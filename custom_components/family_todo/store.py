"""Data model + persistence for a single Family Todo list.

Split in two on purpose: `TodoListData` is a plain-Python model with no
Home Assistant dependency, so its CRUD/ordering/subtask logic can be unit
tested without spinning up a `hass` instance. `FamilyTodoStore` is the thin
wrapper that loads/saves that model through HA's own storage (`Store`),
mirroring how cal_combiner's OwnCalendarStore separates "what the data
looks like" from "where it's persisted".

Subtasks, assignee and section are *not* part of the HA `todo` entity
schema (`TodoItem` only has summary/status/description/due) - they're kept
here as extension data alongside each item, uid-keyed, and are only ever
read/written by the sidepanel via the websocket API. A summary of them
(assignee + delsteg-status) is mirrored into the item's own
`description` field though, via `combine_description`/
`split_description` below, so HA's own todo card and voice assistants
also get to see it - just not the full structured data.

Sections ("delar") group items within a list - e.g. one per room - and
may optionally point at a Home Assistant area (`area_id`, from HA's own
area registry) so the panel can show the area's name/icon instead of
asking for a name again. A section with no `area_id` is just a plain
named group (e.g. "Den här veckan"); items with no `section_id` show up
ungrouped rather than being forced into a section.

Recurrence works differently from the other extension fields: checking
off a recurring item doesn't leave it completed - todo.py intercepts that
transition and instead rolls the item forward to its next occurrence
(new `due`, status back to needs_action, subtasks reset). See
FamilyTodoListEntity.async_update_todo_item.

`quantity` is a free-text amount ("2", "500 g") for shopping-list items -
kept separate from `summary` so the item text stays clean for voice/
search, but mirrored into the description block like the assignee is.

`reminder_sent` backs the due-date push reminder (see reminders.py): it's
set once a reminder has gone out for the item's *current* `due`, and reset
to False by todo.py whenever `due` changes (including a recurrence
rollover), so the next occurrence can be reminded about too. A recurring
item that is *not* checked off gets reminded again at each later
occurrence (`reminded_for` records which one was reminded last), so a
daily "Vattna granen kl 20" keeps nagging every evening until it's done.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
import logging
from typing import Any
import uuid

from dateutil.relativedelta import relativedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, STORAGE_KEY_PREFIX, STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)

RECURRENCE_UNITS = ("days", "weeks", "months")

# Hur många utförda tillfällen som sparas per uppgift - äldsta faller bort.
COMPLETION_LOG_MAX = 100


@dataclass
class Subtask:
    """A single checklist entry within a todo item.

    `due`/`recurrence` are independent of the parent item's own - a
    subtask can have its own deadline and repeat on its own schedule
    (e.g. "vattna blommorna" every 3 days inside a longer-lived item).
    Rollover on check-off is handled the same place the item-level one
    is (ws_set_item_extra in ws_api.py, mirroring the pattern in
    todo.py's async_update_todo_item), not here - this class only holds
    the data.
    """

    id: str
    summary: str
    complete: bool = False
    due: str | None = None
    recurrence: "Recurrence | None" = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "summary": self.summary,
            "complete": self.complete,
            "due": self.due,
            "recurrence": self.recurrence.to_dict() if self.recurrence else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Subtask":
        recurrence_data = data.get("recurrence")
        return cls(
            id=data["id"],
            summary=data["summary"],
            complete=bool(data.get("complete", False)),
            due=data.get("due"),
            recurrence=Recurrence.from_dict(recurrence_data) if recurrence_data else None,
        )


@dataclass
class Section:
    """A named group of items within a list, optionally tied to an HA area.

    `category` is set on sections created from the shopping-list presets
    (see categories.py) - it's what lets a new item be sorted into e.g.
    "Mejeri" automatically by keyword, independent of what the section is
    later renamed to.
    """

    id: str
    name: str
    area_id: str | None = None
    icon: str | None = None
    category: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "area_id": self.area_id,
            "icon": self.icon,
            "category": self.category,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Section":
        return cls(
            id=data["id"],
            name=data["name"],
            area_id=data.get("area_id"),
            icon=data.get("icon"),
            category=data.get("category"),
        )


# Skydd mot en oändlig loop i Recurrence.roll_due om lagrad data är konstig
# (t.ex. ett förfallodatum långt bak i tiden med intervallet "1 dag").
_MAX_CATCH_UP_STEPS = 10_000


def _parse_due_value(value: str | None) -> date | datetime | None:
    """`due` som lagrat ("YYYY-MM-DD" eller ISO-datetime) -> date/datetime, eller None."""
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


@dataclass
class Recurrence:
    """How often a task repeats, e.g. "every other week" (interval=2, unit="weeks")."""

    interval: int
    unit: str  # one of RECURRENCE_UNITS

    def to_dict(self) -> dict[str, Any]:
        return {"interval": self.interval, "unit": self.unit}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Recurrence":
        return cls(interval=int(data["interval"]), unit=data.get("unit", "weeks"))

    def next_date(self, from_date: date) -> date:
        """Nästa förfallodatum räknat från `from_date` (oftast förra förfallodatumet).

        Fungerar lika bra med en datetime - klockslaget följer då med.
        """
        return from_date + relativedelta(**{self.unit: self.interval})

    def roll_due(self, current_due: str | None, now: datetime) -> str:
        """Förfallodatumet för nästa tillfälle, som ISO-sträng, när det här bockas av.

        - Räknas från förra förfallodatumet, så rytmen behålls (en
          söndagssyssla förblir en söndagssyssla även om den görs på
          tisdagen) - eller från idag om inget förfallodatum fanns.
        - Ett klockslag på förfallodatumet följer med till nästa tillfälle,
          i lokal tid (18:00 förblir 18:00 även över sommartidsskiftet).
          Utan det skulle påminnelser (som kräver ett klockslag, se
          reminders.py) bara fungera för allra första tillfället.
        - Hoppar fram förbi tillfällen som redan passerat: en veckosyssla
          som bockas av tre veckor sent hamnar på nästa kommande tillfälle,
          inte på ett datum som redan är förfallet (och då direkt skulle
          trigga en ny påminnelse). Ett datum-utan-tid får landa på idag -
          det är fortfarande att göra idag, inte försenat.
        """
        parsed = _parse_due_value(current_due)
        if isinstance(parsed, datetime):
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=dt_util.get_default_time_zone())
            nxt = self.next_date(dt_util.as_local(parsed))
            for _ in range(_MAX_CATCH_UP_STEPS):
                if nxt > now:
                    break
                nxt = self.next_date(nxt)
            return nxt.isoformat()

        today = now.date()
        nxt = self.next_date(parsed or today)
        for _ in range(_MAX_CATCH_UP_STEPS):
            if nxt >= today:
                break
            nxt = self.next_date(nxt)
        return nxt.isoformat()


@dataclass
class CompletionLogEntry:
    """Ett utfört tillfälle av en återkommande uppgift (eller ett av dess delsteg).

    Skrivs när en återkommande uppgift/delsteg bockas av och rullar vidare
    (todo.py:async_update_todo_item, ws_api.py för delsteg) - annars finns
    inget spår kvar av att den gjorts, eftersom den direkt öppnas igen.
    `due` är förfallodatumet som gällde för just det tillfället, så panelen
    kan visa om det gjordes i tid. `subtask` är delstegets namn om det var
    ett delsteg som bockades av, annars None.
    """

    at: str  # ISO datetime (lokal tid) för avbockningen
    due: str | None = None
    by: str | None = None
    subtask: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"at": self.at, "due": self.due, "by": self.by, "subtask": self.subtask}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CompletionLogEntry":
        return cls(at=data["at"], due=data.get("due"), by=data.get("by"), subtask=data.get("subtask"))


@dataclass
class TodoItemData:
    """A todo item plus the extension fields the HA `todo` platform can't hold."""

    uid: str
    summary: str
    status: str = "needs_action"  # "needs_action" | "completed"
    description: str | None = None
    due: str | None = None  # ISO date or datetime string
    assignee: str | None = None
    subtasks: list[Subtask] = field(default_factory=list)
    section_id: str | None = None
    recurrence: Recurrence | None = None
    last_completed: str | None = None  # ISO date of the last time this was checked off
    reminder_sent: bool = False  # se reminders.py - nollställs varje gång `due` ändras
    # Vilket tillfälle (ISO-datetime) senaste påminnelsen gällde - för en
    # återkommande uppgift som inte bockats av påminns det igen vid nästa
    # tillfälle (se reminders.py). None = `due` självt (äldre data).
    reminded_for: str | None = None
    # "Snooza 30 min" från notisen: påminn igen vid den här tiden (ISO).
    # Nollställs när påminnelsen skickats eller `due` ändras.
    snoozed_until: str | None = None
    # Bild som följer med påminnelsenotisen (https://, /local/ eller
    # /api/image/serve/ - se ws_api.ALLOWED_IMAGE_PREFIXES).
    image: str | None = None
    quantity: str | None = None  # fritext, t.ex. "2" eller "500 g" - mest för inköpslistor
    completion_log: list[CompletionLogEntry] = field(default_factory=list)  # äldst först

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "summary": self.summary,
            "status": self.status,
            "description": self.description,
            "due": self.due,
            "assignee": self.assignee,
            "subtasks": [s.to_dict() for s in self.subtasks],
            "section_id": self.section_id,
            "recurrence": self.recurrence.to_dict() if self.recurrence else None,
            "last_completed": self.last_completed,
            "reminder_sent": self.reminder_sent,
            "reminded_for": self.reminded_for,
            "snoozed_until": self.snoozed_until,
            "image": self.image,
            "quantity": self.quantity,
            "completion_log": [e.to_dict() for e in self.completion_log],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TodoItemData":
        recurrence_data = data.get("recurrence")
        return cls(
            uid=data["uid"],
            summary=data["summary"],
            status=data.get("status", "needs_action"),
            description=data.get("description"),
            due=data.get("due"),
            assignee=data.get("assignee"),
            subtasks=[Subtask.from_dict(s) for s in data.get("subtasks", [])],
            section_id=data.get("section_id"),
            recurrence=Recurrence.from_dict(recurrence_data) if recurrence_data else None,
            last_completed=data.get("last_completed"),
            reminder_sent=bool(data.get("reminder_sent", False)),
            reminded_for=data.get("reminded_for"),
            snoozed_until=data.get("snoozed_until"),
            image=data.get("image"),
            quantity=data.get("quantity"),
            completion_log=[CompletionLogEntry.from_dict(e) for e in data.get("completion_log") or []],
        )

    def log_completion(self, entry: CompletionLogEntry) -> None:
        """Lägger till ett utfört tillfälle och kapar loggen till COMPLETION_LOG_MAX."""
        self.completion_log = [*self.completion_log, entry][-COMPLETION_LOG_MAX:]

    @property
    def subtask_progress(self) -> tuple[int, int]:
        """Return (antal klara, totalt antal) delsteg."""
        if not self.subtasks:
            return (0, 0)
        done = sum(1 for s in self.subtasks if s.complete)
        return (done, len(self.subtasks))


# Markerar var vår auto-genererade sammanfattning börjar i `description`
# (se split_description/combine_description) - ett stycke ingen användare
# rimligen skriver av misstag, så det alltid går att hitta och ersätta
# hela blocket istället för att råka duplicera eller blanda ihop det med
# användarens egen text.
_META_MARKER = "⸻ Family Todo ⸻"


def split_description(description: str | None) -> str:
    """Den del av `description` användaren själv skrivit, utan vårt auto-block.

    Panelen visar/redigerar bara den här delen - se `combine_description`
    för själva blocket med tilldelning/delsteg-status som visas i HA:s
    vanliga todo-kort och för röstassistenten (se IDEAS.md "Synlighet för
    delsteg/tilldelning utanför panelen").
    """
    if not description:
        return ""
    idx = description.find(_META_MARKER)
    return description[:idx].rstrip("\n") if idx != -1 else description


def combine_description(
    user_text: str | None,
    assignee: str | None,
    subtasks: list[Subtask],
    quantity: str | None = None,
) -> str | None:
    """Lägger till en auto-genererad rad för tilldelning/delsteg-status i `description`.

    Ersätter alltid ett ev. redan befintligt block (hittat via
    `_META_MARKER`) istället för att lägga till ett nytt, så upprepade
    anrop (varje gång tilldelning eller delsteg ändras) inte duplicerar
    raden. `user_text` ska redan vara körd genom `split_description` om
    den kan innehålla ett gammalt block (t.ex. en beskrivning som kommer
    tillbaka oförändrad från HA:s eget redigeringsläge).
    """
    user_text = (user_text or "").rstrip("\n")
    meta_lines = []
    if quantity:
        meta_lines.append(f"🔢 {quantity}")
    if assignee:
        meta_lines.append(f"👤 {assignee}")
    if subtasks:
        done = sum(1 for s in subtasks if s.complete)
        meta_lines.append(f"☑️ {done}/{len(subtasks)} delsteg klara")
    if not meta_lines:
        return user_text or None
    meta_block = _META_MARKER + "\n" + "\n".join(meta_lines)
    return f"{user_text}\n\n{meta_block}" if user_text else meta_block


class TodoListData:
    """In-memory model for one list: an ordered collection of items + sections."""

    def __init__(self, items: list[TodoItemData] | None = None) -> None:
        self._items: dict[str, TodoItemData] = {i.uid: i for i in (items or [])}
        self._order: list[str] = [i.uid for i in (items or [])]
        self._sections: dict[str, Section] = {}
        self._section_order: list[str] = []
        # Fylls av from_dict med det som inte gick att läsa in - se där.
        self.load_errors: list[str] = []

    def to_dict(self) -> dict[str, Any]:
        return {
            "items": {uid: item.to_dict() for uid, item in self._items.items()},
            "order": list(self._order),
            "sections": {sid: section.to_dict() for sid, section in self._sections.items()},
            "section_order": list(self._section_order),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TodoListData":
        """Bygger modellen från sparad data - tolerant mot trasiga poster.

        En enskild uppgift/sektion som inte går att tolka hoppas över (och
        noteras i `load_errors`) istället för att hela listan kraschar vid
        uppstart. FamilyTodoStore använder `load_errors` för att spara undan
        originaldatan och skapa ett repair-issue, se IDEAS.md "Robusthet".
        """
        errors: list[str] = []
        if data is None:
            data = {}
        if not isinstance(data, dict):
            errors.append(f"oväntat format på hela listan ({type(data).__name__})")
            data = {}

        items_by_uid: dict[str, TodoItemData] = {}
        for uid, item_data in _as_dict(data.get("items"), "items", errors).items():
            try:
                items_by_uid[uid] = TodoItemData.from_dict(item_data)
            except (KeyError, TypeError, ValueError, AttributeError) as err:
                errors.append(f"uppgift {uid}: {err!r}")
        order = [uid for uid in _as_list(data.get("order"), "order", errors) if uid in items_by_uid]
        # Om ordningslistan tappat bort en uid (t.ex. korrupt data) - visa den
        # ändå, sist, hellre än att tyst döljas.
        order += [uid for uid in items_by_uid if uid not in order]

        sections_by_id: dict[str, Section] = {}
        for sid, section_data in _as_dict(data.get("sections"), "sections", errors).items():
            try:
                sections_by_id[sid] = Section.from_dict(section_data)
            except (KeyError, TypeError, ValueError, AttributeError) as err:
                errors.append(f"sektion {sid}: {err!r}")
        section_order = [
            sid for sid in _as_list(data.get("section_order"), "section_order", errors) if sid in sections_by_id
        ]
        section_order += [sid for sid in sections_by_id if sid not in section_order]

        model = cls()
        model._items = items_by_uid
        model._order = order
        model._sections = sections_by_id
        model._section_order = section_order
        model.load_errors = errors
        return model

    @property
    def items(self) -> list[TodoItemData]:
        """Alla items i sparad ordning."""
        return [self._items[uid] for uid in self._order]

    def get(self, uid: str) -> TodoItemData | None:
        return self._items.get(uid)

    def add(self, item: TodoItemData, *, uid: str | None = None) -> TodoItemData:
        if uid is None:
            uid = uuid.uuid4().hex
        item.uid = uid
        self._items[uid] = item
        self._order.append(uid)
        return item

    def update(self, uid: str, **changes: Any) -> TodoItemData | None:
        item = self._items.get(uid)
        if item is None:
            return None
        for key, value in changes.items():
            setattr(item, key, value)
        return item

    def delete(self, uids: list[str]) -> None:
        for uid in uids:
            self._items.pop(uid, None)
        self._order = [uid for uid in self._order if uid not in uids]

    def move(self, uid: str, previous_uid: str | None) -> None:
        if uid not in self._order:
            return
        self._order.remove(uid)
        if previous_uid is None:
            self._order.insert(0, uid)
        else:
            try:
                index = self._order.index(previous_uid)
            except ValueError:
                self._order.append(uid)
            else:
                self._order.insert(index + 1, uid)

    # ---- sections ----

    @property
    def sections(self) -> list[Section]:
        """Alla sektioner i sparad ordning."""
        return [self._sections[sid] for sid in self._section_order]

    def get_section(self, section_id: str) -> Section | None:
        return self._sections.get(section_id)

    def add_section(self, section: Section, *, section_id: str | None = None) -> Section:
        if section_id is None:
            section_id = uuid.uuid4().hex
        section.id = section_id
        self._sections[section_id] = section
        self._section_order.append(section_id)
        return section

    def update_section(self, section_id: str, **changes: Any) -> Section | None:
        section = self._sections.get(section_id)
        if section is None:
            return None
        for key, value in changes.items():
            setattr(section, key, value)
        return section

    def move_section(self, section_id: str, previous_section_id: str | None) -> None:
        """Samma semantik som `move`, fast för sektionsordningen."""
        if section_id not in self._section_order:
            return
        self._section_order.remove(section_id)
        if previous_section_id is None:
            self._section_order.insert(0, section_id)
        else:
            try:
                index = self._section_order.index(previous_section_id)
            except ValueError:
                self._section_order.append(section_id)
            else:
                self._section_order.insert(index + 1, section_id)

    def delete_section(self, section_id: str) -> None:
        """Tar bort sektionen. Dess uppgifter tas INTE bort - de blir omärkta.

        En bortagen sektion ska aldrig ta uppgifterna i den med sig - att
        radera en gruppering är inte samma sak som att radera det som låg
        i den.
        """
        self._sections.pop(section_id, None)
        self._section_order = [sid for sid in self._section_order if sid != section_id]
        for item in self._items.values():
            if item.section_id == section_id:
                item.section_id = None


def _as_dict(value: Any, name: str, errors: list[str]) -> dict:
    if value is None:
        return {}
    if not isinstance(value, dict):
        errors.append(f"{name}: förväntade ett objekt, fick {type(value).__name__}")
        return {}
    return value


def _as_list(value: Any, name: str, errors: list[str]) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        errors.append(f"{name}: förväntade en lista, fick {type(value).__name__}")
        return []
    return value


def corrupt_issue_id(entry_id: str) -> str:
    return f"corrupt_list_{entry_id}"


class FamilyTodoStore:
    """Persists one list's `TodoListData` in Home Assistant's own storage.

    Om den sparade datan inte går att läsa in helt (se
    TodoListData.from_dict) sparas originalet undan i en egen backup-fil
    *innan* något hinner skrivas över, och ett repair-issue skapas så det
    syns under Inställningar → Reparationer istället för att listan bara
    tyst ser tom/ofullständig ut. (Ren JSON-korruption fångar HA:s egen
    Store redan, med ett eget repair-issue och en .corrupt-fil.)
    """

    def __init__(self, hass: HomeAssistant, entry_id: str, name: str | None = None) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self._name = name or entry_id
        self._store = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY_PREFIX}{entry_id}")
        self._data: TodoListData | None = None

    async def async_load(self) -> TodoListData:
        if self._data is None:
            raw = await self._store.async_load()
            model = TodoListData.from_dict(raw)
            if model.load_errors:
                await self._async_handle_load_errors(raw, model.load_errors)
            else:
                ir.async_delete_issue(self._hass, DOMAIN, corrupt_issue_id(self._entry_id))
            self._data = model
        return self._data

    async def _async_handle_load_errors(self, raw: Any, errors: list[str]) -> None:
        stamp = dt_util.utcnow().strftime("%Y%m%d%H%M%S")
        backup_key = f"{STORAGE_KEY_PREFIX}{self._entry_id}.backup_{stamp}"
        await Store(self._hass, STORAGE_VERSION, backup_key).async_save(raw)
        _LOGGER.error(
            "Family Todo: listan %r gick inte att läsa in helt (%d fel: %s). "
            "Originaldatan är sparad i .storage/%s",
            self._name,
            len(errors),
            "; ".join(errors[:5]),
            backup_key,
        )
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            corrupt_issue_id(self._entry_id),
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="corrupt_list",
            translation_placeholders={
                "name": self._name,
                "count": str(len(errors)),
                "backup": f".storage/{backup_key}",
            },
        )

    async def async_save(self) -> None:
        if self._data is not None:
            await self._store.async_save(self._data.to_dict())

    async def async_remove(self) -> None:
        ir.async_delete_issue(self._hass, DOMAIN, corrupt_issue_id(self._entry_id))
        await self._store.async_remove()

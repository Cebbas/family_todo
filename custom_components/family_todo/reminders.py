"""Push reminder for overdue, un-reminded todo items.

Runs a periodic sweep (every REMINDER_CHECK_INTERVAL_SECONDS) over every
Family Todo list's items. An item gets one reminder per occurrence, fired
once its `due` datetime has passed while it's still `needs_action`. A plain
item has a single occurrence (`due`); a recurring one that hasn't been
checked off also counts every later step of its interval as an occurrence
(`_current_occurrence`), so "Vattna granen, varje dag kl 20" reminds again
the next evening if yesterday's wasn't ticked off. Provided:

- `due` has a time component (a plain date like "2026-01-01" has no
  "klockslag" to remind at, so date-only items are silently skipped - see
  `_due_datetime`)
- its `assignee` matches a `person.*` entity's current friendly name (the
  same matching the panel's assignee dropdown already relies on)
- that person has a notify service configured in the NotifyMapStore (set up
  from the panel's "Notiser" tab)

Anything short of that (no time on `due`, no assignee, assignee not mapped
to a notify service) still marks the item as reminded - once - so a missing
mapping produces one log warning instead of one every sweep forever.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import logging

from homeassistant.components.todo import TodoItem, TodoItemStatus
from homeassistant.core import Event, HomeAssistant
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import CONF_OWNER_USER_ID, DOMAIN, REMINDER_CHECK_INTERVAL_SECONDS
from .notify_map import async_get_notify_map_store
from .permissions import async_is_adult
from .store import _MAX_CATCH_UP_STEPS, Subtask, combine_description, split_description

# Knapparna i påminnelsen (se _reminder_payload) - HA:s mobilapp skickar
# tillbaka knappens action-sträng i ett mobile_app_notification_action-event,
# som async_handle_notification_action lyssnar på. Formatet är
# <PREFIX> + "<entry_id>::<uid>".
DONE_ACTION_PREFIX = "FAMILY_TODO_DONE::"
SNOOZE_ACTION_PREFIX = "FAMILY_TODO_SNOOZE::"
SKIP_ACTION_PREFIX = "FAMILY_TODO_SKIP::"
MOBILE_APP_ACTION_EVENT = "mobile_app_notification_action"
SNOOZE_DURATION = timedelta(minutes=30)


def _reminder_payload(list_name: str, entry_id: str, item) -> dict:
    """Notisens innehåll, med knapparna Klar / Snooza 30 min / Hoppa över.

    `data.actions` är mobilappens (iOS/Android) format för actionable
    notifications; andra notify-tjänster ignorerar fältet. "Hoppa över"
    finns bara för återkommande uppgifter (flyttar till nästa tillfälle
    utan att räknas som gjord). `tag` gör att en ny påminnelse om samma
    uppgift ersätter den gamla istället för att staplas. `image` (om satt
    på uppgiften) visas som bild i notisen.
    """
    ref = f"{entry_id}::{item.uid}"
    actions = [
        {"action": f"{DONE_ACTION_PREFIX}{ref}", "title": "Klar"},
        {"action": f"{SNOOZE_ACTION_PREFIX}{ref}", "title": "Snooza 30 min"},
    ]
    if item.recurrence is not None:
        actions.append({"action": f"{SKIP_ACTION_PREFIX}{ref}", "title": "Hoppa över"})
    data: dict = {"tag": f"family_todo_{item.uid}", "actions": actions}
    if item.image:
        data["image"] = item.image
    return {
        "title": list_name,
        "message": f"Påminnelse: {item.summary}",
        "data": data,
    }

_LOGGER = logging.getLogger(__name__)


def _due_datetime(value: str | None) -> datetime | None:
    """Parse `due` into an aware datetime, or None if it has no time-of-day."""
    if not value or len(value) <= 10:  # "YYYY-MM-DD" - date only, nothing to remind "at"
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = dt_util.as_local(parsed)
    return parsed


def _current_occurrence(due_dt: datetime, recurrence, now: datetime) -> datetime:
    """Senaste tillfället som infallit (<= now), räknat från `due` i uppgiftens rytm.

    Utan upprepning är det alltid `due`. Klockslaget följer med i lokal tid,
    precis som när uppgiften rullar vidare (store.py:Recurrence.roll_due).
    """
    if recurrence is None:
        return due_dt
    occurrence = dt_util.as_local(due_dt)
    for _ in range(_MAX_CATCH_UP_STEPS):
        nxt = recurrence.next_date(occurrence)
        if nxt > now:
            break
        occurrence = nxt
    return occurrence


async def _async_check_due_reminders(hass: HomeAssistant, _now) -> None:
    domain_data = hass.data.get(DOMAIN)
    if not domain_data:
        return

    notify_map = await async_get_notify_map_store(hass).async_load()
    person_entity_by_name = {
        state.attributes.get("friendly_name", state.entity_id): state.entity_id
        for state in hass.states.async_all("person")
    }
    now = dt_util.now()

    for entry_data in list(domain_data.values()):
        if not isinstance(entry_data, dict):
            continue  # skips notify_map_store etc - only config-entry dicts have "entity"
        entity = entry_data.get("entity")
        if entity is None:
            continue
        model = await entity._store.async_load()

        changed = False
        for item in model.items:
            if item.status == "completed":
                continue
            due_dt = _due_datetime(item.due)
            if due_dt is None or due_dt > now:
                continue
            occurrence = _current_occurrence(due_dt, item.recurrence, now)
            snoozed = _due_datetime(item.snoozed_until)
            if snoozed is not None:
                if snoozed > now:
                    continue  # snoozad - ingenting förrän snooze-tiden är ute
            elif item.reminder_sent:
                reminded = _due_datetime(item.reminded_for) or due_dt
                if reminded >= occurrence:
                    continue

            person_entity_id = person_entity_by_name.get(item.assignee) if item.assignee else None
            service = notify_map.get(person_entity_id) if person_entity_id else None
            if service:
                try:
                    await hass.services.async_call(
                        "notify",
                        service,
                        _reminder_payload(entity.name, entity._entry.entry_id, item),
                        blocking=True,
                    )
                except Exception:  # noqa: BLE001 - en trasig notistjänst ska inte stoppa resten av sveepen
                    _LOGGER.exception(
                        "Family Todo: notify.%s misslyckades för påminnelsen %r (%s)",
                        service,
                        item.summary,
                        entity.name,
                    )
            else:
                _LOGGER.warning(
                    "Family Todo: kunde inte skicka påminnelse för %r (%s) - "
                    "tilldelad %r har ingen notistjänst kopplad under Notiser i panelen",
                    item.summary,
                    entity.name,
                    item.assignee,
                )
            item.reminder_sent = True
            item.reminded_for = occurrence.isoformat()
            item.snoozed_until = None
            changed = True

        if changed:
            await entity._store.async_save()


async def async_handle_notification_action(hass: HomeAssistant, event: Event) -> None:
    """Hanterar knapparna i påminnelsen på mobilen: Klar, Snooza 30 min, Hoppa över.

    - Klar: samma väg som en avbockning i panelen (entitetens vanliga
      uppdatering), så en återkommande uppgift rullar vidare och loggas med
      vem som gjorde det.
    - Snooza 30 min: påminner igen om 30 minuter (`snoozed_until`).
    - Hoppa över: en återkommande uppgift flyttas till nästa tillfälle utan
      att loggas som gjord.
    Samma behörighetsregel som panelen: ett barn kan bara ändra i en lista
    som saknar ägare eller är dess egen (se ws_api._require_list_write_access).
    """
    action = (event.data or {}).get("action") or ""
    for prefix in (DONE_ACTION_PREFIX, SNOOZE_ACTION_PREFIX, SKIP_ACTION_PREFIX):
        if action.startswith(prefix):
            break
    else:
        return
    entry_id, sep, uid = action[len(prefix):].partition("::")
    if not sep:
        return
    entry_data = (hass.data.get(DOMAIN) or {}).get(entry_id)
    entity = entry_data.get("entity") if isinstance(entry_data, dict) else None
    if entity is None:
        _LOGGER.warning("Family Todo: listan för notisknappen finns inte längre (%s)", entry_id)
        return

    user_id = event.context.user_id if event.context else None
    if not await async_is_adult(hass, user_id):
        owner = entity._entry.data.get(CONF_OWNER_USER_ID)
        if owner and owner != user_id:
            _LOGGER.warning("Family Todo: %s får inte ändra i listan %s", user_id, entity.name)
            return

    model = await entity._store.async_load()
    item = model.get(uid)
    if item is None or item.status == "completed":
        return

    if prefix == SNOOZE_ACTION_PREFIX:
        model.update(uid, snoozed_until=(dt_util.now() + SNOOZE_DURATION).isoformat())
        await entity._store.async_save()
        entity.async_write_ha_state()
        return

    if prefix == SKIP_ACTION_PREFIX:
        if item.recurrence is None:
            return  # knappen visas bara för återkommande uppgifter
        reset_subtasks = [
            Subtask(id=s.id, summary=s.summary, complete=False, recurrence=s.recurrence)
            for s in item.subtasks
        ]
        model.update(
            uid,
            due=item.recurrence.roll_due(item.due, dt_util.now()),
            subtasks=reset_subtasks,
            description=combine_description(
                split_description(item.description), item.assignee, reset_subtasks, item.quantity
            ),
            reminder_sent=False,
            snoozed_until=None,
        )
        await entity._store.async_save()
        entity.async_write_ha_state()
        return

    entity.async_set_context(event.context)
    await entity.async_update_todo_item(
        TodoItem(
            uid=item.uid,
            summary=item.summary,
            status=TodoItemStatus.COMPLETED,
            description=item.description,
            due=_due_value(item.due),
        )
    )


def _due_value(value: str | None):
    """`due` som date/datetime, så som TodoItem vill ha det (samma tolkning som todo.py)."""
    if not value:
        return None
    from datetime import date

    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def async_setup_reminders(hass: HomeAssistant) -> None:
    """Registrerar den periodiska påminnelse-koll för hela integrationens livstid."""

    async def _tick(now) -> None:
        await _async_check_due_reminders(hass, now)

    async_track_time_interval(hass, _tick, timedelta(seconds=REMINDER_CHECK_INTERVAL_SECONDS))

    async def _on_action(event: Event) -> None:
        await async_handle_notification_action(hass, event)

    hass.bus.async_listen(MOBILE_APP_ACTION_EVENT, _on_action)

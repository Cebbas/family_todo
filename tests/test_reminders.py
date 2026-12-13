"""Tests for reminders.py: the due-date push reminder sweep."""
from datetime import timedelta

from homeassistant.components.todo import TodoItem
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.family_todo.const import DOMAIN
from custom_components.family_todo.notify_map import async_get_notify_map_store
from custom_components.family_todo.reminders import _async_check_due_reminders, _due_datetime
from custom_components.family_todo.store import FamilyTodoStore
from custom_components.family_todo.todo import FamilyTodoListEntity


# ---- _due_datetime: date-only values have no "klockslag" to remind at ----

def test_due_datetime_ignores_date_only_values():
    assert _due_datetime("2026-09-09") is None


def test_due_datetime_ignores_missing_value():
    assert _due_datetime(None) is None


def test_due_datetime_parses_naive_datetime_as_local_and_aware():
    parsed = _due_datetime("2026-09-09T18:30")
    assert (parsed.hour, parsed.minute) == (18, 30)
    assert parsed.tzinfo is not None


def test_due_datetime_rejects_unparsable_value():
    assert _due_datetime("not-a-date") is None


# ---- _async_check_due_reminders: needs a hass instance ----

async def _make_entity(hass, entry_id="entry1", name="Hushåll"):
    entry = MockConfigEntry(domain=DOMAIN, entry_id=entry_id, data={"name": name})
    store = FamilyTodoStore(hass, entry_id)
    await store.async_load()
    entity = FamilyTodoListEntity(entry, store)
    entity.hass = hass
    entity.entity_id = f"todo.{entry_id}"
    hass.data.setdefault(DOMAIN, {})[entry_id] = {"entry": entry, "entity": entity}
    return entity


def _overdue() -> str:
    return (dt_util.now() - timedelta(minutes=5)).isoformat()


async def test_sends_notification_for_overdue_item_assigned_to_mapped_person(hass):
    entity = await _make_entity(hass)
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    await async_get_notify_map_store(hass).async_set("person.anna", "mobile_app_annas_phone")

    calls = []
    hass.services.async_register("notify", "mobile_app_annas_phone", lambda call: calls.append(call))

    await entity.async_create_todo_item(TodoItem(summary="Läxor"))
    uid = entity.todo_items[0].uid
    entity._model().update(uid, assignee="Anna", due=_overdue())

    await _async_check_due_reminders(hass, dt_util.now())

    assert len(calls) == 1
    assert calls[0].data["message"] == "Påminnelse: Läxor"
    assert entity._model().get(uid).reminder_sent is True


async def test_does_not_notify_before_due_time(hass):
    entity = await _make_entity(hass)
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    await async_get_notify_map_store(hass).async_set("person.anna", "mobile_app_annas_phone")
    calls = []
    hass.services.async_register("notify", "mobile_app_annas_phone", lambda call: calls.append(call))

    await entity.async_create_todo_item(TodoItem(summary="Om en timme"))
    uid = entity.todo_items[0].uid
    future = (dt_util.now() + timedelta(hours=1)).isoformat()
    entity._model().update(uid, assignee="Anna", due=future)

    await _async_check_due_reminders(hass, dt_util.now())

    assert calls == []
    assert entity._model().get(uid).reminder_sent is False


async def test_skips_completed_items(hass):
    entity = await _make_entity(hass)
    await entity.async_create_todo_item(TodoItem(summary="Klar uppgift"))
    uid = entity.todo_items[0].uid
    entity._model().update(uid, status="completed", due=_overdue())

    await _async_check_due_reminders(hass, dt_util.now())

    assert entity._model().get(uid).reminder_sent is False


async def test_skips_date_only_due_without_marking_reminded(hass):
    # Ett datum utan tid har inget "klockslag" att påminna vid - se _due_datetime.
    entity = await _make_entity(hass)
    await entity.async_create_todo_item(TodoItem(summary="Ingen tid satt"))
    uid = entity.todo_items[0].uid
    entity._model().update(uid, due="2020-01-01")

    await _async_check_due_reminders(hass, dt_util.now())

    assert entity._model().get(uid).reminder_sent is False


async def test_marks_reminded_without_notify_target_so_it_only_warns_once(hass):
    entity = await _make_entity(hass)
    await entity.async_create_todo_item(TodoItem(summary="Otilldelad"))
    uid = entity.todo_items[0].uid
    entity._model().update(uid, due=_overdue())  # ingen assignee, ingen mappning

    await _async_check_due_reminders(hass, dt_util.now())

    assert entity._model().get(uid).reminder_sent is True


async def test_does_not_resend_already_reminded_item(hass):
    entity = await _make_entity(hass)
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    await async_get_notify_map_store(hass).async_set("person.anna", "mobile_app_annas_phone")
    calls = []
    hass.services.async_register("notify", "mobile_app_annas_phone", lambda call: calls.append(call))

    await entity.async_create_todo_item(TodoItem(summary="Redan påmind"))
    uid = entity.todo_items[0].uid
    entity._model().update(uid, assignee="Anna", due=_overdue(), reminder_sent=True)

    await _async_check_due_reminders(hass, dt_util.now())

    assert calls == []


# ---- "Klar"-knappen i påminnelsen ----

from homeassistant.core import Context  # noqa: E402

from custom_components.family_todo.reminders import (  # noqa: E402
    DONE_ACTION_PREFIX,
    MOBILE_APP_ACTION_EVENT,
    SKIP_ACTION_PREFIX,
    SNOOZE_ACTION_PREFIX,
    async_handle_notification_action,
)
from custom_components.family_todo.store import Recurrence  # noqa: E402


async def test_reminder_carries_a_done_action(hass):
    entity = await _make_entity(hass)
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    await async_get_notify_map_store(hass).async_set("person.anna", "mobile_app_annas_phone")
    calls = []
    hass.services.async_register("notify", "mobile_app_annas_phone", lambda call: calls.append(call))

    await entity.async_create_todo_item(TodoItem(summary="Läxor"))
    uid = entity.todo_items[0].uid
    entity._model().update(uid, assignee="Anna", due=_overdue())
    await _async_check_due_reminders(hass, None)
    await hass.async_block_till_done()

    actions = calls[0].data["data"]["actions"]
    assert actions == [
        {"action": f"{DONE_ACTION_PREFIX}entry1::{uid}", "title": "Klar"},
        {"action": f"{SNOOZE_ACTION_PREFIX}entry1::{uid}", "title": "Snooza 30 min"},
    ]
    assert "image" not in calls[0].data["data"]


async def test_done_action_completes_the_item(hass):
    entity = await _make_entity(hass)
    await entity.async_create_todo_item(TodoItem(summary="Läxor"))
    uid = entity.todo_items[0].uid

    from homeassistant.core import Event

    await async_handle_notification_action(
        hass, Event(MOBILE_APP_ACTION_EVENT, {"action": f"{DONE_ACTION_PREFIX}entry1::{uid}"}, context=Context())
    )
    assert entity._model().get(uid).status == "completed"


async def test_done_action_rolls_a_recurring_item_forward(hass, freezer):
    freezer.move_to("2026-11-15 19:00:00")
    entity = await _make_entity(hass)
    await entity.async_create_todo_item(TodoItem(summary="Soporna"))
    uid = entity.todo_items[0].uid
    entity._model().update(uid, recurrence=Recurrence(1, "weeks"), due="2026-11-15")
    from homeassistant.core import Event

    await async_handle_notification_action(
        hass, Event(MOBILE_APP_ACTION_EVENT, {"action": f"{DONE_ACTION_PREFIX}entry1::{uid}"}, context=Context())
    )
    item = entity._model().get(uid)
    assert (item.status, item.due) == ("needs_action", "2026-11-22")


async def test_unrelated_and_malformed_actions_are_ignored(hass):
    entity = await _make_entity(hass)
    await entity.async_create_todo_item(TodoItem(summary="Läxor"))
    uid = entity.todo_items[0].uid
    from homeassistant.core import Event

    for action in ("SOMETHING_ELSE", f"{DONE_ACTION_PREFIX}no-separator", f"{DONE_ACTION_PREFIX}other::{uid}"):
        await async_handle_notification_action(hass, Event(MOBILE_APP_ACTION_EVENT, {"action": action}))
    assert entity._model().get(uid).status == "needs_action"


# ---- återkommande uppgift som inte bockats av: påminns vid varje tillfälle ----

async def _setup_anna(hass):
    hass.states.async_set("person.anna", "home", {"friendly_name": "Anna"})
    await async_get_notify_map_store(hass).async_set("person.anna", "mobile_app_annas_phone")
    calls = []
    hass.services.async_register("notify", "mobile_app_annas_phone", lambda call: calls.append(call))
    return calls


async def test_daily_recurring_item_is_reminded_again_next_day_if_not_checked_off(hass):
    from custom_components.family_todo.store import Recurrence

    entity = await _make_entity(hass)
    calls = await _setup_anna(hass)
    await entity.async_create_todo_item(TodoItem(summary="Vattna granen"))
    uid = entity.todo_items[0].uid
    # Missad igår kväll: förfallotid för ett dygn + 5 min sedan, påminnelse redan skickad då.
    due = dt_util.now() - timedelta(days=1, minutes=5)
    entity._model().update(
        uid, assignee="Anna", due=due.isoformat(), recurrence=Recurrence(interval=1, unit="days"), reminder_sent=True
    )

    await _async_check_due_reminders(hass, dt_util.now())
    assert len(calls) == 1
    item = entity._model().get(uid)
    assert item.reminder_sent is True
    assert dt_util.parse_datetime(item.reminded_for) > due

    # Samma kväll igen: ingen dubblett.
    await _async_check_due_reminders(hass, dt_util.now())
    assert len(calls) == 1


async def test_recurring_item_not_reminded_twice_for_same_occurrence(hass):
    from custom_components.family_todo.store import Recurrence

    entity = await _make_entity(hass)
    calls = await _setup_anna(hass)
    await entity.async_create_todo_item(TodoItem(summary="Vattna granen"))
    uid = entity.todo_items[0].uid
    entity._model().update(
        uid, assignee="Anna", due=_overdue(), recurrence=Recurrence(interval=1, unit="days")
    )

    await _async_check_due_reminders(hass, dt_util.now())
    await _async_check_due_reminders(hass, dt_util.now())
    assert len(calls) == 1


async def test_non_recurring_item_still_reminded_only_once(hass):
    entity = await _make_entity(hass)
    calls = await _setup_anna(hass)
    await entity.async_create_todo_item(TodoItem(summary="Läxor"))
    uid = entity.todo_items[0].uid
    old_due = (dt_util.now() - timedelta(days=3)).isoformat()
    entity._model().update(uid, assignee="Anna", due=old_due, reminder_sent=True)

    await _async_check_due_reminders(hass, dt_util.now())
    assert calls == []


# ---- Snooza / Hoppa över / bild ----

def _action(prefix, uid):
    from homeassistant.core import Event

    return Event(MOBILE_APP_ACTION_EVENT, {"action": f"{prefix}entry1::{uid}"}, context=Context())


async def test_recurring_reminder_has_skip_action_and_image(hass):
    entity = await _make_entity(hass)
    calls = await _setup_anna(hass)
    await entity.async_create_todo_item(TodoItem(summary="Vattna granen"))
    uid = entity.todo_items[0].uid
    entity._model().update(
        uid, assignee="Anna", due=_overdue(), recurrence=Recurrence(1, "days"), image="/api/image/serve/abc/original"
    )
    await _async_check_due_reminders(hass, None)

    data = calls[0].data["data"]
    assert [a["title"] for a in data["actions"]] == ["Klar", "Snooza 30 min", "Hoppa över"]
    assert data["actions"][2]["action"] == f"{SKIP_ACTION_PREFIX}entry1::{uid}"
    assert data["image"] == "/api/image/serve/abc/original"


async def test_snooze_reminds_again_after_30_minutes(hass, freezer):
    freezer.move_to("2026-12-13 20:01:00+01:00")
    entity = await _make_entity(hass)
    calls = await _setup_anna(hass)
    await entity.async_create_todo_item(TodoItem(summary="Vattna granen"))
    uid = entity.todo_items[0].uid
    entity._model().update(
        uid, assignee="Anna", due="2026-12-13T20:00:00+01:00", recurrence=Recurrence(1, "days")
    )
    await _async_check_due_reminders(hass, None)
    assert len(calls) == 1

    await async_handle_notification_action(hass, _action(SNOOZE_ACTION_PREFIX, uid))
    assert entity._model().get(uid).snoozed_until is not None

    freezer.move_to("2026-12-13 20:20:00+01:00")
    await _async_check_due_reminders(hass, None)
    assert len(calls) == 1  # inte än

    freezer.move_to("2026-12-13 20:32:00+01:00")
    await _async_check_due_reminders(hass, None)
    assert len(calls) == 2
    assert entity._model().get(uid).snoozed_until is None

    await _async_check_due_reminders(hass, None)
    assert len(calls) == 2  # snooze-påminnelsen skickas bara en gång


async def test_skip_moves_recurring_item_to_next_occurrence_without_logging(hass, freezer):
    freezer.move_to("2026-12-13 20:05:00+01:00")
    entity = await _make_entity(hass)
    await entity.async_create_todo_item(TodoItem(summary="Vattna granen"))
    uid = entity.todo_items[0].uid
    entity._model().update(
        uid, due="2026-12-13T20:00:00+01:00", recurrence=Recurrence(1, "days"), reminder_sent=True
    )

    await async_handle_notification_action(hass, _action(SKIP_ACTION_PREFIX, uid))

    item = entity._model().get(uid)
    assert item.status == "needs_action"
    assert dt_util.parse_datetime(item.due) == dt_util.parse_datetime("2026-12-14T20:00:00+01:00")
    assert item.reminder_sent is False
    assert item.completion_log == []
    assert item.last_completed is None


async def test_no_reminder_today_when_already_checked_off_today(hass, freezer):
    freezer.move_to("2026-12-13 17:00:00+01:00")
    entity = await _make_entity(hass)
    calls = await _setup_anna(hass)
    await entity.async_create_todo_item(TodoItem(summary="Vattna granen"))
    uid = entity.todo_items[0].uid
    entity._model().update(
        uid, assignee="Anna", due="2026-12-13T20:00:00+01:00", recurrence=Recurrence(1, "days")
    )
    # Vattnad redan kl 17 - rullar till imorgon kl 20.
    await async_handle_notification_action(hass, _action(DONE_ACTION_PREFIX, uid))
    assert dt_util.parse_datetime(entity._model().get(uid).due) == dt_util.parse_datetime("2026-12-14T20:00:00+01:00")

    freezer.move_to("2026-12-13 20:05:00+01:00")
    await _async_check_due_reminders(hass, None)
    assert calls == []

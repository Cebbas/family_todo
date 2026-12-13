"""Diagnostiken får inte läcka namn, notiskopplingar eller bilder."""
from homeassistant.components.todo import TodoItem
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.family_todo.const import DOMAIN
from custom_components.family_todo.diagnostics import async_get_config_entry_diagnostics
from custom_components.family_todo.notify_map import async_get_notify_map_store
from custom_components.family_todo.store import CompletionLogEntry, FamilyTodoStore
from custom_components.family_todo.todo import FamilyTodoListEntity


async def test_diagnostics_redacts_people_and_images(hass):
    entry = MockConfigEntry(domain=DOMAIN, entry_id="e1", data={"name": "Hushåll", "owner_user_id": "u1"})
    store = FamilyTodoStore(hass, "e1")
    await store.async_load()
    entity = FamilyTodoListEntity(entry, store)
    entity.hass = hass
    entity.entity_id = "todo.e1"
    hass.data.setdefault(DOMAIN, {})["e1"] = {"entry": entry, "entity": entity}
    await entity.async_create_todo_item(TodoItem(summary="Vattna granen"))
    uid = entity.todo_items[0].uid
    item = entity._model().update(uid, assignee="Anna", image="/api/image/serve/x/original", description="Anna")
    item.log_completion(CompletionLogEntry(at="2026-12-13T20:00", due="2026-12-13T20:00", by="Anna"))
    await async_get_notify_map_store(hass).async_set("person.anna", "mobile_app_annas_phone")

    diag = await async_get_config_entry_diagnostics(hass, entry)
    text = str(diag)
    assert "Anna" not in text
    assert "mobile_app_annas_phone" not in text
    assert "/api/image/serve" not in text
    assert "u1" not in text
    assert "Vattna granen" in text

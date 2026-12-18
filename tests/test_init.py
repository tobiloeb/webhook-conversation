"""Tests for setting up, unloading and migrating the integration."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.myjarvis_webhook_conversation import async_migrate_entry
from custom_components.myjarvis_webhook_conversation.const import (
    CONF_AI_TASK_WEBHOOK_URL,
    CONF_AUTH_TYPE,
    CONF_ENABLE_STREAMING,
    CONF_OUTPUT_FIELD,
    CONF_PROFILE,
    CONF_TIMEOUT,
    CONF_WEBHOOK_URL,
    DEFAULT_AI_TASK_NAME,
    DEFAULT_CONVERSATION_NAME,
    DEFAULT_OUTPUT_FIELD,
    DEFAULT_PROFILE,
    DOMAIN,
    AuthType,
)

from .conftest import WEBHOOK_URL, setup_entry


async def test_setup_and_unload(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Test loading and unloading a config entry."""
    await setup_entry(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    entity_id = er.async_get(hass).async_get_entity_id(
        "conversation", DOMAIN, next(iter(mock_config_entry.subentries))
    )
    assert entity_id is not None
    assert hass.states.get(entity_id) is not None

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


async def test_update_listener_reloads_entry(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Changing a subentry triggers the update listener and reloads the entry."""
    await setup_entry(hass, mock_config_entry)
    subentry = next(iter(mock_config_entry.subentries.values()))
    data = dict(subentry.data)
    data[CONF_OUTPUT_FIELD] = "changed"

    hass.config_entries.async_update_subentry(mock_config_entry, subentry, data=data)
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert (
        mock_config_entry.subentries[subentry.subentry_id].data[CONF_OUTPUT_FIELD]
        == "changed"
    )


async def test_migrate_v1_to_v2_creates_conversation_subentry(
    hass: HomeAssistant,
) -> None:
    """Legacy options become a conversation subentry and the entry is emptied."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        data={},
        options={
            CONF_WEBHOOK_URL: WEBHOOK_URL,
            CONF_OUTPUT_FIELD: "answer",
            CONF_PROFILE: "kitchen",
            CONF_TIMEOUT: 45,
            CONF_ENABLE_STREAMING: False,
            CONF_AUTH_TYPE: AuthType.BASIC,
        },
        title="Legacy",
    )
    entry.add_to_hass(hass)

    assert await async_migrate_entry(hass, entry)
    await hass.async_block_till_done()

    assert entry.version == 2
    assert entry.data == {}
    assert entry.options == {}
    subentries = list(entry.subentries.values())
    assert len(subentries) == 1
    subentry = subentries[0]
    assert subentry.subentry_type == "conversation"
    assert subentry.title == DEFAULT_CONVERSATION_NAME
    assert subentry.data[CONF_WEBHOOK_URL] == WEBHOOK_URL
    assert subentry.data[CONF_OUTPUT_FIELD] == "answer"
    assert subentry.data[CONF_PROFILE] == "kitchen"
    assert subentry.data[CONF_TIMEOUT] == 45
    assert subentry.data[CONF_ENABLE_STREAMING] is False
    assert subentry.data[CONF_AUTH_TYPE] == AuthType.BASIC


async def test_migrate_v1_to_v2_creates_ai_task_subentry(
    hass: HomeAssistant,
) -> None:
    """Legacy ai_task webhook URL creates an additional ai_task subentry."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        data={},
        options={
            CONF_WEBHOOK_URL: WEBHOOK_URL,
            CONF_AI_TASK_WEBHOOK_URL: "https://jarvis.example/api/ai_task",
        },
        title="Legacy",
    )
    entry.add_to_hass(hass)

    assert await async_migrate_entry(hass, entry)

    types = {s.subentry_type: s for s in entry.subentries.values()}
    assert set(types) == {"conversation", "ai_task"}
    assert types["conversation"].data[CONF_WEBHOOK_URL] == WEBHOOK_URL
    assert types["conversation"].data[CONF_OUTPUT_FIELD] == DEFAULT_OUTPUT_FIELD
    assert types["conversation"].data[CONF_PROFILE] == DEFAULT_PROFILE
    assert types["ai_task"].title == DEFAULT_AI_TASK_NAME
    assert (
        types["ai_task"].data[CONF_WEBHOOK_URL]
        == "https://jarvis.example/api/ai_task"
    )


async def test_migrate_v1_removes_legacy_entities_and_device(
    hass: HomeAssistant,
) -> None:
    """Legacy entity registry entries and the old device are removed."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=1,
        data={},
        options={
            CONF_WEBHOOK_URL: WEBHOOK_URL,
            CONF_AI_TASK_WEBHOOK_URL: "https://jarvis.example/api/ai_task",
        },
        title="Legacy",
    )
    entry.add_to_hass(hass)

    entity_registry = er.async_get(hass)
    device_registry = dr.async_get(hass)
    conversation_entity = entity_registry.async_get_or_create(
        "conversation", DOMAIN, f"{entry.entry_id}-conversation"
    )
    ai_task_entity = entity_registry.async_get_or_create(
        "ai_task", DOMAIN, f"{entry.entry_id}-ai_task"
    )
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
    )

    assert await async_migrate_entry(hass, entry)

    assert entity_registry.async_get(conversation_entity.entity_id) is None
    assert entity_registry.async_get(ai_task_entity.entity_id) is None
    assert device_registry.async_get(device.id) is None


async def test_migrate_v2_is_noop(hass: HomeAssistant) -> None:
    """Version 2 entries are returned unchanged."""
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={})
    entry.add_to_hass(hass)

    assert await async_migrate_entry(hass, entry)
    assert entry.version == 2
    assert entry.subentries == {}


async def test_migrate_newer_version_returns_false(hass: HomeAssistant) -> None:
    """Entries from a newer version cannot be migrated."""
    entry = MockConfigEntry(domain=DOMAIN, version=3, data={})
    entry.add_to_hass(hass)

    assert not await async_migrate_entry(hass, entry)


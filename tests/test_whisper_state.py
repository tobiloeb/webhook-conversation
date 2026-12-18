"""Tests for the whisper state store and sensor lookup."""

from __future__ import annotations

import time

import pytest
from freezegun import freeze_time
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.myjarvis_webhook_conversation.const import DOMAIN
from custom_components.myjarvis_webhook_conversation.whisper_state import (
    WHISPER_TTL_SECONDS,
    WhisperStateStore,
    find_whisper_sensor,
)


def test_record_and_consume_once() -> None:
    """consume() returns the value exactly once."""
    store = WhisperStateStore()
    store.record("conv-1", True)

    assert store.consume("conv-1") is True
    assert store.consume("conv-1") is False


def test_peek_is_side_effect_free() -> None:
    """peek() returns the value without removing it."""
    store = WhisperStateStore()
    store.record("conv-1", True)

    assert store.peek("conv-1") is True
    assert store.peek("conv-1") is True
    assert store.consume("conv-1") is True
    assert store.peek("conv-1") is False


def test_unknown_conversation_id() -> None:
    """Unknown conversation IDs fail closed."""
    store = WhisperStateStore()
    assert store.peek("unknown") is False
    assert store.consume("unknown") is False


@freeze_time("2026-01-01 12:00:00", auto_tick_seconds=0)
def test_entry_expires_after_ttl() -> None:
    """Entries older than the TTL are treated as not whispered."""
    store = WhisperStateStore()
    store.record("conv-1", True)

    with freeze_time("2026-01-01 12:00:29"):
        assert store.peek("conv-1") is True

    with freeze_time("2026-01-01 12:00:31"):
        assert store.peek("conv-1") is False

    # Expired entry was dropped by peek()
    assert store.consume("conv-1") is False


def test_consume_after_ttl_returns_false() -> None:
    """consume() also respects the TTL and removes the entry."""
    store = WhisperStateStore()
    store.record("conv-1", True)

    with freeze_time("2026-01-01 12:00:31"):
        assert store.consume("conv-1") is False

    with freeze_time("2026-01-01 12:00:32"):
        assert store.consume("conv-1") is False


def test_ttl_boundary_is_inclusive() -> None:
    """An entry exactly at the TTL boundary is still valid."""
    store = WhisperStateStore()
    with freeze_time("2026-01-01 12:00:00"):
        store.record("conv-1", True)

    with freeze_time("2026-01-01 12:00:30"):
        assert store.peek("conv-1") is True


def test_store_caps_entries() -> None:
    """Oldest entries are dropped when the store grows too large."""
    store = WhisperStateStore()
    with freeze_time("2026-01-01 12:00:00"):
        for index in range(501):
            store.record(f"conv-{index}", True)

    assert store.peek("conv-0") is False
    assert store.peek("conv-1") is True
    assert store.peek("conv-500") is True


def _make_entry(hass: HomeAssistant) -> str:
    from pytest_homeassistant.common import MockConfigEntry

    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    return entry.entry_id


def _register_device_with_entities(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
    unique_id_suffix: bool,
) -> tuple[str, str]:
    entry_id = _make_entry(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry_id,
        identifiers={(DOMAIN, "device-1")},
    )
    satellite = entity_registry.async_get_or_create(
        "assist_satellite",
        "test",
        "sat-1",
        device_id=device.id,
    )
    sensor = entity_registry.async_get_or_create(
        "binary_sensor",
        "hassmic",
        "whisper-sensor" if unique_id_suffix else "other",
        suggested_object_id="echo_last_request_whispered"
        if not unique_id_suffix
        else "echo_whisper",
        device_id=device.id,
    )
    if unique_id_suffix:
        # Force the hassmic unique_id suffix convention
        entity_registry.async_update_entity(
            sensor.entity_id, new_unique_id="abc_last_request_whispered"
        )
    else:
        entity_registry.async_update_entity(
            sensor.entity_id, new_unique_id="abc_other"
        )
    return satellite.entity_id, sensor.entity_id


@pytest.mark.parametrize("unique_id_suffix", [True, False], ids=["unique_id", "entity_id"])
async def test_find_whisper_sensor(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
    unique_id_suffix: bool,
) -> None:
    """Whisper sensor is found by unique_id or entity_id suffix on the same device."""
    satellite_id, sensor_id = _register_device_with_entities(
        hass, entity_registry, device_registry, unique_id_suffix
    )

    assert find_whisper_sensor(hass, satellite_id) == sensor_id


async def test_find_whisper_sensor_unknown_satellite(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """Unknown satellite IDs fail closed."""
    _register_device_with_entities(hass, entity_registry, device_registry, True)
    assert find_whisper_sensor(hass, "assist_satellite.does_not_exist") is None


async def test_find_whisper_sensor_no_sensor_on_device(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """A satellite without a whisper sensor returns None."""
    entry_id = _make_entry(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry_id,
        identifiers={(DOMAIN, "device-2")},
    )
    satellite = entity_registry.async_get_or_create(
        "assist_satellite",
        "test",
        "sat-2",
        device_id=device.id,
    )
    assert find_whisper_sensor(hass, satellite.entity_id) is None


async def test_find_whisper_sensor_does_not_leak_other_device(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    device_registry: dr.DeviceRegistry,
) -> None:
    """A whisper sensor on a different device is never returned."""
    entry_id = _make_entry(hass)
    other_device = device_registry.async_get_or_create(
        config_entry_id=entry_id,
        identifiers={(DOMAIN, "device-other")},
    )
    satellite_device = device_registry.async_get_or_create(
        config_entry_id=entry_id,
        identifiers={(DOMAIN, "device-sat")},
    )
    entity_registry.async_get_or_create(
        "binary_sensor",
        "hassmic",
        "other_last_request_whispered",
        suggested_object_id="other_last_request_whispered",
        device_id=other_device.id,
    )
    satellite = entity_registry.async_get_or_create(
        "assist_satellite",
        "test",
        "sat-3",
        device_id=satellite_device.id,
    )
    assert find_whisper_sensor(hass, satellite.entity_id) is None


def test_ttl_constant_is_30_seconds() -> None:
    """The TTL is a documented, intentional value."""
    assert WHISPER_TTL_SECONDS == 30.0
    assert isinstance(time.monotonic(), float)

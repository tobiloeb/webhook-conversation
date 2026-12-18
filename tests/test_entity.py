"""Tests for the shared base entity helpers."""

from __future__ import annotations

import base64
from types import MappingProxyType

import pytest
from homeassistant.config_entries import ConfigSubentry
from pytest_homeassistant.common import MockConfigEntry

from custom_components.myjarvis_webhook_conversation.const import (
    CONF_AUTH_TYPE,
    CONF_PASSWORD,
    CONF_TIMEOUT,
    CONF_USERNAME,
    CONF_WEBHOOK_URL,
    DEFAULT_TIMEOUT,
    DOMAIN,
    AuthType,
)
from custom_components.myjarvis_webhook_conversation.entity import (
    WebhookConversationBaseEntity,
)

URL = "https://jarvis.example/api"


def _entity(data: dict) -> WebhookConversationBaseEntity:
    entry = MockConfigEntry(domain=DOMAIN, version=2, data={})
    subentry = ConfigSubentry(
        data=MappingProxyType(data),
        subentry_type="conversation",
        title="Base",
        unique_id=None,
    )
    return WebhookConversationBaseEntity(entry, subentry)


def test_auth_type_none_sends_no_auth_header() -> None:
    entity = _entity({CONF_WEBHOOK_URL: URL})
    headers = entity._get_auth_headers()
    assert headers == {"Content-Type": "application/json"}


def test_basic_auth_header() -> None:
    entity = _entity(
        {
            CONF_WEBHOOK_URL: URL,
            CONF_AUTH_TYPE: AuthType.BASIC,
            CONF_USERNAME: "user",
            CONF_PASSWORD: "pass",
        }
    )
    headers = entity._get_auth_headers()
    expected = base64.b64encode(b"user:pass").decode()
    assert headers["Authorization"] == f"Basic {expected}"


@pytest.mark.parametrize(
    "data",
    [
        {CONF_AUTH_TYPE: AuthType.BASIC},
        {CONF_AUTH_TYPE: AuthType.BASIC, CONF_USERNAME: "user"},
        {CONF_AUTH_TYPE: AuthType.BASIC, CONF_PASSWORD: "pass"},
    ],
    ids=["no-creds", "no-password", "no-username"],
)
def test_incomplete_basic_auth_sends_no_header(data: dict) -> None:
    entity = _entity({CONF_WEBHOOK_URL: URL, **data})
    assert "Authorization" not in entity._get_auth_headers()


def test_timeout_defaults_to_30() -> None:
    entity = _entity({CONF_WEBHOOK_URL: URL})
    assert entity._timeout == DEFAULT_TIMEOUT


def test_timeout_from_subentry() -> None:
    entity = _entity({CONF_WEBHOOK_URL: URL, CONF_TIMEOUT: 7})
    assert entity._timeout == 7

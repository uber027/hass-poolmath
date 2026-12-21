"""Tests for Pool Math config flow."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant import config_entries
from homeassistant.const import CONF_NAME, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.poolmath.const import (
    CONF_POOL_ID,
    CONF_SHARE_URL,
    CONF_TARGET,
    CONF_USER_ID,
    DEFAULT_NAME,
    DEFAULT_TARGET,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
)


pytestmark = pytest.mark.usefixtures('enable_custom_integrations')


@pytest.fixture(autouse=True)
def mock_setup_entry():
    """Keep config flow tests independent from the network and platform setup."""
    with patch('custom_components.poolmath.async_setup_entry', return_value=True):
        yield


async def test_form_user_step_shows_form(hass: HomeAssistant) -> None:
    """Test we get the form on initial user step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={'source': config_entries.SOURCE_USER}
    )

    assert result['type'] == FlowResultType.FORM
    assert result['step_id'] == 'user'
    assert not result['errors']


async def test_form_user_step_with_valid_url(hass: HomeAssistant) -> None:
    """Test successful config flow with valid share URL."""
    with patch(
        'custom_components.poolmath.config_flow.PoolMathClient.fetch_ids_using_share_url',
        new_callable=AsyncMock,
        return_value=('test-user-id', 'test-pool-id'),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={'source': config_entries.SOURCE_USER}
        )

        result = await hass.config_entries.flow.async_configure(
            result['flow_id'],
            {
                CONF_SHARE_URL: 'https://www.troublefreepool.com/mypool/abc123/xyz789',
                CONF_NAME: 'My Pool',
                CONF_TARGET: DEFAULT_TARGET,
                CONF_SCAN_INTERVAL: DEFAULT_UPDATE_INTERVAL,
            },
        )

        assert result['type'] == FlowResultType.CREATE_ENTRY
        assert result['title'] == 'Pool Math'
        assert result['data'][CONF_USER_ID] == 'test-user-id'
        assert result['data'][CONF_POOL_ID] == 'test-pool-id'
        assert result['data'][CONF_NAME] == 'My Pool'


async def test_form_user_step_with_invalid_url(hass: HomeAssistant) -> None:
    """Test config flow with invalid share URL shows error."""
    with patch(
        'custom_components.poolmath.config_flow.PoolMathClient.fetch_ids_using_share_url',
        new_callable=AsyncMock,
        return_value=(None, None),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={'source': config_entries.SOURCE_USER}
        )

        result = await hass.config_entries.flow.async_configure(
            result['flow_id'],
            {
                CONF_SHARE_URL: 'https://example.com/invalid',
                CONF_NAME: DEFAULT_NAME,
                CONF_TARGET: DEFAULT_TARGET,
                CONF_SCAN_INTERVAL: DEFAULT_UPDATE_INTERVAL,
            },
        )

        assert result['type'] == FlowResultType.FORM
        assert result['errors'] == {'base': 'invalid_share_url'}


async def test_form_user_step_with_connection_error(hass: HomeAssistant) -> None:
    """Test config flow handles connection errors."""
    with patch(
        'custom_components.poolmath.config_flow.PoolMathClient.fetch_ids_using_share_url',
        new_callable=AsyncMock,
        side_effect=Exception('Connection failed'),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={'source': config_entries.SOURCE_USER}
        )

        result = await hass.config_entries.flow.async_configure(
            result['flow_id'],
            {
                CONF_SHARE_URL: 'https://www.troublefreepool.com/mypool/abc123/xyz789',
                CONF_NAME: DEFAULT_NAME,
                CONF_TARGET: DEFAULT_TARGET,
                CONF_SCAN_INTERVAL: DEFAULT_UPDATE_INTERVAL,
            },
        )

        assert result['type'] == FlowResultType.FORM
        assert result['errors'] == {'base': 'unknown_error'}


async def test_form_user_step_duplicate_entry(hass: HomeAssistant) -> None:
    """Test config flow rejects duplicate entries."""
    # create existing entry
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id='test-user-id-test-pool-id',
        data={
            CONF_USER_ID: 'test-user-id',
            CONF_POOL_ID: 'test-pool-id',
        },
    )
    entry.add_to_hass(hass)

    with patch(
        'custom_components.poolmath.config_flow.PoolMathClient.fetch_ids_using_share_url',
        new_callable=AsyncMock,
        return_value=('test-user-id', 'test-pool-id'),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={'source': config_entries.SOURCE_USER}
        )

        result = await hass.config_entries.flow.async_configure(
            result['flow_id'],
            {
                CONF_SHARE_URL: 'https://www.troublefreepool.com/mypool/abc123/xyz789',
                CONF_NAME: DEFAULT_NAME,
                CONF_TARGET: DEFAULT_TARGET,
                CONF_SCAN_INTERVAL: DEFAULT_UPDATE_INTERVAL,
            },
        )

        assert result['type'] == FlowResultType.ABORT
        assert result['reason'] == 'already_configured'

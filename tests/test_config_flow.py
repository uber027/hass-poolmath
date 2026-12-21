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
    CONF_SHARE_CODE,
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
        assert result['result'].options[CONF_SHARE_CODE] == 'abc123'
        assert CONF_SHARE_URL not in result['result'].data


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


@pytest.mark.parametrize(
    ('existing_code', 'submitted_url', 'discovered_pool_id', 'expected_code'),
    [
        (None, 'https://api.poolmathapp.com/share/example-code.json', 'pool-fixture', 'example-code'),
        ('old-code', 'https://www.troublefreepool.com/mypool/replacement-code', 'pool-fixture', 'replacement-code'),
        ('old-code', None, 'pool-fixture', 'old-code'),
        ('old-code', 'https://api.poolmathapp.com/share/different-code.json', 'other-pool', 'old-code'),
    ],
)
async def test_options_preserve_identity(
    hass, existing_code, submitted_url, discovered_pool_id, expected_code
):
    """Support existing entries and only replace codes for the same pool."""
    options = {'timeout': 12}
    if existing_code:
        options[CONF_SHARE_CODE] = existing_code
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id='user-fixture-pool-fixture',
        data={CONF_USER_ID: 'user-fixture', CONF_POOL_ID: 'pool-fixture'},
        options=options,
    )
    entry.add_to_hass(hass)
    flow = hass.config_entries.options
    result = await flow.async_init(entry.entry_id)
    flow_id = result['flow_id']
    result = await flow.async_configure(flow_id, {'next_step_id': 'configure'})
    assert result['step_id'] == 'configure'
    user_input = {CONF_SCAN_INTERVAL: 17}
    if submitted_url:
        user_input[CONF_SHARE_URL] = submitted_url

    with patch(
        'custom_components.poolmath.config_flow.PoolMathClient.fetch_ids_using_share_url',
        return_value=('user-fixture', discovered_pool_id),
    ) as discover:
        result = await flow.async_configure(flow_id, user_input)

    if discovered_pool_id == 'pool-fixture':
        assert result['type'] == FlowResultType.CREATE_ENTRY
        assert entry.options[CONF_SCAN_INTERVAL] == 17
    else:
        assert result['type'] == FlowResultType.ABORT
        assert result['reason'] == 'pool_changed_delete_required'
        assert CONF_SCAN_INTERVAL not in entry.options
    assert discover.await_count == int(bool(submitted_url))
    assert entry.options[CONF_SHARE_CODE] == expected_code
    assert entry.options['timeout'] == 12
    assert CONF_SHARE_URL not in entry.options
    assert entry.unique_id == 'user-fixture-pool-fixture'
    assert entry.data[CONF_POOL_ID] == 'pool-fixture'

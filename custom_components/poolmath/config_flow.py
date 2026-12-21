"""Config flow for Pool Math integration."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_NAME, CONF_SCAN_INTERVAL
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .client import PoolMathClient
from .const import (
    CONF_POOL_ID,
    CONF_SHARE_CODE,
    CONF_SHARE_URL,
    CONF_TARGET,
    CONF_USER_ID,
    DEFAULT_NAME,
    DEFAULT_TARGET,
    DEFAULT_UPDATE_INTERVAL,
    DOMAIN,
    INTEGRATION_NAME,
)

LOG = logging.getLogger(__name__)

TARGET_OPTIONS = [
    {'value': 'tfp', 'label': 'Trouble Free Pools'},
]

_OPTION_DEFAULTS = {
    CONF_NAME: DEFAULT_NAME,
    CONF_TARGET: DEFAULT_TARGET,
    CONF_SCAN_INTERVAL: DEFAULT_UPDATE_INTERVAL,
}


def _build_share_url_schema(*, required: bool = True) -> vol.Schema:
    """Build the data schema for share URL configuration using Selectors."""
    share_field = vol.Required if required else vol.Optional
    return vol.Schema(
        {
            share_field(CONF_SHARE_URL): TextSelector(
                TextSelectorConfig(
                    type=TextSelectorType.URL,
                )
            ),
            vol.Optional(CONF_NAME): TextSelector(
                TextSelectorConfig(
                    type=TextSelectorType.TEXT,
                )
            ),
            vol.Optional(CONF_TARGET): SelectSelector(
                SelectSelectorConfig(
                    options=TARGET_OPTIONS,
                    mode=SelectSelectorMode.DROPDOWN,
                    translation_key='target',
                )
            ),
            vol.Optional(CONF_SCAN_INTERVAL): NumberSelector(
                NumberSelectorConfig(
                    min=5,
                    max=60,
                    step=1,
                    mode=NumberSelectorMode.BOX,
                    unit_of_measurement='minutes',
                )
            ),
        }
    )


def _build_suggested_values(
    name: str | None = None,
    target: str | None = None,
    scan_interval: int | None = None,
) -> dict[str, Any]:
    """Build suggested values for the form."""
    return {
        CONF_NAME: name or DEFAULT_NAME,
        CONF_TARGET: target or DEFAULT_TARGET,
        CONF_SCAN_INTERVAL: scan_interval or DEFAULT_UPDATE_INTERVAL,
    }


async def _process_share_url(
    flow: ConfigFlow | OptionsFlow,
    step_id: str,
    share_url: str | None,
    user_input: dict[str, Any],
) -> ConfigFlowResult | dict[str, Any]:
    """Validate a share URL and return the discovered pool identity."""
    share_code = PoolMathClient.share_code_from_url(share_url)
    error = 'invalid_share_url'
    if share_code and share_url:
        try:
            user_id, pool_id = await PoolMathClient.fetch_ids_using_share_url(share_url)
        except Exception:
            LOG.warning('Unable to process Pool Math share URL')
            error = 'unknown_error'
        else:
            if user_id and pool_id:
                return {
                    CONF_USER_ID: user_id,
                    CONF_POOL_ID: pool_id,
                    CONF_SHARE_CODE: share_code,
                    **{
                        key: user_input.get(key, default)
                        for key, default in _OPTION_DEFAULTS.items()
                    },
                    CONF_SCAN_INTERVAL: int(
                        user_input.get(CONF_SCAN_INTERVAL, DEFAULT_UPDATE_INTERVAL)
                    ),
                }

    return flow.async_show_form(
        step_id=step_id,
        data_schema=flow.add_suggested_values_to_schema(
            _build_share_url_schema(required=step_id == 'user'),
            _build_suggested_values(
                name=user_input.get(CONF_NAME),
                target=user_input.get(CONF_TARGET),
                scan_interval=user_input.get(CONF_SCAN_INTERVAL),
            ),
        ),
        errors={'base': error},
    )


def _initial_form(
    flow: ConfigFlow,
) -> ConfigFlowResult:
    """Return flow form for user step id (initial config)."""
    return flow.async_show_form(
        step_id='user',
        data_schema=flow.add_suggested_values_to_schema(
            _build_share_url_schema(),
            _build_suggested_values(
                name=DEFAULT_NAME,
                target=DEFAULT_TARGET,
                scan_interval=DEFAULT_UPDATE_INTERVAL,
            ),
        ),
    )


def _configure_form(
    flow: OptionsFlow,
) -> ConfigFlowResult:
    """Return flow form for configure step (options flow)."""
    options = {**flow.config_entry.data, **flow.config_entry.options}
    name = options.get(CONF_NAME, DEFAULT_NAME)
    target = options.get(CONF_TARGET, DEFAULT_TARGET)
    scan_interval = options.get(CONF_SCAN_INTERVAL, DEFAULT_UPDATE_INTERVAL)

    return flow.async_show_form(
        step_id='configure',
        data_schema=flow.add_suggested_values_to_schema(
            _build_share_url_schema(required=False),
            _build_suggested_values(
                name=name,
                target=target,
                scan_interval=scan_interval,
            ),
        ),
    )


class PoolMathOptionsFlow(OptionsFlow):
    """Handle Pool Math options."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show menu to choose action."""
        return self.async_show_menu(
            step_id='init',
            menu_options=['configure', 'refresh'],
        )

    async def async_step_configure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage Pool Math options."""
        if user_input is not None:
            entry = self.config_entry
            current = {**entry.data, **entry.options}
            settings = {**entry.options}
            for key, default in _OPTION_DEFAULTS.items():
                settings[key] = user_input.get(key, current.get(key, default))
            settings[CONF_SCAN_INTERVAL] = int(settings[CONF_SCAN_INTERVAL])

            share_url = (user_input.get(CONF_SHARE_URL) or '').strip()
            if share_url:
                result = await _process_share_url(self, 'configure', share_url, settings)
                if CONF_SHARE_CODE not in result:
                    return result

                if any(result[key] != current.get(key) for key in (CONF_USER_ID, CONF_POOL_ID)):
                    return self.async_abort(reason='pool_changed_delete_required')

                settings[CONF_SHARE_CODE] = result[CONF_SHARE_CODE]

            return self.async_create_entry(title=INTEGRATION_NAME, data=settings)

        return _configure_form(self)

    async def async_step_refresh(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Force an immediate data refresh."""
        coordinator = self.hass.data[DOMAIN][self.config_entry.entry_id]['coordinator']
        await coordinator.async_refresh()
        return self.async_abort(reason='refresh_successful')


class PoolMathFlowHandler(ConfigFlow, domain=DOMAIN):
    """Handle a Pool Math config flow."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        if user_input is not None:
            share_url = user_input.get(CONF_SHARE_URL)

            result = await _process_share_url(self, 'user', share_url, user_input)

            if CONF_SHARE_CODE in result:
                user_id = result[CONF_USER_ID]
                pool_id = result[CONF_POOL_ID]

                await self.async_set_unique_id(f'{user_id}-{pool_id}')
                self._abort_if_unique_id_configured()

                share_code = result.pop(CONF_SHARE_CODE)
                return self.async_create_entry(
                    title=INTEGRATION_NAME,
                    data=result,
                    options={CONF_SHARE_CODE: share_code},
                )

            return result

        return _initial_form(self)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> PoolMathOptionsFlow:
        """Get the options flow for this handler."""
        return PoolMathOptionsFlow()

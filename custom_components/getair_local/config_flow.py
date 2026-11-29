"""Config flow."""
from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST, CONF_PORT

from .const import DOMAIN
from .flake import DEFAULT_PORT, DEFAULT_TIMED_MINUTES, TIMED_MODES, FlakeClient, FlakeError, async_discover


class GetAirConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return GetAirOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host, port = user_input[CONF_HOST].strip(), user_input[CONF_PORT]
            client = FlakeClient(host, port)
            try:
                await client.async_connect()
                system_id = client.system_id
            except (FlakeError, OSError, asyncio.TimeoutError):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(system_id)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host, CONF_PORT: port})
                return self.async_create_entry(title=f"getAir ({host})", data={CONF_HOST: host, CONF_PORT: port})
            finally:
                await client.async_close()

        found = await async_discover()
        default_host = (user_input or {}).get(CONF_HOST) or (found[0] if found else "")
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=default_host): str,
                vol.Required(CONF_PORT, default=DEFAULT_PORT): int,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)


class GetAirOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        schema = vol.Schema(
            {
                vol.Required(mode, default=self.config_entry.options.get(mode, DEFAULT_TIMED_MINUTES[mode])): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=1440)
                )
                for mode in TIMED_MODES
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

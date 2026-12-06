"""Config flow for the iFLO integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import aiohttp_client

from .api import (
    IfloApiClient,
    IfloApiError,
    IfloAuthError,
    IfloConnectionError,
    normalize_phone_number,
)
from .const import (
    CONF_ACCESS_TOKEN,
    CONF_PHONE_NUMBER,
    CONF_SCAN_INTERVAL,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

CONF_OTP = "otp"


class IfloConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for iFLO using SMS OTP."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._phone_number: str = ""
        self._client: IfloApiClient | None = None

    def _get_client(self) -> IfloApiClient:
        if self._client is None:
            session = aiohttp_client.async_get_clientsession(self.hass)
            self._client = IfloApiClient(session=session)
        return self._client

    async def _async_send_otp_step(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        default_phone: str = "",
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            raw_phone = str(user_input.get(CONF_PHONE_NUMBER, ""))
            try:
                normalized = normalize_phone_number(raw_phone)
                await self._get_client().async_send_otp(normalized)
            except ValueError:
                errors["base"] = "invalid_phone"
            except IfloConnectionError:
                errors["base"] = "cannot_connect"
            except IfloApiError:
                errors["base"] = "otp_send_failed"
            except Exception:
                _LOGGER.exception("Unexpected error requesting iFLO OTP")
                errors["base"] = "unknown"
            else:
                self._phone_number = normalized
                return await self.async_step_otp()

        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PHONE_NUMBER, default=default_phone): str,
                }
            ),
            errors=errors,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step: collect phone number and send SMS OTP."""
        return await self._async_send_otp_step("user", user_input)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle reauthentication when the stored JWT is no longer valid."""
        self._phone_number = str(entry_data.get(CONF_PHONE_NUMBER, ""))
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm phone number to send a fresh SMS OTP during reauth."""
        default_phone = (
            str(user_input.get(CONF_PHONE_NUMBER, self._phone_number))
            if user_input
            else self._phone_number
        )
        return await self._async_send_otp_step(
            "reauth_confirm", user_input, default_phone=default_phone
        )

    async def async_step_otp(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Verify the SMS OTP and create or update the config entry."""
        errors: dict[str, str] = {}

        if user_input is not None:
            otp = str(user_input.get(CONF_OTP, "")).strip()
            client = self._get_client()
            try:
                token = await client.async_check_otp(self._phone_number, otp)
                profile = await client.async_get_profile()
            except IfloAuthError:
                errors["base"] = "invalid_auth"
            except IfloConnectionError:
                errors["base"] = "cannot_connect"
            except IfloApiError:
                errors["base"] = "unknown"
            except Exception:
                _LOGGER.exception("Unexpected error verifying iFLO OTP")
                errors["base"] = "unknown"
            else:
                unique_id = str(profile.get("id") or self._phone_number)
                await self.async_set_unique_id(unique_id)

                if self.source == SOURCE_REAUTH:
                    reauth_entry = self._get_reauth_entry()
                    self._abort_if_unique_id_mismatch()
                    return self.async_update_reload_and_abort(
                        reauth_entry,
                        data_updates={
                            CONF_PHONE_NUMBER: self._phone_number,
                            CONF_ACCESS_TOKEN: token,
                        },
                    )

                self._abort_if_unique_id_configured()

                label = profile.get("email") or self._phone_number
                return self.async_create_entry(
                    title=f"iFLO ({label})",
                    data={
                        CONF_PHONE_NUMBER: self._phone_number,
                        CONF_ACCESS_TOKEN: token,
                    },
                )

        return self.async_show_form(
            step_id="otp",
            data_schema=vol.Schema({vol.Required(CONF_OTP): str}),
            description_placeholders={"phone_number": self._phone_number},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return IfloOptionsFlow()


class IfloOptionsFlow(OptionsFlow):
    """Handle options for the iFLO integration."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage polling interval option."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current_interval = int(
            self.config_entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_SCAN_INTERVAL,
                        default=current_interval,
                    ): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    )
                }
            ),
        )

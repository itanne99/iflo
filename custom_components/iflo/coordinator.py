"""DataUpdateCoordinator for the iFLO integration."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    IfloApiClient,
    IfloApiError,
    IfloAuthError,
    IfloConnectionError,
    IfloState,
)
from .const import CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

type IfloConfigEntry = ConfigEntry[IfloCoordinator]


class IfloCoordinator(DataUpdateCoordinator[IfloState]):
    """Coordinator polling iFLO cloud device state."""

    config_entry: IfloConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: IfloConfigEntry,
        client: IfloApiClient,
    ) -> None:
        scan_interval = int(
            entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN}_coordinator",
            update_interval=timedelta(seconds=scan_interval),
            always_update=False,
        )
        self.client = client

    async def _async_update_data(self) -> IfloState:
        """Fetch latest device state from the iFLO cloud API."""
        try:
            return await self.client.async_fetch_state()
        except IfloAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (IfloConnectionError, IfloApiError) as err:
            raise UpdateFailed(f"Error communicating with iFLO: {err}") from err

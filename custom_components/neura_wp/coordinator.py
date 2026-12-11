"""Polling bridge between Home Assistant and the heat pump."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Any, Callable

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import NeuraClient, NeuraError
from .const import DOMAIN, SCAN_INTERVAL_SECONDS
from .menus import build_menus
from .ophours import OpHoursTracker, is_ophours_key

_LOGGER = logging.getLogger(__name__)


class NeuraCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, client: NeuraClient, entry_id: str):
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(seconds=SCAN_INTERVAL_SECONDS),
        )
        self.client = client
        self.entry_id = entry_id
        self.ophours = OpHoursTracker(hass, entry_id)

    async def async_setup(self) -> None:
        await self.ophours.async_load()

    def _snapshot(self) -> dict:
        try:
            return self.client.snapshot()
        except NeuraError:
            self.client.disconnect()
            return self.client.snapshot()

    def _enrich(self, data: dict) -> dict:
        config = data.get("config") or {}
        hours = self.ophours.sync_config(config)
        data["ophours"] = hours
        data["menus"] = build_menus(config, hours)
        return data

    async def _async_update_data(self) -> dict:
        try:
            data = await self.hass.async_add_executor_job(self._snapshot)
        except NeuraError as err:
            raise UpdateFailed(str(err)) from err
        return self._enrich(data)

    async def async_call(self, func: Callable[..., Any], *args: Any) -> Any:
        def _do():
            return func(*args)

        try:
            result = await self.hass.async_add_executor_job(_do)
        except NeuraError:
            raise
        await self.async_request_refresh()
        return result

    async def async_set_ophours(self, key: str, hours: float) -> float:
        if not is_ophours_key(key):
            raise NeuraError(f"Kein Betriebsstunden-Schlüssel: {key}")
        result = await self.ophours.async_set_hours(key, hours, self.client)
        await self.async_request_refresh()
        return result

"""Betriebsstunden: Regler speichert Minuten, Anzeige/Setzen in Stunden.

Manuelle Setzungen und Erkennung eines Regler-Resets werden in Home Assistant
persistiert, damit die angezeigten Stunden nach einem Reset nicht verloren gehen.
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.helpers.storage import Store

from .client import NeuraError, _number

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
RESET_SLACK_MINUTES = 1.0


def is_ophours_key(key: str) -> bool:
    return "ophours" in (key or "").lower()


def minutes_to_hours(minutes: float | None) -> float | None:
    if minutes is None:
        return None
    return round(float(minutes) / 60.0, 2)


def hours_to_minutes(hours: float) -> int:
    return max(0, int(round(float(hours) * 60.0)))


class OpHoursTracker:
    """Hält Offset und letzten Reglerstand je Schlüssel."""

    def __init__(self, hass, entry_id: str):
        self._hass = hass
        self._store: Store = Store(hass, STORAGE_VERSION, f"neura_wp_ophours_{entry_id}")
        self._keys: dict[str, dict[str, float]] = {}
        self._loaded = False

    async def async_load(self) -> None:
        data = await self._store.async_load()
        self._keys = {}
        if isinstance(data, dict):
            raw = data.get("keys") or {}
            if isinstance(raw, dict):
                for key, entry in raw.items():
                    if not isinstance(entry, dict):
                        continue
                    offset = _number(entry.get("offset"))
                    last = _number(entry.get("last"))
                    if offset is None:
                        offset = 0.0
                    self._keys[str(key)] = {
                        "offset": float(offset),
                        "last": float(last) if last is not None else 0.0,
                    }
        self._loaded = True

    async def async_save(self) -> None:
        await self._store.async_save({"keys": self._keys})

    def _entry(self, key: str) -> dict[str, float]:
        if key not in self._keys:
            self._keys[key] = {"offset": 0.0, "last": 0.0}
        return self._keys[key]

    def sync_config(self, config: dict[str, Any]) -> dict[str, float]:
        """Reset erkennen, Offsets aktualisieren, Stunden-Map zurückgeben."""
        hours_map: dict[str, float] = {}
        dirty = False
        for key, value in config.items():
            if not is_ophours_key(key):
                continue
            minutes = _number(value)
            if minutes is None:
                continue
            entry = self._entry(key)
            last = entry.get("last")
            if last is not None and minutes + RESET_SLACK_MINUTES < last:
                gained = (last - minutes) / 60.0
                entry["offset"] = float(entry.get("offset") or 0.0) + gained
                dirty = True
                _LOGGER.info(
                    "Betriebsstunden-Reset erkannt für %s (%.0f → %.0f min), Offset +%.2f h",
                    key,
                    last,
                    minutes,
                    gained,
                )
            if entry.get("last") != float(minutes):
                entry["last"] = float(minutes)
                dirty = True
            display = minutes / 60.0 + float(entry.get("offset") or 0.0)
            hours_map[key] = round(max(0.0, display), 2)
        if dirty and self._loaded:
            self._hass.async_create_task(self.async_save())
        return hours_map

    async def async_set_hours(self, key: str, hours: float, client) -> float:
        """Stunden setzen: Regler (Minuten) + persistenter Offset."""
        if not is_ophours_key(key):
            raise NeuraError(f"Kein Betriebsstunden-Schlüssel: {key}")
        target_hours = max(0.0, float(hours))
        target_minutes = hours_to_minutes(target_hours)

        def _current_minutes() -> float:
            config = client.configuration()
            raw = _number(config.get(key))
            return float(raw) if raw is not None else 0.0

        minutes = await self._hass.async_add_executor_job(_current_minutes)
        wrote = False
        try:
            await self._hass.async_add_executor_job(client.set_integer_value, key, target_minutes)
            wrote = True
            minutes = float(target_minutes)
        except NeuraError as exc:
            _LOGGER.warning(
                "Regler übernimmt Betriebsstunden für %s nicht (%s) – nur HA-Offset",
                key,
                exc,
            )

        entry = self._entry(key)
        entry["offset"] = target_hours - minutes / 60.0
        entry["last"] = minutes
        await self.async_save()
        display = minutes / 60.0 + entry["offset"]
        _LOGGER.info(
            "Betriebsstunden %s auf %.2f h gesetzt (Regler %s, Offset %.2f h)",
            key,
            display,
            "ok" if wrote else "übersprungen",
            entry["offset"],
        )
        return round(max(0.0, display), 2)

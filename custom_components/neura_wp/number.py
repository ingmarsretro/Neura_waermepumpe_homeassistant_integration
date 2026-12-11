"""Heat-curve numbers, Handbetrieb and Betriebsstunden setpoints."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .client import NeuraError, _number
from .const import HOUR_NUMBERS, MANUAL_NUMBERS, NUMBER_SETTINGS
from .entity import NeuraEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = hass.data["neura_wp"][entry.entry_id]
    entities = [
        NeuraSetting(coordinator, key, name, minimum, maximum, step, suffix)
        for key, name, minimum, maximum, step, suffix in NUMBER_SETTINGS
    ]
    entities.extend(
        NeuraManualNumber(coordinator, key, name, minimum, maximum, step, suffix)
        for key, name, minimum, maximum, step, suffix in MANUAL_NUMBERS
    )
    entities.extend(
        NeuraHourNumber(coordinator, key, name, minimum, maximum, step, suffix)
        for key, name, minimum, maximum, step, suffix in HOUR_NUMBERS
    )
    async_add_entities(entities)


class NeuraSetting(NeuraEntity, NumberEntity):
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, key, name, minimum, maximum, step, suffix):
        super().__init__(coordinator, suffix)
        self._key = key
        self._attr_name = name
        self._attr_native_min_value = minimum
        self._attr_native_max_value = maximum
        self._attr_native_step = step

    @property
    def native_value(self):
        return _number(self._config().get(self._key))

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self.coordinator.async_call(self.coordinator.client.set_value, self._key, float(value))
        except NeuraError:
            raise


class NeuraManualNumber(NeuraSetting):
    def __init__(self, coordinator, key, name, minimum, maximum, step, suffix):
        super().__init__(coordinator, key, name, minimum, maximum, step, suffix)
        if key.endswith("temporary_temperature"):
            self._attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
            self._attr_icon = "mdi:thermometer-water"
        else:
            self._attr_native_unit_of_measurement = PERCENTAGE
            self._attr_icon = "mdi:sine-wave"

    @property
    def available(self) -> bool:
        return super().available and self._key in self._config()


class NeuraHourNumber(NeuraSetting):
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:timer-outline"

    @property
    def native_value(self):
        hours = ((self.coordinator.data or {}).get("ophours") or {}).get(self._key)
        if hours is not None:
            return hours
        minutes = _number(self._config().get(self._key))
        return None if minutes is None else round(minutes / 60.0, 2)

    @property
    def available(self) -> bool:
        return super().available and (
            self._key in ((self.coordinator.data or {}).get("ophours") or {})
            or self._key in self._config()
        )

    async def async_set_native_value(self, value: float) -> None:
        try:
            await self.coordinator.async_set_ophours(self._key, float(value))
        except NeuraError:
            raise

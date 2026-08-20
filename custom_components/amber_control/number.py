"""Number platform for Amber Control integration."""

from __future__ import annotations

import logging
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_SITE_ID, CONF_SITE_NAME, DOMAIN, MANUFACTURER, MODEL_NAME
from .coordinator import AmberControlDataCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Amber Control number entities."""
    coordinator: AmberControlDataCoordinator = hass.data[DOMAIN][entry.entry_id]

    if coordinator.is_smartshift_enabled:
        async_add_entities([AmberControlMinReserveNumber(coordinator, entry)])


class AmberControlMinReserveNumber(CoordinatorEntity[AmberControlDataCoordinator], NumberEntity):
    """Number slider for setting Battery Minimum Reserve Level (5% - 100%)."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:battery-heart-variant"
    _attr_native_min_value = 5.0
    _attr_native_max_value = 100.0
    _attr_native_step = 1.0
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(
        self,
        coordinator: AmberControlDataCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._site_id = entry.data[CONF_SITE_ID]
        self._site_name = entry.data.get(CONF_SITE_NAME, f"Amber Control - {self._site_id}")
        self._attr_unique_id = f"{self._site_id}_min_reserve_level"
        self._attr_name = "Battery Minimum Reserve"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._site_id)},
            name=self._site_name,
            manufacturer=MANUFACTURER,
            model=MODEL_NAME,
            configuration_url="https://app.amber.com.au",
        )

    @property
    def native_value(self) -> float | None:
        smartshift_data = self.coordinator.get_smartshift_data()
        user_settings = smartshift_data.get("userSettings", {})
        battery_list = user_settings.get("battery", [])
        if battery_list:
            min_reserve = battery_list[0].get("minReserveLevel", {}).get("value")
            if min_reserve is not None:
                return float(min_reserve)
        return None

    async def async_set_native_value(self, value: float) -> None:
        """Update the minimum reserve percentage."""
        reserve_int = int(round(value))
        _LOGGER.info("Setting SmartShift minimum reserve level to %d%%", reserve_int)
        await self.coordinator.async_set_min_reserve_level(reserve_int)

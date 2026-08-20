"""Switch platform for Amber Control integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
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
    """Set up Amber Control switch entities."""
    coordinator: AmberControlDataCoordinator = hass.data[DOMAIN][entry.entry_id]

    if coordinator.is_smartshift_enabled:
        async_add_entities([AmberControlSolarCurtailmentSwitch(coordinator, entry)])


class AmberControlSolarCurtailmentSwitch(CoordinatorEntity[AmberControlDataCoordinator], SwitchEntity):
    """Switch to toggle solar curtailment on or off."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:solar-power-variant"

    def __init__(
        self,
        coordinator: AmberControlDataCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._site_id = entry.data[CONF_SITE_ID]
        self._site_name = entry.data.get(CONF_SITE_NAME, f"Amber Control - {self._site_id}")
        self._attr_unique_id = f"{self._site_id}_solar_curtailment"
        self._attr_name = "Solar Curtailment"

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
    def is_on(self) -> bool:
        smartshift_data = self.coordinator.get_smartshift_data()
        user_settings = smartshift_data.get("userSettings", {})
        curtailment = user_settings.get("solarCurtailment", {})
        return bool(curtailment.get("enabled", False))

    async def async_turn_on(self, **kwargs: Any) -> None:
        _LOGGER.info("Enabling SmartShift solar curtailment")
        await self.coordinator.async_toggle_solar_curtailment(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        _LOGGER.info("Disabling SmartShift solar curtailment")
        await self.coordinator.async_toggle_solar_curtailment(False)

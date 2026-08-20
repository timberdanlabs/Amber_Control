"""Select platform for Amber Control integration."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_SITE_ID,
    CONF_SITE_NAME,
    DOMAIN,
    MANUFACTURER,
    MODEL_NAME,
    OVERRIDE_AUTO,
    OVERRIDE_CHARGE_120,
    OVERRIDE_CHARGE_30,
    OVERRIDE_CHARGE_60,
    OVERRIDE_DISCHARGE_120,
    OVERRIDE_DISCHARGE_30,
    OVERRIDE_DISCHARGE_60,
    OVERRIDE_OPTIONS,
    OVERRIDE_PRESERVE,
    OVERRIDE_SELF_CONSUME,
    STRATEGY_PROFILES,
)
from .coordinator import AmberControlDataCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Amber Control select entities."""
    coordinator: AmberControlDataCoordinator = hass.data[DOMAIN][entry.entry_id]

    if coordinator.is_smartshift_enabled:
        async_add_entities(
            [
                AmberControlStrategySelect(coordinator, entry),
                AmberControlOverrideSelect(coordinator, entry),
            ]
        )


class AmberControlBaseSelect(CoordinatorEntity[AmberControlDataCoordinator], SelectEntity):
    """Base class for Amber Control select entities."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: AmberControlDataCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._site_id = entry.data[CONF_SITE_ID]
        self._site_name = entry.data.get(CONF_SITE_NAME, f"Amber Control - {self._site_id}")

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self._site_id)},
            name=self._site_name,
            manufacturer=MANUFACTURER,
            model=MODEL_NAME,
            configuration_url="https://app.amber.com.au",
        )


class AmberControlStrategySelect(AmberControlBaseSelect):
    """Select entity for SmartShift Battery Strategy Profile."""

    _attr_options = STRATEGY_PROFILES
    _attr_icon = "mdi:shield-car"

    def __init__(
        self,
        coordinator: AmberControlDataCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{self._site_id}_strategy_profile"
        self._attr_name = "Battery Strategy Profile"

    @property
    def current_option(self) -> str | None:
        smartshift_data = self.coordinator.get_smartshift_data()
        strat = smartshift_data.get("strategy", {})
        profile = strat.get("profile")
        if profile and profile.lower() in STRATEGY_PROFILES:
            return profile.lower()
        return None

    async def async_select_option(self, option: str) -> None:
        """Change the strategy profile."""
        _LOGGER.info("Updating SmartShift strategy profile to '%s'", option)
        await self.coordinator.async_set_strategy_profile(option)


class AmberControlOverrideSelect(AmberControlBaseSelect):
    """Select entity for triggering or cancelling manual battery overrides."""

    _attr_options = OVERRIDE_OPTIONS
    _attr_icon = "mdi:tune-vertical"

    def __init__(
        self,
        coordinator: AmberControlDataCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{self._site_id}_battery_override"
        self._attr_name = "Battery Override Mode"

    @property
    def current_option(self) -> str:
        smartshift_data = self.coordinator.get_smartshift_data()
        effective = smartshift_data.get("effectiveOverride")
        if not effective:
            return OVERRIDE_AUTO

        val = (effective.get("value") or "").lower()
        if "charge" in val:
            return OVERRIDE_CHARGE_60
        elif "discharge" in val or "export" in val:
            return OVERRIDE_DISCHARGE_60

        return OVERRIDE_AUTO

    async def async_select_option(self, option: str) -> None:
        """Trigger selected override action."""
        _LOGGER.info("Selecting SmartShift override option: %s", option)

        if option == OVERRIDE_AUTO:
            await self.coordinator.async_cancel_override()
        elif option == OVERRIDE_CHARGE_30:
            await self.coordinator.async_set_override("charge", duration_minutes=30)
        elif option == OVERRIDE_CHARGE_60:
            await self.coordinator.async_set_override("charge", duration_minutes=60)
        elif option == OVERRIDE_CHARGE_120:
            await self.coordinator.async_set_override("charge", duration_minutes=120)
        elif option == OVERRIDE_DISCHARGE_30:
            await self.coordinator.async_set_override("discharge", duration_minutes=30)
        elif option == OVERRIDE_DISCHARGE_60:
            await self.coordinator.async_set_override("discharge", duration_minutes=60)
        elif option == OVERRIDE_DISCHARGE_120:
            await self.coordinator.async_set_override("discharge", duration_minutes=120)
        elif option == OVERRIDE_PRESERVE:
            await self.coordinator.async_set_override("preserve")
        elif option == OVERRIDE_SELF_CONSUME:
            await self.coordinator.async_set_override("self_consume")

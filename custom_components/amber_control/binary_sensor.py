"""Binary sensor platform for Amber Control integration."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTR_SPIKE_STATUS,
    CHANNEL_GENERAL,
    CONF_SITE_ID,
    CONF_SITE_NAME,
    DOMAIN,
    MANUFACTURER,
    MODEL_NAME,
)
from .coordinator import AmberControlDataCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Amber Control binary sensors."""
    coordinator: AmberControlDataCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities: list[BinarySensorEntity] = [
        AmberControlSpikeBinarySensor(coordinator, entry),
    ]

    if coordinator.is_smartshift_enabled:
        entities.append(AmberControlOverrideBinarySensor(coordinator, entry))

    async_add_entities(entities)


class AmberControlBaseBinarySensor(CoordinatorEntity[AmberControlDataCoordinator], BinarySensorEntity):
    """Base class for Amber Control binary sensors."""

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


class AmberControlSpikeBinarySensor(AmberControlBaseBinarySensor):
    """Binary sensor for Wholesale Price Spike status."""

    _attr_icon = "mdi:lightning-bolt"

    def __init__(
        self,
        coordinator: AmberControlDataCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{self._site_id}_price_spike"
        self._attr_name = "Price Spike Active"

    @property
    def is_on(self) -> bool:
        general_data = self.coordinator.get_channel_data(CHANNEL_GENERAL)
        if not general_data:
            return False
        status = (general_data.get(ATTR_SPIKE_STATUS) or "").lower()
        return status in ("spike", "potential")


class AmberControlOverrideBinarySensor(AmberControlBaseBinarySensor):
    """Binary sensor for Active Battery Override status."""

    _attr_icon = "mdi:battery-alert"

    def __init__(
        self,
        coordinator: AmberControlDataCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{self._site_id}_override_active"
        self._attr_name = "Battery Override Active"

    @property
    def is_on(self) -> bool:
        smartshift_data = self.coordinator.get_smartshift_data()
        return bool(smartshift_data.get("effectiveOverride"))

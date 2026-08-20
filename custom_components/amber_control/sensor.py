"""Sensor platform for Amber Control integration."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    ATTR_ADVANCED_PRICE,
    ATTR_DEMAND_WINDOW,
    ATTR_DESCRIPTOR,
    ATTR_DETAILED_FORECAST,
    ATTR_END_TIME,
    ATTR_ESTIMATE,
    ATTR_FORECAST,
    ATTR_FORECASTS,
    ATTR_NEM_TIME,
    ATTR_PER_KWH,
    ATTR_RENEWABLES,
    ATTR_SPIKE_STATUS,
    ATTR_START_TIME,
    CHANNEL_CONTROLLED_LOAD,
    CHANNEL_FEED_IN,
    CHANNEL_GENERAL,
    CONF_DEMAND_WINDOW_PRICE,
    CONF_PRICING_MODE,
    CONF_SITE_ID,
    CONF_SITE_NAME,
    DEFAULT_DEMAND_WINDOW_PRICE,
    DEFAULT_PRICING_MODE,
    DOMAIN,
    MANUFACTURER,
    MODEL_NAME,
    PRICING_MODE_APP,
)
from .coordinator import AmberControlDataCoordinator
from .data import CHANNEL_TYPE_MAP
from .types import ChannelData
from .utils import AMBER_PRICE_DECIMAL_PLACES, get_http_status_label, to_local_iso_minute

PRICE_DECIMAL_PLACES = 4

CHANNEL_PRICE_NAMES = {
    CHANNEL_GENERAL: "General Usage Price",
    CHANNEL_FEED_IN: "Feed-in (Sell) Tariff",
    CHANNEL_CONTROLLED_LOAD: "Controlled Load Price",
}


@dataclass(frozen=True, kw_only=True)
class AmberControlSensorDescription(SensorEntityDescription):
    """Describes an Amber Control diagnostic or battery sensor."""

    value_fn: Callable[[AmberControlDataCoordinator], Any]
    attributes_fn: Callable[[AmberControlDataCoordinator], dict[str, Any]] | None = None


# Battery & Telemetry sensor descriptions
SMARTSHIFT_SENSOR_DESCRIPTIONS: tuple[AmberControlSensorDescription, ...] = (
    AmberControlSensorDescription(
        key="state_of_charge",
        name="Battery State of Charge",
        icon="mdi:battery-high",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.get_smartshift_data().get("plan", {}).get("stateOfChargePercentage"),
    ),
    AmberControlSensorDescription(
        key="battery_power",
        name="Battery Power Flow",
        icon="mdi:battery-charging",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.get_smartshift_data().get("plan", {}).get("batteryPowerW"),
    ),
    AmberControlSensorDescription(
        key="solar_power",
        name="Solar Generation",
        icon="mdi:solar-power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.get_smartshift_data().get("plan", {}).get("solarPowerW"),
    ),
    AmberControlSensorDescription(
        key="household_load",
        name="Household Load",
        icon="mdi:home-lightning-bolt",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.get_smartshift_data().get("plan", {}).get("fixedLoadPowerW"),
    ),
    AmberControlSensorDescription(
        key="grid_power",
        name="Grid Power Flow",
        icon="mdi:transmission-tower",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.get_smartshift_data().get("plan", {}).get("sitePowerW"),
    ),
    AmberControlSensorDescription(
        key="stored_energy",
        name="Battery Stored Energy",
        icon="mdi:battery-heart-variant",
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda c: c.get_smartshift_data().get("plan", {}).get("batteryEnergyWh"),
    ),
    AmberControlSensorDescription(
        key="smartshift_mode",
        name="SmartShift Mode",
        icon="mdi:state-machine",
        value_fn=lambda c: c.get_smartshift_data().get("plan", {}).get("powerStateActionTitle"),
    ),
    AmberControlSensorDescription(
        key="smartshift_description",
        name="SmartShift Description",
        icon="mdi:information-outline",
        value_fn=lambda c: c.get_smartshift_data().get("plan", {}).get("powerStateActionDescription"),
    ),
    AmberControlSensorDescription(
        key="active_override",
        name="Active Battery Override",
        icon="mdi:tune",
        value_fn=lambda c: c.get_smartshift_data().get("effectiveOverride", {}).get("value")
        if c.get_smartshift_data().get("effectiveOverride")
        else "None (SmartShift Auto)",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up Amber Control sensors."""
    coordinator: AmberControlDataCoordinator = hass.data[DOMAIN][entry.entry_id]
    site = coordinator.get_site_info()
    entities: list[SensorEntity] = []

    # 1. Price Sensors for available channels
    available_channels: set[str] = set()
    for ch in site.channels:
        api_type = ch.type.value
        if api_type in CHANNEL_TYPE_MAP:
            available_channels.add(CHANNEL_TYPE_MAP[api_type])

    for channel in available_channels:
        entities.append(AmberControlPriceSensor(coordinator, entry, channel))

    # 2. Grid Renewable Energy Sensor
    entities.append(AmberControlRenewablesSensor(coordinator, entry))

    # 3. Diagnostic Sensors
    entities.append(
        AmberControlSensor(
            coordinator,
            entry,
            AmberControlSensorDescription(
                key="api_status",
                name="Amber API Status",
                icon="mdi:api",
                entity_category=EntityCategory.DIAGNOSTIC,
                value_fn=lambda c: get_http_status_label(c.get_api_status()),
            ),
        )
    )
    entities.append(
        AmberControlSensor(
            coordinator,
            entry,
            AmberControlSensorDescription(
                key="rate_limit_remaining",
                name="API Rate Limit Remaining",
                icon="mdi:gauge",
                native_unit_of_measurement="requests",
                entity_category=EntityCategory.DIAGNOSTIC,
                entity_registry_enabled_default=False,
                value_fn=lambda c: c.get_rate_limit_info().get("remaining"),
            ),
        )
    )

    # 4. SmartShift Battery Telemetry Sensors (if SmartShift configured)
    if coordinator.is_smartshift_enabled:
        for desc in SMARTSHIFT_SENSOR_DESCRIPTIONS:
            entities.append(AmberControlSensor(coordinator, entry, desc))

    async_add_entities(entities)


class AmberControlBaseSensor(CoordinatorEntity[AmberControlDataCoordinator], SensorEntity):
    """Base class for Amber Control sensors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: AmberControlDataCoordinator,
        entry: ConfigEntry,
    ) -> None:
        super().__init__(coordinator)
        self._entry = entry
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


class AmberControlPriceSensor(AmberControlBaseSensor):
    """Sensor for current electricity price with complete forecast arrays."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "$/kWh"
    _attr_suggested_display_precision = 2
    _unrecorded_attributes = frozenset({ATTR_DETAILED_FORECAST, ATTR_FORECAST})

    def __init__(
        self,
        coordinator: AmberControlDataCoordinator,
        entry: ConfigEntry,
        channel: str,
    ) -> None:
        super().__init__(coordinator, entry)
        self._channel = channel
        self._attr_unique_id = f"{self._site_id}_{channel}_price"
        self._attr_name = CHANNEL_PRICE_NAMES.get(channel, f"{channel.title()} Price")
        self._attr_icon = "mdi:currency-usd"

    def _get_price_key(self) -> str:
        pricing_mode = self._entry.options.get(
            CONF_PRICING_MODE, self._entry.data.get(CONF_PRICING_MODE, DEFAULT_PRICING_MODE)
        )
        if pricing_mode == PRICING_MODE_APP:
            return ATTR_ADVANCED_PRICE
        return ATTR_PER_KWH

    def _get_price(self, data: ChannelData, price_key: str) -> float | None:
        price = data.get(price_key)
        if price_key == ATTR_ADVANCED_PRICE and isinstance(price, dict):
            price = price.get("predicted")

        if price is None and price_key == ATTR_ADVANCED_PRICE:
            price = data.get(ATTR_PER_KWH)

        if price is None or not isinstance(price, (int, float)):
            return None

        if self._channel == CHANNEL_FEED_IN:
            return price * -1
        return price

    @property
    def native_value(self) -> float | None:
        channel_data = self.coordinator.get_channel_data(self._channel)
        if not channel_data:
            return None
        price = self._get_price(channel_data, self._get_price_key())
        if price is None:
            return None

        if self._channel == CHANNEL_GENERAL and channel_data.get(ATTR_DEMAND_WINDOW):
            demand_window_price = self._entry.options.get(
                CONF_DEMAND_WINDOW_PRICE, self._entry.data.get(CONF_DEMAND_WINDOW_PRICE, DEFAULT_DEMAND_WINDOW_PRICE)
            )
            return round(price + demand_window_price, AMBER_PRICE_DECIMAL_PLACES)

        return price

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        channel_data = self.coordinator.get_channel_data(self._channel)
        if not channel_data:
            return {}

        attrs: dict[str, Any] = {
            ATTR_START_TIME: to_local_iso_minute(channel_data.get(ATTR_START_TIME)),
            ATTR_END_TIME: to_local_iso_minute(channel_data.get(ATTR_END_TIME)),
            ATTR_ESTIMATE: channel_data.get(ATTR_ESTIMATE),
            ATTR_DESCRIPTOR: channel_data.get(ATTR_DESCRIPTOR),
            ATTR_SPIKE_STATUS: channel_data.get(ATTR_SPIKE_STATUS),
            ATTR_NEM_TIME: channel_data.get(ATTR_NEM_TIME),
            "data_source": self.coordinator.data_source,
        }

        # Build forecasts list for ApexCharts & FluxEM
        forecasts = self.coordinator.get_forecasts(self._channel)
        forecast_list: list[dict[str, Any]] = []
        demand_window_price = self._entry.options.get(
            CONF_DEMAND_WINDOW_PRICE, self._entry.data.get(CONF_DEMAND_WINDOW_PRICE, DEFAULT_DEMAND_WINDOW_PRICE)
        )

        for f in forecasts:
            time_value = to_local_iso_minute(f.get(ATTR_START_TIME))
            value = self._get_price(f, self._get_price_key())
            if value is not None:
                if self._channel == CHANNEL_GENERAL and f.get(ATTR_DEMAND_WINDOW):
                    value += demand_window_price
                value = round(value, PRICE_DECIMAL_PLACES)
            forecast_list.append({"time": time_value, "value": value})

        attrs[ATTR_FORECASTS] = forecast_list
        attrs[ATTR_FORECAST] = forecasts
        attrs[ATTR_DETAILED_FORECAST] = forecasts

        return attrs


class AmberControlRenewablesSensor(AmberControlBaseSensor):
    """Sensor for grid renewable energy percentage with forecast curve."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_device_class = SensorDeviceClass.POWER_FACTOR
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:leaf"

    def __init__(self, coordinator: AmberControlDataCoordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{self._site_id}_renewables"
        self._attr_name = "Grid Renewable Energy"

    @property
    def native_value(self) -> float | None:
        return self.coordinator.get_renewables()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        forecasts = self.coordinator.get_forecasts(CHANNEL_GENERAL)
        forecast_list: list[dict[str, Any]] = []
        for f in forecasts:
            time_val = to_local_iso_minute(f.get(ATTR_START_TIME))
            ren_val = f.get(ATTR_RENEWABLES)
            if ren_val is not None:
                ren_val = round(float(ren_val), 1)
            forecast_list.append({"time": time_val, "value": ren_val})

        return {
            ATTR_FORECASTS: forecast_list,
            "data_source": self.coordinator.data_source,
        }


class AmberControlSensor(AmberControlBaseSensor):
    """Generic sensor driven by description."""

    entity_description: AmberControlSensorDescription

    def __init__(
        self,
        coordinator: AmberControlDataCoordinator,
        entry: ConfigEntry,
        description: AmberControlSensorDescription,
    ) -> None:
        super().__init__(coordinator, entry)
        self.entity_description = description
        self._attr_unique_id = f"{self._site_id}_{description.key}"

    @property
    def native_value(self) -> StateType:
        return self.entity_description.value_fn(self.coordinator)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.entity_description.attributes_fn:
            return self.entity_description.attributes_fn(self.coordinator)
        return None

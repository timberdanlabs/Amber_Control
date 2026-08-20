"""Type definitions for Amber Control integration."""

from __future__ import annotations

from datetime import datetime
from typing import Any, TypedDict


class AdvancedPriceData(TypedDict, total=False):
    """Advanced price prediction data."""

    low: float
    predicted: float
    high: float


class ChannelData(TypedDict, total=False):
    """Per-channel price data in internal format."""

    per_kwh: float
    spot_per_kwh: float
    start_time: str
    end_time: str
    nem_time: str
    renewables: float
    descriptor: str
    spike_status: str
    estimate: bool

    # Optional fields
    duration: int  # Interval length in minutes
    advanced_price_predicted: AdvancedPriceData
    demand_window: bool
    tariff_period: str
    tariff_season: str
    tariff_block: float
    forecast: list[dict[str, Any]]


class RateLimitInfo(TypedDict, total=False):
    """Rate limit information from API response headers."""

    limit: int
    remaining: int
    reset_seconds: int
    reset_at: datetime
    window_seconds: int
    policy: str


class SmartShiftPlanData(TypedDict, total=False):
    """SmartShift battery plan telemetry."""

    sitePowerW: float
    solarPowerW: float
    fixedLoadPowerW: float
    batteryPowerW: float
    batteryEnergyWh: float
    batteryMaxEnergyWh: float
    powerState: str
    powerStateDescription: str
    powerStateAction: str
    powerStateActionTitle: str
    powerStateActionDescription: str
    stateOfChargePercentage: float
    currentGeneralUsagePrice: float
    currentFeedInPrice: float
    currentRenewablePercentage: float


class SmartShiftData(TypedDict, total=False):
    """SmartShift data bundle."""

    plan: SmartShiftPlanData
    effectiveOverride: dict[str, Any] | None
    strategy: dict[str, Any]
    userSettings: dict[str, Any]


class AmberControlCoordinatorData(TypedDict, total=False):
    """Unified data structure returned by Amber Control coordinator."""

    general: ChannelData
    feed_in: ChannelData
    controlled_load: ChannelData
    smartshift: SmartShiftData
    _source: str
    _polling_timestamp: str | None
    _websocket_timestamp: str | None
    _smartshift_timestamp: str | None

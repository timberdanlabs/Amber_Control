"""Interval processor for transforming Amber API responses in Amber Control."""

from __future__ import annotations

from datetime import UTC, datetime
import logging
from typing import Any

from amberelectric.models import CurrentInterval, ForecastInterval, Interval

from ..const import (
    ATTR_ADVANCED_PRICE,
    ATTR_DEMAND_WINDOW,
    ATTR_DESCRIPTOR,
    ATTR_DURATION,
    ATTR_END_TIME,
    ATTR_ESTIMATE,
    ATTR_FORECAST,
    ATTR_NEM_TIME,
    ATTR_PER_KWH,
    ATTR_RENEWABLES,
    ATTR_SPIKE_STATUS,
    ATTR_SPOT_PER_KWH,
    ATTR_START_TIME,
    ATTR_TARIFF_BLOCK,
    ATTR_TARIFF_PERIOD,
    ATTR_TARIFF_SEASON,
    CHANNEL_CONTROLLED_LOAD,
    CHANNEL_FEED_IN,
    CHANNEL_GENERAL,
    PRICING_MODE_APP,
)
from ..types import AdvancedPriceData, ChannelData
from ..utils import cents_to_dollars

_LOGGER = logging.getLogger(__name__)

CHANNEL_TYPE_MAP = {
    "general": CHANNEL_GENERAL,
    "feedIn": CHANNEL_FEED_IN,
    "controlledLoad": CHANNEL_CONTROLLED_LOAD,
}


class IntervalProcessor:
    """Transforms Amber API interval responses into internal ChannelData structures."""

    def __init__(self, pricing_mode: str) -> None:
        self._pricing_mode = pricing_mode

    def process_intervals(self, intervals: list[Interval]) -> dict[str, ChannelData]:
        data: dict[str, ChannelData] = {}
        current_intervals: dict[str, CurrentInterval] = {}
        forecast_intervals: dict[str, list[ForecastInterval]] = {}

        for interval in intervals:
            actual = interval.actual_instance
            if actual is None:
                continue

            if isinstance(actual, CurrentInterval):
                channel_type: str = actual.channel_type.value
                channel = CHANNEL_TYPE_MAP.get(channel_type, channel_type)
                if channel not in forecast_intervals:
                    forecast_intervals[channel] = []
                current_intervals[channel] = actual
            elif isinstance(actual, ForecastInterval):
                channel_type = actual.channel_type.value
                channel = CHANNEL_TYPE_MAP.get(channel_type, channel_type)
                if channel not in forecast_intervals:
                    forecast_intervals[channel] = []
                forecast_intervals[channel].append(actual)

        for channel, interval in current_intervals.items():
            channel_data = self._extract_interval_data(interval)
            forecasts = self._build_forecasts(forecast_intervals.get(channel, []))
            current_as_forecast: dict[str, Any] = {k: v for k, v in channel_data.items() if k != ATTR_FORECAST}
            channel_data[ATTR_FORECAST] = [current_as_forecast, *forecasts]  # type: ignore[typeddict-item]
            data[channel] = channel_data

        for channel, fcast_list in forecast_intervals.items():
            if channel not in data and fcast_list:
                data[channel] = {  # type: ignore[typeddict-item]
                    ATTR_FORECAST: self._build_forecasts(fcast_list),
                }

        return data

    def _extract_interval_data(self, interval: CurrentInterval | ForecastInterval) -> ChannelData:
        if self._pricing_mode == PRICING_MODE_APP and interval.advanced_price:
            price_cents = interval.advanced_price.predicted
        else:
            price_cents = interval.per_kwh

        is_estimate = True if isinstance(interval, ForecastInterval) else interval.estimate

        data: ChannelData = {
            ATTR_PER_KWH: cents_to_dollars(price_cents),  # type: ignore[typeddict-item]
            ATTR_SPOT_PER_KWH: cents_to_dollars(interval.spot_per_kwh),  # type: ignore[typeddict-item]
            ATTR_DURATION: interval.duration,
            ATTR_START_TIME: interval.start_time.isoformat(),
            ATTR_END_TIME: interval.end_time.isoformat(),
            ATTR_NEM_TIME: interval.nem_time.isoformat(),
            ATTR_RENEWABLES: interval.renewables,
            ATTR_DESCRIPTOR: interval.descriptor.value,
            ATTR_SPIKE_STATUS: interval.spike_status.value,
            ATTR_ESTIMATE: is_estimate,
        }

        if interval.advanced_price:
            ap = interval.advanced_price
            advanced_price_data: AdvancedPriceData = {
                "low": cents_to_dollars(ap.low),  # type: ignore[typeddict-item]
                "predicted": cents_to_dollars(ap.predicted),  # type: ignore[typeddict-item]
                "high": cents_to_dollars(ap.high),  # type: ignore[typeddict-item]
            }
            data[ATTR_ADVANCED_PRICE] = advanced_price_data

        if interval.tariff_information:
            tariff = interval.tariff_information
            data[ATTR_DEMAND_WINDOW] = tariff.demand_window
            data[ATTR_TARIFF_PERIOD] = tariff.period
            data[ATTR_TARIFF_SEASON] = tariff.season
            data[ATTR_TARIFF_BLOCK] = tariff.block

        return data

    def _build_forecasts(self, forecast_intervals: list[ForecastInterval]) -> list[ChannelData]:
        sorted_intervals = sorted(
            forecast_intervals,
            key=lambda x: x.start_time or datetime.min.replace(tzinfo=UTC),
        )
        return [self._extract_interval_data(interval) for interval in sorted_intervals]

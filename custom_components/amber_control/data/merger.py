"""Data source merger for combining polling and websocket data in Amber Control."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast

from ..const import (
    ATTR_FORECAST,
    ATTR_START_TIME,
    DATA_SOURCE_POLLING,
    DATA_SOURCE_WEBSOCKET,
)
from ..types import ChannelData


@dataclass
class MergedResult:
    """Result of merging data sources."""

    data: dict[str, Any]
    source: str


def _extract_data_time(data: dict[str, ChannelData]) -> datetime | None:
    for channel, channel_data in data.items():
        if channel.startswith("_"):
            continue
        start_time = channel_data.get(ATTR_START_TIME)
        if isinstance(start_time, str):
            return datetime.fromisoformat(start_time)
    return None


class DataSourceMerger:
    """Merges price data from polling and websocket sources with interval-based priority."""

    def __init__(self) -> None:
        self._polling_current: dict[str, ChannelData] = {}
        self._websocket_current: dict[str, ChannelData] = {}
        self._polling_current_timestamp: datetime | None = None
        self._websocket_current_timestamp: datetime | None = None
        self._forecasts: dict[str, list[dict[str, Any]]] = {}
        self._forecasts_timestamp: datetime | None = None

    def update_polling(self, data: dict[str, ChannelData]) -> None:
        data_time = _extract_data_time(data)
        if data_time is not None:
            self._polling_current_timestamp = data_time

        for channel, channel_data in data.items():
            if channel.startswith("_"):
                continue

            forecasts = channel_data.get(ATTR_FORECAST)
            if forecasts is not None:
                self._forecasts[channel] = forecasts
                if data_time is not None:
                    self._forecasts_timestamp = data_time

            current_only = cast("ChannelData", {k: v for k, v in channel_data.items() if k != ATTR_FORECAST})
            self._polling_current[channel] = current_only

    def update_websocket(self, data: dict[str, ChannelData]) -> None:
        data_time = _extract_data_time(data)
        if data_time is not None:
            self._websocket_current_timestamp = data_time
        self._websocket_current = data

    def get_merged_data(self) -> MergedResult:
        current_data: dict[str, Any]
        data_source: str

        polling_has_data = bool(self._polling_current)
        websocket_has_data = bool(self._websocket_current)

        if polling_has_data and websocket_has_data:
            if (
                self._websocket_current_timestamp is not None
                and self._polling_current_timestamp is not None
                and self._websocket_current_timestamp > self._polling_current_timestamp
            ):
                current_data = {k: dict(v) for k, v in self._websocket_current.items()}
                data_source = DATA_SOURCE_WEBSOCKET
            else:
                current_data = {k: dict(v) for k, v in self._polling_current.items()}
                data_source = DATA_SOURCE_POLLING
        elif websocket_has_data:
            current_data = {k: dict(v) for k, v in self._websocket_current.items()}
            data_source = DATA_SOURCE_WEBSOCKET
        elif polling_has_data:
            current_data = {k: dict(v) for k, v in self._polling_current.items()}
            data_source = DATA_SOURCE_POLLING
        else:
            current_data = {}
            data_source = DATA_SOURCE_POLLING

        for channel, forecasts in self._forecasts.items():
            if channel in current_data:
                current_data[channel][ATTR_FORECAST] = forecasts
            elif forecasts:
                current_data[channel] = {ATTR_FORECAST: forecasts}

        current_data["_source"] = data_source
        current_data["_polling_timestamp"] = (
            self._polling_current_timestamp.isoformat() if self._polling_current_timestamp else None
        )
        current_data["_websocket_timestamp"] = (
            self._websocket_current_timestamp.isoformat() if self._websocket_current_timestamp else None
        )

        return MergedResult(data=current_data, source=data_source)

    @property
    def polling_data(self) -> dict[str, ChannelData]:
        result: dict[str, ChannelData] = {}
        for channel, data in self._polling_current.items():
            result[channel] = cast("ChannelData", dict(data))
            if channel in self._forecasts:
                result[channel][ATTR_FORECAST] = self._forecasts[channel]
        return result

    @property
    def websocket_data(self) -> dict[str, ChannelData]:
        return self._websocket_current

    @property
    def forecasts(self) -> dict[str, list[dict[str, Any]]]:
        return self._forecasts

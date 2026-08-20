"""WebSocket client for Amber Control integration."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from datetime import UTC, datetime, timedelta
import json
import logging

import aiohttp
from amberelectric.models import CurrentInterval
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from ..const import (
    ATTR_ADVANCED_PRICE,
    ATTR_DEMAND_WINDOW,
    ATTR_DESCRIPTOR,
    ATTR_DURATION,
    ATTR_END_TIME,
    ATTR_ESTIMATE,
    ATTR_NEM_TIME,
    ATTR_PER_KWH,
    ATTR_RENEWABLES,
    ATTR_SPIKE_STATUS,
    ATTR_SPOT_PER_KWH,
    ATTR_START_TIME,
    ATTR_TARIFF_PERIOD,
    ATTR_TARIFF_SEASON,
    CHANNEL_CONTROLLED_LOAD,
    CHANNEL_FEED_IN,
    CHANNEL_GENERAL,
    WEBSOCKET_URL,
    WS_HEARTBEAT_INTERVAL,
    WS_MAX_RECONNECT_DELAY,
    WS_MIN_RECONNECT_DELAY,
    WS_STALE_TIMEOUT,
)
from ..types import AdvancedPriceData, ChannelData
from ..utils import cents_to_dollars

_LOGGER = logging.getLogger(__name__)

WS_CHANNEL_TYPE_MAP = {
    "general": CHANNEL_GENERAL,
    "feedIn": CHANNEL_FEED_IN,
    "controlledLoad": CHANNEL_CONTROLLED_LOAD,
}


class AmberWebSocketClient:
    """WebSocket client for real-time Amber Electric price updates."""

    def __init__(
        self,
        hass: HomeAssistant,
        api_token: str,
        site_id: str,
        on_message: Callable[[dict[str, ChannelData]], None],
    ) -> None:
        self.hass = hass
        self.api_token = api_token
        self.site_id = site_id
        self.on_message = on_message

        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._running = False
        self._reconnect_delay = WS_MIN_RECONNECT_DELAY
        self._task: asyncio.Task | None = None
        self._connected = False
        self._last_price_update: datetime | None = None

    @property
    def connected(self) -> bool:
        return self._connected

    async def start(self) -> None:
        if self._running:
            return

        self._running = True
        self._task = self.hass.async_create_background_task(
            self._run(),
            "amber_control_websocket_client",
        )
        _LOGGER.debug("Amber Control WebSocket client started")

    async def stop(self) -> None:
        self._running = False

        if self._ws and not self._ws.closed:
            await self._ws.close()
            self._ws = None

        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

        self._connected = False
        _LOGGER.debug("Amber Control WebSocket client stopped")

    async def _run(self) -> None:
        auth_failed = False
        while self._running:
            try:
                await self._connect_and_listen()
            except asyncio.CancelledError:
                break
            except aiohttp.WSServerHandshakeError as err:
                if err.status == 403:
                    if not auth_failed:
                        _LOGGER.warning(
                            "WebSocket authentication failed (403). The Amber WebSocket API "
                            "may not be available for all accounts. Falling back to polling-only mode."
                        )
                        auth_failed = True
                    self._running = False
                    break
                _LOGGER.warning(
                    "WebSocket handshake error: %s. Reconnecting in %ds...",
                    err,
                    self._reconnect_delay,
                )
            except Exception as err:
                _LOGGER.warning(
                    "WebSocket connection error: %s. Reconnecting in %ds...",
                    err,
                    self._reconnect_delay,
                )

            self._connected = False

            if self._running:
                await asyncio.sleep(self._reconnect_delay)
                self._reconnect_delay = min(self._reconnect_delay * 2, WS_MAX_RECONNECT_DELAY)

    async def _connect_and_listen(self) -> None:
        session = async_get_clientsession(self.hass)
        headers = {
            "authorization": f"Bearer {self.api_token}",
        }

        _LOGGER.debug("Connecting to Amber WebSocket at %s...", WEBSOCKET_URL)

        async with session.ws_connect(
            WEBSOCKET_URL,
            headers=headers,
            heartbeat=WS_HEARTBEAT_INTERVAL,
        ) as ws:
            self._ws = ws
            self._connected = True
            self._reconnect_delay = WS_MIN_RECONNECT_DELAY
            self._last_price_update = datetime.now(UTC)
            _LOGGER.info("Connected to Amber WebSocket stream")

            subscribe_msg = {
                "service": "live-prices",
                "action": "subscribe",
                "data": {"siteId": self.site_id},
            }
            await ws.send_json(subscribe_msg)

            while True:
                try:
                    msg = await asyncio.wait_for(ws.receive(), timeout=60)
                except TimeoutError:
                    if self._is_stale():
                        _LOGGER.debug("No price updates received for %d seconds, reconnecting...", WS_STALE_TIMEOUT)
                        break
                    continue

                if msg.type == aiohttp.WSMsgType.TEXT:
                    await self._handle_message(msg.data)
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    _LOGGER.error("WebSocket error: %s", ws.exception())
                    break
                elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING):
                    _LOGGER.debug("WebSocket connection closed")
                    break

    def _is_stale(self) -> bool:
        if self._last_price_update is None:
            return False
        elapsed = datetime.now(UTC) - self._last_price_update
        return elapsed > timedelta(seconds=WS_STALE_TIMEOUT)

    async def _handle_message(self, data: str) -> None:
        try:
            payload = json.loads(data)
        except json.JSONDecodeError:
            return

        service = payload.get("service", "unknown")
        action = payload.get("action", "unknown")

        if service == "live-prices" and action == "price-update":
            raw_data = payload.get("data", {})
            processed_data = self._process_price_update(raw_data)
            if processed_data:
                self._last_price_update = datetime.now(UTC)
                self.on_message(processed_data)

    def _process_price_update(self, data: object) -> dict[str, ChannelData] | None:
        if not isinstance(data, dict):
            return None

        prices = data.get("prices")
        if not isinstance(prices, list):
            return None

        result: dict[str, ChannelData] = {}

        for price_dict in prices:
            try:
                interval = CurrentInterval.from_dict(price_dict)
            except Exception as err:
                _LOGGER.warning("Failed to parse WebSocket price interval: %s", err)
                continue

            channel_type_value = interval.channel_type.value
            channel = WS_CHANNEL_TYPE_MAP.get(channel_type_value) or channel_type_value
            processed = self._extract_channel_data(interval)
            if processed:
                result[channel] = processed

        return result or None

    def _extract_channel_data(self, interval: CurrentInterval) -> ChannelData:
        result: ChannelData = {
            ATTR_PER_KWH: cents_to_dollars(interval.per_kwh),  # type: ignore[typeddict-item]
            ATTR_SPOT_PER_KWH: cents_to_dollars(interval.spot_per_kwh),  # type: ignore[typeddict-item]
            ATTR_DURATION: interval.duration,
            ATTR_START_TIME: interval.start_time.isoformat(),
            ATTR_END_TIME: interval.end_time.isoformat(),
            ATTR_NEM_TIME: interval.nem_time.isoformat(),
            ATTR_RENEWABLES: interval.renewables,
            ATTR_DESCRIPTOR: interval.descriptor.value,
            ATTR_SPIKE_STATUS: interval.spike_status.value,
            ATTR_ESTIMATE: interval.estimate,
        }

        if interval.advanced_price:
            ap = interval.advanced_price
            advanced_price_data: AdvancedPriceData = {
                "low": cents_to_dollars(ap.low),  # type: ignore[typeddict-item]
                "predicted": cents_to_dollars(ap.predicted),  # type: ignore[typeddict-item]
                "high": cents_to_dollars(ap.high),  # type: ignore[typeddict-item]
            }
            result[ATTR_ADVANCED_PRICE] = advanced_price_data

        if interval.tariff_information:
            result[ATTR_DEMAND_WINDOW] = interval.tariff_information.demand_window
            result[ATTR_TARIFF_PERIOD] = interval.tariff_information.period
            result[ATTR_TARIFF_SEASON] = interval.tariff_information.season

        return result

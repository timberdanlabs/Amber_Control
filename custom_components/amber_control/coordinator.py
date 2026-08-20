"""Unified Data Update Coordinator for Amber Control."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging
from typing import Any

from amberelectric.models import Site
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import AmberApiClient, AmberApiError, ExponentialBackoffRateLimiter, RateLimitedError
from .api.websocket import AmberWebSocketClient
from .const import (
    ATTR_DEMAND_WINDOW,
    ATTR_END_TIME,
    ATTR_ESTIMATE,
    ATTR_FORECAST,
    ATTR_NEM_TIME,
    ATTR_PER_KWH,
    ATTR_RENEWABLES,
    ATTR_SPIKE_STATUS,
    ATTR_START_TIME,
    ATTR_TARIFF_BLOCK,
    ATTR_TARIFF_PERIOD,
    ATTR_TARIFF_SEASON,
    CHANNEL_CONTROLLED_LOAD,
    CHANNEL_FEED_IN,
    CHANNEL_GENERAL,
    CONF_API_TOKEN,
    CONF_CONFIRMATION_TIMEOUT,
    CONF_DEMAND_WINDOW_PRICE,
    CONF_ENABLE_SMARTSHIFT,
    CONF_ENABLE_WEBSOCKET,
    CONF_FORECAST_INTERVALS,
    CONF_PASSWORD,
    CONF_PRICING_MODE,
    CONF_SITE_ID,
    CONF_USERNAME,
    CONF_WAIT_FOR_CONFIRMED,
    DATA_SOURCE_POLLING,
    DATA_SOURCE_WEBSOCKET,
    DEFAULT_CONFIRMATION_TIMEOUT,
    DEFAULT_DEMAND_WINDOW_PRICE,
    DEFAULT_ENABLE_SMARTSHIFT,
    DEFAULT_ENABLE_WEBSOCKET,
    DEFAULT_FORECAST_INTERVALS,
    DEFAULT_PRICING_MODE,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_WAIT_FOR_CONFIRMED,
    DOMAIN,
)
from .data import DataSourceMerger, IntervalProcessor
from .polling import CDFObservationStore, CDFPollingStats, IntervalObservation, SmartPollingManager
from .smartshift import AmberAPIError as SmartShiftAPIError, AmberAuthError, AmberSmartShiftClient
from .types import (
    AmberControlCoordinatorData,
    ChannelData,
    RateLimitInfo,
    SmartShiftData,
)

_LOGGER = logging.getLogger(__name__)

_INTERVAL_CHECK_SECONDS = list(range(0, 60, 1))
_MIN_FORECASTS_FOR_HELD = 2
_INTERVAL_TIME_ATTRS = (ATTR_START_TIME, ATTR_END_TIME, ATTR_NEM_TIME)
_PRE_BOUNDARY_LEAD_SECONDS = 1


class AmberControlDataCoordinator(DataUpdateCoordinator[AmberControlCoordinatorData]):
    """Unified coordinator managing real-time price forecasting and SmartShift battery control."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        site: Site,
        *,
        cdf_store: CDFObservationStore,
        observations: list[IntervalObservation],
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{site.id}",
            update_interval=DEFAULT_SCAN_INTERVAL,
        )
        self.entry = entry
        self.site = site
        self.site_id = site.id

        # Pricing config
        self.api_token = entry.data[CONF_API_TOKEN]
        self._pricing_mode = entry.options.get(CONF_PRICING_MODE, entry.data.get(CONF_PRICING_MODE, DEFAULT_PRICING_MODE))
        self._forecast_intervals = entry.options.get(
            CONF_FORECAST_INTERVALS, entry.data.get(CONF_FORECAST_INTERVALS, DEFAULT_FORECAST_INTERVALS)
        )
        self._enable_websocket = entry.options.get(
            CONF_ENABLE_WEBSOCKET, entry.data.get(CONF_ENABLE_WEBSOCKET, DEFAULT_ENABLE_WEBSOCKET)
        )
        self._wait_for_confirmed = entry.options.get(
            CONF_WAIT_FOR_CONFIRMED, entry.data.get(CONF_WAIT_FOR_CONFIRMED, DEFAULT_WAIT_FOR_CONFIRMED)
        )
        self._confirmation_timeout = entry.options.get(
            CONF_CONFIRMATION_TIMEOUT, entry.data.get(CONF_CONFIRMATION_TIMEOUT, DEFAULT_CONFIRMATION_TIMEOUT)
        )

        # SmartShift config
        self._enable_smartshift = entry.data.get(CONF_ENABLE_SMARTSHIFT, DEFAULT_ENABLE_SMARTSHIFT)
        self._smartshift_username = entry.data.get(CONF_USERNAME)
        self._smartshift_password = entry.data.get(CONF_PASSWORD)
        self.smartshift_client: AmberSmartShiftClient | None = None

        if self._enable_smartshift and self._smartshift_username and self._smartshift_password:
            self.smartshift_client = AmberSmartShiftClient(self._smartshift_username, self._smartshift_password)
            self.smartshift_client.site_id = self.site_id

        # Data & Polling Engines
        self._rate_limiter = ExponentialBackoffRateLimiter()
        self.api_client = AmberApiClient(hass, self.api_token, self._rate_limiter)
        self._cdf_store = cdf_store
        self._observations = observations
        self._polling_manager = SmartPollingManager(
            interval_length=self.site.interval_length or 30,
            observations=observations,
        )
        self._interval_processor = IntervalProcessor(self._pricing_mode)
        self._data_merger = DataSourceMerger()
        self._ws_client: AmberWebSocketClient | None = None

        # Tracking state
        self._scheduled_poll_unsub: Any = None
        self._interval_unsub: Any = None
        self._current_interval_start: datetime | None = None
        self._next_interval_time: datetime | None = None
        self._last_smartshift_data: SmartShiftData = {}
        self._last_smartshift_fetch: datetime | None = None

    @property
    def data_source(self) -> str:
        if not self.data:
            return DATA_SOURCE_POLLING
        return self.data.get("_source", DATA_SOURCE_POLLING)

    @property
    def is_smartshift_enabled(self) -> bool:
        return self.smartshift_client is not None

    async def async_setup(self) -> None:
        """Initialize polling schedules, SmartShift connection, and WebSocket."""
        # Initialize SmartShift details if configured
        if self.smartshift_client:
            try:
                await self.hass.async_add_executor_job(self.smartshift_client.fetch_site_details)
                _LOGGER.info("Successfully connected to Amber SmartShift backend for site %s", self.site_id)
            except (AmberAuthError, SmartShiftAPIError) as err:
                _LOGGER.warning("Could not initialize SmartShift backend for site %s: %s", self.site_id, err)

        # Setup interval clock tracker
        self._interval_unsub = async_track_time_change(
            self.hass,
            self._check_interval_boundary,
            second=_INTERVAL_CHECK_SECONDS,
        )

        # Setup WebSocket stream if enabled
        if self._enable_websocket:
            self._ws_client = AmberWebSocketClient(
                self.hass,
                self.api_token,
                self.site_id,
                self._handle_websocket_update,
            )
            await self._ws_client.start()

    async def async_unload(self) -> None:
        """Unload and stop timers and WebSocket client."""
        if self._scheduled_poll_unsub:
            self._scheduled_poll_unsub()
            self._scheduled_poll_unsub = None

        if self._interval_unsub:
            self._interval_unsub()
            self._interval_unsub = None

        if self._ws_client:
            await self._ws_client.stop()
            self._ws_client = None

    async def _async_update_data(self) -> AmberControlCoordinatorData:
        """Fetch fresh polling prices and SmartShift telemetry."""
        # 1. Fetch Prices & Forecasts from Amber REST API
        try:
            intervals = await self.api_client.fetch_current_prices(
                self.site_id,
                next_intervals=self._forecast_intervals,
                resolution=self.site.interval_length or 30,
            )
            polling_data = self._interval_processor.process_intervals(intervals)
            self._data_merger.update_polling(polling_data)
        except RateLimitedError:
            _LOGGER.debug("Amber API rate limit active, using cached data")
        except AmberApiError as err:
            if not self.data:
                raise ConfigEntryNotReady(f"Failed to communicate with Amber API: {err}") from err
            _LOGGER.warning("Failed to refresh Amber API prices: %s", err)

        # 2. Fetch SmartShift Telemetry if enabled (throttled to max once per 20s)
        if self.smartshift_client:
            now = datetime.now(UTC)
            if self._last_smartshift_fetch is None or (now - self._last_smartshift_fetch) >= timedelta(seconds=20):
                try:
                    telemetry = await self.hass.async_add_executor_job(self.smartshift_client.get_live_telemetry)
                    self._last_smartshift_data = telemetry  # type: ignore[assignment]
                    self._last_smartshift_fetch = now
                except Exception as err:
                    _LOGGER.warning("Failed to fetch SmartShift live telemetry: %s", err)

        # 3. Merge Price Data with SmartShift Data
        merged = self._data_merger.get_merged_data()
        combined: AmberControlCoordinatorData = dict(merged.data)  # type: ignore[assignment]
        combined["smartshift"] = self._last_smartshift_data
        combined["_smartshift_timestamp"] = (
            self._last_smartshift_fetch.isoformat() if self._last_smartshift_fetch else None
        )

        return combined

    @callback
    def _handle_websocket_update(self, data: dict[str, ChannelData]) -> None:
        """Handle real-time price push from WebSocket stream."""
        self._data_merger.update_websocket(data)
        merged = self._data_merger.get_merged_data()
        combined: AmberControlCoordinatorData = dict(merged.data)  # type: ignore[assignment]
        combined["smartshift"] = self._last_smartshift_data
        combined["_smartshift_timestamp"] = (
            self._last_smartshift_fetch.isoformat() if self._last_smartshift_fetch else None
        )
        self.async_set_updated_data(combined)

    @callback
    def _check_interval_boundary(self, now: datetime) -> None:
        """Check for interval boundary transitions and trigger smart polling."""
        # Simple interval alignment check
        interval_mins = self.site.interval_length or 30
        if now.minute % interval_mins == 0 and now.second == 2:
            self.hass.async_create_task(self.async_request_refresh())

    # ---------------------------------------------------------------------------
    # Data Accessors for Entities
    # ---------------------------------------------------------------------------

    def get_site_info(self) -> Site:
        return self.site

    def get_channel_data(self, channel: str) -> ChannelData | None:
        if not self.data:
            return None
        return self.data.get(channel)  # type: ignore[return-value]

    def get_forecasts(self, channel: str) -> list[dict[str, Any]]:
        channel_data = self.get_channel_data(channel)
        if not channel_data:
            return []
        return channel_data.get(ATTR_FORECAST, [])

    def get_renewables(self) -> float | None:
        general = self.get_channel_data(CHANNEL_GENERAL)
        if general and ATTR_RENEWABLES in general:
            return general[ATTR_RENEWABLES]
        return None

    def get_rate_limit_info(self) -> RateLimitInfo:
        return self.api_client.rate_limit_info

    def get_api_status(self) -> int:
        return self.api_client.last_status

    def get_smartshift_data(self) -> SmartShiftData:
        if not self.data:
            return {}
        return self.data.get("smartshift", {})

    # ---------------------------------------------------------------------------
    # SmartShift Control Actions
    # ---------------------------------------------------------------------------

    async def async_set_override(self, action: str, duration_minutes: int = 60) -> dict[str, Any] | None:
        if not self.smartshift_client:
            raise UpdateFailed("SmartShift is not configured for this site.")
        result = await self.hass.async_add_executor_job(
            self.smartshift_client.add_override, action, duration_minutes
        )
        await self.async_request_refresh()
        return result

    async def async_cancel_override(self, override_id: str | None = None) -> dict[str, Any] | None:
        if not self.smartshift_client:
            raise UpdateFailed("SmartShift is not configured for this site.")
        result = await self.hass.async_add_executor_job(
            self.smartshift_client.cancel_override, override_id
        )
        await self.async_request_refresh()
        return result

    async def async_set_min_reserve_level(self, min_reserve_percent: int) -> bool:
        if not self.smartshift_client:
            raise UpdateFailed("SmartShift is not configured for this site.")
        result = await self.hass.async_add_executor_job(
            self.smartshift_client.set_min_reserve_level, min_reserve_percent
        )
        await self.async_request_refresh()
        return result

    async def async_set_strategy_profile(self, profile: str) -> bool:
        if not self.smartshift_client:
            raise UpdateFailed("SmartShift is not configured for this site.")
        result = await self.hass.async_add_executor_job(
            self.smartshift_client.set_strategy_profile, profile
        )
        await self.async_request_refresh()
        return result

    async def async_toggle_solar_curtailment(self, enabled: bool) -> bool:
        if not self.smartshift_client:
            raise UpdateFailed("SmartShift is not configured for this site.")
        result = await self.hass.async_add_executor_job(
            self.smartshift_client.toggle_solar_curtailment, enabled
        )
        await self.async_request_refresh()
        return result

"""API client for Amber Electric API in Amber Control."""

from __future__ import annotations

from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from http import HTTPStatus
import logging
import os
from typing import TYPE_CHECKING, TypeGuard

import amberelectric
from amberelectric.api import amber_api
from amberelectric.configuration import Configuration
from amberelectric.models import Site
from amberelectric.models.interval import Interval
from amberelectric.rest import ApiException
import http_sf
import urllib3

from ..types import RateLimitInfo
from .rate_limiter import ExponentialBackoffRateLimiter

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

HTTP_TOO_MANY_REQUESTS = 429
HTTP_NETWORK_ERROR = 0
_REQUEST_TIMEOUT = (10, 30)
RESET_AT_JITTER_TOLERANCE = 5


class AmberApiError(Exception):
    """Raised when the Amber API returns an error."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


class RateLimitedError(AmberApiError):
    """Raised when the API rate limit is exceeded."""

    def __init__(self, reset_at: datetime | None = None) -> None:
        super().__init__("Rate limited by Amber API", HTTP_TOO_MANY_REQUESTS)
        self.reset_at = reset_at


def _is_site_list(data: object) -> TypeGuard[list[Site]]:
    return isinstance(data, list) and all(isinstance(site, Site) for site in data)


def _is_interval_list(data: object) -> TypeGuard[list[Interval]]:
    return isinstance(data, list) and all(isinstance(item, Interval) for item in data)


class AmberApiClient:
    """Handles all HTTP communication with the Amber Electric API."""

    def __init__(
        self,
        hass: HomeAssistant,
        api_token: str,
        rate_limiter: ExponentialBackoffRateLimiter,
    ) -> None:
        self._hass = hass
        self._rate_limiter = rate_limiter
        configuration = Configuration(access_token=api_token)
        self._api = amber_api.AmberApi(amberelectric.ApiClient(configuration))
        self._last_api_status: int = HTTPStatus.OK
        self._rate_limit_info: RateLimitInfo = {}

    @property
    def last_status(self) -> int:
        return self._last_api_status

    @property
    def rate_limit_info(self) -> RateLimitInfo:
        return self._rate_limit_info

    async def fetch_sites(self) -> list[Site]:
        """Fetch all sites for this API token."""
        try:
            response = await self._hass.async_add_executor_job(
                lambda: self._api.get_sites_with_http_info(_request_timeout=_REQUEST_TIMEOUT)
            )
            headers = response.headers or {}
            self._rate_limit_info = self._extract_rate_limit_info(headers, self._rate_limit_info)
            self._last_api_status = HTTPStatus.OK
            if not _is_site_list(response.data):
                msg = "Unexpected response format from get_sites"
                raise AmberApiError(msg, HTTPStatus.INTERNAL_SERVER_ERROR)

            if override := os.environ.get("AMBER_OVERRIDE_INTERVAL"):
                for site in response.data:
                    site.interval_length = int(override)

            return response.data
        except ApiException as err:
            status = err.status or HTTPStatus.INTERNAL_SERVER_ERROR
            self._last_api_status = status

            if err.status == HTTP_TOO_MANY_REQUESTS:
                reset_at = self._extract_reset_at_from_429(err.headers)
                remaining = self._rate_limit_info.get("remaining") if self._rate_limit_info else None
                self._rate_limiter.record_rate_limit(reset_at, remaining=remaining)
                raise RateLimitedError(reset_at) from err

            self._rate_limiter.record_server_error()
            msg = f"Failed to fetch sites: {err}"
            raise AmberApiError(msg, status) from err
        except (urllib3.exceptions.HTTPError, OSError) as err:
            self._last_api_status = HTTP_NETWORK_ERROR
            self._rate_limiter.record_server_error()
            msg = f"Network error talking to Amber: {type(err).__name__}: {err}"
            raise AmberApiError(msg, HTTP_NETWORK_ERROR) from err

    async def fetch_current_prices(
        self,
        site_id: str,
        *,
        next_intervals: int = 0,
        resolution: int = 30,
    ) -> list[Interval]:
        """Fetch current prices and forecast intervals."""
        if self._rate_limiter.is_limited():
            remaining = self._rate_limiter.remaining_seconds()
            _LOGGER.debug("Rate limit backoff: %.0f seconds remaining", remaining)
            raise RateLimitedError

        if override := os.environ.get("AMBER_OVERRIDE_INTERVAL"):
            resolution = int(override)

        try:
            response = await self._hass.async_add_executor_job(
                lambda: self._api.get_current_prices_with_http_info(
                    site_id,
                    next=next_intervals,
                    previous=0,
                    resolution=resolution,
                    _request_timeout=_REQUEST_TIMEOUT,
                )
            )
            headers = response.headers or {}
            self._rate_limit_info = self._extract_rate_limit_info(headers, self._rate_limit_info)
            self._rate_limiter.record_success()
            self._last_api_status = HTTPStatus.OK

            if not _is_interval_list(response.data):
                msg = "Unexpected response format from get_current_prices"
                raise AmberApiError(msg, HTTPStatus.INTERNAL_SERVER_ERROR)

            return response.data
        except ApiException as err:
            status = err.status or HTTPStatus.INTERNAL_SERVER_ERROR
            self._last_api_status = status

            if err.status == HTTP_TOO_MANY_REQUESTS:
                reset_at = self._extract_reset_at_from_429(err.headers)
                remaining = self._rate_limit_info.get("remaining") if self._rate_limit_info else None
                self._rate_limiter.record_rate_limit(reset_at, remaining=remaining)
                raise RateLimitedError(reset_at) from err

            self._rate_limiter.record_server_error()
            msg = f"Amber API error ({status}): {err.reason}"
            raise AmberApiError(msg, status) from err
        except (urllib3.exceptions.HTTPError, OSError) as err:
            self._last_api_status = HTTP_NETWORK_ERROR
            self._rate_limiter.record_server_error()
            msg = f"Network error talking to Amber: {type(err).__name__}: {err}"
            raise AmberApiError(msg, HTTP_NETWORK_ERROR) from err

    def _extract_reset_at_from_429(self, headers: dict[str, str] | None) -> datetime | None:
        if not headers:
            return None
        try:
            self._rate_limit_info = self._extract_rate_limit_info(headers, self._rate_limit_info)
            return self._rate_limit_info["reset_at"]
        except (KeyError, ValueError) as err:
            _LOGGER.debug("429 response missing rate limit headers (%s)", err)
            return None

    def _extract_rate_limit_info(self, headers: dict[str, str], previous: RateLimitInfo) -> RateLimitInfo:
        headers_lower = {k.lower(): v for k, v in headers.items()}
        policy = headers_lower["ratelimit-policy"]
        parsed = http_sf.parse(policy.encode(), tltype="item")
        value: int = parsed[0]  # type: ignore[assignment,index]
        params: dict[str, int] = parsed[1]  # type: ignore[assignment,index]
        limit = value
        window = params["w"]

        if "ratelimit-limit" in headers_lower:
            limit = int(headers_lower["ratelimit-limit"])

        reset_seconds = int(headers_lower["ratelimit-reset"])
        server_time = parsedate_to_datetime(headers_lower["date"]).astimezone()
        reset_at = server_time + timedelta(seconds=reset_seconds)

        if previous.get("reset_at"):
            delta = abs((reset_at - previous["reset_at"]).total_seconds())
            if delta <= RESET_AT_JITTER_TOLERANCE:
                reset_at = previous["reset_at"]

        return {
            "limit": limit,
            "remaining": int(headers_lower["ratelimit-remaining"]),
            "reset_seconds": reset_seconds,
            "reset_at": reset_at,
            "window_seconds": window,
            "policy": policy,
        }

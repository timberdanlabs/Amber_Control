"""Exponential backoff rate limiter for API calls."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging

_LOGGER = logging.getLogger(__name__)

_QUOTA_WARNING_THRESHOLD = 5


class ExponentialBackoffRateLimiter:
    """Manage exponential backoff for rate-limited and failed API calls."""

    def __init__(
        self,
        *,
        initial_backoff: int = 1,
        max_backoff: int = 300,
    ) -> None:
        self._initial_backoff = initial_backoff
        self._max_backoff = max_backoff
        self._backoff_seconds = 0
        self._rate_limit_until: datetime | None = None
        self._consecutive_errors = 0

    def is_limited(self) -> bool:
        """Check if currently rate limited."""
        if self._rate_limit_until is None:
            return False
        return datetime.now(UTC) < self._rate_limit_until

    def remaining_seconds(self) -> float:
        """Get remaining seconds until rate limit expires."""
        if self._rate_limit_until is None:
            return 0
        remaining = (self._rate_limit_until - datetime.now(UTC)).total_seconds()
        return max(0, remaining)

    def record_success(self) -> None:
        """Record successful API call and reset state."""
        self._backoff_seconds = 0
        self._rate_limit_until = None
        self._consecutive_errors = 0

    def record_rate_limit(self, reset_at: datetime | None, *, remaining: int | None = None) -> datetime | None:
        """Record rate limit event."""
        self._consecutive_errors += 1
        now = datetime.now(UTC)

        if self._consecutive_errors == 1:
            _LOGGER.debug("Rate limited (429), ignoring first occurrence")
            return None

        server_side = remaining is not None and remaining > _QUOTA_WARNING_THRESHOLD
        log = _LOGGER.debug if server_side else _LOGGER.warning

        if reset_at is not None:
            self._backoff_seconds = int((reset_at - now).total_seconds()) + 2
            self._rate_limit_until = reset_at + timedelta(seconds=2)
            log(
                "Rate limited (429). Waiting until %s (from API reset header)",
                self._rate_limit_until.strftime("%H:%M:%S"),
            )
        else:
            was_backing_off = self._backoff_seconds > 0
            self._start_exponential_backoff(now)
            log(
                "Rate limited (429). Backing off for %d seconds%s",
                self._backoff_seconds,
                " (exponential)" if was_backing_off else "",
            )

        return self._rate_limit_until

    def record_server_error(self) -> datetime | None:
        """Record server error."""
        self._consecutive_errors += 1
        if self._consecutive_errors == 1:
            _LOGGER.debug("Server error, ignoring first occurrence")
            return None

        self._start_exponential_backoff(datetime.now(UTC))
        _LOGGER.warning("Server error, backing off for %d seconds", self._backoff_seconds)
        return self._rate_limit_until

    def _start_exponential_backoff(self, now: datetime) -> None:
        if self._backoff_seconds == 0:
            self._backoff_seconds = self._initial_backoff
        else:
            self._backoff_seconds = min(self._backoff_seconds * 2, self._max_backoff)
        self._rate_limit_until = now + timedelta(seconds=self._backoff_seconds)

    @property
    def rate_limit_until(self) -> datetime | None:
        return self._rate_limit_until

    @property
    def current_backoff(self) -> int:
        return self._backoff_seconds

"""Pool Math API client for fetching pool chemistry data."""

from __future__ import annotations

import logging
import math
import re
import random
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from collections.abc import Awaitable, Callable
from types import TracebackType
from typing import Any, Self

import aiohttp

from .const import (
    ATTR_LAST_UPDATED,
    ATTR_TARGET_MAX,
    ATTR_TARGET_MIN,
    ATTR_TARGET_SOURCE,
    DEFAULT_NAME,
    DEFAULT_TIMEOUT,
    SHARE_URL_PATTERN,
)

LOG = logging.getLogger(__name__)


def measurement_datetime(timestamp: Any) -> datetime | None:
    """Parse epoch seconds or timezone-aware ISO 8601 timestamps."""
    try:
        if isinstance(timestamp, str):
            parsed = datetime.fromisoformat(timestamp)
            if parsed.tzinfo is None or parsed.utcoffset() is None:
                return None
            return parsed.astimezone(UTC)
        if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
            return None
        return datetime.fromtimestamp(timestamp, tz=UTC)
    except (ValueError, OSError, TypeError, OverflowError):
        return None


class PoolMathError(Exception):
    """Base exception for Pool Math client."""


class PoolMathConnectionError(PoolMathError):
    """Connection-related errors."""


class PoolMathHTTPError(PoolMathConnectionError):
    """HTTP failure with a safe status code."""

    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(f'Pool Math HTTP status {status}')


class PoolMathRateLimitError(PoolMathHTTPError):
    """API rate limit exceeded."""

    def __init__(self, status: int, retry_after: float | None = None) -> None:
        super().__init__(status)
        self.retry_after = retry_after


class PoolMathBackoffError(PoolMathConnectionError):
    """Request deferred during a transient failure cooldown."""


def _retry_after_seconds(value: str | None) -> float | None:
    """Parse Retry-After seconds or HTTP date."""
    if not value:
        return None
    try:
        if value.isascii() and value.isdecimal():
            seconds = float(value)
            return seconds if math.isfinite(seconds) else None
        date = parsedate_to_datetime(value)
        if date.tzinfo is None:
            date = date.replace(tzinfo=UTC)
        return max(0.0, (date - datetime.now(UTC)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


class PoolMathAccessError(PoolMathHTTPError):
    """API access denied."""


class PoolMathNotFoundError(PoolMathHTTPError):
    """Requested resource not found."""


class PoolMathServerError(PoolMathHTTPError):
    """API server failure."""


class PoolMathTimeoutError(PoolMathError):
    """Timeout errors."""


class PoolMathValidationError(PoolMathError):
    """Data validation errors."""


KNOWN_SENSOR_KEYS: list[str] = [
    'fc',
    'cc',
    'cya',
    'ch',
    'ph',
    'ta',
    'salt',
    'bor',
    'tds',
    'csi',
    'waterTemp',
    'flowRate',
    'pressure',
    'swgCellPercent',
]

ONLY_INCLUDE_IF_TRACKED: dict[str, str] = {
    'salt': 'trackSalt',
    'bor': 'trackBor',
    'cc': 'trackCC',
    'csi': 'trackCSI',
}


def parse_pool(json_data: dict[str, Any]) -> dict[str, Any] | None:
    """Extract pool sub-data from JSON response.

    Args:
        json_data: Pool Math API response data

    Returns:
        Pool data dictionary or None if not found
    """
    if not isinstance(json_data, dict):
        return None

    pools = json_data.get('pools')
    if not pools or not isinstance(pools, list) or len(pools) == 0:
        return None

    first_pool = pools[0]
    if not isinstance(first_pool, dict):
        return None

    pool = first_pool.get('pool')
    return pool if isinstance(pool, dict) else None


def select_history_pool(
    data: dict[str, Any], user_id: str, pool_id: str
) -> dict[str, Any]:
    """Select the wrapper for one exact account and pool."""
    pools = data.get('pools') if isinstance(data, dict) else None
    matches = []
    if isinstance(pools, list):
        for wrapper in pools:
            pool = wrapper.get('pool') if isinstance(wrapper, dict) else None
            if isinstance(pool, dict) and (
                pool.get('userId'), pool.get('id')
            ) == (user_id, pool_id):
                matches.append(wrapper)
    if len(matches) != 1:
        raise PoolMathValidationError('Unexpected pool identity in Pool Math history')
    return matches[0]


class PoolMathClient:
    """Client for interacting with the Pool Math API."""

    def __init__(
        self,
        user_id: str,
        pool_id: str,
        name: str = DEFAULT_NAME,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        """Initialize the client.

        Args:
            user_id: Pool Math user ID
            pool_id: Pool Math pool ID
            name: Pool name for logging
            timeout: Request timeout in seconds
        """
        self._user_id = user_id
        self._pool_id = pool_id
        self._name = name
        self._timeout = timeout
        self._url = (
            f'https://api.poolmathapp.com/share/pool?userId={user_id}&poolId={pool_id}'
        )
        self._session: aiohttp.ClientSession | None = None
        self._failure_count = 0
        self._retry_at = 0.0
        LOG.debug('PoolMathClient initialized')

    async def _get_session(self) -> aiohttp.ClientSession:
        """Get or create aiohttp session."""
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self._timeout)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def close(self) -> None:
        """Close the client session."""
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    async def __aenter__(self) -> Self:
        """Async context manager entry."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        """Async context manager exit."""
        await self.close()

    @staticmethod
    async def _request_json(
        session: aiohttp.ClientSession, url: str, timeout: float
    ) -> dict[str, Any]:
        """Retrieve and validate a response without exposing private URLs."""
        try:
            async with session.get(
                url, timeout=aiohttp.ClientTimeout(total=timeout),
                allow_redirects=False,
            ) as response:
                if response.status == 429:
                    raise PoolMathRateLimitError(
                        response.status, _retry_after_seconds(response.headers.get('Retry-After'))
                    )
                if response.status in (401, 403):
                    raise PoolMathAccessError(response.status)
                if response.status == 404:
                    raise PoolMathNotFoundError(response.status)
                if 500 <= response.status < 600:
                    raise PoolMathServerError(response.status)
                if response.status != 200:
                    raise PoolMathHTTPError(response.status)
                data = await response.json()
        except TimeoutError:
            raise PoolMathTimeoutError('Pool Math request timed out') from None
        except (aiohttp.ContentTypeError, ValueError):
            raise PoolMathValidationError('Invalid Pool Math JSON response') from None
        except aiohttp.ClientError:
            raise PoolMathConnectionError('Pool Math network error') from None
        pool = parse_pool(data)
        if pool is None:
            raise PoolMathValidationError('Missing pool object')
        overview = pool.get('overview')
        if not isinstance(overview, dict):
            raise PoolMathValidationError('Missing pool overview')
        for key in set(KNOWN_SENSOR_KEYS) | {'temp', 'borate', 'tc'}:
            value = overview.get(key)
            if value is not None and (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise PoolMathValidationError('Invalid pool measurement')
        return data

    async def async_get_json(self, timeout: float | None = None) -> dict[str, Any]:
        """Fetch current pool data and verify its identity."""
        if time.monotonic() < self._retry_at:
            raise PoolMathBackoffError('Pool Math request deferred during cooldown')
        session = await self._get_session()
        try:
            data = await self._request_json(
                session, self._url, self._timeout if timeout is None else timeout
            )
        except (PoolMathConnectionError, PoolMathTimeoutError) as exc:
            if isinstance(exc, PoolMathHTTPError) and not isinstance(
                exc, (PoolMathRateLimitError, PoolMathServerError)
            ):
                raise
            self._failure_count = min(self._failure_count + 1, 7)
            base = min(3600.0, 60.0 * 2 ** (self._failure_count - 1))
            delay = min(3600.0, base * random.uniform(1.0, 1.2))
            if isinstance(exc, PoolMathRateLimitError) and exc.retry_after is not None:
                delay = max(delay, exc.retry_after)
            self._retry_at = time.monotonic() + delay
            raise

        pool = parse_pool(data)
        if pool is None or (
            pool.get('userId') != self._user_id or pool.get('id') != self._pool_id
        ):
            raise PoolMathValidationError('Unexpected pool identity')
        self._failure_count = 0
        self._retry_at = 0.0
        return data

    async def async_get_recent_history(self, share_code: str) -> dict[str, Any]:
        """Request the share document with its recent logs."""
        if not re.fullmatch(r'[a-zA-Z0-9-]+', share_code):
            raise PoolMathValidationError('Invalid Pool Math share code')

        url = f'https://api.poolmathapp.com/share/{share_code}.json?recentLogs=100'
        data = await self.async_fetch_data(url, timeout=self._timeout)
        select_history_pool(data, self._user_id, self._pool_id)
        return data

    @staticmethod
    async def async_fetch_data(
        url: str, timeout: float = DEFAULT_TIMEOUT
    ) -> dict[str, Any]:
        """Fetch discovery data with a temporary session."""
        async with aiohttp.ClientSession() as session:
            return await PoolMathClient._request_json(session, url, timeout)

    @staticmethod
    def share_code_from_url(share_url: str | None) -> str | None:
        """Extract the share code from a supported URL."""
        match = re.match(SHARE_URL_PATTERN, share_url.strip()) if share_url else None
        return match.group(1) if match else None

    @staticmethod
    async def fetch_ids_using_share_url(
        share_url: str, timeout: float = DEFAULT_TIMEOUT
    ) -> tuple[str | None, str | None]:
        """Extract user_id and pool_id from a Pool Math share URL.

        Args:
            share_url: Pool Math share URL from troublefreepool.com
            timeout: Request timeout in seconds

        Returns:
            Tuple of (user_id, pool_id) or (None, None) if extraction fails
        """
        share_code = PoolMathClient.share_code_from_url(share_url)
        if not share_code:
            LOG.debug('Invalid Pool Math share URL')
            return None, None

        # call JSON service to discover the user_id and pool_id
        url = f'https://api.poolmathapp.com/share/{share_code}.json'
        try:
            data = await PoolMathClient.async_fetch_data(url, timeout=timeout)

            if pool := parse_pool(data):
                user_id = pool.get('userId')
                pool_id = pool.get('id')
                if user_id and pool_id:
                    return user_id, pool_id

            LOG.debug("Pool Math response did not contain pool identity")
        except PoolMathError:
            raise
        return None, None

    @staticmethod
    def parse_attributes(json_data: dict[str, Any], measurement: str) -> dict[str, Any]:
        """Parse extra attributes returned from Pool Math for a measurement.

        Args:
            json_data: Pool Math API response data
            measurement: Measurement key

        Returns:
            Dictionary of parsed attributes
        """
        attributes: dict[str, Any] = {}
        if pool := parse_pool(json_data):
            overview = pool.get('overview')
            if overview and (timestamp := overview.get(f'{measurement}Ts')) is not None:
                attributes[ATTR_LAST_UPDATED] = timestamp

            if (target := pool.get(f'{measurement}Target')) is not None:
                attributes['target'] = target
                attributes[ATTR_TARGET_SOURCE] = 'tfp'

            if (target_min := pool.get(f'{measurement}Min')) is not None:
                attributes[ATTR_TARGET_MIN] = target_min

            if (target_max := pool.get(f'{measurement}Max')) is not None:
                attributes[ATTR_TARGET_MAX] = target_max

        return attributes

    async def process_log_entry_callbacks(
        self,
        poolmath_json: dict[str, Any],
        async_callback: Callable[
            [str, str | int | float | None, float, dict[str, Any], dict[str, Any]],
            Awaitable[None],
        ],
    ) -> str | int | float | None:
        """Call provided async callback once for each type of log entry.

        Args:
            poolmath_json: JSON response from Pool Math API
            async_callback: Callback function to process each measurement

        Returns:
            Timestamp of the most recent measurement or None
        """
        if not poolmath_json:
            return None

        pool = parse_pool(poolmath_json)
        if not pool:
            return None

        latest_timestamp: str | int | float | None = None
        latest_datetime: datetime | None = None
        overview = pool.get('overview')
        if not overview:
            return None

        for measurement in KNOWN_SENSOR_KEYS:
            value = overview.get(measurement)
            if value is None:
                continue

            # if a measurement can be disabled for tracking in PoolMath, skip adding
            # this sensor if the user has marked it to not be tracked
            if measurement in ONLY_INCLUDE_IF_TRACKED:
                track_key = ONLY_INCLUDE_IF_TRACKED.get(measurement)
                if track_key and not pool.get(track_key):
                    LOG.info(
                        'Ignoring measurement %s - tracking disabled in Pool Math',
                        measurement,
                    )
                    continue

            attr = PoolMathClient.parse_attributes(poolmath_json, measurement)

            # find the timestamp of the most recent measurement update
            timestamp = attr.get(ATTR_LAST_UPDATED)
            normalized_timestamp = measurement_datetime(timestamp)
            if normalized_timestamp and (
                latest_datetime is None or normalized_timestamp > latest_datetime
            ):
                latest_datetime = normalized_timestamp
                latest_timestamp = timestamp

            # update the sensor
            await async_callback(measurement, timestamp, value, attr, poolmath_json)

        return latest_timestamp

    @property
    def pool_id(self) -> str:
        """Return the pool ID."""
        return self._pool_id

    @property
    def user_id(self) -> str:
        """Return the user ID."""
        return self._user_id

    @property
    def name(self) -> str:
        """Return the pool name."""
        return self._name

    @property
    def url(self) -> str:
        """Return the API URL."""
        return self._url

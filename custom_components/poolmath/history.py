"""Synchronize recent chemistry logs independently of current pool polling."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
import math
from time import monotonic
from typing import Any, TypedDict

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store

from .client import (
    PoolMathClient,
    PoolMathRateLimitError,
    PoolMathValidationError,
    measurement_datetime,
    select_history_pool,
)
from .const import DOMAIN

LOG = logging.getLogger(__name__)

HISTORY_INTERVAL = timedelta(hours=1)
FIRST_SYNC_DELAY = timedelta(minutes=2)
CHEMISTRY_FIELDS = ('fc', 'cc', 'ph', 'ta', 'ch', 'cya', 'salt')
CHEMISTRY_TYPE = 'testlog'


class HistoryReading(TypedDict):
    """The persisted projection of one test log."""

    measured_at: str
    measurements: dict[str, int | float | None]


class HistoryArchive(TypedDict):
    """One pool's observations, indexed by record ID."""

    user_id: str
    pool_id: str
    records: dict[str, HistoryReading]


def parse_chemistry_history(
    payload: dict[str, Any], user_id: str, pool_id: str
) -> dict[str, HistoryReading]:
    """Validate a recent window and project its test logs onto verified fields."""
    window = select_history_pool(payload, user_id, pool_id).get('recentLogs')
    if not isinstance(window, list):
        raise PoolMathValidationError('Missing Pool Math recent history array')

    readings: dict[str, HistoryReading] = {}
    for record in window:
        if not isinstance(record, dict) or record.get('poolId') != pool_id:
            raise PoolMathValidationError('Invalid pool identity in a history record')
        record_id = record.get('id')
        record_type = record.get('type')
        if not isinstance(record_id, str) or not record_id.strip():
            raise PoolMathValidationError('Invalid Pool Math history record ID')
        if not isinstance(record_type, str) or not record_type.strip():
            raise PoolMathValidationError('Invalid Pool Math history record type')
        if record_type != CHEMISTRY_TYPE:
            if any(key in record for key in CHEMISTRY_FIELDS):
                raise PoolMathValidationError(
                    'Unexpected Pool Math chemistry record type'
                )
            continue
        # An explicitly deleted row is not a current observation. Keep any archived copy
        # while the share endpoint's deletion semantics are still being verified.
        if record.get('deleted') is True:
            continue

        # Public test-log and timeline implementations use logTimestamp for the
        # observation time. The separate _ts field is assigned by the server.
        logged_at = record.get('logTimestamp')
        measured = (
            measurement_datetime(logged_at) if isinstance(logged_at, str) else None
        )
        if measured is None:
            raise PoolMathValidationError('Invalid Pool Math logTimestamp')

        measurements = {}
        for key in CHEMISTRY_FIELDS:
            if key not in record:
                continue
            value = record[key]
            if value is not None and (
                type(value) not in (int, float) or not math.isfinite(value)
            ):
                raise PoolMathValidationError('Invalid Pool Math history measurement')
            measurements[key] = value

        reading = HistoryReading(
            measured_at=measured.isoformat(), measurements=measurements
        )
        if record_id in readings and readings[record_id] != reading:
            raise PoolMathValidationError('Conflicting Pool Math history records')
        readings[record_id] = reading

    return readings


def history_store(hass: HomeAssistant, entry_id: str) -> Store[HistoryArchive]:
    """Create private, versioned storage scoped to a config entry."""
    return Store(
        hass,
        1,
        f'{DOMAIN}.history.{entry_id}',
        private=True,
        atomic_writes=True,
        serialize_in_event_loop=False,
    )


class PoolMathHistorySync:
    """Keep an incremental local archive without affecting the main coordinator."""

    def __init__(
        self, client: PoolMathClient, share_code: str, store: Store[HistoryArchive]
    ) -> None:
        self._client = client
        self._share_code = share_code
        self._store = store
        self._syncing = False
        self._retry_at = 0.0

    async def async_sync(self) -> None:
        """Merge one recent window and leave absent records untouched."""
        if self._syncing or monotonic() < self._retry_at:
            return
        self._syncing = True
        try:
            user_id, pool_id = self._client.user_id, self._client.pool_id
            snapshot = await self._client.async_get_recent_history(self._share_code)
            window = parse_chemistry_history(snapshot, user_id, pool_id)
            if not window:
                return

            archive = await self._store.async_load()
            current = {}
            if archive is not None:
                if (archive['user_id'], archive['pool_id']) != (user_id, pool_id):
                    raise PoolMathValidationError(
                        'Unexpected stored Pool Math identity'
                    )
                current = archive['records']
            updated = {**current, **window}
            if updated != current:
                await self._async_save(
                    HistoryArchive(user_id=user_id, pool_id=pool_id, records=updated)
                )
        except PoolMathRateLimitError as exc:
            self._retry_at = monotonic() + (exc.retry_after or 0)
            LOG.warning('Pool Math history synchronization is rate limited')
        except Exception as exc:
            LOG.warning(
                'Pool Math history synchronization failed (%s)', type(exc).__name__
            )
        finally:
            self._syncing = False

    async def _async_save(self, archive: HistoryArchive) -> None:
        """Let an atomic write finish if unload cancels its sync task."""
        write = asyncio.create_task(self._store.async_save(archive))
        try:
            await asyncio.shield(write)
        except asyncio.CancelledError:
            await write
            raise

    @callback
    def async_schedule(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Run on a separate schedule after setup and cancel on unload."""

        @callback
        def run_sync(_now: datetime) -> None:
            entry.async_create_background_task(
                hass, self.async_sync(), 'Pool Math history synchronization'
            )

        @callback
        def start_sync(now: datetime) -> None:
            entry.async_on_unload(
                async_track_time_interval(
                    hass, run_sync, HISTORY_INTERVAL, cancel_on_shutdown=True
                )
            )
            run_sync(now)

        entry.async_on_unload(async_call_later(hass, FIRST_SYNC_DELAY, start_sync))

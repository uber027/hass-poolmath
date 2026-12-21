"""Regression tests for chemistry history using synthetic Pool Math records."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.poolmath.client import (
    PoolMathClient,
    PoolMathConnectionError,
    PoolMathRateLimitError,
    PoolMathValidationError,
)
from custom_components.poolmath.const import CONF_SHARE_CODE, DOMAIN
from custom_components.poolmath.history import (
    FIRST_SYNC_DELAY,
    HISTORY_INTERVAL,
    PoolMathHistorySync,
    history_store,
    parse_chemistry_history,
)

USER = 'fixture-user'
POOL = 'fixture-pool'
SHARE = 'fixture-share-code'


def chemistry_log(id_='reading-one', **overrides):
    """Build a synthetic chemistry record."""
    return {
        'id': id_,
        'poolId': POOL,
        'type': 'testlog',
        'logTimestamp': '2025-01-02T05:00:00-05:00',
        '_ts': 1735820000,
        'fc': 0,
        'cc': None,
        'ph': 7.4,
        **overrides,
    }


def share_document(*logs, user_id=USER, pool_id=POOL):
    """Build a share response with recentLogs beside the pool object."""
    return {
        'pools': [
            {
                'pool': {'id': pool_id, 'userId': user_id, 'overview': {}},
                'recentLogs': list(logs),
            }
        ]
    }


def test_parse_chemistry_history():
    """Normalize measurement time, preserve zero and null, and omit absent values."""
    chemistry = chemistry_log()
    payload = share_document(
        chemistry,
        chemistry.copy(),
        {'id': 'add-one', 'poolId': POOL, 'type': 'chemlog', 'amount': 1.5, 'unit': 2},
        {
            'id': 'maint-one',
            'poolId': POOL,
            'type': 'maintlog',
            'notes': 'Synthetic note',
        },
        chemistry_log('deleted-one', deleted=True),
    )
    assert parse_chemistry_history(payload, USER, POOL) == {
        'reading-one': {
            'measured_at': '2025-01-02T10:00:00+00:00',
            'measurements': {'fc': 0, 'cc': None, 'ph': 7.4},
        }
    }


def test_select_only_configured_pool():
    """Select a matching wrapper even if another pool precedes it."""
    payload = share_document(chemistry_log())
    payload['pools'].insert(0, share_document(pool_id='other')['pools'][0])
    assert set(parse_chemistry_history(payload, USER, POOL)) == {'reading-one'}


@pytest.mark.parametrize(
    'payload',
    [
        share_document(user_id='other-account'),
        share_document(pool_id='other-pool'),
        {'pools': [{'pool': {'id': POOL, 'userId': USER}}]},
        share_document(chemistry_log(poolId='other-pool')),
        share_document(chemistry_log(id_='')),
        share_document(chemistry_log(type='other-chemistry-type')),
        share_document(chemistry_log(logTimestamp='2025-01-02T05:00:00')),
        share_document(chemistry_log(logTimestamp=None)),
        share_document(chemistry_log(logTimestamp=1735820000)),
        share_document(chemistry_log(ph=True)),
        share_document(chemistry_log(ph=float('inf'))),
        share_document(chemistry_log(), chemistry_log(ph=7.6)),
        {'pools': share_document()['pools'] * 2},
    ],
)
def test_invalid_history_window(payload):
    """Reject ambiguous timestamps, identities, or records before merging anything."""
    with pytest.raises(PoolMathValidationError):
        parse_chemistry_history(payload, USER, POOL)


async def test_history_sync_is_idempotent_across_restart(hass):
    """Round-trip through Home Assistant storage and retain records outside the window."""
    client = PoolMathClient(USER, POOL)
    store = history_store(hass, 'fixture-entry')
    first = share_document(chemistry_log(), chemistry_log('reading-two', fc=1))
    next_window = share_document(
        chemistry_log('reading-two', fc=2), chemistry_log('reading-three')
    )
    with patch.object(
        client,
        'async_get_recent_history',
        side_effect=[first, next_window, next_window, share_document()],
    ):
        await PoolMathHistorySync(client, SHARE, store).async_sync()
        reopened = history_store(hass, 'fixture-entry')
        sync = PoolMathHistorySync(client, SHARE, reopened)
        with patch.object(reopened, 'async_save', wraps=reopened.async_save) as save:
            await sync.async_sync()
            await sync.async_sync()
            await sync.async_sync()
            assert save.await_count == 1

    archive = await history_store(hass, 'fixture-entry').async_load()
    assert set(archive['records']) == {'reading-one', 'reading-two', 'reading-three'}
    assert archive['records']['reading-two']['measurements']['fc'] == 2
    assert SHARE not in str(archive)
    await reopened.async_remove()
    assert await history_store(hass, 'fixture-entry').async_load() is None


async def test_history_failure_preserves_cache_and_redacts_logs(caplog):
    """A bad window and a network failure cannot mutate the archive."""
    client = PoolMathClient(USER, POOL)
    store = Mock(async_load=AsyncMock(), async_save=AsyncMock())
    sync = PoolMathHistorySync(client, SHARE, store)
    with patch.object(
        client,
        'async_get_recent_history',
        side_effect=[
            share_document(chemistry_log(), chemistry_log('bad', logTimestamp=None)),
            PoolMathConnectionError(f'Private URL with {SHARE}'),
        ],
    ):
        await sync.async_sync()
        await sync.async_sync()
    store.async_save.assert_not_awaited()
    assert SHARE not in caplog.text


async def test_unload_during_save_finishes_atomic_archive_write():
    """Cancellation does not leave a write running after the sync exits."""
    client = PoolMathClient(USER, POOL)
    writing, finish = asyncio.Event(), asyncio.Event()

    async def save_archive(archive):
        writing.set()
        await finish.wait()

    store = Mock(
        async_load=AsyncMock(return_value=None),
        async_save=AsyncMock(side_effect=save_archive),
    )
    sync = PoolMathHistorySync(client, SHARE, store)
    with patch.object(
        client, 'async_get_recent_history', return_value=share_document(chemistry_log())
    ) as fetch:
        task = asyncio.create_task(sync.async_sync())
        await asyncio.wait_for(writing.wait(), timeout=1)
        await sync.async_sync()
        fetch.assert_awaited_once()
        task.cancel()
        await asyncio.sleep(0)
        assert not task.done()
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=1)


async def test_history_does_not_overwrite_archive_for_other_pool():
    """Reusing an entry with a mismatched cache cannot cross pool boundaries."""
    client = PoolMathClient(USER, POOL)
    store = Mock(
        async_load=AsyncMock(
            return_value={'user_id': USER, 'pool_id': 'other-pool', 'records': {}}
        ),
        async_save=AsyncMock(),
    )
    with patch.object(
        client, 'async_get_recent_history', return_value=share_document(chemistry_log())
    ):
        await PoolMathHistorySync(client, SHARE, store).async_sync()
    store.async_save.assert_not_awaited()


async def test_history_rate_limit_has_independent_cooldown():
    """Honor the history Retry-After without touching the current pool client state."""
    client = PoolMathClient(USER, POOL)
    store = Mock(async_load=AsyncMock(return_value=None), async_save=AsyncMock())
    sync = PoolMathHistorySync(client, SHARE, store)
    with (
        patch('custom_components.poolmath.history.monotonic', return_value=0) as clock,
        patch.object(
            client,
            'async_get_recent_history',
            side_effect=[
                PoolMathRateLimitError(429, 7200),
                share_document(chemistry_log()),
            ],
        ) as fetch,
    ):
        await sync.async_sync()
        clock.return_value = 3600
        await sync.async_sync()
        assert fetch.await_count == 1
        clock.return_value = 7200
        await sync.async_sync()
        assert fetch.await_count == 2
    store.async_save.assert_awaited_once()


@pytest.mark.usefixtures('enable_custom_integrations')
@pytest.mark.parametrize('has_share_code', [True, False])
async def test_setup_keeps_history_separate_from_current_polling(
    hass, has_share_code, mock_pool_data
):
    """History starts on its own timer, and unload cancels the timer."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            'name': 'Fixture pool',
            'user_id': 'test-user-id',
            'pool_id': 'test-pool-id',
        },
        options={CONF_SHARE_CODE: SHARE} if has_share_code else {},
    )
    entry.add_to_hass(hass)
    unsubscribe = Mock()
    cancel_first = Mock()
    with (
        patch.object(PoolMathClient, 'async_get_json', return_value=mock_pool_data),
        patch.object(
            PoolMathClient,
            'async_get_recent_history',
            side_effect=PoolMathConnectionError('fixture'),
        ) as history,
        patch(
            'custom_components.poolmath.history.async_call_later',
            return_value=cancel_first,
        ) as initial,
        patch(
            'custom_components.poolmath.history.async_track_time_interval',
            return_value=unsubscribe,
        ) as track,
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        history.assert_not_awaited()
        track.assert_not_called()
        if has_share_code:
            initial.assert_called_once()
            _, delay, timer = initial.call_args.args
            assert delay == FIRST_SYNC_DELAY
            timer(datetime.now(UTC))
            assert track.call_count == 1
            assert track.call_args.args[2] == HISTORY_INTERVAL
        else:
            initial.assert_not_called()
        coordinator = hass.data[DOMAIN][entry.entry_id]['coordinator']
        await coordinator.async_refresh()
        assert coordinator.last_update_success
        assert coordinator.data.json == mock_pool_data
        assert history.await_count == int(has_share_code)
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert unsubscribe.call_count == int(has_share_code)
        assert cancel_first.call_count == int(has_share_code)

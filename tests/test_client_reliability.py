"""Synthetic API reliability tests; no live network access."""
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.poolmath import client


class ClientReliabilityTests(IsolatedAsyncioTestCase):
    async def test_http_classification(self):
        for status, expected in (
            (401, client.PoolMathAccessError),
            (403, client.PoolMathAccessError),
            (404, client.PoolMathNotFoundError),
            (429, client.PoolMathRateLimitError),
            (500, client.PoolMathServerError),
            (503, client.PoolMathServerError),
            (302, client.PoolMathHTTPError),
        ):
            with self.subTest(status=status):
                session = MagicMock()
                response = session.get.return_value.__aenter__.return_value
                response.status = status
                response.headers = {"Retry-After": "120"}
                with self.assertRaises(expected) as caught:
                    await client.PoolMathClient._request_json(
                        session, "https://example.invalid/private", 10
                    )
                self.assertEqual(caught.exception.status, status)
                self.assertNotIn("private", str(caught.exception))
                if status == 429:
                    self.assertEqual(caught.exception.retry_after, 120)

    def test_retry_after(self):
        self.assertEqual(client._retry_after_seconds("120"), 120)
        self.assertEqual(client._retry_after_seconds("0"), 0)
        self.assertIsNone(client._retry_after_seconds(None))
        self.assertIsNone(client._retry_after_seconds("invalid"))
        self.assertEqual(
            client._retry_after_seconds("Wed, 21 Oct 2015 07:28:00 GMT"), 0
        )

    async def test_cooldown_and_recovery(self):
        api = client.PoolMathClient("synthetic-user", "synthetic-pool")
        valid = {"pools": [{"pool": {
            "userId": "synthetic-user", "id": "synthetic-pool",
            "overview": {"fc": 5},
        }}]}
        with (
            patch.object(api, "_get_session", new_callable=AsyncMock),
            patch.object(api, "_request_json", new_callable=AsyncMock) as request,
            patch.object(client.time, "monotonic", return_value=100) as clock,
            patch.object(client.random, "uniform", return_value=1.0),
        ):
            request.side_effect = client.PoolMathRateLimitError(429, 180)
            with self.assertRaises(client.PoolMathRateLimitError):
                await api.async_get_json()
            self.assertEqual(api._retry_at, 280)
            with self.assertRaises(client.PoolMathBackoffError):
                await api.async_get_json()
            self.assertEqual(request.await_count, 1)
            clock.return_value = 280
            request.side_effect = client.PoolMathServerError(503)
            with self.assertRaises(client.PoolMathServerError):
                await api.async_get_json()
            self.assertEqual(api._retry_at, 400)
            clock.return_value = 400
            request.side_effect = None
            request.return_value = valid
            self.assertEqual(await api.async_get_json(), valid)
            self.assertEqual(api._failure_count, 0)
            self.assertEqual(api._retry_at, 0)

    async def test_invalid_identity(self):
        api = client.PoolMathClient("synthetic-user", "synthetic-pool")
        with (
            patch.object(api, "_get_session", new_callable=AsyncMock),
            patch.object(api, "_request_json", new_callable=AsyncMock) as request,
        ):
            request.return_value = {"pools": [{"pool": {
                "userId": "other", "id": "synthetic-pool", "overview": {},
            }}]}
            with self.assertRaises(client.PoolMathValidationError):
                await api.async_get_json()

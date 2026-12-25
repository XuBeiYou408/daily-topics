"""AIHotClient 单元测试：gzip/deflate、ETag 304、限频熔断与分页。"""

from __future__ import annotations

import gzip
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
import zlib

from daily_topics.client import (
    AIHotClient,
    AIHotClientError,
    AIHotRateLimitBlockedError,
    RequestBudgetExceededError,
)
from daily_topics.config import ApiConfig


class _FakeResponse:
    def __init__(self, body: bytes, headers: dict[str, str] | None = None) -> None:
        self._body = body
        self.headers = headers or {}

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args) -> None:
        return None


class TestAIHotClient(unittest.TestCase):
    def _make_config(self, cache_path: str, max_requests: int = 10) -> ApiConfig:
        return ApiConfig(
            base_url="https://aihot.news",
            timeout_seconds=10,
            max_requests_per_run=max_requests,
            max_story_fetches=5,
            max_7d_pages=2,
            cache_path=cache_path,
        )

    def test_gzip_and_etag_304_cache_hit(self) -> None:
        payload = {"schemaVersion": 1, "count": 1, "items": [{"rank": 1, "id": "a1", "title": "测试热点", "source": {"name": "X"}, "links": {"aihot": "https://aihot.news/items/a1", "original": "https://x.com/1"}, "sourceCount": 3, "signalCount": 5, "participantCount": 16, "sourceNames": ["X"], "latestAt": "2026-12-24T00:00:00Z"}]}
        gz = gzip.compress(json.dumps(payload).encode("utf-8"))
        seen_headers: list[dict[str, str]] = []

        def fake_opener(req, timeout=10):
            headers = {k.lower(): v for k, v in req.header_items()}
            seen_headers.append(headers)
            if len(seen_headers) == 1:
                return _FakeResponse(gz, {"Content-Encoding": "gzip", "ETag": 'W/"v1"'})
            raise HTTPError(req.full_url, 304, "Not Modified", {}, BytesIO(b""))

        with tempfile.TemporaryDirectory() as td:
            cache_file = str(Path(td) / "etag.json")
            client = AIHotClient(self._make_config(cache_file), opener=fake_opener, sleep_fn=lambda _: None)
            topics1 = client.get_hot_topics()
            topics2 = client.get_hot_topics()
            client.close()

            self.assertEqual(len(topics1), 1)
            self.assertEqual(topics1[0].title, "测试热点")
            self.assertEqual(len(topics2), 1)
            self.assertEqual(client.cache_hits, 1)
            self.assertIn("gzip", seen_headers[0]["accept-encoding"])
            self.assertEqual(seen_headers[1].get("if-none-match"), 'W/"v1"')

    def test_deflate_and_retry_after_429(self) -> None:
        payload = {"schemaVersion": 1, "items": [], "page": {"hasMore": False}}
        deflated = zlib.compress(json.dumps(payload).encode("utf-8"))
        sleeps: list[float] = []
        calls = 0

        def fake_opener(req, timeout=10):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "4"}, BytesIO(b""))
            return _FakeResponse(deflated, {"Content-Encoding": "deflate"})

        client = AIHotClient(
            self._make_config("", max_requests=5),
            opener=fake_opener,
            sleep_fn=sleeps.append,
            enable_cache=False,
        )
        items = client.get_selected_items("24h")
        self.assertEqual(items, [])
        self.assertEqual(sleeps, [4.0])
        self.assertEqual(calls, 2)

    def test_566_rate_limit_blocks_immediately_without_retry(self) -> None:
        calls = 0

        def fake_opener(req, timeout=10):
            nonlocal calls
            calls += 1
            raise HTTPError(req.full_url, 566, "Blocked", {}, BytesIO(b""))

        client = AIHotClient(
            self._make_config("", max_requests=5),
            opener=fake_opener,
            sleep_fn=lambda _: None,
            enable_cache=False,
        )
        with self.assertRaises(AIHotRateLimitBlockedError):
            client.get_hot_topics()
        self.assertEqual(calls, 1)

    def test_406_and_budget_guard(self) -> None:
        def fake_406(req, timeout=10):
            raise HTTPError(req.full_url, 406, "Not Acceptable", {}, BytesIO(b""))

        client_406 = AIHotClient(
            self._make_config("", max_requests=5),
            opener=fake_406,
            enable_cache=False,
        )
        with self.assertRaises(AIHotClientError):
            client_406.get_hot_topics()

        client_budget = AIHotClient(
            self._make_config("", max_requests=1),
            opener=lambda req, timeout=10: _FakeResponse(b'{"items": []}'),
            enable_cache=False,
        )
        client_budget.get_hot_topics()
        with self.assertRaises(RequestBudgetExceededError):
            client_budget.get_hot_topics()


if __name__ == "__main__":
    unittest.main()
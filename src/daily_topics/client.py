"""AIHOT Public API v1 匿名只读客户端（强制压缩、ETag 缓存、限频退避与预算熔断）。"""

from __future__ import annotations

from collections.abc import Callable
import gzip
import json
import logging
import os
from pathlib import Path
import time
from typing import Any, Literal
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import zlib

from daily_topics.config import ApiConfig
from daily_topics.models import HotTopic, RawItem, StoryDetail, WeeklyReport

logger = logging.getLogger(__name__)


class AIHotClientError(RuntimeError):
    """AIHOT 接口调用失败基类。"""


class RequestBudgetExceededError(AIHotClientError):
    """超过单次运行的 HTTP 请求配额上限。"""


class AIHotRateLimitBlockedError(AIHotClientError):
    """触发 AIHOT 小时级限频封禁 (566/567)，禁止重试。"""


class _EtagCache:
    """本地 ETag + JSON 响应缓存（仅加速条件请求与 304 复用）。"""

    def __init__(self, path: str | Path | None) -> None:
        self._path = Path(path) if path else None
        self._entries: dict[str, dict[str, Any]] = {}
        self._dirty = False
        if self._path and self._path.is_file():
            try:
                loaded = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._entries = loaded
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("读取本地 ETag 缓存失败，将忽略旧缓存: %s", exc)

    def get_etag(self, url: str) -> str | None:
        entry = self._entries.get(url)
        if isinstance(entry, dict) and isinstance(entry.get("etag"), str):
            return entry["etag"]
        return None

    def get_payload(self, url: str) -> dict[str, Any] | None:
        entry = self._entries.get(url)
        if isinstance(entry, dict) and isinstance(entry.get("payload"), dict):
            return entry["payload"]
        return None

    def put(self, url: str, etag: str, payload: dict[str, Any]) -> None:
        self._entries[url] = {
            "etag": etag,
            "updated_at": int(time.time()),
            "payload": payload,
        }
        self._dirty = True

    def flush(self) -> None:
        if not self._dirty or self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp_path = self._path.with_suffix(".json.tmp")
            tmp_path.write_text(
                json.dumps(self._entries, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(tmp_path, self._path)
            self._dirty = False
        except OSError as exc:
            logger.warning("写入本地 ETag 缓存失败（非致命）: %s", exc)


def _decompress_body(raw: bytes, encoding: str | None) -> bytes:
    enc = (encoding or "").lower().strip()
    if "gzip" in enc:
        return gzip.decompress(raw)
    if "deflate" in enc:
        try:
            return zlib.decompress(raw)
        except zlib.error:
            return zlib.decompress(raw, -zlib.MAX_WBITS)
    return raw


def _parse_retry_after(header_value: str | None, default_seconds: float = 3.0) -> float:
    if not header_value:
        return default_seconds
    try:
        seconds = float(header_value.strip())
    except ValueError:
        return default_seconds
    return max(0.5, min(seconds, 30.0))


class AIHotClient:
    """AIHOT v1 结构化 JSON 客户端。"""

    def __init__(
        self,
        config: ApiConfig,
        *,
        opener: Callable[..., Any] = urlopen,
        sleep_fn: Callable[[float], None] = time.sleep,
        enable_cache: bool = True,
    ) -> None:
        self._config = config
        self._opener = opener
        self._sleep = sleep_fn
        self._cache = _EtagCache(config.cache_path if enable_cache else None)
        self.request_count = 0
        self.cache_hits = 0

        actor_id = os.environ.get("AIHOT_ACTOR_ID", "").strip()
        self._user_agent = f"aihot-api/2.0.0 aihot-actor/{actor_id}" if actor_id else "aihot-api/2.0.0"

    def close(self) -> None:
        """刷盘本地 ETag 缓存。"""
        self._cache.flush()

    def _request_json(self, path: str, params: dict[str, str | int] | None = None) -> dict[str, Any]:
        query = urlencode(params) if params else ""
        url = f"{self._config.base_url}{path}"
        if query:
            url = f"{url}?{query}"

        max_attempts = 3
        last_error: Exception | None = None

        for attempt in range(1, max_attempts + 1):
            if self.request_count >= self._config.max_requests_per_run:
                raise RequestBudgetExceededError(
                    f"单次运行已达到请求预算上限 ({self._config.max_requests_per_run})，已熔断防止触碰上游限频"
                )

            headers = {
                "Accept": "application/json",
                "Accept-Encoding": "gzip, deflate",
                "User-Agent": self._user_agent,
            }
            cached_etag = self._cache.get_etag(url)
            if cached_etag:
                headers["If-None-Match"] = cached_etag

            req = Request(url, headers=headers, method="GET")
            self.request_count += 1

            try:
                with self._opener(req, timeout=self._config.timeout_seconds) as resp:
                    raw = resp.read()
                    body = _decompress_body(raw, resp.headers.get("Content-Encoding"))
                    payload = json.loads(body.decode("utf-8"))
                    if not isinstance(payload, dict):
                        raise AIHotClientError(f"AIHOT 返回非对象 JSON ({path})")
                    etag = resp.headers.get("ETag")
                    if etag:
                        self._cache.put(url, etag, payload)
                    return payload
            except HTTPError as exc:
                status = exc.code
                retry_after_header = exc.headers.get("Retry-After") if exc.headers else None
                exc.close()
                if status == 304:
                    cached = self._cache.get_payload(url)
                    if cached is not None:
                        self.cache_hits += 1
                        logger.info("AIHOT 命中 ETag 304 缓存: %s", path)
                        return cached
                    raise AIHotClientError(f"收到 304 但本地无对应缓存体: {path}") from exc

                if status == 406:
                    raise AIHotClientError(
                        "上游返回 406 compression_required：请求缺少 Accept-Encoding: gzip/deflate"
                    ) from exc

                if status in (566, 567):
                    raise AIHotRateLimitBlockedError(
                        f"上游返回 {status}：当前 IP 已触发 AIHOT 每小时 150 次限频封禁，已立即中止"
                    ) from exc

                if status in (429, 503) and attempt < max_attempts:
                    wait_sec = _parse_retry_after(retry_after_header)
                    logger.warning("上游返回 %s，按 Retry-After 等待 %.1fs 后重试 (%s)", status, wait_sec, path)
                    self._sleep(wait_sec)
                    last_error = exc
                    continue

                if 500 <= status < 600 and attempt < 2:
                    logger.warning("上游返回 %s，2s 后重试一次 (%s)", status, path)
                    self._sleep(2.0)
                    last_error = exc
                    continue

                raise AIHotClientError(f"AIHOT 请求失败 HTTP {status}: {path}") from exc
            except (URLError, TimeoutError, OSError, zlib.error, json.JSONDecodeError) as exc:
                last_error = exc
                if attempt < 2:
                    logger.warning("请求异常 (%s)，2s 后重试一次: %s", path, exc)
                    self._sleep(2.0)
                    continue
                raise AIHotClientError(f"AIHOT 请求网络或解析异常 ({path}): {exc}") from exc

        raise AIHotClientError(f"AIHOT 请求多次重试后仍失败 ({path}): {last_error}")

    def get_hot_topics(self) -> list[HotTopic]:
        """获取当前 48 小时热点榜 Top 10。"""
        data = self._request_json("/api/v1/hot-topics")
        raw_items = data.get("items", [])
        if not isinstance(raw_items, list):
            return []
        return [HotTopic.from_dict(x) for x in raw_items if isinstance(x, dict)]

    def get_story(self, public_id: str) -> StoryDetail:
        """获取单个多信源事件的完整时间线与 AI 综述。"""
        clean_id = public_id.strip()
        if not clean_id:
            raise AIHotClientError("story publicId 不能为空")
        data = self._request_json(f"/api/v1/stories/{clean_id}")
        story_obj = data.get("story")
        if not isinstance(story_obj, dict):
            raise AIHotClientError(f"事件详情响应缺少 story 字段: {clean_id}")
        return StoryDetail.from_dict(story_obj)

    def get_selected_items(
        self,
        window: Literal["24h", "7d"],
        *,
        max_pages: int = 1,
        limit: int = 100,
    ) -> list[RawItem]:
        """按窗口分页获取编辑精选资讯。"""
        collected: list[RawItem] = []
        seen_ids: set[str] = set()
        cursor: str | None = None

        for _ in range(max_pages):
            params: dict[str, str | int] = {
                "mode": "selected",
                "window": window,
                "limit": max(1, min(limit, 100)),
            }
            if cursor:
                params["cursor"] = cursor

            data = self._request_json("/api/v1/items", params=params)
            raw_items = data.get("items", [])
            if not isinstance(raw_items, list):
                break

            for raw in raw_items:
                if not isinstance(raw, dict):
                    continue
                item = RawItem.from_dict(raw)
                if item.id and item.id not in seen_ids:
                    seen_ids.add(item.id)
                    collected.append(item)

            page = data.get("page") if isinstance(data.get("page"), dict) else {}
            if not page.get("hasMore"):
                break
            next_cursor = page.get("nextCursor")
            if not isinstance(next_cursor, str) or not next_cursor.strip():
                break
            cursor = next_cursor.strip()

        return collected

    def get_latest_weekly(self) -> WeeklyReport:
        """获取 AIHOT 最新一期结构化官方周报。"""
        data = self._request_json("/api/v1/weeklies/latest")
        report_obj = data.get("report")
        if not isinstance(report_obj, dict):
            raise AIHotClientError("周报响应缺少 report 字段")
        return WeeklyReport.from_dict(report_obj)
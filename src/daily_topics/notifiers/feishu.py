"""飞书群自定义机器人 Webhook 推送器（支持 HMAC-SHA256 签名校验与脱敏日志）。"""

from __future__ import annotations

import base64
from collections.abc import Callable
import hashlib
import hmac
import json
import logging
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)


class FeishuNotifyError(RuntimeError):
    """飞书 Webhook 推送失败时抛出。"""


def mask_webhook_url(url: str) -> str:
    """对 Webhook URL 进行脱敏掩码，禁止在日志中输出完整密钥路径。"""
    parsed = urlparse(url.strip())
    tail = url.strip()[-4:] if len(url.strip()) >= 4 else "****"
    host = parsed.netloc or "unknown-host"
    return f"{parsed.scheme or 'https'}://{host}/...****{tail}"


def generate_feishu_sign(timestamp: str, secret: str) -> str:
    """按飞书自定义机器人官方规范计算 HMAC-SHA256 + Base64 签名。

    注意：飞书规范以 `f"{timestamp}\\n{secret}"` 作为 HMAC 密钥，对空字节串摘要。
    """
    key = f"{timestamp}\n{secret}".encode("utf-8")
    digest = hmac.new(key, b"", digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


class FeishuWebhookNotifier:
    """飞书自定义机器人 Webhook 客户端。"""

    def __init__(
        self,
        webhook_url: str,
        *,
        secret: str | None = None,
        timeout_seconds: int = 15,
        opener: Callable[..., Any] = urlopen,
        time_fn: Callable[[], float] = time.time,
    ) -> None:
        cleaned = webhook_url.strip()
        parsed = urlparse(cleaned)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise FeishuNotifyError("FEISHU_WEBHOOK_URL 格式非法，必须为合法 HTTP(S) URL")
        self._webhook_url = cleaned
        self._secret = (secret or "").strip() or None
        self._timeout = timeout_seconds
        self._opener = opener
        self._time_fn = time_fn

    def send_card(self, card_payload: dict[str, Any]) -> dict[str, Any]:
        """发送飞书交互式卡片并校验响应业务状态码。"""
        body = dict(card_payload)
        if self._secret:
            ts = str(int(self._time_fn()))
            body["timestamp"] = ts
            body["sign"] = generate_feishu_sign(ts, self._secret)

        encoded = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = Request(
            self._webhook_url,
            data=encoded,
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        masked = mask_webhook_url(self._webhook_url)

        try:
            with self._opener(req, timeout=self._timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            raise FeishuNotifyError(f"飞书推送 HTTP 失败 ({masked}): status={exc.code}") from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise FeishuNotifyError(f"飞书推送网络异常 ({masked}): {exc}") from exc

        try:
            result = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise FeishuNotifyError(f"飞书返回非 JSON 响应 ({masked})") from exc

        code = result.get("code")
        status_code = result.get("StatusCode")
        ok = (code == 0) or (code is None and status_code == 0)
        if not ok:
            msg = result.get("msg") or result.get("StatusMessage") or "未知业务错误"
            raise FeishuNotifyError(
                f"飞书 Webhook 返回业务错误 ({masked}): code={code if code is not None else status_code}, msg={msg}"
            )

        logger.info("飞书卡片推送成功 (%s), payload_bytes=%d", masked, len(encoded))
        return result

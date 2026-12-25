"""飞书 Webhook 签名校验、业务状态码处理与凭据脱敏单元测试。"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import unittest

from daily_topics.notifiers.feishu import (
    FeishuNotifyError,
    FeishuWebhookNotifier,
    generate_feishu_sign,
    mask_webhook_url,
)


class _FakeHttpResp:
    def __init__(self, payload: dict) -> None:
        self._bytes = json.dumps(payload).encode("utf-8")

    def read(self) -> bytes:
        return self._bytes

    def __enter__(self) -> _FakeHttpResp:
        return self

    def __exit__(self, *args) -> None:
        return None


class TestFeishuNotifier(unittest.TestCase):
    def test_sign_matches_official_feishu_spec(self) -> None:
        ts = "1700000000"
        secret = "my-top-secret"
        expected = base64.b64encode(
            hmac.new(f"{ts}\n{secret}".encode("utf-8"), b"", digestmod=hashlib.sha256).digest()
        ).decode("utf-8")
        self.assertEqual(generate_feishu_sign(ts, secret), expected)

    def test_mask_webhook_hides_token(self) -> None:
        url = "https://open.feishu.cn/open-apis/bot/v2/hook/99999999-secret-token-1234"
        masked = mask_webhook_url(url)
        self.assertNotIn("secret-token", masked)
        self.assertIn("open.feishu.cn", masked)
        self.assertTrue(masked.endswith("1234"))

    def test_send_card_attaches_sign_and_checks_business_error_code(self) -> None:
        sent_bodies: list[dict] = []

        def ok_opener(req, timeout=15):
            sent_bodies.append(json.loads(req.data.decode("utf-8")))
            return _FakeHttpResp({"code": 0, "msg": "success"})

        notifier = FeishuWebhookNotifier(
            "https://open.feishu.cn/open-apis/bot/v2/hook/abc-secret-9988",
            secret="sec-key",
            opener=ok_opener,
            time_fn=lambda: 1700000123.0,
        )
        res = notifier.send_card({"msg_type": "interactive", "card": {}})
        self.assertEqual(res["code"], 0)
        self.assertEqual(sent_bodies[0]["timestamp"], "1700000123")
        self.assertEqual(sent_bodies[0]["sign"], generate_feishu_sign("1700000123", "sec-key"))

        err_notifier = FeishuWebhookNotifier(
            "https://open.feishu.cn/open-apis/bot/v2/hook/abc-secret-9988",
            opener=lambda req, timeout=15: _FakeHttpResp({"code": 19021, "msg": "sign match fail"}),
        )
        with self.assertRaises(FeishuNotifyError) as ctx:
            err_notifier.send_card({"msg_type": "interactive", "card": {}})
        self.assertIn("19021", str(ctx.exception))
        self.assertNotIn("abc-secret", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
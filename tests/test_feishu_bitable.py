"""飞书多维表格（Bitable）写入、multipart 附件上传与字段别名适配单元测试。"""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from daily_topics.config import FeishuBitableConfig
from daily_topics.feishu_schema import TopicTableRow
from daily_topics.notifiers.feishu_bitable import (
    FeishuBitableClient,
    FeishuBitableError,
    _date_str_to_epoch_ms,
)


class _FakeResp:
    def __init__(self, payload: dict) -> None:
        self._data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self) -> bytes:
        return self._data

    def __enter__(self) -> _FakeResp:
        return self

    def __exit__(self, *args) -> None:
        return None


class TestFeishuBitableClient(unittest.TestCase):
    def _bt_cfg(self) -> FeishuBitableConfig:
        return FeishuBitableConfig(
            topic_field="主题/热点",
            date_field="填报日期",  # 故意测试与真实表 "填表日期" 一字之差的自动别名兼容
            category_field="内容分类",
            format_field="内容形式",
            reference_field="参考资料",
            remark_field="备注",
            attachment_field="预览报告",
            upload_formats=("html", "md"),
        )

    def test_sync_uploads_attachments_and_maps_fields_with_date_alias(self) -> None:
        captured: list[tuple[str, str, bytes]] = []

        def fake_opener(req, timeout=20):
            url = req.full_url
            raw = req.data or b""
            captured.append((req.get_method(), url, raw))

            if url.endswith("/tenant_access_token/internal"):
                return _FakeResp({"code": 0, "tenant_access_token": "t-mock-token", "expire": 7200})
            if url.endswith("/fields"):
                return _FakeResp(
                    {
                        "code": 0,
                        "data": {
                            "items": [
                                {"field_name": "主题/热点", "type": 1, "ui_type": "Text"},
                                {"field_name": "填表日期", "type": 5, "ui_type": "DateTime"},
                                {
                                    "field_name": "内容分类",
                                    "type": 3,
                                    "ui_type": "SingleSelect",
                                    "property": {"options": [{"name": "评测体验"}, {"name": "观点评论"}]},
                                },
                                {
                                    "field_name": "内容形式",
                                    "type": 4,
                                    "ui_type": "MultiSelect",
                                    "property": {"options": [{"name": "图文"}, {"name": "视频"}]},
                                },
                                {"field_name": "参考资料", "type": 15, "ui_type": "Url"},
                                {"field_name": "备注", "type": 1, "ui_type": "Text"},
                                {"field_name": "预览报告", "type": 17, "ui_type": "Attachment"},
                            ]
                        },
                    }
                )
            if "/records?" in url and req.get_method() == "GET":
                return _FakeResp({"code": 0, "data": {"has_more": False, "items": []}})
            if url.endswith("/medias/upload_all"):
                idx = sum(1 for _, u, _ in captured if u.endswith("/medias/upload_all"))
                return _FakeResp({"code": 0, "data": {"file_token": f"ft_{idx}"}})
            if url.endswith("/records/batch_create"):
                return _FakeResp({"code": 0, "data": {"records": [{"record_id": "rec_001"}]}})
            raise AssertionError(f"Unexpected URL: {url}")

        with tempfile.TemporaryDirectory() as td:
            html_file = Path(td) / "r.html"
            md_file = Path(td) / "r.md"
            html_file.write_text("<html><body>demo</body></html>", encoding="utf-8")
            md_file.write_text("# 标题\n正文", encoding="utf-8")

            client = FeishuBitableClient("cli_test", "sec_never_leak", opener=fake_opener)
            row = TopicTableRow(
                row_key="radar:2026/12/24:k1",
                topic="【爆品】月之暗面发布 Kimi K3.2 Flash",
                fill_date="2026/12/24",
                category="评测体验",
                formats=("图文", "视频"),
                reference_url="https://www.kimi.com/blog/kimi-k3-2-flash",
                remark="核心摘要",
                attachment_name="2026-12-24_爆品预警.html",
            )
            res = client.sync_rows_with_attachments(
                app_token="appTok123",
                table_id="tblXYZ",
                rows=[row],
                attachment_files=[("2026-12-24_爆品预警.html", html_file), ("2026-12-24_爆品预警.md", md_file)],
                bitable_config=self._bt_cfg(),
                timezone_name="Asia/Shanghai",
            )

            self.assertEqual(res.resolved_date_field, "填表日期")
            self.assertEqual(res.record_ids, ("rec_001",))
            self.assertEqual(len(res.uploaded_files), 2)

            # 校验 multipart 中正确包含 parent_type=bitable_file 和 parent_node=appTok123
            upload_bodies = [body for _, url, body in captured if url.endswith("/medias/upload_all")]
            self.assertEqual(len(upload_bodies), 2)
            self.assertIn(b'name="parent_type"\r\n\r\nbitable_file', upload_bodies[0])
            self.assertIn(b'name="parent_node"\r\n\r\nappTok123', upload_bodies[0])

            # 校验 batch_create 请求体字段类型精准符合飞书规范
            create_body = [body for _, url, body in captured if url.endswith("/records/batch_create")][0]
            payload = json.loads(create_body.decode("utf-8"))
            fields = payload["records"][0]["fields"]
            self.assertEqual(fields["主题/热点"], "【爆品】月之暗面发布 Kimi K3.2 Flash")
            self.assertEqual(fields["填表日期"], _date_str_to_epoch_ms("2026/12/24", "Asia/Shanghai"))
            self.assertEqual(fields["内容分类"], "评测体验")
            self.assertEqual(fields["内容形式"], ["图文", "视频"])
            self.assertEqual(fields["参考资料"], {"link": "https://www.kimi.com/blog/kimi-k3-2-flash", "text": "查看原文出处"})
            self.assertEqual(fields["预览报告"], [{"file_token": "ft_1"}, {"file_token": "ft_2"}])

    def test_permission_error_gives_clear_hint_without_leaking_secret(self) -> None:
        def err_opener(req, timeout=20):
            if req.full_url.endswith("/tenant_access_token/internal"):
                return _FakeResp({"code": 0, "tenant_access_token": "t-ok", "expire": 7200})
            return _FakeResp({"code": 99991672, "msg": "Access denied"})

        client = FeishuBitableClient("cli_test", "super_secret_should_not_appear", opener=err_opener)
        with self.assertRaises(FeishuBitableError) as ctx:
            client.list_fields("appTok", "tbl1")
        err_text = str(ctx.exception)
        self.assertIn("bitable:app", err_text)
        self.assertNotIn("super_secret_should_not_appear", err_text)

    def test_reuses_empty_rows_first_then_appends_overflow(self) -> None:
        update_payloads: list[dict] = []
        create_payloads: list[dict] = []

        def fake_opener(req, timeout=20):
            url = req.full_url
            if url.endswith("/tenant_access_token/internal"):
                return _FakeResp({"code": 0, "tenant_access_token": "t-ok", "expire": 7200})
            if url.endswith("/fields"):
                return _FakeResp(
                    {
                        "code": 0,
                        "data": {
                            "items": [
                                {"field_name": "主题/热点", "type": 1, "ui_type": "Text"},
                                {"field_name": "创建时间", "type": 1001, "ui_type": "CreatedTime"},
                            ]
                        },
                    }
                )
            if "/records?" in url and req.get_method() == "GET":
                return _FakeResp(
                    {
                        "code": 0,
                        "data": {
                            "has_more": False,
                            "items": [
                                {"record_id": "rec_existing", "fields": {"主题/热点": "人工已填选题", "创建时间": 1700000000000}},
                                {"record_id": "rec_empty_1", "fields": {"创建时间": 1700000001000}},
                                {"record_id": "rec_empty_2", "fields": {}},
                            ],
                        },
                    }
                )
            if url.endswith("/records/batch_update"):
                body = json.loads(req.data.decode("utf-8"))
                update_payloads.append(body)
                return _FakeResp({"code": 0, "data": {"records": [{"record_id": r["record_id"]} for r in body["records"]]}})
            if url.endswith("/records/batch_create"):
                body = json.loads(req.data.decode("utf-8"))
                create_payloads.append(body)
                return _FakeResp({"code": 0, "data": {"records": [{"record_id": "rec_new_3"}]}})
            raise AssertionError(f"Unexpected URL: {url}")

        client = FeishuBitableClient("cli_test", "sec", opener=fake_opener)
        rows = [
            TopicTableRow(f"k{i}", f"选题 {i}", "2026/12/24", "评测体验", ("图文",), "", "", "")
            for i in range(1, 4)
        ]
        res = client.sync_rows_with_attachments(
            app_token="app1",
            table_id="tbl1",
            rows=rows,
            attachment_files=[],
            bitable_config=self._bt_cfg(),
            timezone_name="Asia/Shanghai",
        )

        self.assertEqual(res.reused_empty_count, 2)
        self.assertEqual(res.created_new_count, 1)
        self.assertEqual(res.record_ids, ("rec_empty_1", "rec_empty_2", "rec_new_3"))
        self.assertEqual([r["record_id"] for r in update_payloads[0]["records"]], ["rec_empty_1", "rec_empty_2"])
        self.assertEqual(len(create_payloads[0]["records"]), 1)
        self.assertEqual(create_payloads[0]["records"][0]["fields"]["主题/热点"], "选题 3")


if __name__ == "__main__":
    unittest.main()
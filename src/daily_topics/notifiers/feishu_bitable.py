"""飞书开放平台多维表格（Bitable）官方 REST API 客户端（纯标准库，支持原生附件上传与批量写行）。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import logging
import mimetypes
from pathlib import Path
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen
import uuid
from zoneinfo import ZoneInfo

from daily_topics.config import FeishuBitableConfig
from daily_topics.feishu_schema import TopicTableRow

logger = logging.getLogger(__name__)

_FEISHU_API_BASE = "https://open.feishu.cn/open-apis"
_MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 飞书 upload_all 单文件上限 20MB
# 飞书只读/自动计算字段类型（公式/查找引用/创建时间/修改时间/创建人/修改人/自动编号），判定空行时自动忽略
_READONLY_FIELD_TYPES = frozenset({19, 20, 1001, 1002, 1003, 1004, 1005})


class FeishuBitableError(RuntimeError):
    """飞书多维表格 API 调用或权限失败时抛出（绝不包含敏感密钥）。"""


@dataclass(slots=True, frozen=True)
class BitableFieldMeta:
    field_name: str
    field_type: int
    ui_type: str
    options: tuple[str, ...] = ()


@dataclass(slots=True, frozen=True)
class BitableSyncResult:
    """单次写入飞书多维表格的结果摘要。"""

    uploaded_files: tuple[tuple[str, str], ...]
    record_ids: tuple[str, ...]
    resolved_date_field: str
    reused_empty_count: int = 0
    created_new_count: int = 0


def _date_str_to_epoch_ms(date_str: str, tz_name: str) -> int:
    """将 YYYY/MM/DD 或 YYYY-MM-DD 转为目标时区 00:00:00 的毫秒级时间戳。"""
    normalized = date_str.strip()[:10].replace("/", "-")
    d = date.fromisoformat(normalized)
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone(timedelta(hours=8))
    dt = datetime(d.year, d.month, d.day, 0, 0, 0, tzinfo=tz)
    return int(dt.timestamp() * 1000)


def _encode_multipart_formdata(
    fields: dict[str, str],
    file_field: str,
    file_name: str,
    file_bytes: bytes,
    content_type: str,
) -> tuple[bytes, str]:
    """使用纯标准库构造标准 RFC-7578 multipart/form-data 请求体。"""
    boundary = f"----DailyTopicsBoundary{uuid.uuid4().hex}"
    chunks: list[bytes] = []

    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode("utf-8"))
        chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
        chunks.append(value.encode("utf-8"))
        chunks.append(b"\r\n")

    safe_filename = file_name.replace('"', "_").replace("\r", "").replace("\n", "")
    chunks.append(f"--{boundary}\r\n".encode("utf-8"))
    chunks.append(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_filename}"\r\n'.encode("utf-8")
    )
    chunks.append(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
    chunks.append(file_bytes)
    chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))

    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _is_field_value_empty(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, dict)):
        return len(value) == 0
    return False


def _is_record_empty(fields: Any, editable_field_names: set[str]) -> bool:
    """严格判定一条记录是否全部可编辑业务字段均为空，绝不误判已有数据的行。"""
    if not isinstance(fields, dict) or len(fields) == 0:
        return True
    for name, value in fields.items():
        if editable_field_names and name not in editable_field_names:
            continue
        if not _is_field_value_empty(value):
            return False
    return True


def _is_valid_http_url(url: str) -> bool:
    parsed = urlparse(url.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


class FeishuBitableClient:
    """飞书多维表格写入 + 附件上传客户端（零第三方依赖）。"""

    def __init__(
        self,
        app_id: str,
        app_secret: str,
        *,
        timeout_seconds: int = 20,
        opener: Callable[..., Any] = urlopen,
        time_fn: Callable[[], float] = time.time,
    ) -> None:
        self._app_id = app_id.strip()
        self._app_secret = app_secret.strip()
        if not self._app_id or not self._app_secret:
            raise FeishuBitableError("缺少 FEISHU_APP_ID 或 FEISHU_APP_SECRET")
        self._timeout = timeout_seconds
        self._opener = opener
        self._time_fn = time_fn
        self._cached_token: str | None = None
        self._token_expire_at: float = 0.0

    def _http_json(
        self,
        method: str,
        path: str,
        *,
        token: str | None = None,
        json_body: dict[str, Any] | None = None,
        raw_body: bytes | None = None,
        content_type: str = "application/json; charset=utf-8",
    ) -> dict[str, Any]:
        url = f"{_FEISHU_API_BASE}{path}"
        headers = {"Content-Type": content_type}
        if token:
            headers["Authorization"] = f"Bearer {token}"

        data = raw_body if raw_body is not None else (
            json.dumps(json_body, ensure_ascii=False).encode("utf-8") if json_body is not None else None
        )
        req = Request(url, data=data, headers=headers, method=method)

        try:
            with self._opener(req, timeout=self._timeout) as resp:
                text = resp.read().decode("utf-8", errors="replace")
        except HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            exc.close()
            try:
                parsed_err = json.loads(err_body)
                code = parsed_err.get("code")
                msg = parsed_err.get("msg") or err_body[:240]
            except json.JSONDecodeError:
                code = exc.code
                msg = err_body[:240]
            raise FeishuBitableError(self._format_api_error(path, exc.code, code, msg)) from exc
        except (URLError, TimeoutError, OSError) as exc:
            raise FeishuBitableError(f"飞书 API 网络异常 ({path}): {exc}") from exc

        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise FeishuBitableError(f"飞书 API 返回非 JSON 响应 ({path})") from exc

        if payload.get("code") != 0:
            raise FeishuBitableError(
                self._format_api_error(path, 200, payload.get("code"), str(payload.get("msg") or "未知错误"))
            )
        return payload

    @staticmethod
    def _format_api_error(path: str, http_status: int, code: Any, msg: str) -> str:
        hint = ""
        if code in (99991672, 99991668, 99991663):
            hint = "（请检查飞书开放平台应用是否已开通 bitable:app 与 drive:drive 权限并发布了最新版本）"
        elif code in (1254043, 1254302, 91403):
            hint = "（请确认已在多维表格右上角「... → 添加文档应用」中为该应用开启「可编辑」权限）"
        return f"飞书接口失败 ({path}): http={http_status} code={code} msg={msg}{hint}"

    def get_tenant_access_token(self) -> str:
        """获取并缓存内部自建应用的 tenant_access_token。"""
        now = self._time_fn()
        if self._cached_token and now < self._token_expire_at - 120:
            return self._cached_token

        payload = self._http_json(
            "POST",
            "/auth/v3/tenant_access_token/internal",
            json_body={"app_id": self._app_id, "app_secret": self._app_secret},
        )
        token = str(payload.get("tenant_access_token") or "").strip()
        if not token:
            raise FeishuBitableError("飞书鉴权成功但未返回 tenant_access_token")
        expire = int(payload.get("expire") or 7200)
        self._cached_token = token
        self._token_expire_at = now + expire
        return token

    def list_fields(self, app_token: str, table_id: str) -> dict[str, BitableFieldMeta]:
        """读取目标数据表的全部字段定义，用于写入前契约校验与别名适配。"""
        token = self.get_tenant_access_token()
        payload = self._http_json(
            "GET",
            f"/bitable/v1/apps/{app_token.strip()}/tables/{table_id.strip()}/fields",
            token=token,
        )
        result: dict[str, BitableFieldMeta] = {}
        for item in payload.get("data", {}).get("items", []) or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("field_name") or "").strip()
            if not name:
                continue
            prop = item.get("property") if isinstance(item.get("property"), dict) else {}
            opts = tuple(
                str(o.get("name"))
                for o in (prop.get("options") or [])
                if isinstance(o, dict) and o.get("name")
            )
            result[name] = BitableFieldMeta(
                field_name=name,
                field_type=int(item.get("type") or 0),
                ui_type=str(item.get("ui_type") or ""),
                options=opts,
            )
        return result

    def upload_attachment(
        self,
        app_token: str,
        file_path: str | Path,
        *,
        file_name: str | None = None,
    ) -> str:
        """上传本地文件至目标多维表格素材空间（parent_type=bitable_file），返回 file_token。"""
        src = Path(file_path)
        if not src.is_file():
            raise FeishuBitableError(f"待上传附件文件不存在: {src}")

        raw_bytes = src.read_bytes()
        if len(raw_bytes) == 0:
            raise FeishuBitableError(f"待上传附件为空文件: {src}")
        if len(raw_bytes) > _MAX_UPLOAD_BYTES:
            raise FeishuBitableError(f"待上传附件超过飞书 20MB 限制 ({len(raw_bytes)} bytes): {src.name}")

        upload_name = (file_name or src.name).strip()
        mime_type, _ = mimetypes.guess_type(upload_name)
        if upload_name.lower().endswith(".md"):
            mime_type = "text/markdown; charset=utf-8"
        elif upload_name.lower().endswith(".html"):
            mime_type = "text/html; charset=utf-8"
        content_type = mime_type or "application/octet-stream"

        body, header_ct = _encode_multipart_formdata(
            fields={
                "file_name": upload_name,
                "parent_type": "bitable_file",
                "parent_node": app_token.strip(),
                "size": str(len(raw_bytes)),
            },
            file_field="file",
            file_name=upload_name,
            file_bytes=raw_bytes,
            content_type=content_type,
        )

        token = self.get_tenant_access_token()
        payload = self._http_json(
            "POST",
            "/drive/v1/medias/upload_all",
            token=token,
            raw_body=body,
            content_type=header_ct,
        )
        file_token = str(payload.get("data", {}).get("file_token") or "").strip()
        if not file_token:
            raise FeishuBitableError(f"飞书附件上传未返回 file_token: {upload_name}")
        logger.info("飞书附件上传成功: name=%s bytes=%d", upload_name, len(raw_bytes))
        return file_token

    def batch_create_records(
        self,
        app_token: str,
        table_id: str,
        records: list[dict[str, Any]],
    ) -> list[str]:
        """批量写入记录至多维表格（自动分批，返回全部 record_id）。"""
        if not records:
            return []

        token = self.get_tenant_access_token()
        created_ids: list[str] = []
        chunk_size = 100

        for i in range(0, len(records), chunk_size):
            batch = [{"fields": rec} for rec in records[i : i + chunk_size]]
            payload = self._http_json(
                "POST",
                f"/bitable/v1/apps/{app_token.strip()}/tables/{table_id.strip()}/records/batch_create",
                token=token,
                json_body={"records": batch},
            )
            items = payload.get("data", {}).get("records", []) or []
            for item in items:
                if isinstance(item, dict) and item.get("record_id"):
                    created_ids.append(str(item["record_id"]))

        logger.info("飞书多维表格写入成功: table=%s records=%d", table_id.strip(), len(created_ids))
        return created_ids

    def find_empty_record_ids(
        self,
        app_token: str,
        table_id: str,
        schema: dict[str, BitableFieldMeta],
        *,
        needed: int,
        max_pages: int = 5,
    ) -> list[str]:
        """按表格顺序查找最靠前的全空业务行 record_id，供优先填充复用。"""
        if needed <= 0:
            return []

        editable_names = {
            name for name, meta in schema.items() if meta.field_type not in _READONLY_FIELD_TYPES
        }
        token = self.get_tenant_access_token()
        empty_ids: list[str] = []
        page_token: str | None = None

        for _ in range(max_pages):
            params: dict[str, str | int] = {"page_size": 200}
            if page_token:
                params["page_token"] = page_token
            query = urlencode(params)
            payload = self._http_json(
                "GET",
                f"/bitable/v1/apps/{app_token.strip()}/tables/{table_id.strip()}/records?{query}",
                token=token,
            )
            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            items = data.get("items") or []
            for rec in items:
                if not isinstance(rec, dict):
                    continue
                rid = str(rec.get("record_id") or "").strip()
                if not rid:
                    continue
                if _is_record_empty(rec.get("fields"), editable_names):
                    empty_ids.append(rid)
                    if len(empty_ids) >= needed:
                        return empty_ids

            if not data.get("has_more"):
                break
            next_tok = str(data.get("page_token") or "").strip()
            if not next_tok:
                break
            page_token = next_tok

        return empty_ids

    def batch_update_records(
        self,
        app_token: str,
        table_id: str,
        updates: list[tuple[str, dict[str, Any]]],
    ) -> list[str]:
        """批量更新指定空行 record_id 的字段内容。"""
        if not updates:
            return []

        token = self.get_tenant_access_token()
        updated_ids: list[str] = []
        chunk_size = 100

        for i in range(0, len(updates), chunk_size):
            batch = [{"record_id": rid, "fields": fields} for rid, fields in updates[i : i + chunk_size]]
            payload = self._http_json(
                "POST",
                f"/bitable/v1/apps/{app_token.strip()}/tables/{table_id.strip()}/records/batch_update",
                token=token,
                json_body={"records": batch},
            )
            items = payload.get("data", {}).get("records", []) or []
            for item in items:
                if isinstance(item, dict) and item.get("record_id"):
                    updated_ids.append(str(item["record_id"]))

        logger.info("飞书多维表格空行填充成功: table=%s updated=%d", table_id.strip(), len(updated_ids))
        return updated_ids

    def sync_rows_with_attachments(
        self,
        *,
        app_token: str,
        table_id: str,
        rows: list[TopicTableRow],
        attachment_files: list[tuple[str, Path]],
        bitable_config: FeishuBitableConfig,
        timezone_name: str,
    ) -> BitableSyncResult:
        """端到端同步：校验表结构 → 上传共享附件（1次）→ 映射全部字段并批量写入。"""
        if not rows:
            return BitableSyncResult(uploaded_files=(), record_ids=(), resolved_date_field=bitable_config.date_field)

        schema = self.list_fields(app_token, table_id)

        # 智能兼容“填表日期”与“填报日期”一字之差
        date_field = bitable_config.date_field
        if date_field not in schema:
            for alias in ("填表日期", "填报日期", "日期"):
                if alias in schema:
                    date_field = alias
                    break

        if bitable_config.topic_field not in schema:
            raise FeishuBitableError(
                f"目标多维表格缺少主列 {bitable_config.topic_field!r}，当前已有字段: {list(schema.keys())}"
            )

        uploaded: list[tuple[str, str]] = []
        if bitable_config.attachment_field in schema and attachment_files:
            for display_name, file_path in attachment_files:
                ft = self.upload_attachment(app_token, file_path, file_name=display_name)
                uploaded.append((display_name, ft))

        attachment_value = [{"file_token": ft} for _, ft in uploaded]

        payload_records: list[dict[str, Any]] = []
        for row in rows:
            fields: dict[str, Any] = {
                bitable_config.topic_field: row.topic,
            }

            if date_field in schema:
                if schema[date_field].field_type == 5:
                    fields[date_field] = _date_str_to_epoch_ms(row.fill_date, timezone_name)
                else:
                    fields[date_field] = row.fill_date

            if bitable_config.category_field in schema:
                cat_meta = schema[bitable_config.category_field]
                cat_val = row.category
                if cat_meta.options and cat_val not in cat_meta.options:
                    cat_val = cat_meta.options[0]
                fields[bitable_config.category_field] = cat_val

            if bitable_config.format_field in schema:
                fmt_meta = schema[bitable_config.format_field]
                valid_fmts = [f for f in row.formats if (not fmt_meta.options or f in fmt_meta.options)]
                if not valid_fmts and fmt_meta.options:
                    valid_fmts = [fmt_meta.options[0]]
                if fmt_meta.field_type == 4:
                    fields[bitable_config.format_field] = valid_fmts
                elif valid_fmts:
                    fields[bitable_config.format_field] = valid_fmts[0]

            if bitable_config.reference_field in schema and _is_valid_http_url(row.reference_url):
                ref_meta = schema[bitable_config.reference_field]
                if ref_meta.field_type == 15:
                    fields[bitable_config.reference_field] = {
                        "link": row.reference_url.strip(),
                        "text": "查看原文出处",
                    }
                else:
                    fields[bitable_config.reference_field] = row.reference_url.strip()

            if bitable_config.remark_field in schema and row.remark:
                fields[bitable_config.remark_field] = row.remark

            if bitable_config.attachment_field in schema and attachment_value:
                fields[bitable_config.attachment_field] = attachment_value

            payload_records.append(fields)

        reused_ids: list[str] = []
        created_ids: list[str] = []

        if bitable_config.reuse_empty_rows:
            empty_ids = self.find_empty_record_ids(
                app_token, table_id, schema, needed=len(payload_records)
            )
            reuse_n = min(len(empty_ids), len(payload_records))
            if reuse_n > 0:
                updates = list(zip(empty_ids[:reuse_n], payload_records[:reuse_n]))
                reused_ids = self.batch_update_records(app_token, table_id, updates)
            remaining = payload_records[reuse_n:]
            if remaining:
                created_ids = self.batch_create_records(app_token, table_id, remaining)
        else:
            created_ids = self.batch_create_records(app_token, table_id, payload_records)

        all_ids = tuple(reused_ids + created_ids)
        return BitableSyncResult(
            uploaded_files=tuple(uploaded),
            record_ids=all_ids,
            resolved_date_field=date_field,
            reused_empty_count=len(reused_ids),
            created_new_count=len(created_ids),
        )

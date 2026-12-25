"""轻量跨日去重、事件发酵增量追踪与原子落盘状态库。"""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Literal

from daily_topics.models import BreakoutCandidate, HistoricalAlertRef


def _parse_iso_date(value: Any) -> date | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


class HistoryStore:
    """管理 data/history.json（仅保存轻量元数据，不缓存第三方正文）。"""

    SCHEMA_VERSION = 1

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._data: dict[str, Any] = {
            "schema_version": self.SCHEMA_VERSION,
            "updated_at": None,
            "items": {},
            "stories": {},
            "weekly_editions": {},
        }
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"加载历史状态文件失败 ({self.path}): {exc}") from exc

        if not isinstance(loaded, dict):
            raise RuntimeError(f"历史状态文件格式非法 ({self.path})：根节点必须为 JSON 对象")

        self._data["updated_at"] = loaded.get("updated_at")
        self._data["items"] = dict(loaded.get("items") or {})
        self._data["stories"] = dict(loaded.get("stories") or {})
        self._data["weekly_editions"] = dict(loaded.get("weekly_editions") or {})

    def is_item_on_cooldown(self, item_id: str, today: date, cooldown_days: int) -> bool:
        """检查单条资讯是否在防重推送冷却期内。"""
        entry = self._data["items"].get(item_id)
        if not isinstance(entry, dict):
            return False
        pushed = _parse_iso_date(entry.get("pushed_date"))
        if pushed is None:
            return False
        return (today - pushed).days < cooldown_days

    def evaluate_story_history(
        self,
        story_public_id: str,
        current_report_count: int,
        today: date,
        cooldown_days: int,
        surge_delta: int,
    ) -> tuple[Literal["new", "surging", "duplicate"], int]:
        """判断多信源事件是首次出现、超级发酵还是冷却期重复。"""
        entry = self._data["stories"].get(story_public_id)
        if not isinstance(entry, dict):
            return ("new", 0)

        last_pushed = _parse_iso_date(entry.get("last_pushed_date"))
        prev_reports = int(entry.get("report_count") or 0)
        delta = max(0, current_report_count - prev_reports)

        if last_pushed is None or (today - last_pushed).days >= cooldown_days:
            return ("new", delta)

        if delta >= surge_delta:
            return ("surging", delta)

        return ("duplicate", delta)

    def is_weekly_pushed(self, week_label: str) -> bool:
        return week_label in self._data["weekly_editions"]

    def get_recent_alerts(self, today: date, days: int = 7) -> list[HistoricalAlertRef]:
        """提取过去 N 天内已经通过爆品雷达推送过的记录，供周报回放与遗珠去重。"""
        refs: list[HistoricalAlertRef] = []

        for pid, entry in self._data["stories"].items():
            if not isinstance(entry, dict):
                continue
            pushed = _parse_iso_date(entry.get("last_pushed_date"))
            if pushed is not None and 0 <= (today - pushed).days <= days:
                refs.append(
                    HistoricalAlertRef(
                        key=pid,
                        kind="event",
                        title=str(entry.get("title") or ""),
                        pushed_date=pushed.isoformat(),
                        aihot_url=str(entry.get("aihot_url") or ""),
                        original_url=str(entry.get("original_url") or ""),
                        tags=tuple(str(t) for t in entry.get("tags") or []),
                    )
                )

        for item_id, entry in self._data["items"].items():
            if not isinstance(entry, dict):
                continue
            pushed = _parse_iso_date(entry.get("pushed_date"))
            if pushed is not None and 0 <= (today - pushed).days <= days:
                refs.append(
                    HistoricalAlertRef(
                        key=item_id,
                        kind="item",
                        title=str(entry.get("title") or ""),
                        pushed_date=pushed.isoformat(),
                        aihot_url=str(entry.get("aihot_url") or ""),
                        original_url=str(entry.get("original_url") or ""),
                        tags=tuple(str(t) for t in entry.get("tags") or []),
                    )
                )

        refs.sort(key=lambda r: (r.pushed_date, r.kind == "event"), reverse=True)
        return refs

    def recent_alerted_item_ids(self, today: date, days: int = 7) -> set[str]:
        """返回过去 N 天已预警过的单条 item_id 集合。"""
        ids: set[str] = set()
        for item_id, entry in self._data["items"].items():
            if not isinstance(entry, dict):
                continue
            pushed = _parse_iso_date(entry.get("pushed_date"))
            if pushed is not None and 0 <= (today - pushed).days <= days:
                ids.add(item_id)
        for entry in self._data["stories"].values():
            if not isinstance(entry, dict):
                continue
            pushed = _parse_iso_date(entry.get("last_pushed_date"))
            if pushed is not None and 0 <= (today - pushed).days <= days:
                for rid in entry.get("report_ids") or []:
                    ids.add(str(rid))
        return ids

    def record_radar_alerts(self, breakouts: tuple[BreakoutCandidate, ...], today: date) -> None:
        """记录本次实际推送的爆品，避免重复预警。"""
        today_str = today.isoformat()
        for item in breakouts:
            if item.channel == "event" and item.story_public_id:
                existing = self._data["stories"].get(item.story_public_id)
                first_date = (
                    existing.get("first_pushed_date")
                    if isinstance(existing, dict) and existing.get("first_pushed_date")
                    else today_str
                )
                report_ids = sorted({r.id for r in item.reports if r.id} | ({item.item_id} if item.item_id else set()))
                self._data["stories"][item.story_public_id] = {
                    "title": item.title,
                    "report_count": max(item.report_count, len(item.reports)),
                    "first_pushed_date": first_date,
                    "last_pushed_date": today_str,
                    "aihot_url": item.story_url or item.aihot_url,
                    "original_url": item.original_url,
                    "tags": list(item.tags),
                    "report_ids": report_ids,
                }
            elif item.item_id:
                self._data["items"][item.item_id] = {
                    "title": item.title,
                    "pushed_date": today_str,
                    "aihot_url": item.aihot_url,
                    "original_url": item.original_url,
                    "tags": list(item.tags),
                }

    def record_weekly_edition(self, week_label: str, today: date) -> None:
        """记录已完成推送的周报期号。"""
        self._data["weekly_editions"][week_label] = {
            "pushed_date": today.isoformat(),
        }

    def prune_expired(self, today: date, retention_days: int) -> None:
        """清理超过保留周期的旧历史记录，维持文件轻量。"""
        self._data["items"] = {
            k: v
            for k, v in self._data["items"].items()
            if isinstance(v, dict)
            and (_parse_iso_date(v.get("pushed_date")) is not None)
            and (today - _parse_iso_date(v.get("pushed_date"))).days <= retention_days  # type: ignore[operator]
        }
        self._data["stories"] = {
            k: v
            for k, v in self._data["stories"].items()
            if isinstance(v, dict)
            and (_parse_iso_date(v.get("last_pushed_date")) is not None)
            and (today - _parse_iso_date(v.get("last_pushed_date"))).days <= retention_days  # type: ignore[operator]
        }
        self._data["weekly_editions"] = {
            k: v
            for k, v in self._data["weekly_editions"].items()
            if isinstance(v, dict)
            and (_parse_iso_date(v.get("pushed_date")) is not None)
            and (today - _parse_iso_date(v.get("pushed_date"))).days <= max(retention_days, 90)  # type: ignore[operator]
        }

    def save(self) -> None:
        """原子写入 JSON 状态文件，避免中断损坏。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data["schema_version"] = self.SCHEMA_VERSION
        self._data["updated_at"] = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        tmp_path = self.path.with_suffix(".json.tmp")
        tmp_path.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp_path, self.path)
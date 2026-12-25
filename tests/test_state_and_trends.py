"""HistoryStore 原子持久化与 7 天暗涌专题聚合单元测试。"""

from __future__ import annotations

from datetime import date
from pathlib import Path
import tempfile
import unittest

from daily_topics.config import load_config
from daily_topics.models import RawItem
from daily_topics.state import HistoryStore
from daily_topics.trends import build_trend_packs


class TestStateAndTrends(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_config("config.toml")

    def _raw(self, item_id: str, title: str, day: str, score: float = 80.0, category: str = "industry") -> RawItem:
        return RawItem(
            id=item_id,
            title=title,
            original_title=None,
            summary=title,
            source_name="测试源",
            aihot_url=f"https://aihot.news/items/{item_id}",
            original_url=f"https://example.com/{item_id}",
            published_at=f"{day}T04:00:00Z",
            discovered_at=f"{day}T04:05:00Z",
            category=category,
            score=score,
            selected=True,
            reason="测试理由",
        )

    def test_trend_pack_requires_multiple_days_and_filters_single_day_burst(self) -> None:
        # 主题 1（安全/监管）：3 条且跨 3 天 -> 应成包
        multi_day = [
            self._raw("s1", "美国国会通过 AI 芯片出口管制法案", "2026-12-20", 85.0, "industry"),
            self._raw("s2", "JFrog 发现超 4000 个恶意 Agent 技能投毒木马", "2026-12-22", 86.0, "industry"),
            self._raw("s3", "Cursor 曝出零点击 RCE 安全漏洞风险", "2026-12-24", 85.0, "industry"),
        ]
        # 主题 2（音视频）：3 条但全部在同一天 -> 应被拦截，防止单日刷屏伪装成周趋势
        single_day = [
            self._raw("v1", "某公司发布 AI 视频生成模型 Alpha", "2026-12-24", 78.0, "ai-products"),
            self._raw("v2", "某工具新增实时语音与声音克隆体验", "2026-12-24", 77.0, "ai-products"),
            self._raw("v3", "全双工多模态音视频对话演示刷屏", "2026-12-24", 76.0, "ai-products"),
        ]

        packs = build_trend_packs(multi_day + single_day, self.config)
        pack_ids = [p.theme_id for p in packs]
        self.assertIn("safety-policy", pack_ids)
        self.assertNotIn("multimodal-av", pack_ids)
        safety_pack = next(p for p in packs if p.theme_id == "safety-policy")
        self.assertEqual(safety_pack.distinct_days, 3)
        self.assertEqual(safety_pack.item_count, 3)

    def test_history_atomic_save_and_prune(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "history.json"
            store = HistoryStore(path)
            store.record_weekly_edition("2026-W51", date(2026, 12, 21))
            store._data["items"]["old-id"] = {"title": "旧闻", "pushed_date": "2026-10-01"}
            store._data["items"]["new-id"] = {"title": "新闻", "pushed_date": "2026-12-23"}
            store.prune_expired(date(2026, 12, 24), retention_days=35)
            store.save()

            reloaded = HistoryStore(path)
            self.assertTrue(reloaded.is_weekly_pushed("2026-W51"))
            self.assertFalse(reloaded.is_item_on_cooldown("old-id", date(2026, 12, 24), 14))
            self.assertTrue(reloaded.is_item_on_cooldown("new-id", date(2026, 12, 24), 14))


if __name__ == "__main__":
    unittest.main()
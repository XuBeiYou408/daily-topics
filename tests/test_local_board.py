"""方案 C 表格映射与本地双轨看板归档单元测试。"""

from __future__ import annotations

import csv
from pathlib import Path
import tempfile
import unittest

from daily_topics.config import LocalBoardConfig
from daily_topics.feishu_schema import (
    TABLE_COLUMNS,
    map_to_bitable_category,
    map_to_bitable_formats,
)
from daily_topics.local_board import LocalBoardExporter
from daily_topics.models import (
    BreakoutCandidate,
    GateDecision,
    RadarReport,
    RawItem,
    ScoreBreakdown,
    TrendPack,
    WeeklyBrief,
    WeeklyGemPick,
)


class TestLocalBoardAndFeishuSchema(unittest.TestCase):
    def _cfg(self, export_dir: str) -> LocalBoardConfig:
        return LocalBoardConfig(
            export_dir=export_dir,
            export_csv=True,
            build_index=True,
            silent_when_no_breakout=True,
        )

    def _breakout(self) -> BreakoutCandidate:
        return BreakoutCandidate(
            item_id="b1",
            story_public_id="st-kimi",
            channel="event",
            title="月之暗面发布首款Flash模型Kimi K3.2 Flash",
            summary="定位更快更便宜的日常模型，支持100万上下文与视频输入。",
            reason="6 家独立信源报道",
            category="hot-event",
            source_name="Moonshot AI",
            source_names=("Moonshot AI", "Arena"),
            source_count=6,
            participant_count=27,
            report_count=6,
            published_at="2026-12-24T01:00:00Z",
            aihot_url="https://aihot.news/items/b1",
            original_url="https://www.kimi.com/blog/kimi-k3-2-flash",
            story_url="https://aihot.news/story/st-kimi",
            reports=(),
            tags=("🔥 全网破圈", "🚀 旗舰发布"),
            suggested_format="通俗科普 / 能力对比",
            surge_delta=0,
            breakdown=ScoreBreakdown(100.0, 1.0, 100.0, 10.0, 6.0, 0.0, 116.0),
            gate=GateDecision(True, "event", ("达标",), 82.0, 34.0),
        )

    def _weekly_brief(self) -> WeeklyBrief:
        gem = WeeklyGemPick(
            item_id="g1",
            title="Anthropic 限制外部预训练研究引发科技界反对",
            summary="各方激烈批评。",
            reason="观点交锋激烈",
            category="industry",
            source_name="IT之家",
            published_at="2026-12-22T00:00:00Z",
            aihot_url="https://aihot.news/items/g1",
            original_url="https://example.com/g1",
            tags=("💥 热点争议",),
            suggested_format="深度解读 / 观点评论",
            breakdown=ScoreBreakdown(89.0, 1.1, 97.9, 10.0, 6.0, 0.0, 113.9),
        )
        raw = RawItem(
            id="g1",
            title=gem.title,
            original_title=None,
            summary=gem.summary,
            source_name=gem.source_name,
            aihot_url=gem.aihot_url,
            original_url=gem.original_url,
            published_at=gem.published_at,
            discovered_at="2026-12-22T00:00:00Z",
            category=gem.category,
            score=89.0,
            selected=True,
            reason=gem.reason,
        )
        return WeeklyBrief(
            generated_at="2026-12-24T10:15:00+08:00",
            run_date="2026-12-24",
            week_label="2026-W51",
            timezone="Asia/Shanghai",
            official_headline="Google 发布 Gemini Helium",
            official_overview="本周模型与监管并行。",
            official_weekly_url="https://aihot.news/weekly/2026-W51",
            recent_alerts=(),
            gem_picks=(gem,),
            trend_packs=(TrendPack("t1", "安全与监管", "描述", 5, 3, 83.0, (raw,)),),
        )

    def test_category_and_format_mapping_matches_feishu_options(self) -> None:
        self.assertEqual(
            map_to_bitable_category(category="ai-models", title="月之暗面发布Kimi新模型", summary="支持多模态"),
            "评测体验",
        )
        self.assertEqual(
            map_to_bitable_category(category="tip", title="Claude Opus 使用指南与工作流", summary="实操教程"),
            "经验教程",
        )
        self.assertEqual(
            map_to_bitable_category(category="industry", title="Altman 提议联邦监管限制AI智能", summary="引发争议"),
            "观点评论",
        )
        self.assertEqual(
            map_to_bitable_category(category="unknown", title="大模型 API 价格对比与免费额度羊毛", summary="性价比选型"),
            "导购",
        )
        self.assertEqual(
            map_to_bitable_formats(bitable_category="评测体验", title="原生支持全双工视频与语音", summary="演示"),
            ("图文", "视频"),
        )

    def test_zero_breakout_is_strictly_silent_without_creating_files(self) -> None:
        empty_report = RadarReport(
            generated_at="2026-12-24T08:20:00+08:00",
            run_date="2026-12-24",
            timezone="Asia/Shanghai",
            breakouts=(),
            near_miss_candidates=(),
        )
        with tempfile.TemporaryDirectory() as td:
            export_dir = Path(td) / "target_boards"
            exporter = LocalBoardExporter(export_dir, self._cfg(str(export_dir)))
            res = exporter.export_radar(empty_report, "<html>empty</html>")
            self.assertFalse(res.exported)
            self.assertFalse(export_dir.exists())

    def test_radar_and_weekly_export_idempotent_csv_and_index(self) -> None:
        radar_report = RadarReport(
            generated_at="2026-12-24T08:20:00+08:00",
            run_date="2026-12-24",
            timezone="Asia/Shanghai",
            breakouts=(self._breakout(),),
            near_miss_candidates=(),
        )
        weekly_brief = self._weekly_brief()

        with tempfile.TemporaryDirectory() as td:
            export_dir = Path(td) / "target_boards"
            exporter = LocalBoardExporter(export_dir, self._cfg(str(export_dir)))

            r1 = exporter.export_radar(radar_report, "<html>radar</html>")
            # 重复导出同一天，CSV 行数应保持幂等不重复
            r2 = exporter.export_radar(radar_report, "<html>radar-v2</html>")
            w1 = exporter.export_weekly(weekly_brief, "<html>weekly</html>")

            self.assertTrue(r1.exported and r2.exported and w1.exported)
            self.assertTrue((export_dir / "radar" / "2026-12-24_爆品预警.html").is_file())
            self.assertTrue((export_dir / "weekly" / "2026-W51_每周复盘.html").is_file())
            self.assertTrue((export_dir / "index.html").is_file())

            with (export_dir / "选题归档表.csv").open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                self.assertEqual(tuple(reader.fieldnames or ()), TABLE_COLUMNS)
                rows = list(reader)

            self.assertEqual(len(rows), 2)
            topics = [r["主题/热点"] for r in rows]
            self.assertTrue(any(t.startswith("【爆品】") for t in topics))
            self.assertTrue(any(t.startswith("【AI周报·2026-W51】") for t in topics))
            for r in rows:
                self.assertIn(r["内容分类"], ("评测体验", "导购", "经验教程", "观点评论"))

            index_html = (export_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn("AI 选题推荐总看板", index_html)
            self.assertIn("radar/2026-12-24_爆品预警.html", index_html)
            self.assertIn("weekly/2026-W51_每周复盘.html", index_html)


if __name__ == "__main__":
    unittest.main()
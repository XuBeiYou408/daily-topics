"""HTML 逃逸安全、Markdown 输出与飞书卡片体积裁剪单元测试。"""

from __future__ import annotations

import json
import unittest

from daily_topics.models import (
    BreakoutCandidate,
    GateDecision,
    RadarReport,
    RawItem,
    ScoreBreakdown,
    StoryReport,
    TrendPack,
    WeeklyBrief,
    WeeklyGemPick,
)
from daily_topics.renderers.feishu_card import (
    build_radar_feishu_card,
    build_weekly_feishu_card,
)
from daily_topics.renderers.html_renderer import (
    render_radar_html,
    render_weekly_html,
)
from daily_topics.renderers.markdown_renderer import (
    render_radar_markdown,
    render_weekly_markdown,
)


class TestRenderers(unittest.TestCase):
    def _sample_breakout(self, title: str = "OpenAI 重磅发布", url: str = "https://openai.com/x") -> BreakoutCandidate:
        return BreakoutCandidate(
            item_id="i1",
            story_public_id="st-1",
            channel="event",
            title=title,
            summary="这是多源融合综述。" * 12,
            reason="全网多信源热议。",
            category="hot-event",
            source_name="OpenAI 官方",
            source_names=("OpenAI 官方", "TechCrunch"),
            source_count=4,
            participant_count=22,
            report_count=4,
            published_at="2026-12-24T01:00:00Z",
            aihot_url="https://aihot.news/items/i1",
            original_url=url,
            story_url="https://aihot.news/story/st-1",
            reports=(
                StoryReport(
                    id="r1",
                    title="官方博客公告",
                    summary="一手公告",
                    source_name="OpenAI Blog",
                    first_party=True,
                    published_at="2026-12-24T00:00:00Z",
                    aihot_url="https://aihot.news/items/r1",
                    original_url="https://openai.com/x",
                ),
            ),
            tags=("🔥 全网破圈", "🚀 旗舰发布"),
            suggested_format="通俗科普 / 能力对比",
            surge_delta=0,
            breakdown=ScoreBreakdown(80.0, 1.0, 80.0, 10.0, 6.0, 0.0, 96.0, ("OpenAI",), ("发布",), "test"),
            gate=GateDecision(True, "event", ("通道 A 达标",), 82.0, 14.0),
        )

    def test_html_escapes_xss_and_blocks_javascript_urls(self) -> None:
        malicious = self._sample_breakout(
            title='<script>alert("xss")</script> 恶意标题',
            url="javascript:alert(1)",
        )
        report = RadarReport(
            generated_at="2026-12-24T08:20:00+08:00",
            run_date="2026-12-24",
            timezone="Asia/Shanghai",
            breakouts=(malicious,),
            near_miss_candidates=(),
            stats={"breakouts_count": 1},
        )
        html = render_radar_html(report)
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("javascript:alert", html)
        self.assertIn("一手官方", html)

        md = render_radar_markdown(report)
        self.assertIn("🔥 AI 爆品选题预警", md)

    def test_near_miss_candidates_keep_collapsed_links_to_original_and_aihot(self) -> None:
        near_miss = BreakoutCandidate(
            item_id="nm1",
            story_public_id=None,
            channel="item",
            title="英伟达 2026 年投资 700 亿美元",
            summary="被称作 AI 央行的资本布局详情。",
            reason="行业关注度高",
            category="industry",
            source_name="TechCrunch",
            source_names=("TechCrunch",),
            source_count=1,
            participant_count=1,
            report_count=1,
            published_at="2026-12-24T01:00:00Z",
            aihot_url="https://aihot.news/items/nm1",
            original_url="https://techcrunch.com/nvda-70b",
            story_url=None,
            reports=(),
            tags=("💰 行业变局",),
            suggested_format="热点快讯 / 商业速评",
            surge_delta=0,
            breakdown=ScoreBreakdown(78.0, 1.1, 85.8, 4.5, 0.0, 0.0, 90.3, ("英伟达",), (), "原生 78 × 1.10"),
            gate=GateDecision(False, "item", ("大众媒体综合分 90.3 < 阈值 92.0（差 1.7 分）",), 92.0, -1.7),
        )
        report = RadarReport(
            generated_at="2026-12-24T08:20:00+08:00",
            run_date="2026-12-24",
            timezone="Asia/Shanghai",
            breakouts=(),
            near_miss_candidates=(near_miss,),
            stats={"breakouts_count": 0, "near_miss_count": 1},
        )

        html = render_radar_html(report)
        # 必须默认折叠（不包含 <details open）且折叠体内包含原文与 AIHOT 链接
        self.assertIn('<details class="score-details">', html)
        self.assertNotIn("<details open", html)
        self.assertIn("https://techcrunch.com/nvda-70b", html)
        self.assertIn("https://aihot.news/items/nm1", html)
        self.assertIn("查看原文出处", html)
        self.assertIn("AIHOT 详情页", html)

        md = render_radar_markdown(report)
        self.assertIn("<details>", md)
        self.assertIn("[查看原文](https://techcrunch.com/nvda-70b)", md)
        self.assertIn("[AIHOT 详情](https://aihot.news/items/nm1)", md)

    def test_feishu_cards_respect_max_bytes_budget(self) -> None:
        long_gems = tuple(
            WeeklyGemPick(
                item_id=f"g{i}",
                title=f"重磅精选选题 {i}：AI 生态巨变与商业化实测",
                summary="这是一段较长的中文摘要内容用于测试飞书卡片字节超限自动裁剪保护。" * 25,
                reason="入选理由非常详尽。" * 15,
                category="ai-products",
                source_name="测试信源",
                published_at="2026-12-22T00:00:00Z",
                aihot_url=f"https://aihot.news/items/g{i}",
                original_url=f"https://example.com/g{i}",
                tags=("🛠️ 工具实测",),
                suggested_format="上手实测 / 图文教程",
                breakdown=ScoreBreakdown(82.0, 1.12, 91.8, 5.0, 3.0, 0.0, 99.8),
            )
            for i in range(6)
        )
        pack_item = RawItem(
            id="p1",
            title="专题素材一",
            original_title=None,
            summary="摘要",
            source_name="源",
            aihot_url="https://aihot.news/items/p1",
            original_url="https://example.com/p1",
            published_at="2026-12-22T00:00:00Z",
            discovered_at="2026-12-22T00:00:00Z",
            category="industry",
            score=80.0,
            selected=True,
            reason=None,
        )
        brief = WeeklyBrief(
            generated_at="2026-12-24T10:15:00+08:00",
            run_date="2026-12-24",
            week_label="2026-W51",
            timezone="Asia/Shanghai",
            official_headline="本周 AI 头条主线",
            official_overview="本周总体概览。" * 30,
            official_weekly_url="https://aihot.news/weekly/2026-W51",
            recent_alerts=(),
            gem_picks=long_gems,
            trend_packs=(TrendPack("t1", "安全与监管", "描述", 5, 3, 83.0, (pack_item,)),),
            stats={"items_7d_scanned": 100},
        )
        weekly_card = build_weekly_feishu_card(brief, max_bytes=4500)
        size = len(json.dumps(weekly_card, ensure_ascii=False).encode("utf-8"))
        self.assertLessEqual(size, 4500)
        self.assertEqual(weekly_card["card"]["header"]["template"], "indigo")

        weekly_html = render_weekly_html(brief)
        self.assertIn("AI 媒体每周选题复盘", weekly_html)
        weekly_md = render_weekly_markdown(brief)
        self.assertIn("2026-W51", weekly_md)

        radar_report = RadarReport(
            generated_at="2026-12-24T08:20:00+08:00",
            run_date="2026-12-24",
            timezone="Asia/Shanghai",
            breakouts=(self._sample_breakout(),),
            near_miss_candidates=(),
        )
        radar_card = build_radar_feishu_card(radar_report, max_bytes=2000)
        self.assertLessEqual(len(json.dumps(radar_card, ensure_ascii=False).encode("utf-8")), 2000)
        self.assertEqual(radar_card["card"]["header"]["template"], "red")


if __name__ == "__main__":
    unittest.main()
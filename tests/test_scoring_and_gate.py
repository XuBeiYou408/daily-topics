"""大众媒体评分公式、爆品双通道闸门与去重单元测试。"""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
import tempfile
import unittest

from daily_topics.config import load_config
from daily_topics.models import HotTopic, RawItem, StoryDetail, StoryReport
from daily_topics.scoring import (
    evaluate_event_candidate,
    evaluate_item_candidate,
    score_raw_item,
    title_similarity,
)
from daily_topics.state import HistoryStore


class TestScoringAndGate(unittest.TestCase):
    def setUp(self) -> None:
        self.config = load_config("config.toml")
        self.now = datetime(2026, 12, 24, 2, 0, 0, tzinfo=timezone.utc)
        self.today = date(2026, 12, 24)

    def _make_item(self, **overrides) -> RawItem:
        base = {
            "id": "it-1",
            "title": "OpenAI 发布 GPT-Live-1.2，语音模型原生支持全双工视频",
            "original_title": None,
            "summary": "OpenAI 推出全新全双工音视频交互能力。",
            "source_name": "OpenAI 官网动态",
            "aihot_url": "https://aihot.news/items/it-1",
            "original_url": "https://openai.com/blog/gpt-live",
            "published_at": "2026-12-24T00:00:00Z",
            "discovered_at": "2026-12-24T00:10:00Z",
            "category": "ai-models",
            "score": 85.0,
            "selected": True,
            "reason": "重磅旗舰模型上线，大众可直观体验。",
        }
        base.update(overrides)
        return RawItem(**base)

    def test_mass_media_item_passes_channel_b_while_paper_is_gated(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            history = HistoryStore(Path(td) / "history.json")
            flagship = self._make_item(score=86.0, category="ai-models")
            cand_ok = evaluate_item_candidate(flagship, self.config, history, self.today, self.now)
            self.assertTrue(cand_ok.gate.passed, msg=cand_ok.gate.reasons)
            self.assertGreaterEqual(cand_ok.breakdown.total_score, self.config.radar.min_item_media_score)

            paper_item = self._make_item(
                id="paper-1",
                title="Berkeley RDI 研究强化学习奖励对齐收敛界",
                summary="纯学术理论证明。",
                category="paper",
                score=84.0,
            )
            cand_paper = evaluate_item_candidate(paper_item, self.config, history, self.today, self.now)
            self.assertFalse(cand_paper.gate.passed)
            self.assertTrue(any("paper" in r for r in cand_paper.gate.reasons))

            # 原生 >= 90 的超核论文允许豁免品类限制
            super_paper = self._make_item(
                id="paper-super",
                title="OpenAI 发布新一代开源推理突破论文并开放免费评测",
                summary="OpenAI 开源新架构，引发行业热议。",
                category="paper",
                score=92.0,
            )
            b = score_raw_item(super_paper, self.config.scoring, self.now)
            self.assertEqual(b.category_weight, self.config.scoring.paper_exempt_weight)
            cand_super = evaluate_item_candidate(super_paper, self.config, history, self.today, self.now)
            self.assertTrue(cand_super.gate.passed, msg=cand_super.gate.reasons)

    def test_channel_a_event_gate_and_surge_detection(self) -> None:
        topic = HotTopic(
            rank=1,
            id="evt-1",
            story_public_id="story-abc",
            title="Anthropic 发布 Claude Opus 5.6 与 Sonnet 5.6",
            source_name="Anthropic 官方",
            aihot_url="https://aihot.news/items/evt-1",
            original_url="https://anthropic.com/news/claude-56",
            story_url="https://aihot.news/story/story-abc",
            source_count=4,
            signal_count=16,
            participant_count=20,
            source_names=("Anthropic", "TechCrunch", "The Verge", "X"),
            latest_at="2026-12-24T01:00:00Z",
        )
        story = StoryDetail(
            public_id="story-abc",
            title=topic.title,
            status="active",
            source_count=4,
            report_count=4,
            first_report_at="2026-12-23T20:00:00Z",
            latest_at="2026-12-24T01:00:00Z",
            latest="多平台上线",
            digest="Anthropic 正式发布新一代旗舰模型，大幅降低调用成本。",
            digest_updated_at="2026-12-24T01:05:00Z",
            aihot_url="https://aihot.news/story/story-abc",
            reports=(
                StoryReport(
                    id="r1",
                    title="Anthropic 官方发布说明",
                    summary="官方公告",
                    source_name="Anthropic Newsroom",
                    first_party=True,
                    published_at="2026-12-23T20:00:00Z",
                    aihot_url="https://aihot.news/items/r1",
                    original_url="https://anthropic.com/news/claude-56",
                ),
            ),
        )

        with tempfile.TemporaryDirectory() as td:
            history = HistoryStore(Path(td) / "history.json")
            first = evaluate_event_candidate(topic, story, self.config, history, self.today)
            self.assertTrue(first.gate.passed)
            self.assertIn("🔥 全网破圈", first.tags)

            # 记录已推送后，次日无新增报道应被拦截
            history.record_radar_alerts((first,), self.today)
            second = evaluate_event_candidate(topic, story, self.config, history, date(2026, 12, 25))
            self.assertFalse(second.gate.passed)
            self.assertTrue(any("冷却期已推" in r for r in second.gate.reasons))

            # 若报道数暴涨 +3，应触发超级发酵放行
            surged_story = StoryDetail(
                public_id=story.public_id,
                title=story.title,
                status=story.status,
                source_count=7,
                report_count=7,
                first_report_at=story.first_report_at,
                latest_at=story.latest_at,
                latest=story.latest,
                digest=story.digest,
                digest_updated_at=story.digest_updated_at,
                aihot_url=story.aihot_url,
                reports=story.reports,
            )
            surged = evaluate_event_candidate(topic, surged_story, self.config, history, date(2026, 12, 25))
            self.assertTrue(surged.gate.passed)
            self.assertEqual(surged.surge_delta, 3)
            self.assertTrue(any("超级发酵" in t for t in surged.tags))

    def test_title_similarity_detects_cross_channel_duplicates(self) -> None:
        a = "Anthropic 发布 Claude Opus 5.6 与 Sonnet 5.6"
        b = "Anthropic 发布 Claude Opus 5.6 和 Sonnet 5.6，智能成本大幅下降"
        c = "Nvidia 宣布新型数据中心液冷散热方案"
        self.assertGreaterEqual(title_similarity(a, b), 0.5)
        self.assertLess(title_similarity(a, c), 0.2)


if __name__ == "__main__":
    unittest.main()
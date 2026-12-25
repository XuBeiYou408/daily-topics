"""飞书《选题管理》方案 C 字段契约映射器（严格对齐既有 4 类单选 + 2 种形式 + 附件列）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from daily_topics.models import BreakoutCandidate, RadarReport, WeeklyBrief

BitableCategory = Literal["评测体验", "导购", "经验教程", "观点评论"]
BitableFormat = Literal["图文", "视频"]

TABLE_COLUMNS: tuple[str, ...] = (
    "主题/热点",
    "填报日期",
    "内容分类",
    "内容形式",
    "参考资料",
    "备注",
    "预览报告",
)


@dataclass(slots=True, frozen=True)
class TopicTableRow:
    """严格对齐飞书《选题管理》独立子表（方案 C）的单行结构。"""

    row_key: str
    topic: str
    fill_date: str
    category: BitableCategory
    formats: tuple[BitableFormat, ...]
    reference_url: str
    remark: str
    attachment_name: str

    def to_csv_dict(self) -> dict[str, str]:
        return {
            "主题/热点": self.topic,
            "填报日期": self.fill_date,
            "内容分类": self.category,
            "内容形式": ", ".join(self.formats),
            "参考资料": self.reference_url,
            "备注": self.remark,
            "预览报告": self.attachment_name,
        }


def _slash_date(iso_date: str) -> str:
    return iso_date.strip()[:10].replace("-", "/")


def _compact_text(text: str, limit: int = 240) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


def map_to_bitable_category(
    *,
    category: str,
    title: str,
    summary: str,
    matched_angles: tuple[str, ...] = (),
) -> BitableCategory:
    """将上游分类与内容语义精确映射到既有 4 项单选：评测体验 / 导购 / 经验教程 / 观点评论。"""
    text = f"{title} {summary}".lower()
    angle_set = {a.lower() for a in matched_angles}

    guide_kws = ("指南", "教程", "工作流", "上手", "怎么用", "技巧", "实操", "配置", "prompt")
    buying_kws = ("价格", "定价", "降价", "免费额度", "羊毛", "套餐", "硬件", "手机", "显卡", "选型", "性价比")
    review_kws = ("发布", "上线", "推出", "模型", "体验", "工具", "实测", "对比", "评测", "声音", "视频", "语音")
    opinion_kws = ("监管", "法案", "出口管制", "起诉", "抵制", "反对", "争议", "漏洞", "木马", "rce", "审计", "失准", "攻击", "裁员", "封杀")

    title_lower = title.lower()
    if category == "tip" or any(k in title_lower for k in guide_kws):
        return "经验教程"
    if any(k in text for k in opinion_kws) or category in ("opinion", "industry"):
        if not any(k in text for k in opinion_kws) and any(k in title_lower for k in ("发布", "上线", "推出")):
            return "评测体验"
        return "观点评论"
    if any(k in title_lower for k in buying_kws) or (
        "降价" in angle_set and "模型" not in title_lower and "发布" not in title_lower
    ):
        return "导购"
    if category in ("ai-models", "ai-products") or any(k in title_lower for k in review_kws):
        return "评测体验"
    return "观点评论"


def map_to_bitable_formats(
    *,
    bitable_category: BitableCategory,
    title: str,
    summary: str,
    is_multi_source: bool = False,
) -> tuple[BitableFormat, ...]:
    """根据内容分类与视听/破圈特征映射到既有表单多选：图文 / 视频。"""
    text = f"{title} {summary}".lower()
    visual_kws = ("视频", "语音", "声音", "动画", "机器人", "具身", "演示", "全双工", "sora", "veo", "猎奇")

    if any(k in text for k in visual_kws):
        return ("图文", "视频")
    if is_multi_source and bitable_category == "观点评论":
        return ("图文", "视频")
    if bitable_category in ("评测体验", "经验教程", "导购"):
        return ("图文",)
    return ("图文",)


def build_radar_table_rows(report: RadarReport, attachment_rel_path: str) -> list[TopicTableRow]:
    """方案 C 爆品拆条：每条达标爆品独立占 1 行，共享当期看板附件。"""
    rows: list[TopicTableRow] = []
    fill_date = _slash_date(report.run_date)

    for item in report.breakouts:
        rows.append(_candidate_to_row(item, fill_date, attachment_rel_path))
    return rows


def _candidate_to_row(item: BreakoutCandidate, fill_date: str, attachment_rel_path: str) -> TopicTableRow:
    cat = map_to_bitable_category(
        category=item.category,
        title=item.title,
        summary=item.summary,
        matched_angles=item.breakdown.matched_angles,
    )
    formats = map_to_bitable_formats(
        bitable_category=cat,
        title=item.title,
        summary=item.summary,
        is_multi_source=item.channel == "event",
    )
    tags_str = " / ".join(item.tags)
    remark_parts = [
        f"【爆品分 {item.breakdown.total_score:.1f}｜{tags_str}】",
        _compact_text(item.summary, 180),
    ]
    if item.story_url or item.aihot_url:
        remark_parts.append(f"AIHOT详情：{item.story_url or item.aihot_url}")

    key = f"radar:{fill_date}:{item.story_public_id or item.item_id}"
    return TopicTableRow(
        row_key=key,
        topic=f"【爆品】{item.title}",
        fill_date=fill_date,
        category=cat,
        formats=formats,
        reference_url=item.original_url or item.story_url or item.aihot_url,
        remark=" ".join(remark_parts),
        attachment_name=attachment_rel_path,
    )


def build_weekly_table_rows(brief: WeeklyBrief, attachment_rel_path: str) -> list[TopicTableRow]:
    """方案 C 周报汇总：每周复盘固定占 1 行总览，避免刷乱选题表。"""
    fill_date = _slash_date(brief.run_date)
    headline_hint = brief.official_headline or (
        brief.gem_picks[0].title if brief.gem_picks else "本周 AI 行业热点复盘"
    )
    topic = (
        f"【AI周报·{brief.week_label}】{len(brief.gem_picks)}条遗珠 + {len(brief.trend_packs)}组暗涌专题"
        f"（{_compact_text(headline_hint, 28)}）"
    )

    bullet_titles = [f"{i}.{g.title}" for i, g in enumerate(brief.gem_picks[:4], 1)]
    pack_names = [f"{p.theme_name}({p.item_count}条)" for p in brief.trend_packs]
    remark_parts = []
    if brief.official_overview:
        remark_parts.append(f"主线：{_compact_text(brief.official_overview, 110)}")
    if bullet_titles:
        remark_parts.append("遗珠：" + "；".join(bullet_titles))
    if pack_names:
        remark_parts.append("专题包：" + " / ".join(pack_names))

    ref_url = (
        brief.official_weekly_url
        or (brief.gem_picks[0].original_url if brief.gem_picks else "")
    )

    return [
        TopicTableRow(
            row_key=f"weekly:{brief.week_label}",
            topic=topic,
            fill_date=fill_date,
            category="观点评论",
            formats=("图文", "视频"),
            reference_url=ref_url,
            remark=" ｜ ".join(remark_parts),
            attachment_name=attachment_rel_path,
        )
    ]
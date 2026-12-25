"""核心数据契约模型（上游 AIHOT 响应实体 + 下游雷达/周报产出实体）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


def _as_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value).strip()


def _as_opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text if text else None


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_opt_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass(slots=True, frozen=True)
class RawItem:
    """AIHOT /api/v1/items 返回的单条资讯。"""

    id: str
    title: str
    original_title: str | None
    summary: str
    source_name: str
    aihot_url: str
    original_url: str
    published_at: str | None
    discovered_at: str
    category: str
    score: float | None
    selected: bool
    reason: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RawItem:
        source = data.get("source") if isinstance(data.get("source"), dict) else {}
        links = data.get("links") if isinstance(data.get("links"), dict) else {}
        return cls(
            id=_as_str(data.get("id")),
            title=_as_str(data.get("title")),
            original_title=_as_opt_str(data.get("originalTitle")),
            summary=_as_str(data.get("summary")),
            source_name=_as_str(source.get("name"), "未知信源"),
            aihot_url=_as_str(links.get("aihot")),
            original_url=_as_str(links.get("original")),
            published_at=_as_opt_str(data.get("publishedAt")),
            discovered_at=_as_str(data.get("discoveredAt")),
            category=_as_str(data.get("category"), "unknown"),
            score=_as_opt_float(data.get("score")),
            selected=bool(data.get("selected", False)),
            reason=_as_opt_str(data.get("reason")),
        )


@dataclass(slots=True, frozen=True)
class HotTopic:
    """AIHOT /api/v1/hot-topics 返回的热点榜事件。"""

    rank: int
    id: str
    story_public_id: str | None
    title: str
    source_name: str
    aihot_url: str
    original_url: str
    story_url: str | None
    source_count: int
    signal_count: int
    participant_count: int
    source_names: tuple[str, ...]
    latest_at: str

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HotTopic:
        source = data.get("source") if isinstance(data.get("source"), dict) else {}
        links = data.get("links") if isinstance(data.get("links"), dict) else {}
        raw_names = data.get("sourceNames")
        names = tuple(_as_str(n) for n in raw_names if _as_str(n)) if isinstance(raw_names, list) else ()
        return cls(
            rank=_as_int(data.get("rank"), 10),
            id=_as_str(data.get("id")),
            story_public_id=_as_opt_str(data.get("storyPublicId")),
            title=_as_str(data.get("title")),
            source_name=_as_str(source.get("name"), "未知信源"),
            aihot_url=_as_str(links.get("aihot")),
            original_url=_as_str(links.get("original")),
            story_url=_as_opt_str(links.get("story")),
            source_count=_as_int(data.get("sourceCount"), 0),
            signal_count=_as_int(data.get("signalCount"), 0),
            participant_count=_as_int(data.get("participantCount"), 0),
            source_names=names,
            latest_at=_as_str(data.get("latestAt")),
        )


@dataclass(slots=True, frozen=True)
class StoryReport:
    """事件时间线中的单篇报道，包含是否一手官方信源标记。"""

    id: str
    title: str
    summary: str
    source_name: str
    first_party: bool
    published_at: str
    aihot_url: str
    original_url: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StoryReport:
        source = data.get("source") if isinstance(data.get("source"), dict) else {}
        links = data.get("links") if isinstance(data.get("links"), dict) else {}
        return cls(
            id=_as_str(data.get("id")),
            title=_as_str(data.get("title")),
            summary=_as_str(data.get("summary")),
            source_name=_as_str(source.get("name"), "未知信源"),
            first_party=bool(source.get("firstParty", False)),
            published_at=_as_str(data.get("publishedAt")),
            aihot_url=_as_str(links.get("aihot")),
            original_url=_as_opt_str(links.get("original")),
        )


@dataclass(slots=True, frozen=True)
class StoryDetail:
    """AIHOT /api/v1/stories/{publicId} 返回的多信源事件详情与综述。"""

    public_id: str
    title: str
    status: str
    source_count: int
    report_count: int
    first_report_at: str
    latest_at: str
    latest: str
    digest: str | None
    digest_updated_at: str | None
    aihot_url: str
    reports: tuple[StoryReport, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StoryDetail:
        links = data.get("links") if isinstance(data.get("links"), dict) else {}
        raw_reports = data.get("reports")
        reports = (
            tuple(StoryReport.from_dict(r) for r in raw_reports if isinstance(r, dict))
            if isinstance(raw_reports, list)
            else ()
        )
        return cls(
            public_id=_as_str(data.get("publicId")),
            title=_as_str(data.get("title")),
            status=_as_str(data.get("status"), "active"),
            source_count=_as_int(data.get("sourceCount"), 0),
            report_count=_as_int(data.get("reportCount"), len(reports)),
            first_report_at=_as_str(data.get("firstReportAt")),
            latest_at=_as_str(data.get("latestAt")),
            latest=_as_str(data.get("latest")),
            digest=_as_opt_str(data.get("digest")),
            digest_updated_at=_as_opt_str(data.get("digestUpdatedAt")),
            aihot_url=_as_str(links.get("aihot")),
            reports=reports,
        )


@dataclass(slots=True, frozen=True)
class WeeklyReportItem:
    """AIHOT 周报单个栏目下的重点条目。"""

    id: str | None
    title: str
    summary: str
    source_name: str
    aihot_url: str | None
    original_url: str
    published_at: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WeeklyReportItem:
        source = data.get("source") if isinstance(data.get("source"), dict) else {}
        links = data.get("links") if isinstance(data.get("links"), dict) else {}
        return cls(
            id=_as_opt_str(data.get("id")),
            title=_as_str(data.get("title")),
            summary=_as_str(data.get("summary")),
            source_name=_as_str(source.get("name"), "未知信源"),
            aihot_url=_as_opt_str(links.get("aihot")),
            original_url=_as_str(links.get("original")),
            published_at=_as_opt_str(data.get("publishedAt")),
        )


@dataclass(slots=True, frozen=True)
class WeeklySection:
    """AIHOT 周报中的单个栏目。"""

    label: str
    summary: str | None
    items: tuple[WeeklyReportItem, ...]

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WeeklySection:
        raw_items = data.get("items")
        items = (
            tuple(WeeklyReportItem.from_dict(x) for x in raw_items if isinstance(x, dict))
            if isinstance(raw_items, list)
            else ()
        )
        return cls(
            label=_as_str(data.get("label")),
            summary=_as_opt_str(data.get("summary")),
            items=items,
        )


@dataclass(slots=True, frozen=True)
class WeeklyReport:
    """AIHOT /api/v1/weeklies/latest 返回的官方周报结构。"""

    week: str
    headline: str | None
    overview: str | None
    sections: tuple[WeeklySection, ...]
    aihot_url: str | None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> WeeklyReport:
        links = data.get("links") if isinstance(data.get("links"), dict) else {}
        raw_sections = data.get("sections")
        sections = (
            tuple(WeeklySection.from_dict(s) for s in raw_sections if isinstance(s, dict))
            if isinstance(raw_sections, list)
            else ()
        )
        return cls(
            week=_as_str(data.get("week")),
            headline=_as_opt_str(data.get("headline")),
            overview=_as_opt_str(data.get("overview")),
            sections=sections,
            aihot_url=_as_opt_str(links.get("aihot")),
        )


# === 推荐产出与评估结果模型 ===


@dataclass(slots=True, frozen=True)
class ScoreBreakdown:
    """完全透明可解释的得分拆解结构，供预览校准页展示。"""

    base_score: float
    category_weight: float
    weighted_base: float
    entity_bonus: float
    angle_bonus: float
    freshness_bonus: float
    total_score: float
    matched_entities: tuple[str, ...] = ()
    matched_angles: tuple[str, ...] = ()
    formula_note: str = ""


@dataclass(slots=True, frozen=True)
class GateDecision:
    """爆品双通道准入闸门的判定结果与分差解释。"""

    passed: bool
    channel: Literal["event", "item"]
    reasons: tuple[str, ...]
    threshold_target: float
    gap_to_threshold: float


@dataclass(slots=True, frozen=True)
class BreakoutCandidate:
    """经过大众媒体势能评估与爆品闸门判定的候选/达标爆品。"""

    item_id: str
    story_public_id: str | None
    channel: Literal["event", "item"]
    title: str
    summary: str
    reason: str | None
    category: str
    source_name: str
    source_names: tuple[str, ...]
    source_count: int
    participant_count: int
    report_count: int
    published_at: str | None
    aihot_url: str
    original_url: str
    story_url: str | None
    reports: tuple[StoryReport, ...]
    tags: tuple[str, ...]
    suggested_format: str
    surge_delta: int
    breakdown: ScoreBreakdown
    gate: GateDecision


@dataclass(slots=True, frozen=True)
class RadarReport:
    """轨道一：爆品雷达单次巡检产出。"""

    generated_at: str
    run_date: str
    timezone: str
    breakouts: tuple[BreakoutCandidate, ...]
    near_miss_candidates: tuple[BreakoutCandidate, ...]
    stats: dict[str, int | float | str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


@dataclass(slots=True, frozen=True)
class HistoricalAlertRef:
    """周报中用于回放上周已预警爆品的精简索引条目。"""

    key: str
    kind: Literal["event", "item"]
    title: str
    pushed_date: str
    aihot_url: str
    original_url: str
    tags: tuple[str, ...] = ()


@dataclass(slots=True, frozen=True)
class WeeklyGemPick:
    """周报中从过去 7 天重排筛选出的高质媒体遗珠。"""

    item_id: str
    title: str
    summary: str
    reason: str | None
    category: str
    source_name: str
    published_at: str | None
    aihot_url: str
    original_url: str
    tags: tuple[str, ...]
    suggested_format: str
    breakdown: ScoreBreakdown


@dataclass(slots=True, frozen=True)
class TrendPack:
    """基于过去 7 天持续发酵主题打包的专题素材包。"""

    theme_id: str
    theme_name: str
    description: str
    item_count: int
    distinct_days: int
    avg_score: float
    items: tuple[RawItem, ...]


@dataclass(slots=True, frozen=True)
class WeeklyBrief:
    """轨道二：每周选题复盘完整产出。"""

    generated_at: str
    run_date: str
    week_label: str
    timezone: str
    official_headline: str | None
    official_overview: str | None
    official_weekly_url: str | None
    recent_alerts: tuple[HistoricalAlertRef, ...]
    gem_picks: tuple[WeeklyGemPick, ...]
    trend_packs: tuple[TrendPack, ...]
    stats: dict[str, int | float | str] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()

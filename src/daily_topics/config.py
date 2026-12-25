"""基于标准库 tomllib 的强类型配置加载与校验模块。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tomllib
from typing import Any


class ConfigError(ValueError):
    """配置文件缺失或参数非法时抛出。"""


@dataclass(slots=True, frozen=True)
class ApiConfig:
    base_url: str
    timeout_seconds: int
    max_requests_per_run: int
    max_story_fetches: int
    max_7d_pages: int
    cache_path: str


@dataclass(slots=True, frozen=True)
class DeliveryConfig:
    push_enabled: bool
    timezone: str
    output_dir: str
    history_path: str
    feishu_max_bytes: int


@dataclass(slots=True, frozen=True)
class LocalBoardConfig:
    export_dir: str
    export_csv: bool
    build_index: bool
    silent_when_no_breakout: bool


@dataclass(slots=True, frozen=True)
class FeishuBitableConfig:
    topic_field: str
    date_field: str
    category_field: str
    format_field: str
    reference_field: str
    remark_field: str
    attachment_field: str
    upload_formats: tuple[str, ...]
    reuse_empty_rows: bool = True


@dataclass(slots=True, frozen=True)
class RadarConfig:
    min_event_sources: int
    min_event_participants: int
    min_event_score: float
    min_item_raw_score: float
    min_item_media_score: float
    restricted_categories: tuple[str, ...]
    exempt_paper_raw_score: float
    max_alerts_per_run: int
    candidate_preview_limit: int


@dataclass(slots=True, frozen=True)
class WeeklyConfig:
    gem_picks_limit: int
    trend_packs_limit: int
    trend_min_items: int
    trend_min_days: int
    trend_min_score: float
    trend_items_per_pack: int
    max_paper_in_gems: int


@dataclass(slots=True, frozen=True)
class DedupConfig:
    item_cooldown_days: int
    story_cooldown_days: int
    story_surge_delta: int
    history_retention_days: int
    title_similarity_threshold: float


@dataclass(slots=True, frozen=True)
class ScoringConfig:
    max_entity_bonus: float
    max_angle_bonus: float
    freshness_hours: int
    freshness_bonus: float
    paper_high_score_exempt: float
    paper_exempt_weight: float
    category_weights: dict[str, float]
    entities: dict[str, float]
    angle_keywords: dict[str, float]


@dataclass(slots=True, frozen=True)
class TrendThemeConfig:
    id: str
    name: str
    description: str
    keywords: tuple[str, ...]
    categories: tuple[str, ...]


@dataclass(slots=True, frozen=True)
class AppConfig:
    api: ApiConfig
    delivery: DeliveryConfig
    local_board: LocalBoardConfig
    feishu_bitable: FeishuBitableConfig
    radar: RadarConfig
    weekly: WeeklyConfig
    dedup: DedupConfig
    scoring: ScoringConfig
    trend_themes: tuple[TrendThemeConfig, ...]


def _require_section(raw: dict[str, Any], name: str) -> dict[str, Any]:
    section = raw.get(name)
    if not isinstance(section, dict):
        raise ConfigError(f"配置文件缺少必需的配置节: [{name}]")
    return section


def _positive_int(value: Any, field_name: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigError(f"配置项 {field_name} 必须为 >= {minimum} 的整数，当前值: {value!r}")
    return value


def _non_negative_float(value: Any, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or float(value) < 0:
        raise ConfigError(f"配置项 {field_name} 必须为非负数值，当前值: {value!r}")
    return float(value)


def _float_map(raw_map: Any, field_name: str) -> dict[str, float]:
    if not isinstance(raw_map, dict):
        raise ConfigError(f"配置项 {field_name} 必须为键值映射表")
    parsed: dict[str, float] = {}
    for k, v in raw_map.items():
        parsed[str(k)] = _non_negative_float(v, f"{field_name}.{k}")
    return parsed


def load_config(path: str | Path = "config.toml") -> AppConfig:
    """读取并校验 TOML 配置文件。"""
    config_path = Path(path)
    if not config_path.is_file():
        raise ConfigError(f"未找到配置文件: {config_path}")

    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"解析配置文件失败 ({config_path}): {exc}") from exc

    api_raw = _require_section(raw, "api")
    delivery_raw = _require_section(raw, "delivery")
    radar_raw = _require_section(raw, "radar")
    weekly_raw = _require_section(raw, "weekly")
    dedup_raw = _require_section(raw, "dedup")
    scoring_raw = _require_section(raw, "scoring")

    base_url = str(api_raw.get("base_url", "")).strip().rstrip("/")
    if not base_url.startswith(("http://", "https://")):
        raise ConfigError(f"api.base_url 必须为合法 HTTP(S) URL，当前值: {base_url!r}")

    api = ApiConfig(
        base_url=base_url,
        timeout_seconds=_positive_int(api_raw.get("timeout_seconds", 15), "api.timeout_seconds"),
        max_requests_per_run=_positive_int(api_raw.get("max_requests_per_run", 25), "api.max_requests_per_run"),
        max_story_fetches=_positive_int(api_raw.get("max_story_fetches", 5), "api.max_story_fetches", minimum=0),
        max_7d_pages=_positive_int(api_raw.get("max_7d_pages", 2), "api.max_7d_pages"),
        cache_path=str(api_raw.get("cache_path", ".cache/etag_cache.json")).strip(),
    )

    delivery = DeliveryConfig(
        push_enabled=bool(delivery_raw.get("push_enabled", False)),
        timezone=str(delivery_raw.get("timezone", "Asia/Shanghai")).strip() or "Asia/Shanghai",
        output_dir=str(delivery_raw.get("output_dir", "output")).strip() or "output",
        history_path=str(delivery_raw.get("history_path", "data/history.json")).strip() or "data/history.json",
        feishu_max_bytes=_positive_int(
            delivery_raw.get("feishu_max_bytes", 26000), "delivery.feishu_max_bytes", minimum=2048
        ),
    )

    local_raw = raw.get("local_board") if isinstance(raw.get("local_board"), dict) else {}
    local_board = LocalBoardConfig(
        export_dir=str(local_raw.get("export_dir", "boards")).strip() or "boards",
        export_csv=bool(local_raw.get("export_csv", True)),
        build_index=bool(local_raw.get("build_index", True)),
        silent_when_no_breakout=bool(local_raw.get("silent_when_no_breakout", True)),
    )

    bitable_raw = raw.get("feishu_bitable") if isinstance(raw.get("feishu_bitable"), dict) else {}
    raw_formats = bitable_raw.get("upload_formats", ["html", "md"])
    if not isinstance(raw_formats, list):
        raise ConfigError("feishu_bitable.upload_formats 必须为字符串数组")
    upload_formats = tuple(
        str(f).strip().lower() for f in raw_formats if str(f).strip().lower() in ("html", "md")
    )
    feishu_bitable = FeishuBitableConfig(
        topic_field=str(bitable_raw.get("topic_field", "主题/热点")).strip() or "主题/热点",
        date_field=str(bitable_raw.get("date_field", "填表日期")).strip() or "填表日期",
        category_field=str(bitable_raw.get("category_field", "内容分类")).strip() or "内容分类",
        format_field=str(bitable_raw.get("format_field", "内容形式")).strip() or "内容形式",
        reference_field=str(bitable_raw.get("reference_field", "参考资料")).strip() or "参考资料",
        remark_field=str(bitable_raw.get("remark_field", "备注")).strip() or "备注",
        attachment_field=str(bitable_raw.get("attachment_field", "预览报告")).strip() or "预览报告",
        upload_formats=upload_formats,
        reuse_empty_rows=bool(bitable_raw.get("reuse_empty_rows", True)),
    )

    restricted = radar_raw.get("restricted_categories", ["paper", "tip"])
    if not isinstance(restricted, list):
        raise ConfigError("radar.restricted_categories 必须为字符串数组")

    radar = RadarConfig(
        min_event_sources=_positive_int(radar_raw.get("min_event_sources", 3), "radar.min_event_sources"),
        min_event_participants=_positive_int(
            radar_raw.get("min_event_participants", 14), "radar.min_event_participants", minimum=0
        ),
        min_event_score=_non_negative_float(radar_raw.get("min_event_score", 82.0), "radar.min_event_score"),
        min_item_raw_score=_non_negative_float(
            radar_raw.get("min_item_raw_score", 84.0), "radar.min_item_raw_score"
        ),
        min_item_media_score=_non_negative_float(
            radar_raw.get("min_item_media_score", 92.0), "radar.min_item_media_score"
        ),
        restricted_categories=tuple(str(c).strip() for c in restricted if str(c).strip()),
        exempt_paper_raw_score=_non_negative_float(
            radar_raw.get("exempt_paper_raw_score", 90.0), "radar.exempt_paper_raw_score"
        ),
        max_alerts_per_run=_positive_int(radar_raw.get("max_alerts_per_run", 3), "radar.max_alerts_per_run"),
        candidate_preview_limit=_positive_int(
            radar_raw.get("candidate_preview_limit", 8), "radar.candidate_preview_limit", minimum=0
        ),
    )

    weekly = WeeklyConfig(
        gem_picks_limit=_positive_int(weekly_raw.get("gem_picks_limit", 6), "weekly.gem_picks_limit"),
        trend_packs_limit=_positive_int(weekly_raw.get("trend_packs_limit", 3), "weekly.trend_packs_limit", minimum=0),
        trend_min_items=_positive_int(weekly_raw.get("trend_min_items", 3), "weekly.trend_min_items"),
        trend_min_days=_positive_int(weekly_raw.get("trend_min_days", 2), "weekly.trend_min_days"),
        trend_min_score=_non_negative_float(weekly_raw.get("trend_min_score", 68.0), "weekly.trend_min_score"),
        trend_items_per_pack=_positive_int(
            weekly_raw.get("trend_items_per_pack", 4), "weekly.trend_items_per_pack"
        ),
        max_paper_in_gems=_positive_int(weekly_raw.get("max_paper_in_gems", 1), "weekly.max_paper_in_gems", minimum=0),
    )

    sim_threshold = _non_negative_float(
        dedup_raw.get("title_similarity_threshold", 0.52), "dedup.title_similarity_threshold"
    )
    if sim_threshold > 1.0:
        raise ConfigError("dedup.title_similarity_threshold 必须在 [0, 1] 之间")

    dedup = DedupConfig(
        item_cooldown_days=_positive_int(dedup_raw.get("item_cooldown_days", 14), "dedup.item_cooldown_days"),
        story_cooldown_days=_positive_int(dedup_raw.get("story_cooldown_days", 7), "dedup.story_cooldown_days"),
        story_surge_delta=_positive_int(dedup_raw.get("story_surge_delta", 3), "dedup.story_surge_delta"),
        history_retention_days=_positive_int(
            dedup_raw.get("history_retention_days", 35), "dedup.history_retention_days"
        ),
        title_similarity_threshold=sim_threshold,
    )

    scoring = ScoringConfig(
        max_entity_bonus=_non_negative_float(scoring_raw.get("max_entity_bonus", 10.0), "scoring.max_entity_bonus"),
        max_angle_bonus=_non_negative_float(scoring_raw.get("max_angle_bonus", 8.0), "scoring.max_angle_bonus"),
        freshness_hours=_positive_int(scoring_raw.get("freshness_hours", 12), "scoring.freshness_hours"),
        freshness_bonus=_non_negative_float(scoring_raw.get("freshness_bonus", 2.0), "scoring.freshness_bonus"),
        paper_high_score_exempt=_non_negative_float(
            scoring_raw.get("paper_high_score_exempt", 90.0), "scoring.paper_high_score_exempt"
        ),
        paper_exempt_weight=_non_negative_float(
            scoring_raw.get("paper_exempt_weight", 1.02), "scoring.paper_exempt_weight"
        ),
        category_weights=_float_map(scoring_raw.get("category_weights", {}), "scoring.category_weights"),
        entities=_float_map(scoring_raw.get("entities", {}), "scoring.entities"),
        angle_keywords=_float_map(scoring_raw.get("angle_keywords", {}), "scoring.angle_keywords"),
    )

    themes_raw = raw.get("trends", {}).get("themes", []) if isinstance(raw.get("trends"), dict) else []
    if not isinstance(themes_raw, list):
        raise ConfigError("trends.themes 必须为表数组")

    themes: list[TrendThemeConfig] = []
    for idx, t in enumerate(themes_raw):
        if not isinstance(t, dict):
            raise ConfigError(f"trends.themes[{idx}] 必须为对象")
        tid = str(t.get("id", "")).strip()
        name = str(t.get("name", "")).strip()
        if not tid or not name:
            raise ConfigError(f"trends.themes[{idx}] 缺少 id 或 name")
        kws = tuple(str(k).strip() for k in t.get("keywords", []) if str(k).strip())
        cats = tuple(str(c).strip() for c in t.get("categories", []) if str(c).strip())
        themes.append(
            TrendThemeConfig(
                id=tid,
                name=name,
                description=str(t.get("description", "")).strip(),
                keywords=kws,
                categories=cats,
            )
        )

    return AppConfig(
        api=api,
        delivery=delivery,
        local_board=local_board,
        feishu_bitable=feishu_bitable,
        radar=radar,
        weekly=weekly,
        dedup=dedup,
        scoring=scoring,
        trend_themes=tuple(themes),
    )
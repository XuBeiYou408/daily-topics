"""双轨制业务编排器：轨道一（平日爆品雷达）+ 轨道二（每周选题复盘）。"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import logging
from zoneinfo import ZoneInfo

from daily_topics.client import AIHotClient, AIHotClientError
from daily_topics.config import AppConfig
from daily_topics.models import (
    BreakoutCandidate,
    RadarReport,
    StoryDetail,
    WeeklyBrief,
    WeeklyGemPick,
)
from daily_topics.scoring import (
    classify_tags_and_format,
    evaluate_event_candidate,
    evaluate_item_candidate,
    is_similar_to_any,
    normalize_url,
    score_raw_item,
)
from daily_topics.state import HistoryStore
from daily_topics.trends import build_trend_packs, deduplicate_raw_items

logger = logging.getLogger(__name__)


def _now_in_tz(tz_name: str, now: datetime | None = None) -> datetime:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone(timedelta(hours=8))
    base = now if now is not None else datetime.now(timezone.utc)
    if base.tzinfo is None:
        base = base.replace(tzinfo=timezone.utc)
    return base.astimezone(tz)


def run_radar_pipeline(
    config: AppConfig,
    client: AIHotClient,
    history: HistoryStore,
    *,
    now: datetime | None = None,
) -> RadarReport:
    """执行轨道一：爆品雷达巡检，产出达标爆品与未过线阈值校准候选。"""
    local_now = _now_in_tz(config.delivery.timezone, now)
    today = local_now.date()
    warnings: list[str] = []

    hot_topics = client.get_hot_topics()
    items_24h = client.get_selected_items("24h", max_pages=1, limit=100)

    # 仅对有潜力达标或排名前列的热榜事件拉取 StoryDetail（控制上游请求数）
    stories: dict[str, StoryDetail] = {}
    story_candidates = sorted(
        [t for t in hot_topics if t.story_public_id],
        key=lambda t: (t.source_count >= config.radar.min_event_sources, -t.rank),
        reverse=True,
    )[: config.api.max_story_fetches]

    for topic in story_candidates:
        if not topic.story_public_id:
            continue
        try:
            stories[topic.story_public_id] = client.get_story(topic.story_public_id)
        except AIHotClientError as exc:
            msg = f"获取事件详情失败 ({topic.story_public_id}): {exc}"
            logger.warning(msg)
            warnings.append(msg)

    event_candidates: list[BreakoutCandidate] = []
    for topic in hot_topics:
        story = stories.get(topic.story_public_id) if topic.story_public_id else None
        event_candidates.append(evaluate_event_candidate(topic, story, config, history, today))

    # 收集已被热榜事件覆盖的 ID、URL 与标题，避免同一事件在通道 B 重复出现
    covered_ids: set[str] = set()
    covered_urls: set[str] = set()
    covered_titles: list[str] = []

    passed_events = [c for c in event_candidates if c.gate.passed]
    for ev in passed_events:
        if ev.item_id:
            covered_ids.add(ev.item_id)
        if ev.original_url:
            covered_urls.add(normalize_url(ev.original_url))
        covered_titles.append(ev.title)
        for rep in ev.reports:
            if rep.id:
                covered_ids.add(rep.id)
            if rep.original_url:
                covered_urls.add(normalize_url(rep.original_url))
            covered_titles.append(rep.title)

    # 通道 B 评估 24h selected（先跳过与已达标事件重复的条目）
    item_candidates: list[BreakoutCandidate] = []
    seen_item_titles: list[str] = list(covered_titles)
    for raw in sorted(items_24h, key=lambda x: float(x.score or 0.0), reverse=True):
        if raw.id in covered_ids:
            continue
        norm_url = normalize_url(raw.original_url)
        if norm_url and norm_url in covered_urls:
            continue
        if is_similar_to_any(raw.title, seen_item_titles, config.dedup.title_similarity_threshold):
            continue

        cand = evaluate_item_candidate(raw, config, history, today, local_now)
        item_candidates.append(cand)
        seen_item_titles.append(raw.title)

    all_passed = sorted(
        [c for c in event_candidates + item_candidates if c.gate.passed],
        key=lambda c: (c.channel == "event", c.breakdown.total_score),
        reverse=True,
    )

    # 对最终爆品列表再做一次温和标题防撞车，并按配额截取
    final_breakouts: list[BreakoutCandidate] = []
    overflow_passed: list[BreakoutCandidate] = []
    final_titles: list[str] = []
    for cand in all_passed:
        if is_similar_to_any(cand.title, final_titles, config.dedup.title_similarity_threshold):
            continue
        if len(final_breakouts) < config.radar.max_alerts_per_run:
            final_breakouts.append(cand)
            final_titles.append(cand.title)
        else:
            overflow_passed.append(cand)

    # 整理“未过线候选观察区”，按距离阈值由近到远排序，便于幼麟在 HTML 预览页校准阈值
    raw_near_misses = [c for c in event_candidates + item_candidates if not c.gate.passed]
    raw_near_misses.sort(
        key=lambda c: (
            any("冷却期已推" in r for r in c.gate.reasons),
            -c.gate.gap_to_threshold,
            -c.breakdown.total_score,
        )
    )

    near_misses: list[BreakoutCandidate] = []
    near_titles = list(final_titles)
    for cand in overflow_passed:
        if is_similar_to_any(cand.title, near_titles, config.dedup.title_similarity_threshold):
            continue
        overflow_gate = replace(
            cand.gate,
            passed=False,
            reasons=(
                f"已过爆品线，因单次最多推送 Top {config.radar.max_alerts_per_run} 条配额满而进入候补",
                *cand.gate.reasons,
            ),
        )
        near_misses.append(replace(cand, gate=overflow_gate))
        near_titles.append(cand.title)
        if len(near_misses) >= config.radar.candidate_preview_limit:
            break

    for cand in raw_near_misses:
        if len(near_misses) >= config.radar.candidate_preview_limit:
            break
        if is_similar_to_any(cand.title, near_titles, config.dedup.title_similarity_threshold):
            continue
        near_misses.append(cand)
        near_titles.append(cand.title)

    stats: dict[str, int | float | str] = {
        "hot_topics_scanned": len(hot_topics),
        "stories_fetched": len(stories),
        "items_24h_scanned": len(items_24h),
        "breakouts_count": len(final_breakouts),
        "near_miss_count": len(near_misses),
        "api_requests": client.request_count,
        "cache_hits": client.cache_hits,
    }

    return RadarReport(
        generated_at=local_now.replace(microsecond=0).isoformat(),
        run_date=today.isoformat(),
        timezone=config.delivery.timezone,
        breakouts=tuple(final_breakouts),
        near_miss_candidates=tuple(near_misses),
        stats=stats,
        warnings=tuple(warnings),
    )


def run_weekly_pipeline(
    config: AppConfig,
    client: AIHotClient,
    history: HistoryStore,
    *,
    now: datetime | None = None,
) -> WeeklyBrief:
    """执行轨道二：每周选题复盘（官方周报总述 + 爆品索引 + 媒体遗珠 + 7 天暗涌专题包）。"""
    local_now = _now_in_tz(config.delivery.timezone, now)
    today = local_now.date()
    warnings: list[str] = []

    official_weekly = None
    try:
        official_weekly = client.get_latest_weekly()
    except AIHotClientError as exc:
        msg = f"获取 AIHOT 官方周报失败，将降级仅基于 7d 精选生成: {exc}"
        logger.warning(msg)
        warnings.append(msg)

    items_7d = client.get_selected_items("7d", max_pages=config.api.max_7d_pages, limit=100)

    iso_year, iso_week, _ = today.isocalendar()
    week_label = (
        official_weekly.week
        if official_weekly and official_weekly.week
        else f"{iso_year}-W{iso_week:02d}"
    )

    recent_alerts = history.get_recent_alerts(today, days=7)
    alerted_ids = history.recent_alerted_item_ids(today, days=7)
    alerted_titles = [a.title for a in recent_alerts if a.title]
    alerted_urls = {normalize_url(a.original_url) for a in recent_alerts if a.original_url}

    # 先对 7 天池做同事件去重，再计算大众媒体分挑选遗珠
    deduped_7d = deduplicate_raw_items(items_7d, config.dedup.title_similarity_threshold)
    scored_gems: list[WeeklyGemPick] = []

    for raw in deduped_7d:
        if raw.id in alerted_ids:
            continue
        norm_url = normalize_url(raw.original_url)
        if norm_url and norm_url in alerted_urls:
            continue
        if is_similar_to_any(raw.title, alerted_titles, config.dedup.title_similarity_threshold):
            continue

        breakdown = score_raw_item(raw, config.scoring, local_now)
        tags, suggested_format = classify_tags_and_format(
            category=raw.category,
            title=raw.title,
            summary=raw.summary,
            matched_angles=breakdown.matched_angles,
            is_multi_source=False,
        )
        scored_gems.append(
            WeeklyGemPick(
                item_id=raw.id,
                title=raw.title,
                summary=raw.summary,
                reason=raw.reason,
                category=raw.category,
                source_name=raw.source_name,
                published_at=raw.published_at or raw.discovered_at,
                aihot_url=raw.aihot_url,
                original_url=raw.original_url,
                tags=tags,
                suggested_format=suggested_format,
                breakdown=breakdown,
            )
        )

    scored_gems.sort(key=lambda g: g.breakdown.total_score, reverse=True)

    final_gems: list[WeeklyGemPick] = []
    paper_count = 0
    for gem in scored_gems:
        if gem.category == "paper":
            if paper_count >= config.weekly.max_paper_in_gems:
                continue
            paper_count += 1
        final_gems.append(gem)
        if len(final_gems) >= config.weekly.gem_picks_limit:
            break

    trend_packs = build_trend_packs(items_7d, config)

    stats: dict[str, int | float | str] = {
        "items_7d_scanned": len(items_7d),
        "items_7d_deduped": len(deduped_7d),
        "recent_alerts_count": len(recent_alerts),
        "gem_picks_count": len(final_gems),
        "trend_packs_count": len(trend_packs),
        "api_requests": client.request_count,
        "cache_hits": client.cache_hits,
    }

    return WeeklyBrief(
        generated_at=local_now.replace(microsecond=0).isoformat(),
        run_date=today.isoformat(),
        week_label=week_label,
        timezone=config.delivery.timezone,
        official_headline=official_weekly.headline if official_weekly else None,
        official_overview=official_weekly.overview if official_weekly else None,
        official_weekly_url=official_weekly.aihot_url if official_weekly else None,
        recent_alerts=tuple(recent_alerts),
        gem_picks=tuple(final_gems),
        trend_packs=tuple(trend_packs),
        stats=stats,
        warnings=tuple(warnings),
    )

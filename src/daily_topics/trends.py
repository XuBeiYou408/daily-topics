"""基于过去 7 天精选池的暗涌专题素材包聚合引擎。"""

from __future__ import annotations

from daily_topics.config import AppConfig
from daily_topics.models import RawItem, TrendPack
from daily_topics.scoring import (
    is_similar_to_any,
    normalize_url,
    to_local_date_str,
)


def deduplicate_raw_items(items: list[RawItem], similarity_threshold: float) -> list[RawItem]:
    """按原生分降序对同一事件的多渠道报道去重，保留最高分代表。"""
    ordered = sorted(
        items,
        key=lambda x: (float(x.score or 0.0), x.published_at or x.discovered_at),
        reverse=True,
    )
    kept: list[RawItem] = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    seen_titles: list[str] = []

    for item in ordered:
        if item.id and item.id in seen_ids:
            continue
        norm_url = normalize_url(item.original_url)
        if norm_url and norm_url in seen_urls:
            continue
        if is_similar_to_any(item.title, seen_titles, similarity_threshold):
            continue

        kept.append(item)
        if item.id:
            seen_ids.add(item.id)
        if norm_url:
            seen_urls.add(norm_url)
        seen_titles.append(item.title)

    return kept


def _theme_match_score(item: RawItem, keywords: tuple[str, ...], categories: tuple[str, ...]) -> int:
    text = f"{item.title} {item.summary} {item.reason or ''}".lower()
    kw_hits = sum(1 for kw in keywords if kw.lower() in text)
    if kw_hits == 0:
        return 0
    cat_bonus = 1 if (not categories or item.category in categories) else 0
    return kw_hits * 2 + cat_bonus


def build_trend_packs(items_7d: list[RawItem], config: AppConfig) -> list[TrendPack]:
    """从过去 7 天高分精选里聚合持续发酵（跨多日、多条动态）的专题素材包。"""
    weekly_cfg = config.weekly
    if weekly_cfg.trend_packs_limit <= 0 or not config.trend_themes:
        return []

    eligible = [
        item
        for item in items_7d
        if (item.score or 0.0) >= weekly_cfg.trend_min_score
    ]
    deduped = deduplicate_raw_items(eligible, config.dedup.title_similarity_threshold)

    # 每条新闻归入匹配度最高的单一主题，避免同一个大新闻出现在所有专题包里重复凑数
    buckets: dict[str, list[RawItem]] = {theme.id: [] for theme in config.trend_themes}
    for item in deduped:
        best_theme_id: str | None = None
        best_score = 0
        for theme in config.trend_themes:
            score = _theme_match_score(item, theme.keywords, theme.categories)
            if score > best_score:
                best_score = score
                best_theme_id = theme.id
        if best_theme_id and best_score >= 2:
            buckets[best_theme_id].append(item)

    packs: list[TrendPack] = []
    for theme in config.trend_themes:
        matched_items = buckets.get(theme.id, [])
        if len(matched_items) < weekly_cfg.trend_min_items:
            continue

        days = {
            d
            for item in matched_items
            if (d := to_local_date_str(item.published_at or item.discovered_at, config.delivery.timezone))
        }
        distinct_days = len(days)
        if distinct_days < weekly_cfg.trend_min_days:
            continue

        avg_score = round(sum(float(i.score or 0.0) for i in matched_items) / len(matched_items), 1)
        top_items = tuple(
            sorted(
                matched_items,
                key=lambda x: (float(x.score or 0.0), x.published_at or x.discovered_at),
                reverse=True,
            )[: weekly_cfg.trend_items_per_pack]
        )

        packs.append(
            TrendPack(
                theme_id=theme.id,
                theme_name=theme.name,
                description=theme.description,
                item_count=len(matched_items),
                distinct_days=distinct_days,
                avg_score=avg_score,
                items=top_items,
            )
        )

    packs.sort(
        key=lambda p: (p.item_count * 10.0 + p.distinct_days * 8.0 + p.avg_score * 0.5),
        reverse=True,
    )
    return packs[: weekly_cfg.trend_packs_limit]
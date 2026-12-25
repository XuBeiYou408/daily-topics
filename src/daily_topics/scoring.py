"""大众媒体零大模型评分引擎、双通道爆品闸门、去重与标签载体映射。"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import re
from zoneinfo import ZoneInfo

from daily_topics.config import AppConfig, ScoringConfig
from daily_topics.models import (
    BreakoutCandidate,
    GateDecision,
    HotTopic,
    RawItem,
    ScoreBreakdown,
    StoryDetail,
)
from daily_topics.state import HistoryStore

_ASCII_WORD_RE = re.compile(r"^[A-Za-z0-9._+-]+$")
_NON_ALNUM_ZH_RE = re.compile(r"[^\u4e00-\u9fffA-Za-z0-9]+")
_EN_TOKEN_RE = re.compile(r"[a-z0-9]+")
_ZH_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")


def parse_iso_datetime(value: str | None) -> datetime | None:
    """安全解析 ISO-8601 UTC/带偏移时间字符串。"""
    if not value:
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def to_local_date_str(iso_str: str | None, tz_name: str) -> str | None:
    dt = parse_iso_datetime(iso_str)
    if dt is None:
        return None
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = timezone(timedelta(hours=8))
    return dt.astimezone(tz).date().isoformat()


def normalize_url(url: str | None) -> str:
    if not url:
        return ""
    cleaned = url.strip().lower().rstrip("/")
    for prefix in ("https://", "http://"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :]
            break
    if cleaned.startswith("www."):
        cleaned = cleaned[4:]
    return cleaned


def title_tokens(title: str) -> set[str]:
    """生成混合中英文的轻量特征集合（中文 2-gram + 英文数字词）。"""
    lowered = title.lower()
    tokens: set[str] = set()
    for token in _EN_TOKEN_RE.findall(lowered):
        if len(token) >= 2:
            tokens.add(token)
    for run in _ZH_RUN_RE.findall(lowered):
        if len(run) == 1:
            tokens.add(run)
        else:
            for i in range(len(run) - 1):
                tokens.add(run[i : i + 2])
    return tokens


def title_similarity(title_a: str, title_b: str) -> float:
    """计算两个新闻标题的 Jaccard 相似度，用于识别同题不同渠道报道。"""
    norm_a = _NON_ALNUM_ZH_RE.sub("", title_a.lower())
    norm_b = _NON_ALNUM_ZH_RE.sub("", title_b.lower())
    if not norm_a or not norm_b:
        return 0.0
    if norm_a == norm_b:
        return 1.0
    shorter, longer = (norm_a, norm_b) if len(norm_a) <= len(norm_b) else (norm_b, norm_a)
    if len(shorter) >= 8 and shorter in longer:
        return 0.85

    tok_a = title_tokens(title_a)
    tok_b = title_tokens(title_b)
    if not tok_a or not tok_b:
        return 0.0
    inter = len(tok_a & tok_b)
    union = len(tok_a | tok_b)
    jaccard = inter / union if union else 0.0
    # 针对“短标题 vs 扩写长标题”（同一事件在不同媒体的常见写法），引入重合系数兜底
    min_len = min(len(tok_a), len(tok_b))
    overlap = (inter / min_len) if (min_len > 0 and inter >= 3) else 0.0
    return max(jaccard, round(overlap * 0.85, 4))


def is_similar_to_any(title: str, existing_titles: list[str], threshold: float) -> bool:
    return any(title_similarity(title, t) >= threshold for t in existing_titles)


def _match_keyword(text: str, text_lower: str, keyword: str) -> bool:
    kw = keyword.strip()
    if not kw:
        return False
    if _ASCII_WORD_RE.match(kw) and len(kw) <= 4:
        pattern = rf"(?<![A-Za-z0-9]){re.escape(kw)}(?![A-Za-z0-9])"
        return re.search(pattern, text, flags=re.IGNORECASE) is not None
    return kw.lower() in text_lower


def match_weighted_dictionary(
    text: str,
    dictionary: dict[str, float],
    max_bonus: float,
) -> tuple[float, tuple[str, ...]]:
    """按词典匹配加分，大小写归一化防重复叠分，并执行上限封顶。"""
    text_lower = text.lower()
    matched: list[tuple[str, float]] = []
    seen_lower: set[str] = set()

    for kw, weight in sorted(dictionary.items(), key=lambda kv: kv[1], reverse=True):
        norm = kw.lower()
        if norm in seen_lower:
            continue
        if _match_keyword(text, text_lower, kw):
            seen_lower.add(norm)
            matched.append((kw, weight))

    total = min(max_bonus, round(sum(w for _, w in matched), 2))
    labels = tuple(k for k, _ in matched[:5])
    return total, labels


def score_raw_item(item: RawItem, scoring: ScoringConfig, now: datetime) -> ScoreBreakdown:
    """计算单条资讯面向大众泛科技媒体的综合传播势能分。"""
    base = float(item.score) if item.score is not None else 60.0
    cat_weight = scoring.category_weights.get(item.category, 1.0)
    if item.category == "paper" and base >= scoring.paper_high_score_exempt:
        cat_weight = scoring.paper_exempt_weight

    weighted_base = round(base * cat_weight, 2)
    combined_text = f"{item.title} {item.summary} {item.reason or ''} {item.source_name}"

    entity_bonus, matched_entities = match_weighted_dictionary(
        combined_text, scoring.entities, scoring.max_entity_bonus
    )
    angle_bonus, matched_angles = match_weighted_dictionary(
        combined_text, scoring.angle_keywords, scoring.max_angle_bonus
    )

    freshness = 0.0
    ts = parse_iso_datetime(item.published_at) or parse_iso_datetime(item.discovered_at)
    if ts is not None:
        age_hours = (now - ts).total_seconds() / 3600.0
        if 0 <= age_hours <= scoring.freshness_hours:
            freshness = scoring.freshness_bonus

    total = round(weighted_base + entity_bonus + angle_bonus + freshness, 2)
    note = (
        f"原生 {base:.0f} × 品类({item.category}:{cat_weight:.2f}) = {weighted_base:.1f}"
        f" + 实体 {entity_bonus:.1f} + 爆点 {angle_bonus:.1f} + 新鲜度 {freshness:.1f}"
    )
    return ScoreBreakdown(
        base_score=base,
        category_weight=cat_weight,
        weighted_base=weighted_base,
        entity_bonus=entity_bonus,
        angle_bonus=angle_bonus,
        freshness_bonus=freshness,
        total_score=total,
        matched_entities=matched_entities,
        matched_angles=matched_angles,
        formula_note=note,
    )


def score_hot_event(
    topic: HotTopic,
    story: StoryDetail | None,
    scoring: ScoringConfig,
) -> ScoreBreakdown:
    """计算多信源热点事件的大众传播爆品分。"""
    rank_pts = max(1, 11 - topic.rank) * 5.0
    source_pts = min(topic.source_count, 8) * 6.0
    participant_pts = round(min(topic.participant_count, 30) * 1.1, 2)
    base_heat = round(rank_pts + source_pts + participant_pts, 2)

    digest_text = story.digest if story and story.digest else ""
    combined_text = f"{topic.title} {digest_text} {' '.join(topic.source_names)}"

    entity_bonus, matched_entities = match_weighted_dictionary(
        combined_text, scoring.entities, scoring.max_entity_bonus
    )
    angle_bonus, matched_angles = match_weighted_dictionary(
        combined_text, scoring.angle_keywords, scoring.max_angle_bonus
    )

    total = round(base_heat + entity_bonus + angle_bonus, 2)
    note = (
        f"热榜#{topic.rank}({rank_pts:.0f}) + 多源×{topic.source_count}({source_pts:.0f})"
        f" + 参与方×{topic.participant_count}({participant_pts:.1f})"
        f" + 实体 {entity_bonus:.1f} + 爆点 {angle_bonus:.1f}"
    )
    return ScoreBreakdown(
        base_score=base_heat,
        category_weight=1.0,
        weighted_base=base_heat,
        entity_bonus=entity_bonus,
        angle_bonus=angle_bonus,
        freshness_bonus=0.0,
        total_score=total,
        matched_entities=matched_entities,
        matched_angles=matched_angles,
        formula_note=note,
    )


def classify_tags_and_format(
    *,
    category: str,
    title: str,
    summary: str,
    matched_angles: tuple[str, ...],
    is_multi_source: bool,
    surge_delta: int = 0,
) -> tuple[tuple[str, ...], str]:
    """根据品类与关键词确定性输出传播标签与建议内容形态。"""
    text = f"{title} {summary}".lower()
    angle_set = {a.lower() for a in matched_angles}
    tags: list[str] = []

    if surge_delta > 0:
        tags.append(f"📈 超级发酵 (+{surge_delta}报道)")
    if is_multi_source:
        tags.append("🔥 全网破圈")

    controversy_kws = ("监管", "法案", "起诉", "抵制", "反对", "争议", "漏洞", "rce", "木马", "恶意", "攻击", "封杀", "裁员", "失准")
    product_title_kws = ("工具", "功能", "声音", "视频生成", "语音", "skydive", "cursor", "codex", "插件", "应用", "免费")
    model_title_kws = ("发布", "模型", "开源", "旗舰", "flash", "opus", "sonnet", "helium", "gpt-", "kimi", "deepseek", "qwen", "glm")

    title_lower = title.lower()
    is_controversy = category == "opinion" or any(k in text for k in controversy_kws)
    is_model_release = category == "ai-models" or (
        any(k in title_lower for k in ("发布", "推出", "开源"))
        and any(k in title_lower for k in model_title_kws)
        and "模型" in title_lower
    )
    is_product = category in ("ai-products", "tip") or any(k in title_lower for k in product_title_kws)

    if is_controversy:
        tags.append("💥 热点争议")
        suggested = "深度解读 / 观点评论"
    elif is_product and not is_model_release:
        tags.append("🛠️ 工具实测")
        suggested = "上手实测 / 图文教程"
    elif is_model_release:
        tags.append("🚀 旗舰发布")
        suggested = "通俗科普 / 能力对比"
    elif category == "industry":
        tags.append("💰 行业变局")
        suggested = "热点快讯 / 商业速评"
    elif category == "paper":
        tags.append("🧠 前沿突破")
        suggested = "硬核转译 / 科普图文"
    else:
        tags.append("⚡ AI 热点")
        suggested = "热点快讯 / 短视频"

    # 保持标签简洁（最多 3 个）
    deduped_tags = tuple(dict.fromkeys(tags))[:3]
    return deduped_tags, suggested


def evaluate_event_candidate(
    topic: HotTopic,
    story: StoryDetail | None,
    config: AppConfig,
    history: HistoryStore,
    today: date,
) -> BreakoutCandidate:
    """用通道 A（多信源破圈事件）评估单条热榜事件。"""
    breakdown = score_hot_event(topic, story, config.scoring)
    radar_cfg = config.radar
    dedup_cfg = config.dedup

    report_count = story.report_count if story else topic.source_count
    hist_status = "new"
    surge_delta = 0
    if topic.story_public_id:
        hist_status, surge_delta = history.evaluate_story_history(
            topic.story_public_id,
            report_count,
            today,
            dedup_cfg.story_cooldown_days,
            dedup_cfg.story_surge_delta,
        )

    reasons: list[str] = []
    if hist_status == "duplicate":
        reasons.append(f"冷却期已推（近 {dedup_cfg.story_cooldown_days} 天内已预警，新增报道 +{surge_delta} < {dedup_cfg.story_surge_delta}）")
    if topic.source_count < radar_cfg.min_event_sources:
        reasons.append(f"独立信源 {topic.source_count} 家 < 门槛 {radar_cfg.min_event_sources} 家")
    if topic.participant_count < radar_cfg.min_event_participants:
        reasons.append(f"参与方 {topic.participant_count} < 门槛 {radar_cfg.min_event_participants}")
    if breakdown.total_score < radar_cfg.min_event_score:
        gap = round(radar_cfg.min_event_score - breakdown.total_score, 1)
        reasons.append(f"综合爆品分 {breakdown.total_score:.1f} < 阈值 {radar_cfg.min_event_score:.1f}（差 {gap:.1f} 分）")

    passed = len(reasons) == 0
    if passed:
        ok_reasons = [
            f"通道 A 达标：多源 {topic.source_count} 家 / 参与方 {topic.participant_count} / 爆品分 {breakdown.total_score:.1f}"
        ]
        if hist_status == "surging":
            ok_reasons.append(f"事件超级发酵（较上次新增 +{surge_delta} 条报道）")
        reasons = ok_reasons

    summary = (story.digest if story and story.digest else "") or (
        story.latest if story and story.latest else f"多源热议事件，覆盖 {topic.source_count} 个独立信源。"
    )
    tags, suggested_format = classify_tags_and_format(
        category="industry",
        title=topic.title,
        summary=summary,
        matched_angles=breakdown.matched_angles,
        is_multi_source=True,
        surge_delta=surge_delta if hist_status == "surging" else 0,
    )

    gate = GateDecision(
        passed=passed,
        channel="event",
        reasons=tuple(reasons),
        threshold_target=radar_cfg.min_event_score,
        gap_to_threshold=round(breakdown.total_score - radar_cfg.min_event_score, 2),
    )

    return BreakoutCandidate(
        item_id=topic.id,
        story_public_id=topic.story_public_id,
        channel="event",
        title=topic.title,
        summary=summary,
        reason=f"48h 热点榜 #{topic.rank}，{topic.source_count} 家独立信源、{topic.participant_count} 个参与方共同讨论。",
        category="hot-event",
        source_name=topic.source_name,
        source_names=topic.source_names,
        source_count=topic.source_count,
        participant_count=topic.participant_count,
        report_count=report_count,
        published_at=topic.latest_at,
        aihot_url=topic.aihot_url,
        original_url=topic.original_url,
        story_url=story.aihot_url if story else topic.story_url,
        reports=story.reports if story else (),
        tags=tags,
        suggested_format=suggested_format,
        surge_delta=surge_delta if hist_status == "surging" else 0,
        breakdown=breakdown,
        gate=gate,
    )


def evaluate_item_candidate(
    item: RawItem,
    config: AppConfig,
    history: HistoryStore,
    today: date,
    now: datetime,
) -> BreakoutCandidate:
    """用通道 B（单源重磅核弹）评估单条 24h 精选资讯。"""
    breakdown = score_raw_item(item, config.scoring, now)
    radar_cfg = config.radar
    dedup_cfg = config.dedup
    raw_score = float(item.score) if item.score is not None else 0.0

    reasons: list[str] = []
    if history.is_item_on_cooldown(item.id, today, dedup_cfg.item_cooldown_days):
        reasons.append(f"冷却期已推（近 {dedup_cfg.item_cooldown_days} 天内已预警）")

    if item.category in radar_cfg.restricted_categories and raw_score < radar_cfg.exempt_paper_raw_score:
        reasons.append(
            f"品类 {item.category} 对大众媒体偏硬核（需原生分 ≥ {radar_cfg.exempt_paper_raw_score:.0f} 才破格，当前 {raw_score:.0f}）"
        )

    if raw_score < radar_cfg.min_item_raw_score:
        reasons.append(f"AIHOT 原生分 {raw_score:.0f} < 门槛 {radar_cfg.min_item_raw_score:.0f}")

    if breakdown.total_score < radar_cfg.min_item_media_score:
        gap = round(radar_cfg.min_item_media_score - breakdown.total_score, 1)
        reasons.append(f"大众媒体综合分 {breakdown.total_score:.1f} < 阈值 {radar_cfg.min_item_media_score:.1f}（差 {gap:.1f} 分）")

    passed = len(reasons) == 0
    if passed:
        reasons = [
            f"通道 B 达标：原生分 {raw_score:.0f} / 综合分 {breakdown.total_score:.1f}（{item.category}）"
        ]

    tags, suggested_format = classify_tags_and_format(
        category=item.category,
        title=item.title,
        summary=item.summary,
        matched_angles=breakdown.matched_angles,
        is_multi_source=False,
    )

    gate = GateDecision(
        passed=passed,
        channel="item",
        reasons=tuple(reasons),
        threshold_target=radar_cfg.min_item_media_score,
        gap_to_threshold=round(breakdown.total_score - radar_cfg.min_item_media_score, 2),
    )

    return BreakoutCandidate(
        item_id=item.id,
        story_public_id=None,
        channel="item",
        title=item.title,
        summary=item.summary,
        reason=item.reason,
        category=item.category,
        source_name=item.source_name,
        source_names=(item.source_name,),
        source_count=1,
        participant_count=1,
        report_count=1,
        published_at=item.published_at or item.discovered_at,
        aihot_url=item.aihot_url,
        original_url=item.original_url,
        story_url=None,
        reports=(),
        tags=tags,
        suggested_format=suggested_format,
        surge_delta=0,
        breakdown=breakdown,
        gate=gate,
    )
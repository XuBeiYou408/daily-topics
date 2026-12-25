"""飞书群自定义机器人交互式卡片 JSON 构建器（含 UTF-8 字节体积防溢出安全裁剪）。"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

from daily_topics.models import BreakoutCandidate, RadarReport, WeeklyBrief


def _safe_md_link(label: str, url: str | None) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    safe_label = label.replace("[", "【").replace("]", "】")
    return f"[{safe_label}]({url.strip()})"


def _truncate(text: str, limit: int) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(1, limit - 1)].rstrip() + "…"


def _payload_bytes(card: dict[str, Any]) -> int:
    return len(json.dumps(card, ensure_ascii=False).encode("utf-8"))


def _format_breakout_block(idx: int, item: BreakoutCandidate, summary_limit: int) -> str:
    tags = " · ".join(item.tags)
    lines = [
        f"**{idx}. {item.title}**",
        f"<font color='grey'>{tags} ｜ 建议：{item.suggested_format} ｜ 爆品分 {item.breakdown.total_score:.1f}</font>",
    ]
    if item.summary:
        lines.append(_truncate(item.summary, summary_limit))

    meta_links: list[str] = []
    fp_url: str | None = None
    if item.reports:
        fp_sources = [r for r in item.reports if r.first_party]
        if fp_sources:
            fp_url = fp_sources[0].original_url or fp_sources[0].aihot_url
            fp_link = _safe_md_link(f"一手官方·{fp_sources[0].source_name}", fp_url)
            if fp_link:
                meta_links.append(fp_link)
    if item.original_url and item.original_url.strip().rstrip("/") != (fp_url or "").strip().rstrip("/"):
        orig = _safe_md_link("查看原文", item.original_url)
        if orig:
            meta_links.append(orig)
    detail = _safe_md_link("AIHOT详情", item.story_url or item.aihot_url)
    if detail:
        meta_links.append(detail)
    if meta_links:
        lines.append(" 🔗 " + " ｜ ".join(meta_links))
    return "\n".join(lines)


def build_radar_feishu_card(report: RadarReport, *, max_bytes: int = 26000) -> dict[str, Any]:
    """构建飞书橙红爆品预警卡片（0 爆品时生成预览占位卡，push 模式不会发送）。"""
    def _assemble(summary_limit: int, max_items: int) -> dict[str, Any]:
        elements: list[dict[str, Any]] = []
        items = report.breakouts[:max_items]
        if not items:
            elements.append(
                {
                    "tag": "markdown",
                    "content": "🟢 **本次巡检无达标爆品**\n在正式 push 模式下群聊保持静默零打扰，普通资讯将留待周一复盘周报汇总。",
                }
            )
        else:
            for idx, item in enumerate(items, 1):
                elements.append(
                    {
                        "tag": "markdown",
                        "content": _format_breakout_block(idx, item, summary_limit),
                    }
                )
                if idx < len(items):
                    elements.append({"tag": "hr"})

        elements.append(
            {
                "tag": "note",
                "elements": [
                    {
                        "tag": "plain_text",
                        "content": f"内部选题参考 · 生成于 {report.generated_at} · 撰稿前请点击原文核实数据与原话",
                    }
                ],
            }
        )

        title = (
            f"🔥 AI 爆品预警｜发现 {len(items)} 条高潜选题（{report.run_date}）"
            if items
            else f"🟢 AI 爆品雷达预览｜今日静默无爆品（{report.run_date}）"
        )
        return {
            "msg_type": "interactive",
            "card": {
                "config": {"wide_screen_mode": True, "enable_forward": True},
                "header": {
                    "template": "red" if items else "green",
                    "title": {"tag": "plain_text", "content": title},
                },
                "elements": elements,
            },
        }

    # 渐进裁剪摘要长度与条数，确保严格满足飞书消息体字节限制
    for summary_limit in (180, 110, 65):
        card = _assemble(summary_limit, len(report.breakouts))
        if _payload_bytes(card) <= max_bytes:
            return card

    for count in range(max(1, len(report.breakouts) - 1), 0, -1):
        card = _assemble(60, count)
        if _payload_bytes(card) <= max_bytes:
            return card

    return _assemble(40, 1)


def build_weekly_feishu_card(brief: WeeklyBrief, *, max_bytes: int = 26000) -> dict[str, Any]:
    """构建飞书靛蓝每周选题复盘卡片（含体积防溢出自动裁剪）。"""
    def _assemble(summary_limit: int, gem_count: int, pack_count: int, items_per_pack: int) -> dict[str, Any]:
        elements: list[dict[str, Any]] = []

        # 1. 本周大局总述
        if brief.official_headline or brief.official_overview:
            overview_lines = ["**🧭 本周大局总述**"]
            if brief.official_headline:
                overview_lines.append(f"头条主线：**{brief.official_headline}**")
            if brief.official_overview:
                overview_lines.append(_truncate(brief.official_overview, summary_limit + 90))
            wk_link = _safe_md_link("查看 AIHOT 官方周报", brief.official_weekly_url)
            if wk_link:
                overview_lines.append(f"🔗 {wk_link}")
            elements.append({"tag": "markdown", "content": "\n".join(overview_lines)})
            elements.append({"tag": "hr"})

        # 2. 上周已预警爆品索引
        if brief.recent_alerts:
            alert_lines = ["**🔥 上周已预警爆品速查（避免重复展开）**"]
            for ref in brief.recent_alerts[:6]:
                link = _safe_md_link(ref.title, ref.original_url or ref.aihot_url) or ref.title
                alert_lines.append(f"• `{ref.pushed_date}` {link}")
            elements.append({"tag": "markdown", "content": "\n".join(alert_lines)})
            elements.append({"tag": "hr"})

        # 3. 本周媒体遗珠精选
        gems = brief.gem_picks[:gem_count]
        gem_lines = [f"**💎 本周媒体遗珠精选（Top {len(gems)}）**"]
        if not gems:
            gem_lines.append("本周暂无额外遗珠推荐。")
        else:
            for idx, gem in enumerate(gems, 1):
                tags = " · ".join(gem.tags)
                orig = _safe_md_link("原文", gem.original_url)
                aihot = _safe_md_link("详情", gem.aihot_url)
                links = " / ".join(x for x in (orig, aihot) if x)
                gem_lines.append(f"**{idx}. {gem.title}**")
                gem_lines.append(f"<font color='grey'>{tags} ｜ 建议：{gem.suggested_format}</font>")
                if gem.reason:
                    gem_lines.append(_truncate(gem.reason, summary_limit))
                elif gem.summary:
                    gem_lines.append(_truncate(gem.summary, summary_limit))
                if links:
                    gem_lines.append(f"🔗 {gem.source_name} · {links}")
        elements.append({"tag": "markdown", "content": "\n".join(gem_lines)})

        # 4. 7 天暗涌专题素材包
        packs = brief.trend_packs[:pack_count]
        if packs:
            elements.append({"tag": "hr"})
            pack_lines = ["**📌 7 天暗涌专题素材包（适合做合集/深挖）**"]
            for pack in packs:
                pack_lines.append(
                    f"**▪ {pack.theme_name}**（7天 {pack.item_count} 条 · 跨 {pack.distinct_days} 天）"
                )
                for it in pack.items[:items_per_pack]:
                    link = _safe_md_link(it.title, it.original_url or it.aihot_url) or it.title
                    pack_lines.append(f"  - {link}")
            elements.append({"tag": "markdown", "content": "\n".join(pack_lines)})

        elements.append(
            {
                "tag": "note",
                "elements": [
                    {
                        "tag": "plain_text",
                        "content": f"内部选题参考 · 期号 {brief.week_label} · 动笔前请回原文核查原始数据与原话",
                    }
                ],
            }
        )

        return {
            "msg_type": "interactive",
            "card": {
                "config": {"wide_screen_mode": True, "enable_forward": True},
                "header": {
                    "template": "indigo",
                    "title": {
                        "tag": "plain_text",
                        "content": f"📰 AI 媒体每周选题复盘｜{brief.week_label}",
                    },
                },
                "elements": elements,
            },
        }

    tiers = [
        (130, len(brief.gem_picks), len(brief.trend_packs), 4),
        (90, len(brief.gem_picks), len(brief.trend_packs), 3),
        (65, min(5, len(brief.gem_picks)), min(2, len(brief.trend_packs)), 3),
        (45, min(4, len(brief.gem_picks)), min(2, len(brief.trend_packs)), 2),
        (35, min(3, len(brief.gem_picks)), 1, 2),
    ]
    for s_lim, g_cnt, p_cnt, i_cnt in tiers:
        card = _assemble(s_lim, g_cnt, p_cnt, i_cnt)
        if _payload_bytes(card) <= max_bytes:
            return card

    return _assemble(30, min(2, len(brief.gem_picks)), 0, 0)

"""Markdown 文本预览渲染器（适合本地阅读、飞书文档归档与快速审阅）。"""

from __future__ import annotations

from daily_topics.models import RadarReport, WeeklyBrief


def render_radar_markdown(report: RadarReport) -> str:
    lines: list[str] = [
        f"# 🔥 AI 爆品选题预警（{report.run_date}）",
        "",
        f"> 生成时间：{report.generated_at}（{report.timezone}） ｜ 命中爆品：**{len(report.breakouts)} 条** ｜ 扫描热榜 {report.stats.get('hot_topics_scanned', 0)} 条 / 24h 精选 {report.stats.get('items_24h_scanned', 0)} 条",
        "",
    ]

    if not report.breakouts:
        lines.extend(
            [
                "## 🟢 本次巡检无达标爆品（正式模式下飞书群保持静默）",
                "",
                "常规资讯不打扰群聊，已自动留待周一复盘周报汇总。",
                "",
            ]
        )
    else:
        lines.append("## 🔥 达标爆品（将推送至飞书群）")
        lines.append("")
        for idx, item in enumerate(report.breakouts, 1):
            tags = " ".join(f"`{t}`" for t in item.tags)
            lines.append(f"### {idx}. {item.title}")
            lines.append(f"- **标签与载体**：{tags} ｜ 建议：**{item.suggested_format}** ｜ 爆品分：**{item.breakdown.total_score:.1f}**")
            if item.summary:
                lines.append(f"- **核心摘要**：{item.summary}")
            if item.reason:
                lines.append(f"- **编辑依据**：{item.reason}")
            if item.reports:
                first_party = [r for r in item.reports if r.first_party]
                if first_party:
                    fp_links = " / ".join(
                        f"[{r.source_name}]({r.original_url or r.aihot_url})" for r in first_party[:3]
                    )
                    lines.append(f"- **一手官方信源**：{fp_links}")
            links = []
            if item.original_url:
                links.append(f"[查看原文]({item.original_url})")
            if item.story_url or item.aihot_url:
                links.append(f"[AIHOT 详情]({item.story_url or item.aihot_url})")
            if links:
                lines.append(f"- **直达链接**：{' ｜ '.join(links)}")
            lines.append("")

    if report.near_miss_candidates:
        lines.append("## 🧊 未过线候选与阈值校准（仅预览可见，不会推群）")
        lines.append("")
        for cand in report.near_miss_candidates:
            reasons = "；".join(cand.gate.reasons)
            lines.append("<details>")
            lines.append(
                f"<summary><strong>{cand.title}</strong>（得分 <code>{cand.breakdown.total_score:.1f}</code> / 阈值 <code>{cand.gate.threshold_target:.1f}</code>）— {reasons}</summary>"
            )
            lines.append("")
            if cand.summary:
                lines.append(f"- **核心摘要**：{cand.summary}")
            if cand.reason:
                lines.append(f"- **编辑依据**：{cand.reason}")
            links: list[str] = []
            if cand.original_url:
                links.append(f"[查看原文]({cand.original_url})")
            aihot_page = cand.story_url or cand.aihot_url
            if aihot_page:
                links.append(f"[AIHOT 详情]({aihot_page})")
            if cand.story_url and cand.aihot_url and cand.story_url.strip() != cand.aihot_url.strip():
                links.append(f"[AIHOT 单条页]({cand.aihot_url})")
            if links:
                lines.append(f"- **直达链接**：{' ｜ '.join(links)}")
            lines.append(f"- **来源与公式**：{cand.source_name} ｜ `{cand.breakdown.formula_note}`")
            lines.append("")
            lines.append("</details>")
            lines.append("")

    lines.append("---")
    lines.append("*内部选题参考 · 撰稿前请点击原文链接核实原始事实与数据。*")
    return "\n".join(lines) + "\n"


def render_weekly_markdown(brief: WeeklyBrief) -> str:
    lines: list[str] = [
        f"# 📰 AI 媒体每周选题复盘（{brief.week_label}）",
        "",
        f"> 生成时间：{brief.generated_at} ｜ 扫描 7 天精选 {brief.stats.get('items_7d_scanned', 0)} 条（去重后 {brief.stats.get('items_7d_deduped', 0)} 条）",
        "",
    ]

    if brief.official_headline or brief.official_overview:
        lines.append("## 🧭 本周大局总述")
        lines.append("")
        if brief.official_headline:
            lines.append(f"**本周头条**：{brief.official_headline}")
        if brief.official_overview:
            lines.append("")
            lines.append(brief.official_overview)
        if brief.official_weekly_url:
            lines.append(f"\n[查看 AIHOT 官方周报]({brief.official_weekly_url})")
        lines.append("")

    if brief.recent_alerts:
        lines.append("## 🔥 上周已预警爆品速查")
        lines.append("")
        for ref in brief.recent_alerts:
            url = ref.original_url or ref.aihot_url
            title = f"[{ref.title}]({url})" if url else ref.title
            lines.append(f"- `{ref.pushed_date}` {title}")
        lines.append("")

    lines.append("## 💎 本周媒体遗珠精选")
    lines.append("")
    if not brief.gem_picks:
        lines.append("本周暂无额外遗珠推荐。")
    else:
        for idx, gem in enumerate(brief.gem_picks, 1):
            tags = " ".join(f"`{t}`" for t in gem.tags)
            lines.append(f"### {idx}. {gem.title}")
            lines.append(
                f"- **标签与载体**：{tags} ｜ 建议：**{gem.suggested_format}** ｜ 媒体分：**{gem.breakdown.total_score:.1f}**"
            )
            if gem.summary:
                lines.append(f"- **核心摘要**：{gem.summary}")
            if gem.reason:
                lines.append(f"- **入选理由**：{gem.reason}")
            links = []
            if gem.original_url:
                links.append(f"[查看原文]({gem.original_url})")
            if gem.aihot_url:
                links.append(f"[AIHOT 详情]({gem.aihot_url})")
            if links:
                lines.append(f"- **来源与链接**：{gem.source_name} ｜ {' ｜ '.join(links)}")
            lines.append("")

    lines.append("## 📌 7 天暗涌专题素材包")
    lines.append("")
    if not brief.trend_packs:
        lines.append("过去 7 天暂无满足跨多日连续发酵条件的专题包。")
    else:
        for pack in brief.trend_packs:
            lines.append(
                f"### {pack.theme_name}（7天 {pack.item_count} 条 · 跨 {pack.distinct_days} 天 · 均分 {pack.avg_score:.1f}）"
            )
            if pack.description:
                lines.append(f"> {pack.description}")
            for it in pack.items:
                url = it.original_url or it.aihot_url
                t = f"[{it.title}]({url})" if url else it.title
                score_txt = f"（{it.score:.0f}分）" if it.score is not None else ""
                lines.append(f"- {t}{score_txt}")
            lines.append("")

    lines.append("---")
    lines.append("*内部选题参考 · 撰稿前请务必回原文核查原始数据与原话。*")
    return "\n".join(lines) + "\n"

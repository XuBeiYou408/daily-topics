"""现代科技编辑部风 HTML 预览渲染器（单文件零外部资源、强 XSS 逃逸与阈值校准面板）。"""

from __future__ import annotations

from html import escape
from urllib.parse import urlparse

from daily_topics.models import (
    BreakoutCandidate,
    RadarReport,
    WeeklyBrief,
    WeeklyGemPick,
)

_CATEGORY_LABELS: dict[str, str] = {
    "hot-event": "多源热榜事件",
    "ai-models": "模型发布",
    "ai-products": "产品上新",
    "industry": "行业动态",
    "opinion": "大佬观点",
    "tip": "教程技巧",
    "paper": "论文研究",
}


def _esc(text: str | None) -> str:
    return escape(text or "", quote=True)


def _safe_url(url: str | None) -> str | None:
    if not url:
        return None
    cleaned = url.strip()
    parsed = urlparse(cleaned)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return cleaned
    return None


def _cat_label(category: str) -> str:
    return _CATEGORY_LABELS.get(category, category or "资讯")


def _link_btn(url: str | None, label: str, primary: bool = False) -> str:
    safe = _safe_url(url)
    if not safe:
        return ""
    cls = "btn btn-primary" if primary else "btn"
    return f'<a class="{cls}" href="{_esc(safe)}" target="_blank" rel="noopener noreferrer">{_esc(label)}</a>'


def _shared_css(accent: str, accent_soft: str, accent_border: str) -> str:
    return f"""
:root {{
  --canvas: #F8F6F1;
  --surface: #FFFFFF;
  --ink: #1C1917;
  --ink-secondary: #57534E;
  --ink-muted: #78716C;
  --hairline: #E7E3DC;
  --hairline-strong: #D6D0C6;
  --accent: {accent};
  --accent-soft: {accent_soft};
  --accent-border: {accent_border};
  --first-party: #15803D;
  --first-party-bg: #F0FDF4;
  --warn-ink: #9A3412;
  --warn-bg: #FFF7ED;
}}
* {{ box-sizing: border-box; }}
html, body {{
  margin: 0;
  padding: 0;
  background: var(--canvas);
  color: var(--ink);
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB",
               "Microsoft YaHei", "Segoe UI", Roboto, sans-serif;
  line-height: 1.68;
  -webkit-font-smoothing: antialiased;
}}
.page {{
  max-width: 920px;
  margin: 0 auto;
  padding: 36px 24px 72px;
}}
.masthead {{
  border-top: 3px solid var(--ink);
  border-bottom: 1px solid var(--hairline-strong);
  padding: 20px 0 18px;
  margin-bottom: 28px;
}}
.masthead-eyebrow {{
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: var(--ink-muted);
  margin-bottom: 8px;
}}
.mode-pill {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 10px;
  border-radius: 999px;
  background: var(--accent-soft);
  color: var(--accent);
  border: 1px solid var(--accent-border);
  font-weight: 600;
  letter-spacing: 0.02em;
}}
.masthead h1 {{
  margin: 0 0 8px;
  font-size: 28px;
  line-height: 1.25;
  font-weight: 750;
  letter-spacing: -0.02em;
}}
.masthead-sub {{
  margin: 0;
  color: var(--ink-secondary);
  font-size: 15px;
}}
.stats-strip {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(140px, 1fr));
  gap: 16px;
  padding: 16px 20px;
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: 10px;
  margin-bottom: 28px;
}}
.stat-item {{
  display: flex;
  flex-direction: column;
  gap: 2px;
}}
.stat-label {{
  font-size: 12px;
  color: var(--ink-muted);
}}
.stat-value {{
  font-size: 20px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--ink);
}}
.stat-value.is-accent {{ color: var(--accent); }}
.status-banner {{
  padding: 14px 18px;
  border-radius: 10px;
  border-left: 4px solid var(--accent);
  background: var(--accent-soft);
  color: var(--ink);
  font-size: 14px;
  margin-bottom: 28px;
}}
.status-banner.silent {{
  border-left-color: #15803D;
  background: #F0FDF4;
}}
.section-header {{
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  border-bottom: 1px solid var(--hairline-strong);
  padding-bottom: 8px;
  margin: 36px 0 18px;
}}
.section-header h2 {{
  margin: 0;
  font-size: 19px;
  font-weight: 700;
  letter-spacing: -0.01em;
}}
.section-meta {{
  font-size: 13px;
  color: var(--ink-muted);
}}
.entry-list {{
  display: flex;
  flex-direction: column;
  gap: 18px;
}}
.entry {{
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: 12px;
  padding: 22px 24px;
}}
.entry.is-breakout {{
  border-left: 4px solid var(--accent);
}}
.entry-top {{
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}}
.tags {{
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
}}
.tag {{
  display: inline-block;
  font-size: 12px;
  font-weight: 600;
  padding: 2px 9px;
  border-radius: 6px;
  background: #F3EFE8;
  color: var(--ink-secondary);
}}
.tag.tag-accent {{
  background: var(--accent-soft);
  color: var(--accent);
}}
.tag.tag-format {{
  background: #EEF2FF;
  color: #3730A3;
}}
.score-badge {{
  font-size: 13px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
  color: var(--accent);
  white-space: nowrap;
}}
.entry-title {{
  margin: 0 0 10px;
  font-size: 19px;
  line-height: 1.38;
  font-weight: 700;
}}
.entry-title a {{
  color: var(--ink);
  text-decoration: none;
}}
.entry-title a:hover {{
  color: var(--accent);
  text-decoration: underline;
}}
.entry-summary {{
  margin: 0 0 12px;
  color: var(--ink-secondary);
  font-size: 14.5px;
  max-width: 72ch;
}}
.entry-reason {{
  margin: 0 0 14px;
  padding: 10px 14px;
  border-left: 3px solid var(--hairline-strong);
  background: #FAF8F4;
  color: var(--ink-secondary);
  font-size: 13.5px;
}}
.reports-block {{
  margin: 14px 0;
  padding-top: 12px;
  border-top: 1px dashed var(--hairline);
}}
.reports-title {{
  font-size: 12.5px;
  font-weight: 600;
  color: var(--ink-muted);
  margin-bottom: 6px;
}}
.reports-list {{
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}}
.reports-list li {{
  font-size: 13px;
  color: var(--ink-secondary);
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: baseline;
}}
.fp-badge {{
  display: inline-block;
  font-size: 11px;
  font-weight: 700;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--first-party-bg);
  color: var(--first-party);
  border: 1px solid #BBF7D0;
}}
.entry-footer {{
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--hairline);
  font-size: 12.5px;
  color: var(--ink-muted);
}}
.actions {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}}
.btn {{
  display: inline-block;
  padding: 5px 11px;
  border-radius: 6px;
  border: 1px solid var(--hairline-strong);
  color: var(--ink);
  text-decoration: none;
  font-size: 12.5px;
  font-weight: 600;
  background: var(--surface);
}}
.btn:hover {{
  border-color: var(--accent);
  color: var(--accent);
}}
.btn-primary {{
  background: var(--accent);
  border-color: var(--accent);
  color: #FFFFFF;
}}
.btn-primary:hover {{
  opacity: 0.92;
  color: #FFFFFF;
}}
details.score-details {{
  margin-top: 12px;
  font-size: 12.5px;
  color: var(--ink-muted);
}}
details.score-details summary {{
  cursor: pointer;
  user-select: none;
  color: var(--ink-secondary);
  font-weight: 600;
}}
.formula-box {{
  margin-top: 8px;
  padding: 10px 12px;
  border-radius: 8px;
  background: #F6F3EC;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  color: var(--ink-secondary);
  line-height: 1.6;
}}
.calibration-table {{
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: 12px;
  overflow: hidden;
}}
.cal-row {{
  padding: 15px 20px;
  border-bottom: 1px solid var(--hairline);
}}
.cal-row:last-child {{ border-bottom: none; }}
.cal-head {{
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  align-items: baseline;
  margin-bottom: 6px;
}}
.cal-title {{
  font-size: 15px;
  font-weight: 650;
  color: var(--ink);
  text-decoration: none;
}}
.cal-title:hover {{ color: var(--accent); text-decoration: underline; }}
.cal-score {{
  font-size: 12.5px;
  font-weight: 650;
  font-variant-numeric: tabular-nums;
  color: var(--ink-secondary);
}}
.cal-reasons {{
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 6px 0 4px;
}}
.cal-expanded {{
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--hairline);
  display: flex;
  flex-direction: column;
  gap: 10px;
}}
.cal-summary {{
  margin: 0;
  font-size: 13.5px;
  color: var(--ink-secondary);
  line-height: 1.65;
  max-width: 72ch;
}}
.cal-links-bar {{
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
}}
.reason-chip {{
  font-size: 12px;
  padding: 2px 8px;
  border-radius: 5px;
  background: var(--warn-bg);
  color: var(--warn-ink);
}}
.overview-quote {{
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-left: 4px solid var(--accent);
  border-radius: 10px;
  padding: 18px 22px;
  margin-bottom: 24px;
}}
.overview-quote h3 {{
  margin: 0 0 8px;
  font-size: 17px;
  line-height: 1.4;
}}
.overview-quote p {{
  margin: 0;
  color: var(--ink-secondary);
  font-size: 14.5px;
}}
.trend-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: 18px;
}}
.trend-box {{
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: 12px;
  padding: 20px 22px;
}}
.trend-box h3 {{
  margin: 0 0 6px;
  font-size: 17px;
}}
.trend-desc {{
  margin: 0 0 12px;
  font-size: 13px;
  color: var(--ink-muted);
}}
.trend-stats {{
  display: flex;
  gap: 12px;
  font-size: 12.5px;
  font-weight: 600;
  color: var(--accent);
  margin-bottom: 12px;
  font-variant-numeric: tabular-nums;
}}
.trend-items {{
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-top: 1px solid var(--hairline);
  padding-top: 12px;
}}
.trend-items li {{
  font-size: 13.5px;
  line-height: 1.5;
}}
.trend-items a {{
  color: var(--ink);
  text-decoration: none;
}}
.trend-items a:hover {{ color: var(--accent); text-decoration: underline; }}
.compact-index {{
  background: var(--surface);
  border: 1px solid var(--hairline);
  border-radius: 10px;
  padding: 8px 18px;
}}
.compact-row {{
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 0;
  border-bottom: 1px solid var(--hairline);
  font-size: 14px;
}}
.compact-row:last-child {{ border-bottom: none; }}
.warning-box {{
  margin: 16px 0;
  padding: 12px 16px;
  border-radius: 8px;
  background: #FEF3C7;
  color: #92400E;
  font-size: 13px;
}}
.compliance-footer {{
  margin-top: 44px;
  padding-top: 16px;
  border-top: 1px solid var(--hairline-strong);
  font-size: 12.5px;
  color: var(--ink-muted);
  display: flex;
  flex-direction: column;
  gap: 4px;
}}
@media (max-width: 640px) {{
  .page {{ padding: 20px 14px 48px; }}
  .entry {{ padding: 16px; }}
  .masthead h1 {{ font-size: 22px; }}
}}
"""


def _render_breakout_card(idx: int, item: BreakoutCandidate) -> str:
    tags_html = "".join(
        f'<span class="tag {"tag-accent" if i == 0 else ""}">{_esc(t)}</span>'
        for i, t in enumerate(item.tags)
    )
    format_html = f'<span class="tag tag-format">建议：{_esc(item.suggested_format)}</span>'
    channel_label = "通道 A · 多源破圈" if item.channel == "event" else f"通道 B · 单源核弹 ({_cat_label(item.category)})"

    primary_href = _safe_url(item.original_url) or _safe_url(item.story_url) or _safe_url(item.aihot_url)
    title_html = (
        f'<a href="{_esc(primary_href)}" target="_blank" rel="noopener noreferrer">{idx}. {_esc(item.title)}</a>'
        if primary_href
        else f"{idx}. {_esc(item.title)}"
    )

    reason_html = (
        f'<div class="entry-reason"><strong>编辑判断依据：</strong>{_esc(item.reason)}</div>'
        if item.reason
        else ""
    )

    reports_html = ""
    if item.reports:
        rows: list[str] = []
        for rep in item.reports[:5]:
            fp = '<span class="fp-badge">一手官方</span>' if rep.first_party else ""
            rep_url = _safe_url(rep.original_url) or _safe_url(rep.aihot_url)
            rep_link = (
                f'<a href="{_esc(rep_url)}" target="_blank" rel="noopener noreferrer">{_esc(rep.title)}</a>'
                if rep_url
                else _esc(rep.title)
            )
            rows.append(f"<li>{fp}<span>[{_esc(rep.source_name)}]</span> {rep_link}</li>")
        reports_html = (
            '<div class="reports-block">'
            f'<div class="reports-title">多信源报道脉络（共 {item.source_count} 家信源 / {item.report_count} 篇报道，建议优先核查一手官方原文）</div>'
            f'<ul class="reports-list">{"".join(rows)}</ul>'
            "</div>"
        )

    entities_str = "、".join(item.breakdown.matched_entities) or "无"
    angles_str = "、".join(item.breakdown.matched_angles) or "无"
    gate_str = "；".join(item.gate.reasons)

    links_html = "".join(
        [
            _link_btn(item.original_url, "查看原文出处", primary=True),
            _link_btn(item.story_url or item.aihot_url, "AIHOT 详情页"),
        ]
    )

    return f"""
<article class="entry is-breakout">
  <div class="entry-top">
    <div class="tags">{tags_html}{format_html}</div>
    <div class="score-badge">爆品分 {item.breakdown.total_score:.1f}</div>
  </div>
  <h3 class="entry-title">{title_html}</h3>
  <p class="entry-summary">{_esc(item.summary)}</p>
  {reason_html}
  {reports_html}
  <div class="entry-footer">
    <span>{_esc(channel_label)} · 来源：{_esc(item.source_name)}</span>
    <div class="actions">{links_html}</div>
  </div>
  <details class="score-details">
    <summary>展开透明评分与爆品闸门拆解</summary>
    <div class="formula-box">
      公式拆解：{_esc(item.breakdown.formula_note)} = <strong>{item.breakdown.total_score:.1f}</strong><br>
      命中实体：{_esc(entities_str)} ｜ 命中爆点词：{_esc(angles_str)}<br>
      过线说明：{_esc(gate_str)}
    </div>
  </details>
</article>
"""


def _render_calibration_row(cand: BreakoutCandidate) -> str:
    href = _safe_url(cand.original_url) or _safe_url(cand.story_url) or _safe_url(cand.aihot_url)
    title_html = (
        f'<a class="cal-title" href="{_esc(href)}" target="_blank" rel="noopener noreferrer">{_esc(cand.title)}</a>'
        if href
        else f'<span class="cal-title">{_esc(cand.title)}</span>'
    )
    ch = "多源热榜" if cand.channel == "event" else _cat_label(cand.category)
    reasons_html = "".join(
        f'<span class="reason-chip" style="{"background:#EFF6FF;color:#1E40AF;" if "已过爆品线" in r else ""}">{_esc(r)}</span>'
        for r in cand.gate.reasons
    )
    gap_sign = "+" if cand.gate.gap_to_threshold >= 0 else ""

    summary_html = f'<p class="cal-summary">{_esc(cand.summary)}</p>' if cand.summary else ""
    reason_html = (
        f'<div class="entry-reason" style="margin:0;"><strong>编辑判断依据：</strong>{_esc(cand.reason)}</div>'
        if cand.reason
        else ""
    )

    reports_html = ""
    if cand.reports:
        rep_rows: list[str] = []
        for rep in cand.reports[:4]:
            fp = '<span class="fp-badge">一手官方</span>' if rep.first_party else ""
            rep_url = _safe_url(rep.original_url) or _safe_url(rep.aihot_url)
            rep_link = (
                f'<a href="{_esc(rep_url)}" target="_blank" rel="noopener noreferrer">{_esc(rep.title)}</a>'
                if rep_url
                else _esc(rep.title)
            )
            rep_rows.append(f"<li>{fp}<span>[{_esc(rep.source_name)}]</span> {rep_link}</li>")
        reports_html = (
            '<div class="reports-block" style="margin:0;">'
            f'<div class="reports-title">多信源报道脉络（共 {cand.source_count} 家信源 / {cand.report_count} 篇报道）</div>'
            f'<ul class="reports-list">{"".join(rep_rows)}</ul>'
            "</div>"
        )

    aihot_page_url = cand.story_url or cand.aihot_url
    links_parts = [
        _link_btn(cand.original_url, "查看原文出处", primary=True),
        _link_btn(aihot_page_url, "AIHOT 详情页"),
    ]
    if cand.story_url and cand.aihot_url and cand.story_url.strip() != cand.aihot_url.strip():
        links_parts.append(_link_btn(cand.aihot_url, "AIHOT 单条页"))
    links_html = "".join(links_parts)

    entities_str = "、".join(cand.breakdown.matched_entities) or "无"
    angles_str = "、".join(cand.breakdown.matched_angles) or "无"

    return f"""
<div class="cal-row">
  <div class="cal-head">
    {title_html}
    <span class="cal-score">[{_esc(ch)}] 得分 {cand.breakdown.total_score:.1f} / 阈值 {cand.gate.threshold_target:.1f}（{gap_sign}{cand.gate.gap_to_threshold:.1f}）</span>
  </div>
  <div class="cal-reasons">{reasons_html}</div>
  <details class="score-details">
    <summary>展开详情、原文链接、AIHOT 报道页与评分拆解</summary>
    <div class="cal-expanded">
      {summary_html}
      {reason_html}
      {reports_html}
      <div class="cal-links-bar">
        <span class="section-meta">来源：{_esc(cand.source_name)} ｜ 建议：{_esc(cand.suggested_format)}</span>
        <div class="actions">{links_html}</div>
      </div>
      <div class="formula-box" style="margin-top:0;">
        公式拆解：{_esc(cand.breakdown.formula_note)} = <strong>{cand.breakdown.total_score:.1f}</strong><br>
        命中实体：{_esc(entities_str)} ｜ 命中爆点词：{_esc(angles_str)}
      </div>
    </div>
  </details>
</div>
"""


def render_radar_html(report: RadarReport) -> str:
    """渲染轨道一「爆品雷达 + 阈值校准」单文件 HTML 预览页。"""
    has_breakouts = len(report.breakouts) > 0
    banner_cls = "status-banner" if has_breakouts else "status-banner silent"
    banner_text = (
        f"<strong>本次巡检命中 {len(report.breakouts)} 条达标爆品：</strong>"
        "在正式 push 模式下将立即向飞书群发送橙红预警卡片；当前为预览模式，未发送任何群消息。"
        if has_breakouts
        else "<strong>本次巡检 0 条达标爆品：</strong>"
        "在正式 push 模式下飞书群将<strong>保持完全静默、零打扰</strong>，所有普通动态将留待周一复盘周报汇总。下方展示了最接近阈值的候选，方便你微调 config.toml。"
    )

    warnings_html = "".join(
        f'<div class="warning-box">⚠️ {_esc(w)}</div>' for w in report.warnings
    )

    breakouts_html = (
        "".join(_render_breakout_card(i, item) for i, item in enumerate(report.breakouts, 1))
        if has_breakouts
        else '<div class="entry"><p class="entry-summary" style="margin:0;">当前窗口内暂无达到爆品阈值的选题，已成功拦下全部常规资讯噪音。</p></div>'
    )

    cal_rows_html = (
        "".join(_render_calibration_row(c) for c in report.near_miss_candidates)
        if report.near_miss_candidates
        else '<div class="cal-row">暂无未过线候选。</div>'
    )

    stats = report.stats
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>AI 爆品雷达预览 · {_esc(report.run_date)}</title>
  <style>{_shared_css("#C2410C", "#FFF7ED", "#FDBA74")}</style>
</head>
<body>
  <main class="page">
    <header class="masthead">
      <div class="masthead-eyebrow">
        <span class="mode-pill">🔥 轨道一 · 爆品雷达预览（阈值校准版）</span>
        <span>生成时间：{_esc(report.generated_at)} ({_esc(report.timezone)})</span>
      </div>
      <h1>AI 爆品选题预警 · {_esc(report.run_date)}</h1>
      <p class="masthead-sub">面向大众 / 泛科技媒体：宁缺毋滥，仅真正破圈的大事件与重磅核弹才唤醒飞书群。</p>
    </header>

    <section class="stats-strip" aria-label="巡检指标">
      <div class="stat-item"><span class="stat-label">命中爆品</span><span class="stat-value is-accent">{stats.get("breakouts_count", 0)}</span></div>
      <div class="stat-item"><span class="stat-label">扫描热榜事件</span><span class="stat-value">{stats.get("hot_topics_scanned", 0)}</span></div>
      <div class="stat-item"><span class="stat-label">扫描 24h 精选</span><span class="stat-value">{stats.get("items_24h_scanned", 0)}</span></div>
      <div class="stat-item"><span class="stat-label">API 请求 / 304 缓存</span><span class="stat-value">{stats.get("api_requests", 0)} / {stats.get("cache_hits", 0)}</span></div>
    </section>

    <div class="{banner_cls}">{banner_text}</div>
    {warnings_html}

    <section>
      <div class="section-header">
        <h2>🔥 已过爆品线（将推送至飞书群）</h2>
        <span class="section-meta">单次最多推送 Top 3 · 强溯源一手原文</span>
      </div>
      <div class="entry-list">{breakouts_html}</div>
    </section>

    <section>
      <div class="section-header">
        <h2>🧊 未过线候选与阈值校准区（仅预览可见，不会发群）</h2>
        <span class="section-meta">按距离阈值由近到远排序 · 修改 config.toml 即刻生效</span>
      </div>
      <div class="calibration-table">{cal_rows_html}</div>
    </section>

    <footer class="compliance-footer">
      <span>🛡️ 内部选题参考专用 · 数据源：AIHOT 公开 API v1（匿名只读）。</span>
      <span>⚠️ 媒体核查红线：所有标题与摘要源自第三方聚合，同事动笔撰稿或对外传播前请务必点击「查看原文出处」核实原始数字与原话。</span>
    </footer>
  </main>
</body>
</html>
"""


def _render_gem_card(idx: int, gem: WeeklyGemPick) -> str:
    tags_html = "".join(
        f'<span class="tag {"tag-accent" if i == 0 else ""}">{_esc(t)}</span>'
        for i, t in enumerate(gem.tags)
    )
    format_html = f'<span class="tag tag-format">建议：{_esc(gem.suggested_format)}</span>'
    href = _safe_url(gem.original_url) or _safe_url(gem.aihot_url)
    title_html = (
        f'<a href="{_esc(href)}" target="_blank" rel="noopener noreferrer">{idx}. {_esc(gem.title)}</a>'
        if href
        else f"{idx}. {_esc(gem.title)}"
    )
    reason_html = (
        f'<div class="entry-reason"><strong>入选理由：</strong>{_esc(gem.reason)}</div>'
        if gem.reason
        else ""
    )
    links_html = "".join(
        [
            _link_btn(gem.original_url, "查看原文出处", primary=True),
            _link_btn(gem.aihot_url, "AIHOT 详情页"),
        ]
    )
    entities_str = "、".join(gem.breakdown.matched_entities) or "无"
    angles_str = "、".join(gem.breakdown.matched_angles) or "无"

    return f"""
<article class="entry">
  <div class="entry-top">
    <div class="tags">{tags_html}{format_html}</div>
    <div class="score-badge">媒体分 {gem.breakdown.total_score:.1f}</div>
  </div>
  <h3 class="entry-title">{title_html}</h3>
  <p class="entry-summary">{_esc(gem.summary)}</p>
  {reason_html}
  <div class="entry-footer">
    <span>{_esc(_cat_label(gem.category))} · 来源：{_esc(gem.source_name)}</span>
    <div class="actions">{links_html}</div>
  </div>
  <details class="score-details">
    <summary>展开评分拆解</summary>
    <div class="formula-box">
      {_esc(gem.breakdown.formula_note)} = <strong>{gem.breakdown.total_score:.1f}</strong><br>
      命中实体：{_esc(entities_str)} ｜ 命中爆点词：{_esc(angles_str)}
    </div>
  </details>
</article>
"""


def render_weekly_html(brief: WeeklyBrief) -> str:
    """渲染轨道二「每周选题复盘」单文件 HTML 预览页。"""
    warnings_html = "".join(
        f'<div class="warning-box">⚠️ {_esc(w)}</div>' for w in brief.warnings
    )

    overview_html = ""
    if brief.official_headline or brief.official_overview:
        wk_btn = _link_btn(brief.official_weekly_url, "查看 AIHOT 官方周报原文")
        overview_html = f"""
<section class="overview-quote">
  <h3>🧭 本周头条主线：{_esc(brief.official_headline or "本周 AI 行业重点回溯")}</h3>
  <p>{_esc(brief.official_overview or "综合过去 7 天精选池生成。")}</p>
  {f'<div class="actions" style="margin-top:12px;">{wk_btn}</div>' if wk_btn else ""}
</section>
"""

    alerts_section = ""
    if brief.recent_alerts:
        rows = []
        for ref in brief.recent_alerts:
            href = _safe_url(ref.original_url) or _safe_url(ref.aihot_url)
            link = (
                f'<a class="cal-title" href="{_esc(href)}" target="_blank" rel="noopener noreferrer">{_esc(ref.title)}</a>'
                if href
                else f'<span class="cal-title">{_esc(ref.title)}</span>'
            )
            rows.append(
                f'<div class="compact-row">{link}<span class="section-meta">已于 {_esc(ref.pushed_date)} 爆品预警</span></div>'
            )
        alerts_section = f"""
<section>
  <div class="section-header">
    <h2>🔥 上周已预警爆品速查（精简索引）</h2>
    <span class="section-meta">已在平日雷达推送过，此处仅作周一复盘回放，避免重复刷屏</span>
  </div>
  <div class="compact-index">{"".join(rows)}</div>
</section>
"""

    gems_html = (
        "".join(_render_gem_card(i, g) for i, g in enumerate(brief.gem_picks, 1))
        if brief.gem_picks
        else '<div class="entry"><p class="entry-summary" style="margin:0;">过去 7 天暂无额外媒体遗珠。</p></div>'
    )

    packs_html_parts: list[str] = []
    for pack in brief.trend_packs:
        li_parts: list[str] = []
        for it in pack.items:
            href = _safe_url(it.original_url) or _safe_url(it.aihot_url)
            item_link = (
                f'<a href="{_esc(href)}" target="_blank" rel="noopener noreferrer">{_esc(it.title)}</a>'
                if href
                else _esc(it.title)
            )
            score_tag = f"（{it.score:.0f}分）" if it.score is not None else ""
            li_parts.append(f"<li>• {item_link} <span class=\"section-meta\">{_esc(score_tag)}</span></li>")
        packs_html_parts.append(
            f"""
<article class="trend-box">
  <h3>{_esc(pack.theme_name)}</h3>
  <p class="trend-desc">{_esc(pack.description)}</p>
  <div class="trend-stats">
    <span>7天累计 {pack.item_count} 条高分动态</span>
    <span>跨 {pack.distinct_days} 天持续发酵</span>
    <span>均分 {pack.avg_score:.1f}</span>
  </div>
  <ul class="trend-items">{"".join(li_parts)}</ul>
</article>
"""
        )

    packs_section_body = (
        f'<div class="trend-grid">{"".join(packs_html_parts)}</div>'
        if packs_html_parts
        else '<div class="entry"><p class="entry-summary" style="margin:0;">过去 7 天暂无满足“跨多日 ≥3 条高分”条件的持续暗涌专题。</p></div>'
    )

    stats = brief.stats
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>AI 媒体每周选题复盘 · {_esc(brief.week_label)}</title>
  <style>{_shared_css("#1E3A5F", "#EFF6FF", "#BFDBFE")}</style>
</head>
<body>
  <main class="page">
    <header class="masthead">
      <div class="masthead-eyebrow">
        <span class="mode-pill">📰 轨道二 · 每周选题复盘预览</span>
        <span>期号：{_esc(brief.week_label)} ｜ 生成时间：{_esc(brief.generated_at)}</span>
      </div>
      <h1>AI 媒体每周选题复盘 · {_esc(brief.week_label)}</h1>
      <p class="masthead-sub">每周一固定兜底全景汇总：融合官方周报主线、本周高质媒体遗珠与 7 天暗涌专题素材包。</p>
    </header>

    <section class="stats-strip" aria-label="周报指标">
      <div class="stat-item"><span class="stat-label">7 天扫描 / 去重</span><span class="stat-value">{stats.get("items_7d_scanned", 0)} / {stats.get("items_7d_deduped", 0)}</span></div>
      <div class="stat-item"><span class="stat-label">媒体遗珠精选</span><span class="stat-value is-accent">{stats.get("gem_picks_count", 0)}</span></div>
      <div class="stat-item"><span class="stat-label">7 天暗涌专题包</span><span class="stat-value is-accent">{stats.get("trend_packs_count", 0)}</span></div>
      <div class="stat-item"><span class="stat-label">上周已推爆品</span><span class="stat-value">{stats.get("recent_alerts_count", 0)}</span></div>
    </section>

    {warnings_html}
    {overview_html}
    {alerts_section}

    <section>
      <div class="section-header">
        <h2>💎 本周媒体遗珠精选（适合做深度图文 / 实测 / 观点）</h2>
        <span class="section-meta">已按大众媒体势能重排并完成同事件去重</span>
      </div>
      <div class="entry-list">{gems_html}</div>
    </section>

    <section>
      <div class="section-header">
        <h2>📌 7 天暗涌专题素材包（适合做周更合集 / 趋势深挖）</h2>
        <span class="section-meta">自动识别跨多日连续发酵的高分赛道</span>
      </div>
      {packs_section_body}
    </section>

    <footer class="compliance-footer">
      <span>🛡️ 内部选题参考专用 · 数据源：AIHOT 公开 API v1（匿名只读）。</span>
      <span>⚠️ 媒体核查红线：正式采写或对外发布前请务必点击「查看原文出处」核实原始出处与关键数据。</span>
    </footer>
  </main>
</body>
</html>
"""

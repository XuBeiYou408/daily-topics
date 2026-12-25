"""本地双轨看板归档引擎（指定目录导出 + 方案 C CSV 归档 + 总入口 index.html）。"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from html import escape
import json
import os
from pathlib import Path
from typing import Any

from daily_topics.config import LocalBoardConfig
from daily_topics.feishu_schema import (
    TABLE_COLUMNS,
    TopicTableRow,
    build_radar_table_rows,
    build_weekly_table_rows,
)
from daily_topics.models import RadarReport, WeeklyBrief


@dataclass(slots=True, frozen=True)
class LocalExportResult:
    """单次本地看板导出的执行结果。"""

    exported: bool
    kind: str
    reason: str
    board_path: Path | None = None
    index_path: Path | None = None
    csv_path: Path | None = None
    rows_written: int = 0


def _atomic_write_text(path: Path, content: str, encoding: str = "utf-8") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(content, encoding=encoding)
    os.replace(tmp, path)


def _esc(text: str | None) -> str:
    return escape(text or "", quote=True)


class LocalBoardExporter:
    """将达标爆品看板与每周复盘看板归档至指定目录，并维护总入口与方案 C 表格。"""

    MANIFEST_VERSION = 1

    def __init__(self, export_dir: str | Path, config: LocalBoardConfig) -> None:
        self.export_dir = Path(export_dir)
        self.config = config
        self.manifest_path = self.export_dir / "manifest.json"
        self.csv_path = self.export_dir / "选题归档表.csv"
        self.index_path = self.export_dir / "index.html"

    def _load_manifest(self) -> dict[str, Any]:
        if not self.manifest_path.is_file():
            return {
                "schema_version": self.MANIFEST_VERSION,
                "updated_at": None,
                "boards": {},
                "table_rows": {},
            }
        try:
            loaded = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"读取本地看板索引失败 ({self.manifest_path}): {exc}") from exc
        if not isinstance(loaded, dict):
            raise RuntimeError(f"本地看板索引格式非法 ({self.manifest_path})")
        loaded.setdefault("boards", {})
        loaded.setdefault("table_rows", {})
        return loaded

    def _save_manifest(self, manifest: dict[str, Any]) -> None:
        _atomic_write_text(
            self.manifest_path,
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        )

    def _write_csv_archive(self, manifest: dict[str, Any]) -> Path:
        rows_map: dict[str, dict[str, str]] = manifest.get("table_rows", {})
        ordered_rows = sorted(
            rows_map.values(),
            key=lambda r: (r.get("填报日期", ""), r.get("主题/热点", "")),
            reverse=True,
        )
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.csv_path.with_name(self.csv_path.name + ".tmp")
        # 使用 utf-8-sig (UTF-8 BOM)，确保 Windows Excel 与飞书多维表格导入均无中文乱码
        with tmp.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(TABLE_COLUMNS))
            writer.writeheader()
            for row in ordered_rows:
                writer.writerow({col: row.get(col, "") for col in TABLE_COLUMNS})
        os.replace(tmp, self.csv_path)
        return self.csv_path

    def _merge_rows(self, manifest: dict[str, Any], rows: list[TopicTableRow]) -> int:
        table_rows: dict[str, dict[str, str]] = manifest.setdefault("table_rows", {})
        for row in rows:
            table_rows[row.row_key] = row.to_csv_dict()
        return len(rows)

    def export_radar(self, report: RadarReport, html_content: str) -> LocalExportResult:
        """导出轨道一爆品看板：0 条爆品时严格静默不写目录。"""
        if self.config.silent_when_no_breakout and len(report.breakouts) == 0:
            return LocalExportResult(
                exported=False,
                kind="radar",
                reason="当日无超过阈值的爆品，已按规则静默跳过（未写入看板目录与归档表）",
            )

        rel_path = f"radar/{report.run_date}_爆品预警.html"
        board_file = self.export_dir / "radar" / f"{report.run_date}_爆品预警.html"
        _atomic_write_text(board_file, html_content)

        manifest = self._load_manifest()
        manifest["updated_at"] = report.generated_at
        board_key = f"radar:{report.run_date}"
        manifest["boards"][board_key] = {
            "key": board_key,
            "kind": "radar",
            "date": report.run_date,
            "label": f"{report.run_date} 爆品预警",
            "title": f"🔥 AI 爆品预警（{len(report.breakouts)} 条达标）",
            "rel_path": rel_path,
            "generated_at": report.generated_at,
            "count": len(report.breakouts),
            "highlights": [b.title for b in report.breakouts[:3]],
            "top_score": max((b.breakdown.total_score for b in report.breakouts), default=0.0),
        }

        rows_written = 0
        csv_out: Path | None = None
        if self.config.export_csv:
            rows = build_radar_table_rows(report, rel_path)
            rows_written = self._merge_rows(manifest, rows)
            csv_out = self._write_csv_archive(manifest)

        self._save_manifest(manifest)

        index_out: Path | None = None
        if self.config.build_index:
            index_out = self._write_index_html(manifest)

        return LocalExportResult(
            exported=True,
            kind="radar",
            reason=f"已导出 {len(report.breakouts)} 条达标爆品看板至指定目录",
            board_path=board_file,
            index_path=index_out,
            csv_path=csv_out,
            rows_written=rows_written,
        )

    def export_weekly(self, brief: WeeklyBrief, html_content: str) -> LocalExportResult:
        """导出轨道二每周热点复盘看板（固定产出，每周 1 期）。"""
        safe_week = brief.week_label.replace("/", "-").replace("\\", "-")
        rel_path = f"weekly/{safe_week}_每周复盘.html"
        board_file = self.export_dir / "weekly" / f"{safe_week}_每周复盘.html"
        _atomic_write_text(board_file, html_content)

        manifest = self._load_manifest()
        manifest["updated_at"] = brief.generated_at
        board_key = f"weekly:{safe_week}"
        highlights = []
        if brief.official_headline:
            highlights.append(f"主线：{brief.official_headline}")
        highlights.extend(g.title for g in brief.gem_picks[:2])

        manifest["boards"][board_key] = {
            "key": board_key,
            "kind": "weekly",
            "date": brief.run_date,
            "label": f"{brief.week_label} 每周复盘",
            "title": f"📰 AI 每周热点复盘 · {brief.week_label}",
            "rel_path": rel_path,
            "generated_at": brief.generated_at,
            "count": len(brief.gem_picks),
            "trend_count": len(brief.trend_packs),
            "highlights": highlights[:3],
        }

        rows_written = 0
        csv_out: Path | None = None
        if self.config.export_csv:
            rows = build_weekly_table_rows(brief, rel_path)
            rows_written = self._merge_rows(manifest, rows)
            csv_out = self._write_csv_archive(manifest)

        self._save_manifest(manifest)

        index_out: Path | None = None
        if self.config.build_index:
            index_out = self._write_index_html(manifest)

        return LocalExportResult(
            exported=True,
            kind="weekly",
            reason=f"已导出 {brief.week_label} 每周热点复盘看板至指定目录",
            board_path=board_file,
            index_path=index_out,
            csv_path=csv_out,
            rows_written=rows_written,
        )

    def _write_index_html(self, manifest: dict[str, Any]) -> Path:
        html = render_index_html(manifest)
        _atomic_write_text(self.index_path, html)
        return self.index_path


def render_index_html(manifest: dict[str, Any]) -> str:
    """渲染总入口导航看板 index.html（含历史期数筛选与方案 C 飞书表格预览）。"""
    boards = list((manifest.get("boards") or {}).values())
    boards.sort(key=lambda b: (b.get("date", ""), b.get("generated_at", "")), reverse=True)

    radar_cnt = sum(1 for b in boards if b.get("kind") == "radar")
    weekly_cnt = sum(1 for b in boards if b.get("kind") == "weekly")
    rows_map = manifest.get("table_rows") or {}
    ordered_rows = sorted(
        rows_map.values(),
        key=lambda r: (r.get("填报日期", ""), r.get("主题/热点", "")),
        reverse=True,
    )

    cards_html: list[str] = []
    for b in boards:
        kind = str(b.get("kind") or "radar")
        is_radar = kind == "radar"
        badge_cls = "badge-radar" if is_radar else "badge-weekly"
        badge_text = "🔥 爆品预警" if is_radar else "📰 每周复盘"
        rel = str(b.get("rel_path") or "")
        meta = (
            f"命中 {b.get('count', 0)} 条爆品 · 最高分 {float(b.get('top_score', 0)):.1f}"
            if is_radar
            else f"{b.get('count', 0)} 条媒体遗珠 · {b.get('trend_count', 0)} 组暗涌专题"
        )
        hl_items = "".join(f"<li>{_esc(str(h))}</li>" for h in (b.get("highlights") or []))
        cards_html.append(
            f"""
<article class="board-card {'is-radar' if is_radar else 'is-weekly'}" data-kind="{_esc(kind)}">
  <div class="card-top">
    <span class="badge {badge_cls}">{badge_text}</span>
    <span class="card-date">{_esc(str(b.get('date') or ''))}</span>
  </div>
  <h3 class="card-title"><a href="{_esc(rel)}">{_esc(str(b.get('title') or ''))}</a></h3>
  <div class="card-meta">{_esc(meta)}</div>
  <ul class="hl-list">{hl_items}</ul>
  <div class="card-foot">
    <span class="gen-time">生成于 {_esc(str(b.get('generated_at') or ''))}</span>
    <a class="open-btn" href="{_esc(rel)}">打开完整看板 →</a>
  </div>
</article>
"""
        )

    board_list_html = (
        "".join(cards_html)
        if cards_html
        else '<div class="empty">暂无归档看板。首次运行达标爆品或每周复盘后将自动出现在这里。</div>'
    )

    table_rows_html: list[str] = []
    for r in ordered_rows[:12]:
        ref_url = str(r.get("参考资料") or "")
        ref_cell = (
            f'<a href="{_esc(ref_url)}" target="_blank" rel="noopener noreferrer">原文</a>'
            if ref_url.startswith(("http://", "https://"))
            else "—"
        )
        att = str(r.get("预览报告") or "")
        att_cell = f'<a href="{_esc(att)}">{_esc(Path(att).name)}</a>' if att else "—"
        table_rows_html.append(
            "<tr>"
            f'<td class="col-topic">{_esc(r.get("主题/热点"))}</td>'
            f'<td class="col-date">{_esc(r.get("填报日期"))}</td>'
            f'<td><span class="chip">{_esc(r.get("内容分类"))}</span></td>'
            f'<td>{_esc(r.get("内容形式"))}</td>'
            f"<td>{ref_cell}</td>"
            f"<td>{att_cell}</td>"
            "</tr>"
        )

    table_body = (
        "".join(table_rows_html)
        if table_rows_html
        else '<tr><td colspan="6" class="empty-td">暂无归档选题记录</td></tr>'
    )

    updated_at = str(manifest.get("updated_at") or "尚未更新")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>AI 选题推荐总看板（本地自动化归档）</title>
  <style>
    :root {{
      --canvas: #F8F6F1;
      --surface: #FFFFFF;
      --ink: #1C1917;
      --ink-secondary: #57534E;
      --ink-muted: #78716C;
      --hairline: #E7E3DC;
      --hairline-strong: #D6D0C6;
      --radar: #C2410C;
      --radar-soft: #FFF7ED;
      --weekly: #1E3A5F;
      --weekly-soft: #EFF6FF;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: var(--canvas);
      color: var(--ink);
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Segoe UI", sans-serif;
      line-height: 1.6;
    }}
    .wrap {{ max-width: 1040px; margin: 0 auto; padding: 36px 24px 72px; }}
    .masthead {{
      border-top: 3px solid var(--ink);
      border-bottom: 1px solid var(--hairline-strong);
      padding: 20px 0 18px;
      margin-bottom: 24px;
    }}
    .eyebrow {{
      display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px;
      font-size: 12px; color: var(--ink-muted); letter-spacing: 0.04em; margin-bottom: 6px;
    }}
    h1 {{ margin: 0 0 6px; font-size: 28px; font-weight: 750; letter-spacing: -0.02em; }}
    .sub {{ margin: 0; font-size: 14.5px; color: var(--ink-secondary); }}
    .stats {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 16px;
      background: var(--surface); border: 1px solid var(--hairline); border-radius: 10px;
      padding: 16px 20px; margin-bottom: 24px;
    }}
    .stat-k {{ font-size: 12px; color: var(--ink-muted); }}
    .stat-v {{ font-size: 22px; font-weight: 700; font-variant-numeric: tabular-nums; }}
    .stat-v.radar {{ color: var(--radar); }}
    .stat-v.weekly {{ color: var(--weekly); }}
    .toolbar {{
      display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px;
      margin-bottom: 18px;
    }}
    .filters {{ display: flex; gap: 8px; }}
    .filter-btn {{
      border: 1px solid var(--hairline-strong); background: var(--surface); color: var(--ink-secondary);
      padding: 6px 14px; border-radius: 999px; font-size: 13px; font-weight: 600; cursor: pointer;
    }}
    .filter-btn.active {{ background: var(--ink); color: #FFFFFF; border-color: var(--ink); }}
    .csv-link {{
      font-size: 13px; font-weight: 600; color: var(--weekly); text-decoration: none;
      padding: 6px 12px; border-radius: 8px; background: var(--weekly-soft); border: 1px solid #BFDBFE;
    }}
    .csv-link:hover {{ text-decoration: underline; }}
    .grid {{
      display: grid; grid-template-columns: repeat(auto-fill, minmax(440px, 1fr)); gap: 18px;
    }}
    .board-card {{
      background: var(--surface); border: 1px solid var(--hairline); border-radius: 12px;
      padding: 20px 22px; display: flex; flex-direction: column; gap: 10px;
    }}
    .board-card.is-radar {{ border-left: 4px solid var(--radar); }}
    .board-card.is-weekly {{ border-left: 4px solid var(--weekly); }}
    .board-card.hidden {{ display: none; }}
    .card-top {{ display: flex; justify-content: space-between; align-items: center; }}
    .badge {{ font-size: 12px; font-weight: 700; padding: 2px 10px; border-radius: 999px; }}
    .badge-radar {{ background: var(--radar-soft); color: var(--radar); }}
    .badge-weekly {{ background: var(--weekly-soft); color: var(--weekly); }}
    .card-date {{ font-size: 13px; color: var(--ink-muted); font-variant-numeric: tabular-nums; }}
    .card-title {{ margin: 0; font-size: 18px; line-height: 1.35; }}
    .card-title a {{ color: var(--ink); text-decoration: none; }}
    .card-title a:hover {{ text-decoration: underline; }}
    .card-meta {{ font-size: 13px; color: var(--ink-secondary); font-weight: 600; }}
    .hl-list {{
      margin: 0; padding-left: 18px; color: var(--ink-secondary); font-size: 13.5px;
      display: flex; flex-direction: column; gap: 4px;
    }}
    .card-foot {{
      margin-top: auto; padding-top: 12px; border-top: 1px solid var(--hairline);
      display: flex; justify-content: space-between; align-items: center; gap: 10px;
    }}
    .gen-time {{ font-size: 12px; color: var(--ink-muted); }}
    .open-btn {{
      font-size: 13px; font-weight: 650; color: var(--ink); text-decoration: none;
      padding: 5px 12px; border: 1px solid var(--hairline-strong); border-radius: 6px;
    }}
    .open-btn:hover {{ background: var(--ink); color: #FFFFFF; border-color: var(--ink); }}
    .section-head {{
      margin: 38px 0 14px; padding-bottom: 8px; border-bottom: 1px solid var(--hairline-strong);
      display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 8px;
    }}
    .section-head h2 {{ margin: 0; font-size: 18px; }}
    .section-sub {{ font-size: 13px; color: var(--ink-muted); }}
    .table-wrap {{
      background: var(--surface); border: 1px solid var(--hairline); border-radius: 10px;
      overflow-x: auto;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; }}
    th, td {{ text-align: left; padding: 11px 14px; border-bottom: 1px solid var(--hairline); }}
    th {{ background: #FAF8F4; font-size: 12.5px; color: var(--ink-muted); font-weight: 650; white-space: nowrap; }}
    tr:last-child td {{ border-bottom: none; }}
    .col-topic {{ font-weight: 600; max-width: 380px; }}
    .col-date {{ font-variant-numeric: tabular-nums; white-space: nowrap; color: var(--ink-secondary); }}
    .chip {{
      display: inline-block; padding: 2px 8px; border-radius: 6px;
      background: #F3EFE8; color: var(--ink-secondary); font-size: 12px; font-weight: 600; white-space: nowrap;
    }}
    td a {{ color: var(--weekly); text-decoration: none; font-weight: 600; }}
    td a:hover {{ text-decoration: underline; }}
    .empty, .empty-td {{ padding: 28px; text-align: center; color: var(--ink-muted); }}
    @media (max-width: 640px) {{
      .grid {{ grid-template-columns: 1fr; }}
      .wrap {{ padding: 20px 14px 48px; }}
    }}
  </style>
</head>
<body>
  <main class="wrap">
    <header class="masthead">
      <div class="eyebrow">
        <span>本地双轨自动化总入口 · 方案 C 结构化归档</span>
        <span>最近更新：{_esc(updated_at)}</span>
      </div>
      <h1>AI 选题推荐总看板</h1>
      <p class="sub">平日仅在达标爆品出现时生成看板（无爆品静默不打扰）；每周一固定汇总上一周热点事件与专题包。</p>
    </header>

    <section class="stats">
      <div><div class="stat-k">累计爆品预警期数</div><div class="stat-v radar">{radar_cnt}</div></div>
      <div><div class="stat-k">累计每周复盘期数</div><div class="stat-v weekly">{weekly_cnt}</div></div>
      <div><div class="stat-k">方案 C 归档表总行数</div><div class="stat-v">{len(ordered_rows)}</div></div>
    </section>

    <div class="toolbar">
      <div class="filters" role="group" aria-label="按类型筛选">
        <button class="filter-btn active" data-filter="all">全部 ({len(boards)})</button>
        <button class="filter-btn" data-filter="radar">🔥 爆品预警 ({radar_cnt})</button>
        <button class="filter-btn" data-filter="weekly">📰 每周复盘 ({weekly_cnt})</button>
      </div>
      <a class="csv-link" href="选题归档表.csv" download>📥 下载 选题归档表.csv（可直接导入飞书新子表）</a>
    </div>

    <section class="grid" id="boardGrid">
      {board_list_html}
    </section>

    <section>
      <div class="section-head">
        <h2>📋 最新入库记录预览（100% 对齐飞书《选题管理》方案 C 列格式）</h2>
        <span class="section-sub">展示最近 12 条 · 完整历史见同目录 选题归档表.csv</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>主题/热点</th>
              <th>填报日期</th>
              <th>内容分类</th>
              <th>内容形式</th>
              <th>参考资料</th>
              <th>预览报告</th>
            </tr>
          </thead>
          <tbody>
            {table_body}
          </tbody>
        </table>
      </div>
    </section>
  </main>
  <script>
    (function () {{
      const buttons = document.querySelectorAll('.filter-btn');
      const cards = document.querySelectorAll('.board-card');
      buttons.forEach(function (btn) {{
        btn.addEventListener('click', function () {{
          const target = btn.getAttribute('data-filter');
          buttons.forEach(function (b) {{ b.classList.remove('active'); }});
          btn.classList.add('active');
          cards.forEach(function (c) {{
            const show = target === 'all' || c.getAttribute('data-kind') === target;
            c.classList.toggle('hidden', !show);
          }});
        }});
      }});
    }})();
  </script>
</body>
</html>
"""

"""命令行入口：支持 radar / weekly 的 preview / local / bitable / push 模式及 feishu-check 体检。"""

from __future__ import annotations

import argparse
from datetime import date
import json
import logging
import os
from pathlib import Path
import sys

from daily_topics.client import AIHotClient
from daily_topics.config import AppConfig, load_config
from daily_topics.env_loader import load_dotenv_file
from daily_topics.feishu_schema import build_radar_table_rows, build_weekly_table_rows
from daily_topics.local_board import LocalBoardExporter
from daily_topics.notifiers.feishu import FeishuWebhookNotifier
from daily_topics.notifiers.feishu_bitable import FeishuBitableClient, FeishuBitableError
from daily_topics.pipelines import run_radar_pipeline, run_weekly_pipeline
from daily_topics.renderers.feishu_card import (
    build_radar_feishu_card,
    build_weekly_feishu_card,
)
from daily_topics.renderers.html_renderer import (
    render_radar_html,
    render_weekly_html,
)
from daily_topics.renderers.markdown_renderer import (
    render_radar_markdown,
    render_weekly_markdown,
)
from daily_topics.state import HistoryStore

logger = logging.getLogger("daily_topics")


def _configure_logging(verbose: bool = False, log_file: str | None = None) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_file:
        lf = Path(log_file)
        lf.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(lf, encoding="utf-8"))

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=handlers,
        force=True,
    )


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _is_push_allowed(config_enabled: bool, force_push: bool) -> bool:
    if force_push or config_enabled:
        return True
    env_flag = os.environ.get("ENABLE_FEISHU_PUSH", "").strip().lower()
    return env_flag in ("1", "true", "yes", "on")


def _require_bitable_env() -> tuple[str, str, str, str]:
    app_id = os.environ.get("FEISHU_APP_ID", "").strip()
    app_secret = os.environ.get("FEISHU_APP_SECRET", "").strip()
    app_token = os.environ.get("FEISHU_BITABLE_APP_TOKEN", "").strip()
    table_id = os.environ.get("FEISHU_BITABLE_TABLE_ID", "").strip()
    missing = [
        name
        for name, val in (
            ("FEISHU_APP_ID", app_id),
            ("FEISHU_APP_SECRET", app_secret),
            ("FEISHU_BITABLE_APP_TOKEN", app_token),
            ("FEISHU_BITABLE_TABLE_ID", table_id),
        )
        if not val
    ]
    if missing:
        raise FeishuBitableError(f"缺少飞书多维表格必需环境变量: {', '.join(missing)}（请在 .env 或系统环境变量中配置）")
    return app_id, app_secret, app_token, table_id


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m daily_topics",
        description="基于 AIHOT 公开 API 的双轨制 AI 媒体选题推荐系统（爆品雷达 + 每周复盘）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name, help_text in (
        ("radar", "轨道一：爆品雷达巡检（仅达标爆品输出看板/写表/推群，0 爆品保持静默）"),
        ("weekly", "轨道二：每周选题复盘（固定汇报上一周热点事件、媒体遗珠与 7 天专题包）"),
    ):
        p = sub.add_parser(cmd_name, help=help_text)
        p.add_argument(
            "--mode",
            choices=("preview", "local", "bitable", "push"),
            default="preview",
            help=(
                "preview 仅生成校准预览不改历史；"
                "local 导出本地看板与方案 C CSV 至指定目录；"
                "bitable 自动写入飞书多维表格并上传预览报告附件；"
                "push 推送至飞书群自定义机器人 Webhook（默认 preview）"
            ),
        )
        p.add_argument(
            "--config",
            default="config.toml",
            help="配置文件路径（默认 config.toml）",
        )
        p.add_argument(
            "--output-dir",
            default=None,
            help="调试预览输出目录（默认读取 config.toml 中的 delivery.output_dir）",
        )
        p.add_argument(
            "--export-dir",
            default=None,
            help="local 模式指定的本地看板存放路径（默认读取 config.toml 中的 local_board.export_dir）",
        )
        p.add_argument(
            "--save-history",
            action="store_true",
            help="在 preview 模式下也强制写入 data/history.json",
        )
        p.add_argument(
            "--no-save-history",
            action="store_true",
            help="在 local/bitable 模式下仅试跑不写入 data/history.json（便于测试联调）",
        )
        p.add_argument(
            "--force-export",
            action="store_true",
            help="在 local/bitable weekly 模式下忽略同周重复校验，强制重新写入",
        )
        p.add_argument(
            "--force-push",
            action="store_true",
            help="在 push 模式下忽略 push_enabled=false 与同周重复校验",
        )
        p.add_argument(
            "--no-cache",
            action="store_true",
            help="禁用本地 ETag 缓存，强制重新拉取上游数据",
        )
        p.add_argument(
            "--log-file",
            default=None,
            help="附加写入日志文件路径（如 logs/automation.log，适合静默后台任务）",
        )
        p.add_argument(
            "-v",
            "--verbose",
            action="store_true",
            help="输出详细调试日志",
        )

    chk = sub.add_parser("feishu-check", help="只读检查飞书应用鉴权与目标多维表格字段配置")
    chk.add_argument("--config", default="config.toml", help="配置文件路径（默认 config.toml）")
    chk.add_argument("-v", "--verbose", action="store_true", help="输出详细调试日志")

    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv_file()
    parser = _build_parser()
    args = parser.parse_args(argv)
    _configure_logging(args.verbose, getattr(args, "log_file", None))

    config = load_config(args.config)

    if args.command == "feishu-check":
        return _handle_feishu_check(config)

    out_root = Path(args.output_dir or config.delivery.output_dir)
    export_root = Path(args.export_dir or config.local_board.export_dir)
    history = HistoryStore(config.delivery.history_path)
    client = AIHotClient(config.api, enable_cache=not args.no_cache)

    try:
        if args.command == "radar":
            return _handle_radar(args, config, client, history, out_root, export_root)
        return _handle_weekly(args, config, client, history, out_root, export_root)
    finally:
        client.close()


def _handle_feishu_check(config: AppConfig) -> int:
    app_id, app_secret, app_token, table_id = _require_bitable_env()
    bt_client = FeishuBitableClient(app_id, app_secret, timeout_seconds=config.api.timeout_seconds)
    bt_client.get_tenant_access_token()
    fields = bt_client.list_fields(app_token, table_id)
    logger.info("飞书鉴权与多维表格连通性正常: app_token=%s table_id=%s 字段数=%d", app_token, table_id, len(fields))
    for name, meta in fields.items():
        opts = f" options={list(meta.options)}" if meta.options else ""
        logger.info("  列 %-10s | type=%d (%s)%s", name, meta.field_type, meta.ui_type, opts)
    return 0


def _collect_attachments(
    upload_formats: tuple[str, ...],
    base_prefix: str,
    html_path: Path,
    md_path: Path,
) -> list[tuple[str, Path]]:
    attachments: list[tuple[str, Path]] = []
    for fmt in upload_formats:
        if fmt == "html":
            attachments.append((f"{base_prefix}.html", html_path))
        elif fmt == "md":
            attachments.append((f"{base_prefix}.md", md_path))
    return attachments


def _handle_radar(
    args: argparse.Namespace,
    config: AppConfig,
    client: AIHotClient,
    history: HistoryStore,
    out_root: Path,
    export_root: Path,
) -> int:
    report = run_radar_pipeline(config, client, history)
    html_content = render_radar_html(report)
    md_content = render_radar_markdown(report)
    card_payload = build_radar_feishu_card(report, max_bytes=config.delivery.feishu_max_bytes)

    logger.info(
        "爆品雷达完成: mode=%s date=%s breakouts=%d near_miss=%d api_requests=%d cache_hits=%d",
        args.mode,
        report.run_date,
        len(report.breakouts),
        len(report.near_miss_candidates),
        client.request_count,
        client.cache_hits,
    )

    today = date.fromisoformat(report.run_date)

    if args.mode == "local":
        exporter = LocalBoardExporter(export_root, config.local_board)
        result = exporter.export_radar(report, html_content)
        if not result.exported:
            logger.info("本地自动看板静默跳过: %s", result.reason)
            return 0

        logger.info(
            "本地爆品看板已生成: board=%s index=%s csv=%s rows=%d",
            result.board_path,
            result.index_path,
            result.csv_path,
            result.rows_written,
        )
        if not args.no_save_history:
            history.record_radar_alerts(report.breakouts, today)
            history.prune_expired(today, config.dedup.history_retention_days)
            history.save()
            logger.info("已更新跨日去重历史状态: %s", history.path)
        return 0

    day_dir = out_root / report.run_date
    html_path = day_dir / "radar_preview.html"
    md_path = day_dir / "radar_preview.md"
    card_path = day_dir / "radar_feishu_card.json"

    _write_text(html_path, html_content)
    _write_text(md_path, md_content)
    _write_text(card_path, json.dumps(card_payload, ensure_ascii=False, indent=2) + "\n")
    logger.info("预览报告已生成: html=%s md=%s card=%s", html_path, md_path, card_path)

    if args.mode == "bitable":
        if not report.breakouts:
            logger.info("本次巡检 0 条达标爆品：飞书多维表格保持静默，不写行、不传附件。")
            return 0

        app_id, app_secret, app_token, table_id = _require_bitable_env()
        bt_client = FeishuBitableClient(app_id, app_secret, timeout_seconds=config.api.timeout_seconds)
        prefix = f"{report.run_date}_爆品预警"
        rows = build_radar_table_rows(report, f"{prefix}.html")
        attachments = _collect_attachments(config.feishu_bitable.upload_formats, prefix, html_path, md_path)

        sync_res = bt_client.sync_rows_with_attachments(
            app_token=app_token,
            table_id=table_id,
            rows=rows,
            attachment_files=attachments,
            bitable_config=config.feishu_bitable,
            timezone_name=config.delivery.timezone,
        )
        logger.info(
            "飞书多维表格爆品写入完成: total=%d (复用空行=%d, 新增=%d) attachments=%d date_field=%s record_ids=%s",
            len(sync_res.record_ids),
            sync_res.reused_empty_count,
            sync_res.created_new_count,
            len(sync_res.uploaded_files),
            sync_res.resolved_date_field,
            list(sync_res.record_ids),
        )
        if not args.no_save_history:
            history.record_radar_alerts(report.breakouts, today)
            history.prune_expired(today, config.dedup.history_retention_days)
            history.save()
            logger.info("已更新跨日去重历史状态: %s", history.path)
        return 0

    if args.mode == "push":
        if not report.breakouts:
            logger.info("本次巡检 0 条达标爆品：飞书群保持静默，不发送任何消息。")
            return 0

        if not _is_push_allowed(config.delivery.push_enabled, args.force_push):
            logger.warning(
                "安全阀已拦截推群：config.delivery.push_enabled=false 且 ENABLE_FEISHU_PUSH 未启用。"
                "已安全降级为预览产物，未向飞书发送消息。"
            )
            return 0

        webhook_url = os.environ.get("FEISHU_WEBHOOK_URL", "").strip()
        if not webhook_url:
            logger.warning("未检测到环境变量 FEISHU_WEBHOOK_URL，已安全降级为仅生成预览产物。")
            return 0

        notifier = FeishuWebhookNotifier(
            webhook_url,
            secret=os.environ.get("FEISHU_WEBHOOK_SECRET"),
            timeout_seconds=config.api.timeout_seconds,
        )
        notifier.send_card(card_payload)

        history.record_radar_alerts(report.breakouts, today)
        history.prune_expired(today, config.dedup.history_retention_days)
        history.save()
        logger.info("已更新跨日去重历史状态: %s", history.path)
        return 0

    if args.save_history and report.breakouts:
        history.record_radar_alerts(report.breakouts, today)
        history.prune_expired(today, config.dedup.history_retention_days)
        history.save()
        logger.info("预览模式已按 --save-history 写入历史状态: %s", history.path)

    return 0


def _handle_weekly(
    args: argparse.Namespace,
    config: AppConfig,
    client: AIHotClient,
    history: HistoryStore,
    out_root: Path,
    export_root: Path,
) -> int:
    brief = run_weekly_pipeline(config, client, history)
    html_content = render_weekly_html(brief)
    md_content = render_weekly_markdown(brief)
    card_payload = build_weekly_feishu_card(brief, max_bytes=config.delivery.feishu_max_bytes)

    logger.info(
        "每周复盘完成: mode=%s week=%s gems=%d trend_packs=%d recent_alerts=%d api_requests=%d cache_hits=%d",
        args.mode,
        brief.week_label,
        len(brief.gem_picks),
        len(brief.trend_packs),
        len(brief.recent_alerts),
        client.request_count,
        client.cache_hits,
    )

    today = date.fromisoformat(brief.run_date)

    if args.mode == "local":
        if history.is_weekly_pushed(brief.week_label) and not args.force_export:
            logger.info("期号 %s 的每周复盘看板已生成过，自动跳过重复归档（可加 --force-export 覆盖）。", brief.week_label)
            return 0

        exporter = LocalBoardExporter(export_root, config.local_board)
        result = exporter.export_weekly(brief, html_content)
        logger.info(
            "本地每周复盘看板已生成: board=%s index=%s csv=%s rows=%d",
            result.board_path,
            result.index_path,
            result.csv_path,
            result.rows_written,
        )
        if not args.no_save_history:
            history.record_weekly_edition(brief.week_label, today)
            history.prune_expired(today, config.dedup.history_retention_days)
            history.save()
            logger.info("已记录周报期号状态: %s (%s)", brief.week_label, history.path)
        return 0

    day_dir = out_root / brief.run_date
    html_path = day_dir / "weekly_preview.html"
    md_path = day_dir / "weekly_preview.md"
    card_path = day_dir / "weekly_feishu_card.json"

    _write_text(html_path, html_content)
    _write_text(md_path, md_content)
    _write_text(card_path, json.dumps(card_payload, ensure_ascii=False, indent=2) + "\n")
    logger.info("周报预览已生成: html=%s md=%s card=%s", html_path, md_path, card_path)

    if args.mode == "bitable":
        if history.is_weekly_pushed(brief.week_label) and not args.force_export:
            logger.info("期号 %s 已写入过飞书多维表格，自动跳过（可加 --force-export 重新写入）。", brief.week_label)
            return 0

        app_id, app_secret, app_token, table_id = _require_bitable_env()
        bt_client = FeishuBitableClient(app_id, app_secret, timeout_seconds=config.api.timeout_seconds)
        safe_week = brief.week_label.replace("/", "-").replace("\\", "-")
        prefix = f"{safe_week}_每周复盘"
        rows = build_weekly_table_rows(brief, f"{prefix}.html")
        attachments = _collect_attachments(config.feishu_bitable.upload_formats, prefix, html_path, md_path)

        sync_res = bt_client.sync_rows_with_attachments(
            app_token=app_token,
            table_id=table_id,
            rows=rows,
            attachment_files=attachments,
            bitable_config=config.feishu_bitable,
            timezone_name=config.delivery.timezone,
        )
        logger.info(
            "飞书多维表格周报写入完成: week=%s total=%d (复用空行=%d, 新增=%d) attachments=%d date_field=%s record_ids=%s",
            brief.week_label,
            len(sync_res.record_ids),
            sync_res.reused_empty_count,
            sync_res.created_new_count,
            len(sync_res.uploaded_files),
            sync_res.resolved_date_field,
            list(sync_res.record_ids),
        )
        if not args.no_save_history:
            history.record_weekly_edition(brief.week_label, today)
            history.prune_expired(today, config.dedup.history_retention_days)
            history.save()
            logger.info("已记录周报期号状态: %s (%s)", brief.week_label, history.path)
        return 0

    if args.mode == "push":
        if history.is_weekly_pushed(brief.week_label) and not args.force_push:
            logger.info("期号 %s 本周已推送过，自动跳过避免重复刷屏。", brief.week_label)
            return 0

        if not _is_push_allowed(config.delivery.push_enabled, args.force_push):
            logger.warning(
                "安全阀已拦截推群：config.delivery.push_enabled=false 且 ENABLE_FEISHU_PUSH 未启用。"
                "已安全降级为预览产物，未向飞书发送消息。"
            )
            return 0

        webhook_url = os.environ.get("FEISHU_WEBHOOK_URL", "").strip()
        if not webhook_url:
            logger.warning("未检测到环境变量 FEISHU_WEBHOOK_URL，已安全降级为仅生成预览产物。")
            return 0

        notifier = FeishuWebhookNotifier(
            webhook_url,
            secret=os.environ.get("FEISHU_WEBHOOK_SECRET"),
            timeout_seconds=config.api.timeout_seconds,
        )
        notifier.send_card(card_payload)

        history.record_weekly_edition(brief.week_label, today)
        history.prune_expired(today, config.dedup.history_retention_days)
        history.save()
        logger.info("已记录周报推送状态: %s (%s)", brief.week_label, history.path)
        return 0

    if args.save_history:
        history.record_weekly_edition(brief.week_label, today)
        history.prune_expired(today, config.dedup.history_retention_days)
        history.save()
        logger.info("预览模式已按 --save-history 写入历史状态: %s", history.path)

    return 0


if __name__ == "__main__":
    sys.exit(main())
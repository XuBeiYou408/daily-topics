<div align="center">

# 📡 Daily Topics · AI 资讯双轨制选题推荐系统

**面向大众 / 泛科技媒体编辑部的「爆品雷达 + 每周复盘」自动化选题引擎**

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Dependencies](https://img.shields.io/badge/Runtime%20Dependencies-Zero%20(Stdlib%20Only)-2EA44F)](#核心亮点)
[![License](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![GitHub Actions](https://img.shields.io/badge/Automation-Windows%20%2F%20GitHub%20Actions-2088FF?logo=githubactions&logoColor=white)](#自动化部署方案)

*零第三方运行时依赖 · 零大模型 API 费用 · 零服务器运维成本 · 平日无爆品严格静默防刷屏*

</div>

---

## ✨ 核心亮点

- **🪶 极致轻量，零成本运行**：基于 [AIHOT Public API v1](https://aihot.news/openapi-v1.json) 与 **Python 3.11+ 纯标准库**构建，无需安装任何第三方包，无需购买 LLM Token，内置 HTTP ETag 缓存与请求限额保护。
- **🚦 双轨防刷屏设计**：彻底告别“每日信息轰炸”——平日只抓真正破圈的硬核爆品（**0 爆品时严格静默，不落盘、不写表、不发群**），每周一固定做系统化复盘与专题策划。
- **🎯 大众媒体向加权与双通道闸门**：结合实体破圈词典、传播角度词典、时效加成与分类权重，自动过滤纯硬核论文（`paper`）与纯工程技巧（`tip`），仅高分破格放行；同时内置多维冷却去重机制防止重复推题。
- **🧩 四种灵活交付形态**：
  1. **本地自动化看板（`local`）**：零门槛开箱即用，自动维护可视化总导航页 `index.html`、单期精美 HTML 看板与可直接导入飞书的 UTF-8 BOM CSV 选题表；
  2. **阈值校准预览（`preview`）**：直观对比「已过爆品线」与「未过线候选分差」，辅助精细微调阈值；
  3. **飞书多维表格直连（`bitable`）**：自动写入结构化字段并上传 **HTML + Markdown 双格式预览报告附件**，支持表内空行优先复用；
  4. **飞书群卡片推送（`push`）**：支持自定义机器人交互式卡片、HMAC-SHA256 签名校验与安全阀开关。
- **🤫 Windows 零黑框本地自动化 + GitHub Actions 云端托管**：支持一键双击 `.bat` 启停本地静默后台任务（无需管理员权限、支持关机补跑），也内置开箱即用的 GitHub Actions 定时工作流。

---

## 🏗️ 系统架构与双轨工作流

```mermaid
flowchart TD
    API["AIHOT Public API v1 (含 ETag 缓存与请求配额保护)"]

    API --> R["轨道一：平日爆品雷达 (radar)"]
    API --> W["轨道二：每周选题复盘 (weekly)"]

    subgraph RadarFlow["轨道一：双通道硬闸门 + 冷却去重"]
        R --> ChA["通道 A：多信源破圈事件 (hot-topics + stories)"]
        R --> ChB["通道 B：单源重磅核弹 (24h selected，自动剔除通道 A 已覆盖事件)"]
        ChA --> Gate{"达标爆品闸门 & 去重校验"}
        ChB --> Gate
        Gate -->|"0 条达标"| Silent["严格静默 (不生成文件 / 不写表 / 不推送)"]
        Gate -->|"≥1 条达标 (Top 3)"| ROut["输出爆品预警报告"]
    end

    subgraph WeeklyFlow["轨道二：周一 10:15 固定复盘"]
        W --> WOut["本周大局总述 + 上周已预警索引 + 媒体遗珠精选 + 7 天暗涌专题素材包"]
    end

    ROut --> Deliver
    WOut --> Deliver

    subgraph Deliver["多通道交付层"]
        D1["preview：本地阈值校准预览页"]
        D2["local：本地归档看板 (index.html + 选题归档表.csv)"]
        D3["bitable：飞书多维表格写入 + HTML/MD 双附件"]
        D4["push：飞书群自定义机器人卡片"]
    end
```

---

## 📊 四种运行模式对比

| 运行模式 | 命令参数 | 适用场景 | 产物与动作 | 是否需要飞书凭据 |
| :--- | :--- | :--- | :--- | :---: |
| **本地自动化看板** | `--mode local` | 个人 / 小团队零门槛使用（推荐先体验） | 维护 `index.html` 总入口、`选题归档表.csv` 及每期 HTML 报告 | 否 |
| **阈值校准预览** | `--mode preview` | 调整 `config.toml` 权重与阈值后的效果验证 | 在 `output/` 生成含“未过线分差区”的预览报告，不改去重历史 | 否 |
| **飞书多维表格直连** | `--mode bitable` | 团队协作选题库自动化入表与在线预览 | 写入飞书多维表格并自动上传 HTML + MD 预览报告附件 | 是（自建应用） |
| **飞书群卡片推送** | `--mode push` | 群内即时爆品提醒与周一简报推送 | 发送飞书交互式卡片（受 `ENABLE_FEISHU_PUSH` 安全阀保护） | 是（群机器人） |

---

## 🚀 快速开始

### 环境要求
- **Python 3.11+**（内置 `tomllib`、`zoneinfo`、`urllib` 等标准库，**无需 `pip install` 任何运行时依赖**）

### 1. 克隆项目
```bash
git clone https://github.com/XuBeiYou408/daily-topics.git
cd daily-topics
```

### 2. 零配置试跑本地看板（不写入去重历史）

**Windows PowerShell：**
```powershell
$env:PYTHONPATH = "src"
# 试跑轨道一：平日爆品雷达
python -m daily_topics radar --mode local --no-save-history
# 试跑轨道二：每周选题复盘
python -m daily_topics weekly --mode local --no-save-history --force-export
```

**macOS / Linux：**
```bash
PYTHONPATH=src python3 -m daily_topics radar --mode local --no-save-history
PYTHONPATH=src python3 -m daily_topics weekly --mode local --no-save-history --force-export
```

运行完成后，默认在 `boards/` 目录下自动生成结构化归档（可通过 `config.toml` 的 `[local_board].export_dir` 或 `--export-dir` 自定义路径）：
- `boards/index.html`：🌟 **总入口导航看板**（浏览器收藏即可按「爆品预警 / 每周复盘」筛选并查阅全部往期报告）
- `boards/选题归档表.csv`：📊 **UTF-8 BOM 归档表**（列名对齐飞书选题表方案 C，可直接一键导入飞书多维表格）
- `boards/radar/YYYY-MM-DD_爆品预警.html`：达标爆品日专属预警看板（0 爆品日静默不生成）
- `boards/weekly/YYYY-Www_每周复盘.html`：每周固定生成的上周热点复盘看板

### 3. 阈值校准预览模式
修改 `config.toml` 中的阈值或词典权重后，运行预览模式对比过线与未过线候选项：
```powershell
$env:PYTHONPATH = "src"
python -m daily_topics radar --mode preview
python -m daily_topics weekly --mode preview
```

---

## 🤖 自动化部署方案

### 方案 A：Windows 本地零黑框定时任务（无需管理员权限）

1. **可视化中文菜单（推荐）**：直接鼠标双击项目根目录的 `本地自动化开关.bat`，按提示数字即可：
   - `[1]` 一键开启本地看板模式（每天 `08:20` & `18:20` 巡检爆品，每周一 `10:15` 生成周报）
   - `[2]` 一键开启飞书多维表格直连模式
   - `[3]` 一键关闭并卸载全部本地定时任务
   - `[4]` 立即手动试跑本地看板
   - `[5]` 查看静默后台运行日志（`logs/automation.log`）

2. **命令行快捷切换**：
```powershell
.\本地自动化开关.bat on          # 开启本地看板模式
.\本地自动化开关.bat on-feishu   # 开启飞书多维表格模式
.\本地自动化开关.bat off         # 关闭并卸载所有定时任务
.\本地自动化开关.bat toggle      # 智能切换启停状态
.\本地自动化开关.bat status      # 查看任务计划状态

# 如需指定自定义看板导出路径：
.\scripts\manage_windows_tasks.ps1 -Action on -ExportDir "C:\Users\<YourName>\Desktop\AI选题看板"
```
> 后台任务通过 `pythonw.exe` 调用 `scripts/run_local_job.py` 静默执行，**绝不弹出黑框**，且开启了 Windows 任务计划的 `StartWhenAvailable`（关机错过触发时间后，下次开机自动补跑）。

### 方案 B：飞书多维表格直连 / 群卡片推送

1. 复制环境变量模板并填入凭据（`.env` 已在 `.gitignore` 中被严格忽略，**切勿提交至版本库**）：
```powershell
Copy-Item .env.example .env
```

2. 在 `.env` 中配置对应字段：
```dotenv
# 飞书多维表格直连模式（--mode bitable）
FEISHU_APP_ID=cli_your_app_id_here
FEISHU_APP_SECRET=your_app_secret_here
FEISHU_BITABLE_APP_TOKEN=your_bitable_app_token_here
FEISHU_BITABLE_TABLE_ID=tbl_your_table_id_here

# 飞书群自定义机器人模式（--mode push，可选）
# FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/your-webhook-token
# FEISHU_WEBHOOK_SECRET=your_optional_sign_secret
```

3. 执行只读体检与写入：
```powershell
$env:PYTHONPATH = "src"
# 1) 只读体检：核验鉴权与目标表字段是否齐全
python -m daily_topics feishu-check

# 2) 爆品雷达写入多维表格（0 爆品严格静默；优先复用表内空白行）
python -m daily_topics radar --mode bitable

# 3) 每周复盘写入多维表格（1 期 1 行总览 + HTML/MD 原生双附件）
python -m daily_topics weekly --mode bitable
```

### 方案 C：GitHub Actions 免费云端定时托管

仓库已内置两条工作流：
- `.github/workflows/breakout_radar.yml`：北京时间每日 `08:20` 与 `18:20` 自动巡检
- `.github/workflows/weekly_digest.yml`：北京时间每周一 `10:15` 自动复盘

在 GitHub 仓库的 **Settings → Secrets and variables → Actions** 中按需配置：
- **多维表格模式**：添加 Secrets `FEISHU_APP_ID`、`FEISHU_APP_SECRET`、`FEISHU_BITABLE_APP_TOKEN`、`FEISHU_BITABLE_TABLE_ID`，并添加 Repository Variable `ENABLE_FEISHU_PUSH = true`；
- **群卡片模式**：添加 Secret `FEISHU_WEBHOOK_URL`（及可选 `FEISHU_WEBHOOK_SECRET`），并添加 Repository Variable `ENABLE_FEISHU_PUSH = true`；
- **仅预览模式**：不配置上述变量时默认运行 `preview` 并将报告作为 Workflow Artifacts 保留 14 天。

工作流在有新推送记录时会自动提交更新 `data/history.json` 以维持跨日冷却去重状态。

---

## ⚙️ 阈值三档与配置指南

核心策略统一集中在 [config.toml](config.toml) 中，支持随时微调：

| 档位参考 | 通道 A · 多信源破圈 (`sources / participants / score`) | 通道 B · 单源重磅核弹 (`raw_score / media_score`) | 适用节奏 |
| :--- | :---: | :---: | :--- |
| **严格档** | `4 / 18 / 88.0` | `88 / 96.0` | 仅抓行业级大事件，低频高精 |
| **均衡档（默认）** | `3 / 14 / 82.0` | `84 / 92.0` | 兼顾破圈热点与重要产品发布 |
| **灵敏档** | `3 / 10 / 74.0` | `80 / 86.0` | 适合日更高频追踪，扩大候选池 |

此外，你还可以自由定制：
- `[scoring.category_weights]`：各类目权重（如 `ai-products`、`industry`、`ai-models`、`paper` 等）
- `[scoring.entities]` & `[scoring.angle_keywords]`：大众媒体高传播实体与角度词加权词典
- `[[trends.themes]]`：每周「7 天暗涌专题素材包」聚合主题定义
- `[dedup]`：条目冷却期（默认 14 天）、事件冷却期（默认 7 天）与标题相似度阈值

---

## 📂 项目结构

```text
daily-topics/
├── .github/workflows/          # GitHub Actions 定时任务（爆品雷达 + 每周复盘）
│   ├── breakout_radar.yml
│   └── weekly_digest.yml
├── data/
│   └── history.json            # 冷却去重与往期预警索引状态文件
├── scripts/
│   ├── manage_windows_tasks.ps1# Windows 零黑框任务计划一键启停与菜单脚本
│   └── run_local_job.py        # pythonw.exe 静默执行包装器
├── src/daily_topics/
│   ├── __main__.py             # CLI 主入口（radar / weekly / feishu-check）
│   ├── client.py               # AIHOT Public API 客户端（ETag 缓存 + 重试限流）
│   ├── config.py               # config.toml 强类型配置解析器
│   ├── env_loader.py           # 零依赖 .env 加载器（系统环境变量优先）
│   ├── feishu_schema.py        # 飞书多维表格方案 C 行模型与字段映射
│   ├── local_board.py          # 本地看板导出器（index.html + CSV + 清单）
│   ├── models.py               # 领域数据模型定义
│   ├── pipelines.py            # 双轨业务编排器（爆品雷达 / 每周复盘）
│   ├── scoring.py              # 媒体分值计算、双通道硬闸门与标签分类
│   ├── state.py                # 历史去重持久化存储
│   ├── trends.py               # 7 天暗涌专题素材包聚合引擎
│   ├── notifiers/              # 飞书群 Webhook 与多维表格 API 客户端
│   └── renderers/              # HTML 精美看板 / Markdown / 飞书卡片渲染器
├── tests/                      # 基于 unittest 的全套单元测试
├── .env.example                # 环境变量脱敏模板
├── config.toml                 # 阈值、权重词典与主题核心配置
├── pyproject.toml              # 项目元信息与命令行入口定义
├── 本地自动化开关.bat           # Windows 双击交互式开关入口
└── LICENSE                     # MIT 开源协议
```

---

## 🧪 运行单元测试

```powershell
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
```

---

## 🛡️ 安全与合规声明

- **凭据隔离**：所有飞书密钥仅通过本地 `.env` 或系统环境变量 / GitHub Secrets 读取，严禁写入 `config.toml` 或提交到代码仓库；日志输出内置 Webhook Token 脱敏保护。
- **数据源合规**：本工具面向**团队内部编辑选题参考**，请遵守 [AIHOT 公开使用规则](https://aihot.news/terms)，勿用于商业代理转售或公开镜像站点。
- **事实核查**：聚合标题与摘要源自第三方渠道，动笔撰稿或公开发布前，请务必点击看板中的原文链接核实一手信源与原始数据。

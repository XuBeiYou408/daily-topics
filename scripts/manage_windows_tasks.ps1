<#
.SYNOPSIS
    Windows 本地零黑框定时任务一键开关与管理脚本（普通用户权限，无需管理员提权）。
.DESCRIPTION
    支持鼠标双击根目录「本地自动化开关.bat」进入中文交互菜单，也支持命令行一键启停：
      本地自动化开关.bat on          # 开启（本地看板模式）
      本地自动化开关.bat on-feishu   # 开启（直连写入飞书多维表格模式）
      本地自动化开关.bat off         # 关闭（卸载全部本地定时任务）
      本地自动化开关.bat toggle      # 智能切换（已开则关，已关则开）
      本地自动化开关.bat status      # 查看当前运行状态
#>

param(
    [ValidateSet(
        "menu", "on", "on-feishu", "off", "toggle",
        "register", "unregister", "status",
        "test-radar", "test-weekly", "test-all", "logs"
    )]
    [string]$Action = "menu",

    [ValidateSet("local", "bitable")]
    [string]$Mode = "local",

    [string]$ExportDir = "",

    [string]$RadarMorningTime = "08:20",

    [string]$RadarEveningTime = "18:20",

    [string]$WeeklyMondayTime = "10:15"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$RunnerScript = Join-Path $ProjectRoot "scripts\run_local_job.py"
$ConfigFile = Join-Path $ProjectRoot "config.toml"
$LogFile = Join-Path $ProjectRoot "logs\automation.log"
$RadarTaskName = "AITopicRadar_Daily"
$WeeklyTaskName = "AITopicWeekly_Monday"

function Resolve-PythonwPath {
    $pyCmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
    if ($pyCmd) {
        return $pyCmd.Source
    }
    $pyFallback = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($pyFallback) {
        $candidate = Join-Path (Split-Path $pyFallback.Source -Parent) "pythonw.exe"
        if (Test-Path $candidate) {
            return $candidate
        }
        return $pyFallback.Source
    }
    throw "未在 PATH 中找到 pythonw.exe 或 python.exe，请确认已安装 Python 3.11+。"
}

function Get-ConfiguredExportDir {
    if ($ExportDir.Trim()) {
        return $ExportDir.Trim()
    }
    if (Test-Path $ConfigFile) {
        $content = Get-Content $ConfigFile -Encoding UTF8
        $inLocalBoard = $false
        foreach ($line in $content) {
            $trimmed = $line.Trim()
            if ($trimmed -match '^\[(.+)\]$') {
                $inLocalBoard = ($Matches[1] -eq 'local_board')
                continue
            }
            if ($inLocalBoard -and $trimmed -match '^export_dir\s*=\s*"([^"]+)"') {
                return $Matches[1]
            }
        }
    }
    return "boards"
}

function Build-RunnerArgs {
    param(
        [string]$SubCommand,
        [string]$RunMode,
        [switch]$NoSaveHistory,
        [switch]$ForceExport
    )
    $parts = @(
        "`"$RunnerScript`"",
        $SubCommand,
        "--mode", $RunMode
    )
    if ($RunMode -eq "local" -and $ExportDir.Trim()) {
        $parts += @("--export-dir", "`"$($ExportDir.Trim())`"")
    }
    if ($NoSaveHistory) {
        $parts += "--no-save-history"
    }
    if ($ForceExport) {
        $parts += "--force-export"
    }
    return ($parts -join " ")
}

function Test-AutomationEnabled {
    $t1 = Get-ScheduledTask -TaskName $RadarTaskName -ErrorAction SilentlyContinue
    $t2 = Get-ScheduledTask -TaskName $WeeklyTaskName -ErrorAction SilentlyContinue
    return ($null -ne $t1 -or $null -ne $t2)
}

function Get-CurrentTaskMode {
    $t1 = Get-ScheduledTask -TaskName $RadarTaskName -ErrorAction SilentlyContinue
    if ($t1 -and $t1.Actions -and $t1.Actions.Count -gt 0) {
        $argText = [string]$t1.Actions[0].Arguments
        if ($argText -match '--mode\s+bitable') {
            return "bitable (飞书多维表格)"
        }
        if ($argText -match '--mode\s+local') {
            return "local (本地看板)"
        }
    }
    return "未知"
}

function Show-Status {
    Write-Host ""
    Write-Host "================ AI 选题本地自动化状态 ================" -ForegroundColor Cyan
    $enabled = Test-AutomationEnabled
    if ($enabled) {
        Write-Host "  总开关状态 : [已开启] 模式 = $(Get-CurrentTaskMode)" -ForegroundColor Green
    } else {
        Write-Host "  总开关状态 : [已关闭] 当前无后台定时任务" -ForegroundColor Yellow
    }
    Write-Host "  默认看板目录 : $(Get-ConfiguredExportDir)"
    Write-Host "  运行日志文件 : $LogFile"
    Write-Host "------------------------------------------------------"
    foreach ($name in @($RadarTaskName, $WeeklyTaskName)) {
        $task = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
        if (-not $task) {
            Write-Host "  [$name] 未注册" -ForegroundColor DarkGray
            continue
        }
        $info = Get-ScheduledTaskInfo -TaskName $name
        Write-Host "  [$name]" -ForegroundColor White
        Write-Host "    状态=$($task.State) | 下次运行=$($info.NextRunTime) | 上次运行=$($info.LastRunTime) | 退出码=$($info.LastTaskResult)"
    }
    Write-Host "======================================================" -ForegroundColor Cyan
    Write-Host ""
}

function Enable-Automation {
    param([string]$TargetMode)

    if ($TargetMode -eq "bitable") {
        $envFile = Join-Path $ProjectRoot ".env"
        if (-not (Test-Path $envFile) -and -not $env:FEISHU_APP_ID) {
            Write-Host "警告：未检测到根目录 .env 或环境变量 FEISHU_APP_ID，请确认飞书凭据已配置。" -ForegroundColor Yellow
        }
    }

    $pythonw = Resolve-PythonwPath
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 5)

    $radarArgs = Build-RunnerArgs -SubCommand "radar" -RunMode $TargetMode
    $radarAction = New-ScheduledTaskAction -Execute $pythonw -Argument $radarArgs -WorkingDirectory $ProjectRoot
    $radarTriggers = @(
        (New-ScheduledTaskTrigger -Daily -At $RadarMorningTime),
        (New-ScheduledTaskTrigger -Daily -At $RadarEveningTime)
    )
    Register-ScheduledTask `
        -TaskName $RadarTaskName `
        -Action $radarAction `
        -Trigger $radarTriggers `
        -Settings $settings `
        -Description "AI 选题爆品雷达 ($TargetMode)：每天 $RadarMorningTime & $RadarEveningTime 静默巡检，无爆品静默" `
        -Force | Out-Null

    $weeklyArgs = Build-RunnerArgs -SubCommand "weekly" -RunMode $TargetMode
    $weeklyAction = New-ScheduledTaskAction -Execute $pythonw -Argument $weeklyArgs -WorkingDirectory $ProjectRoot
    $weeklyTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At $WeeklyMondayTime
    Register-ScheduledTask `
        -TaskName $WeeklyTaskName `
        -Action $weeklyAction `
        -Trigger $weeklyTrigger `
        -Settings $settings `
        -Description "AI 选题每周复盘 ($TargetMode)：每周一 $WeeklyMondayTime 固定生成上周热点复盘" `
        -Force | Out-Null

    $modeLabel = if ($TargetMode -eq "bitable") { "飞书多维表格模式 (bitable)" } else { "本地看板模式 (local)" }
    Write-Host ""
    Write-Host "[已开启] 本地零黑框定时自动化 -> $modeLabel" -ForegroundColor Green
    Write-Host "  1. 平日爆品雷达 ($RadarTaskName)  : 每天 $RadarMorningTime & $RadarEveningTime（0 爆品静默不写入）"
    Write-Host "  2. 每周热点复盘 ($WeeklyTaskName) : 每周一 $WeeklyMondayTime（固定汇报上周热点）"
    Write-Host "  静默解释器 : $pythonw"
    if ($TargetMode -eq "local") {
        Write-Host "  看板输出路径 : $(Get-ConfiguredExportDir)"
    }
    Write-Host "  关机补跑保护 : 已开启（错过时间点后，下次开机自动补跑）"
    Write-Host ""
}

function Disable-Automation {
    $removed = 0
    foreach ($name in @($RadarTaskName, $WeeklyTaskName)) {
        if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
            Write-Host "  已关闭并移除任务: $name" -ForegroundColor Yellow
            $removed++
        }
    }
    if ($removed -eq 0) {
        Write-Host "本地自动化原本即处于关闭状态，无需重复卸载。" -ForegroundColor DarkGray
    } else {
        Write-Host "[已关闭] 所有本地自动定时任务已停止并清理完毕。" -ForegroundColor Green
    }
}

function Invoke-TrialRun {
    param(
        [string]$SubCommand,
        [string]$TargetMode
    )
    $python = (Get-Command python.exe).Source
    $cliArgs = @($RunnerScript, $SubCommand, "--mode", $TargetMode, "--no-save-history")
    if ($SubCommand -eq "weekly") {
        $cliArgs += "--force-export"
    }
    if ($TargetMode -eq "local" -and $ExportDir.Trim()) {
        $cliArgs += @("--export-dir", $ExportDir.Trim())
    }
    Write-Host "正在试跑 $SubCommand ($TargetMode 模式，不写入历史去重文件)..." -ForegroundColor Cyan
    & $python @cliArgs
}

function Show-RecentLogs {
    Write-Host ""
    if (-not (Test-Path $LogFile)) {
        Write-Host "暂无运行日志 ($LogFile)。" -ForegroundColor DarkGray
        return
    }
    Write-Host "=== 最近 30 行运行日志 ($LogFile) ===" -ForegroundColor Cyan
    Get-Content $LogFile -Encoding UTF8 -Tail 30
    Write-Host ""
}

function Start-InteractiveMenu {
    while ($true) {
        Show-Status
        Write-Host "请选择操作（输入数字后按回车）：" -ForegroundColor White
        Write-Host "  [1] 一键开启本地自动化（本地看板模式：写入 $(Get-ConfiguredExportDir)）"
        Write-Host "  [2] 一键开启本地自动化（飞书表格模式：直连写入飞书多维表格 + 双附件）"
        Write-Host "  [3] 一键关闭本地自动化（停止并卸载定时任务）"
        Write-Host "  [4] 立刻手动试跑一次本地看板（爆品雷达 + 每周复盘，不改历史）"
        Write-Host "  [5] 查看最近后台运行日志"
        Write-Host "  [0] 退出"
        Write-Host ""
        $choice = Read-Host "请输入编号"

        switch ($choice.Trim()) {
            "1" {
                $customDir = Read-Host "请输入看板存放目录（直接回车使用默认: $(Get-ConfiguredExportDir)）"
                if ($customDir.Trim()) {
                    $script:ExportDir = $customDir.Trim()
                }
                Enable-Automation -TargetMode "local"
            }
            "2" {
                Enable-Automation -TargetMode "bitable"
            }
            "3" {
                Disable-Automation
            }
            "4" {
                Invoke-TrialRun -SubCommand "radar" -TargetMode "local"
                Invoke-TrialRun -SubCommand "weekly" -TargetMode "local"
            }
            "5" {
                Show-RecentLogs
            }
            "0" {
                Write-Host "已退出。"
                return
            }
            default {
                Write-Host "无效选项，请输入 0-5 之间的数字。" -ForegroundColor Red
            }
        }
    }
}

switch ($Action) {
    "menu" {
        Start-InteractiveMenu
    }
    "on" {
        Enable-Automation -TargetMode $Mode
    }
    "on-feishu" {
        Enable-Automation -TargetMode "bitable"
    }
    "register" {
        Enable-Automation -TargetMode $Mode
    }
    "off" {
        Disable-Automation
    }
    "unregister" {
        Disable-Automation
    }
    "toggle" {
        if (Test-AutomationEnabled) {
            Disable-Automation
        } else {
            Enable-Automation -TargetMode $Mode
        }
    }
    "status" {
        Show-Status
    }
    "test-radar" {
        Invoke-TrialRun -SubCommand "radar" -TargetMode $Mode
    }
    "test-weekly" {
        Invoke-TrialRun -SubCommand "weekly" -TargetMode $Mode
    }
    "test-all" {
        Invoke-TrialRun -SubCommand "radar" -TargetMode $Mode
        Invoke-TrialRun -SubCommand "weekly" -TargetMode $Mode
    }
    "logs" {
        Show-RecentLogs
    }
}

<#
.SYNOPSIS
    Единая команда проверки качества ИИ-администратора перед коммитом или релизом.
.DESCRIPTION
    1. Запускает быстрые unit/integration тесты (pytest).
    2. Прогоняет регрессионные eval-сценарии (по умолчанию в быстром --mock режиме).
    Опционально:
      -Live    — дополнительно прогоняет сценарии через живую LLM.
      -Harvest — собирает новые сбои/правки из локальной БД в evals/harvested_failures.json.
.EXAMPLE
    .\scripts\verify.ps1
    .\scripts\verify.ps1 -Live
    .\scripts\verify.ps1 -Harvest
#>

param(
    [switch]$Live,
    [switch]$Harvest
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $ProjectRoot

try {
    $VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
    $Python = if (Test-Path $VenvPython) { $VenvPython } else { "python" }

    Write-Host "`n========================================" -ForegroundColor Cyan
    Write-Host " 0/3  Ruff Linter & Syntax Check" -ForegroundColor Cyan
    Write-Host "========================================" -ForegroundColor Cyan
    & $Python -m ruff check core api services
    if ($LASTEXITCODE -ne 0) {
        Write-Host "`n❌ Ruff обнаружил ошибки в коде. Останавливаем проверку." -ForegroundColor Red
        exit $LASTEXITCODE
    }

    Write-Host "`n========================================" -ForegroundColor Cyan
    Write-Host " 1/3  System Doctor (диагностика целостности)" -ForegroundColor Cyan
    Write-Host "========================================" -ForegroundColor Cyan
    & $Python -m core.doctor --strict
    if ($LASTEXITCODE -ne 0) {
        Write-Host "`n❌ System Doctor обнаружил критические ошибки. Останавливаем проверку." -ForegroundColor Red
        exit $LASTEXITCODE
    }

    Write-Host "`n========================================" -ForegroundColor Cyan
    if ($Live) {
        Write-Host " 2/3  Pytest FULL (включая живые E2E LLM-тесты)" -ForegroundColor Cyan
        Write-Host "========================================" -ForegroundColor Cyan
        & $Python -m pytest tests -q
    } else {
        Write-Host " 2/3  Pytest FAST (логика, БД, интеграции без живых LLM E2E)" -ForegroundColor Cyan
        Write-Host "========================================" -ForegroundColor Cyan
        & $Python -m pytest tests -q --ignore=tests/test_vladimir_booking.py --ignore=tests/test_vladimir_reschedule.py
    }
    if ($LASTEXITCODE -ne 0) {
        Write-Host "`n❌ Pytest упал. Останавливаем проверку." -ForegroundColor Red
        exit $LASTEXITCODE
    }

    if ($Harvest) {
        Write-Host "`n========================================" -ForegroundColor Cyan
        Write-Host " Сбор сбоев из БД (harvest_failures)" -ForegroundColor Cyan
        Write-Host "========================================" -ForegroundColor Cyan
        & $Python evals/harvest_failures.py --business gladkaya --output evals/harvested_failures.json
        if ($LASTEXITCODE -ne 0) {
            Write-Host "`n⚠️ Не удалось собрать сбои из БД (проверьте наличие БД), продолжаем." -ForegroundColor Yellow
        }
    }

    Write-Host "`n========================================" -ForegroundColor Cyan
    if ($Live) {
        Write-Host " 2/2  Regression Evals (LIVE LLM)" -ForegroundColor Cyan
        Write-Host "========================================" -ForegroundColor Cyan
        & $Python evals/run_regression_evals.py --live --threshold 95
    } else {
        Write-Host " 2/2  Regression Evals (MOCK)" -ForegroundColor Cyan
        Write-Host "========================================" -ForegroundColor Cyan
        & $Python evals/run_regression_evals.py --mock --threshold 95
    }

    if ($LASTEXITCODE -ne 0) {
        Write-Host "`n❌ Regression Evals не прошли порог качества." -ForegroundColor Red
        exit $LASTEXITCODE
    }

    Write-Host "`n✅ Все проверки пройдены! Можно коммитить / деплоить." -ForegroundColor Green
    exit 0
}
finally {
    Pop-Location
}

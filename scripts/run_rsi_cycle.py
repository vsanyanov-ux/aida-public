#!/usr/bin/env python3
"""
Recursive Self-Improvement (RSI) CLI Runner
============================================
Runs the closed-loop self-improvement cycle:
- Harvests low-scoring/corrected dialogs
- Performs error clustering & synthesizes prompt mutations
- Evaluates against Google ADK regression datasets
- Safely promotes candidate prompts (or rolls back)

Usage:
  python scripts/run_rsi_cycle.py --business gladkaya --dry-run
  python scripts/run_rsi_cycle.py --business gladkaya --curate-few-shot
  python scripts/run_rsi_cycle.py --rollback 1
"""

import os
import sys
import argparse
import logging
from pathlib import Path

# Ensure UTF-8 on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception as e:
        sys.stderr.write(f"Предупреждение кодировки консоли: {e}\n")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.rsi_optimizer import RSIOptimizer
from services.few_shot_curator import curate_few_shot_database

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("scripts.run_rsi_cycle")


def main():
    parser = argparse.ArgumentParser(description="CRM AI Administrator Recursive Self-Improvement (RSI) Runner")
    parser.add_argument("--business", type=str, default="gladkaya", help="Business type (gladkaya, forma)")
    parser.add_argument("--dry-run", action="store_true", help="Evaluate and simulate without overwriting active prompt")
    parser.add_argument("--no-auto-apply", action="store_true", help="Do not promote even if Quality Gate passes")
    parser.add_argument("--curate-few-shot", action="store_true", help="Run hygiene and deduplication on dynamic few-shot DB")
    parser.add_argument("--threshold", type=float, default=0.95, help="Minimum passing score for Quality Gate")
    parser.add_argument("--rollback", type=int, default=None, help="Iteration ID to roll back to")

    args = parser.parse_args()

    print("\n" + "=" * 70)
    print("🤖 RECURSIVE SELF-IMPROVEMENT (RSI) PIPELINE")
    print(f"Target Business: {args.business.upper()}")
    print("=" * 70)

    # 1. Rollback
    if args.rollback is not None:
        print(f"\n⏪ Выполняется откат к состоянию до итерации #{args.rollback}...")
        optimizer = RSIOptimizer(business_type=args.business)
        success = optimizer.rollback_iteration(args.rollback)
        if success:
            print("✅ Откат успешно завершен! Промпт восстановлен из резервной копии.")
        else:
            print("❌ Ошибка при выполнении отката.")
        return

    # 2. Curate few-shot
    if args.curate_few_shot:
        print("\n🧹 Запуск курации динамической Few-Shot базы...")
        curate_res = curate_few_shot_database(business_type=args.business, auto_prune=True)
        print(f"  • Всего записей: {curate_res['total_scanned']}")
        print(f"  • Найдено дубликатов: {curate_res['duplicates_found']}")
        print(f"  • Разрешено конфликтов: {curate_res['conflicts_resolved']}")
        print(f"  • Активных эталонов: {curate_res['active_examples_count']}")

    # 3. Run RSI cycle
    print(f"\n⚙️ Запуск цикла самооптимизации (Threshold >= {args.threshold * 100:.0f}%)...")
    optimizer = RSIOptimizer(business_type=args.business, threshold=args.threshold)
    result = optimizer.run_cycle(auto_apply=not args.no_auto_apply, dry_run=args.dry_run)

    print("\n" + "-" * 70)
    print(f"Результат цикла RSI: [{result.status.upper()}]")
    print(f"Итерация ID: {result.iteration_id}")
    print(f"Балл до (Baseline):      {result.baseline_score * 100:.1f}%")
    print(f"Балл после (Candidate):  {result.candidate_score * 100:.1f}%")
    print(f"Количество регрессий:   {result.regressions_count}")
    print(f"Гипотеза: {result.hypothesis}")
    if result.diff:
        print("\n--- Сгенерированный diff промпта ---")
        print(result.diff)
    print("-" * 70)
    print(f"Сообщение: {result.message}\n")


if __name__ == "__main__":
    main()

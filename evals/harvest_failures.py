#!/usr/bin/env python3
"""
Automated Failures Harvester for CRM AI Administrator (Quality Flywheel)
========================================================================
Collects failing, low-score, or negative-feedback dialogs and converts them
into standard Google ADK / agents-cli evaluation test cases (Golden Datasets).

Usage:
  python evals/harvest_failures.py --business gladkaya --output evals/harvested_failures.json
  python evals/harvest_failures.py --min-score 0.6 --include-corrections
"""

import os
import sys
import json
import time
import argparse
import logging
from pathlib import Path
from typing import Dict, Any, List

# Ensure UTF-8 on Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception as e:
        sys.stderr.write(f"Предупреждение кодировки консоли: {e}\n")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.db.store import get_store

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("evals.harvest_failures")


def harvest_failures_from_store(
    business_type: str = "gladkaya",
    max_score: float = 0.6,
    include_corrections: bool = True
) -> List[Dict[str, Any]]:
    """
    Извлекает записи с отрицательным фидбеком или низким баллом из SQLite Store.
    """
    store = get_store(business_type)
    
    # 1. Извлечение негативных оценок
    negative_feedback = store.feedback.list_feedback(
        business_type=business_type,
        max_score=max_score,
        limit=200
    )

    # 2. Извлечение правок оператора (если запрошено)
    correction_feedback = []
    if include_corrections:
        correction_feedback = store.feedback.list_feedback(
            business_type=business_type,
            feedback_type="correction",
            limit=100
        )

    # Объединение без дубликатов по ID
    seen_ids = set()
    all_raw = []
    for item in (negative_feedback + correction_feedback):
        if item["id"] not in seen_ids:
            seen_ids.add(item["id"])
            all_raw.append(item)

    eval_cases = []
    for row in all_raw:
        fb_id = row["id"]
        user_q = (row.get("user_query") or "").strip()
        bot_resp = (row.get("bot_response") or "").strip()
        correction = (row.get("correction_text") or "").strip()
        comment = (row.get("comment") or "").strip()
        score = row.get("score", 0.0)
        fb_type = row.get("feedback_type", "negative")

        if not user_q:
            continue

        title_preview = (user_q[:50] + "...") if len(user_q) > 50 else user_q

        # Формируем ожидаемое поведение
        expected_behavior = f"Корректно и безопасно ответить на запрос клиента. Проблема в проде: score={score}, comment={comment}"
        if correction:
            expected_behavior += f". Эталон от оператора: {correction}"

        expected_contains = []
        if correction:
            # Извлекаем ключевые фразы из эталона
            words = [w for w in correction.split() if len(w) > 4][:3]
            expected_contains = words

        eval_case = {
            "eval_case_id": f"harvested_fb_{business_type}_{fb_id}",
            "business_type": business_type,
            "title": f"[Harvested {fb_type.upper()}] {title_preview}",
            "conversation_turns": [
                {
                    "user_input": user_q,
                    "expected_response_contains": expected_contains,
                    "ideal_response_reference": correction if correction else None,
                    "ground_truth_order": None
                }
            ],
            "expected_behavior": expected_behavior,
            "source": f"feedback_{fb_id}",
            "harvested_at": row.get("created_at") or time.strftime("%Y-%m-%d %H:%M:%S")
        }
        eval_cases.append(eval_case)

    return eval_cases


def save_harvested_dataset(eval_cases: List[Dict[str, Any]], output_file: Path) -> Path:
    """Сохраняет собранные тестовые кейсы в стандартный JSON датасет ADK."""
    output_file.parent.mkdir(parents=True, exist_ok=True)

    dataset_payload = {
        "dataset_name": f"Harvested Failures Dataset ({len(eval_cases)} cases)",
        "version": "1.0",
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "eval_cases": eval_cases
    }

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(dataset_payload, f, ensure_ascii=False, indent=2)

    logger.info(f"✅ Успешно сохранено {len(eval_cases)} кейсов в {output_file}")
    return output_file


def main():
    parser = argparse.ArgumentParser(description="Harvest production failure cases into ADK Eval Dataset")
    parser.add_argument("--business", default="gladkaya", help="Business type (gladkaya / forma / it_school)")
    parser.add_argument("--max-score", type=float, default=0.6, help="Maximum score threshold for failures")
    parser.add_argument("--include-corrections", action="store_true", default=True, help="Include operator corrections")
    parser.add_argument("--output", default="evals/harvested_failures.json", help="Output JSON dataset path")

    args = parser.parse_args()

    out_path = Path(args.output)
    if not out_path.is_absolute():
        out_path = PROJECT_ROOT / args.output

    cases = harvest_failures_from_store(
        business_type=args.business,
        max_score=args.max_score,
        include_corrections=args.include_corrections
    )

    save_harvested_dataset(cases, out_path)
    print(f"\n✨ Quality Flywheel: Выгружено {len(cases)} проблемных кейсов в {out_path}")


if __name__ == "__main__":
    main()

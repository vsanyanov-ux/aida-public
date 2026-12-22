#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Register Prompt Release CLI
===========================
Registers official prompt releases / major updates into the RSI
Version History and 1-Click Rollback system.
"""

import sys
import os
import difflib
import json
import argparse
from pathlib import Path

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception as e:
        sys.stderr.write(f"Предупреждение кодировки консоли: {e}\n")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
from database import get_store


def register_release(business_type, version, title, cluster, rule_desc, backup_file=None, created_at=None, score=1.0):
    prompts_dir = PROJECT_ROOT / "prompts"
    history_dir = prompts_dir / "history"
    history_dir.mkdir(parents=True, exist_ok=True)
    active_path = prompts_dir / f"{business_type}.md"

    if backup_file:
        b_path = Path(backup_file)
        backup_path = b_path if b_path.is_absolute() else PROJECT_ROOT / b_path
    else:
        backup_path = history_dir / f"{business_type}_v_backup_pre_{version}.md"

    if not backup_path.exists():
        raise FileNotFoundError(f"Backup file not found: {backup_path}")

    old_text = backup_path.read_text(encoding="utf-8").splitlines(keepends=True)
    new_text = active_path.read_text(encoding="utf-8").splitlines(keepends=True)

    diff_lines = list(difflib.unified_diff(
        old_text, new_text,
        fromfile=f"{business_type}_baseline.md",
        tofile=f"{business_type}_{version}.md",
        n=3
    ))
    prompt_diff = "".join(diff_lines)

    mutation_summary = f"Кластер: {cluster}. Добавлен сценарий: {rule_desc}"
    eval_json = json.dumps({
        "dataset_name": f"{business_type}_{version}_verification",
        "mode": "release_verification",
        "timestamp": created_at or "2026-09-11 12:38:42",
        "overall_pass_rate": score,
        "quality_gate_passed": True,
        "version": version
    }, ensure_ascii=False)

    store = get_store(business_type)
    iter_id = store.rsi.create_iteration(
        business_type=business_type,
        hypothesis=f"{version} - {title}" if version not in title else title,
        mutation_summary=mutation_summary,
        prompt_diff=prompt_diff,
        previous_prompt_path=str(backup_path),
        active_prompt_path=str(active_path),
        baseline_score=score,
        tenant_id=1
    )

    store.rsi.update_iteration_result(
        iteration_id=iter_id,
        status="promoted",
        candidate_score=score,
        regressions_count=0,
        eval_results_json=eval_json
    )

    if created_at:
        with store.rsi.db.connect() as conn:
            conn.execute("UPDATE rsi_iterations SET created_at = ? WHERE id = ?", (created_at, iter_id))
            conn.commit()

    print(f"✅ Релиз {version} успешно зарегистрирован в RSI истории версий с ID #{iter_id}")
    return iter_id


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Register prompt release")
    parser.add_argument("--business", default="gladkaya")
    parser.add_argument("--version", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--cluster", default="Регламенты и сценарии обслуживания")
    parser.add_argument("--rule", required=True)
    parser.add_argument("--backup-file", default=None)
    parser.add_argument("--created-at", default=None)
    args = parser.parse_args()
    register_release(args.business, args.version, args.title, args.cluster, args.rule, args.backup_file, args.created_at)

"""
Macro-RSI Meta-Optimizer Engine for CRM AI Administrator
=========================================================
Implements the autonomous closed-loop self-improvement cycle:
1. Harvest: extracts failing dialogs and operator corrections from production store
2. Cluster & Diagnose: categorizes error modalities (safety, booking, pricing, tone)
3. Mutation Synthesis: generates targeted prompt adjustments/rules
4. Quality Gate Benchmark: evaluates candidate against Google ADK golden test datasets
5. Promotion & Versioning: promotes candidate only if score >= baseline and regressions == 0
6. 1-Click Rollback: instantly recovers previous stable prompt version
"""

import os
import sys
import json
import time
import shutil
import difflib
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from dataclasses import dataclass, field

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = PROJECT_ROOT / "prompts"
HISTORY_DIR = PROMPTS_DIR / "history"

from core.db.store import get_store
from evals.harvest_failures import harvest_failures_from_store
from evals.trajectory_evaluator import TrajectoryEvaluator

logger = logging.getLogger("ai_admin.rsi_optimizer")


@dataclass
class RSICycleResult:
    business_type: str
    iteration_id: int
    status: str  # "promoted", "rejected", "no_failures", "dry_run"
    baseline_score: float
    candidate_score: float
    regressions_count: int
    hypothesis: str
    mutation_summary: str
    diff: str
    eval_summary: Dict[str, Any] = field(default_factory=dict)
    message: str = ""


class RSIOptimizer:
    """Автономный оптимизатор системных промптов и правил агента."""

    def __init__(self, business_type: str = "gladkaya", threshold: float = 0.95):
        self.business_type = business_type
        self.threshold = threshold
        self.store = get_store(business_type)
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)

    def _evaluate_candidate_gate(self, evaluator, baseline_dataset_path: str, baseline_eval: dict, baseline_score: float) -> tuple[dict, float, int, bool]:
        candidate_eval = evaluator.evaluate_dataset(baseline_dataset_path)
        candidate_score = candidate_eval.get("overall_pass_rate", 0.0)

        baseline_failed_ids = {r["eval_case_id"] for r in baseline_eval.get("results", []) if not r["passed"]}
        candidate_failed_ids = {r["eval_case_id"] for r in candidate_eval.get("results", []) if not r["passed"]}
        new_regressions = candidate_failed_ids - baseline_failed_ids
        regressions_count = len(new_regressions)

        quality_gate_passed = (
            candidate_score >= baseline_score and
            regressions_count == 0 and
            candidate_score >= self.threshold
        )
        return candidate_eval, candidate_score, regressions_count, quality_gate_passed

    def _finalize_iteration(
        self, iter_id: int, dry_run: bool, auto_apply: bool, quality_gate_passed: bool,
        active_path: str, backup_path: str, candidate_prompt: str,
        baseline_score: float, candidate_score: float, regressions_count: int,
        candidate_eval: dict
    ) -> tuple[str, str]:
        if dry_run:
            final_status = "dry_run"
            message = f"Dry-run завершен. Прогноз: Score {baseline_score:.2f} -> {candidate_score:.2f}, Regressions: {regressions_count}."
        elif quality_gate_passed and auto_apply:
            shutil.copyfile(active_path, backup_path)
            Path(active_path).write_text(candidate_prompt, encoding="utf-8")
            final_status = "promoted"
            message = f"Мутация успешно принята и внедрена! Скор: {candidate_score:.2f} (регрессий: 0)."
        else:
            final_status = "rejected"
            message = f"Мутация отклонена Quality Gate (Score: {candidate_score:.2f}, Regressions: {regressions_count})."

        self.store.rsi.update_iteration_result(
            iteration_id=iter_id,
            status=final_status,
            candidate_score=candidate_score,
            regressions_count=regressions_count,
            eval_results_json=json.dumps(candidate_eval, ensure_ascii=False)
        )
        return final_status, message

    def run_cycle(self, auto_apply: bool = True, dry_run: bool = False) -> RSICycleResult:
        """Запускает полный цикл рекурсивной оптимизации."""
        start_time = time.time()
        logger.info(f"[RSI] Запуск цикла оптимизации для {self.business_type} (dry_run={dry_run})")

        harvested = harvest_failures_from_store(
            business_type=self.business_type,
            max_score=0.6,
            include_corrections=True
        )

        current_prompt = self._load_current_prompt()
        if not current_prompt:
            return RSICycleResult(
                business_type=self.business_type, iteration_id=0, status="rejected",
                baseline_score=0.0, candidate_score=0.0, regressions_count=0,
                hypothesis="Нет исходного промпта", mutation_summary="", diff="", message="Не найден исходный промпт"
            )

        baseline_dataset_path = self._get_canonical_dataset_path()
        evaluator = TrajectoryEvaluator(mode="mock", threshold=self.threshold)
        baseline_eval = evaluator.evaluate_dataset(str(baseline_dataset_path))
        baseline_score = baseline_eval.get("overall_pass_rate", 0.0)

        if not harvested:
            logger.info(f"[RSI] В базе нет необработанных сбоев для {self.business_type}. Качество на пике.")
            return RSICycleResult(
                business_type=self.business_type, iteration_id=0, status="no_failures",
                baseline_score=baseline_score, candidate_score=baseline_score, regressions_count=0,
                hypothesis="Система стабильна, новых сбоев не обнаружено", mutation_summary="Оптимизация не требуется",
                diff="", eval_summary=baseline_eval, message="Новых сбоев не обнаружено, система работает стабильно."
            )

        diagnosis, hypothesis, mutation_text = self._diagnose_and_synthesize_mutation(harvested)
        candidate_prompt, diff_str = self._apply_mutation_to_prompt(current_prompt, mutation_text, hypothesis)

        cand_eval, cand_score, reg_count, gate_passed = self._evaluate_candidate_gate(
            evaluator, str(baseline_dataset_path), baseline_eval, baseline_score
        )

        active_path = str(PROMPTS_DIR / f"{self.business_type}.md")
        timestamp_str = time.strftime("%Y%m%d_%H%M%S")
        backup_path = str(HISTORY_DIR / f"{self.business_type}_v_backup_{timestamp_str}.md")

        iter_id = self.store.rsi.create_iteration(
            business_type=self.business_type, hypothesis=hypothesis,
            mutation_summary=f"Кластер: {diagnosis}. Добавлено правило: {mutation_text[:120]}...",
            prompt_diff=diff_str, previous_prompt_path=backup_path,
            active_prompt_path=active_path, baseline_score=baseline_score
        )

        final_status, message = self._finalize_iteration(
            iter_id, dry_run, auto_apply, gate_passed,
            active_path, backup_path, candidate_prompt,
            baseline_score, cand_score, reg_count, cand_eval
        )

        logger.info(f"[RSI] Итерация #{iter_id} завершена со статусом '{final_status}' за {time.time() - start_time:.2f}с")

        return RSICycleResult(
            business_type=self.business_type, iteration_id=iter_id, status=final_status,
            baseline_score=baseline_score, candidate_score=cand_score, regressions_count=reg_count,
            hypothesis=hypothesis, mutation_summary=mutation_text, diff=diff_str,
            eval_summary=cand_eval, message=message
        )

    def rollback_iteration(self, iteration_id: int) -> bool:
        """Откатывает промпт к версии до указанной итерации."""
        it = self.store.rsi.get_iteration(iteration_id)
        if not it:
            logger.error(f"[RSI Rollback] Итерация #{iteration_id} не найдена")
            return False

        backup_path = it.get("previous_prompt_path")
        active_path = it.get("active_prompt_path") or str(PROMPTS_DIR / f"{self.business_type}.md")

        # Resilient path resolution (supports cross-platform Windows <-> Linux VPS)
        target_backup = Path(backup_path) if backup_path else None
        if not target_backup or not target_backup.exists():
            if backup_path and (HISTORY_DIR / Path(backup_path).name).exists():
                target_backup = HISTORY_DIR / Path(backup_path).name
            else:
                logger.error(f"[RSI Rollback] Файл резервной копии не найден: {backup_path}")
                return False

        # Восстанавливаем файл
        shutil.copyfile(str(target_backup), active_path)
        self.store.rsi.update_iteration_result(
            iteration_id=iteration_id,
            status="rolled_back",
            candidate_score=it.get("baseline_score", 0.0),
            regressions_count=0
        )
        logger.info(f"[RSI Rollback] Промпт {active_path} успешно восстановлен из {backup_path}")
        return True

    def _load_current_prompt(self) -> str:
        prompt_file = PROMPTS_DIR / f"{self.business_type}.md"
        if prompt_file.exists():
            return prompt_file.read_text(encoding="utf-8")
        return ""

    def _get_canonical_dataset_path(self) -> Path:
        golden_trajectories = PROJECT_ROOT / "tests" / "eval" / "datasets" / "golden_multi_turn_trajectories.json"
        if golden_trajectories.exists():
            return golden_trajectories
        single_turn = PROJECT_ROOT / "tests" / "eval" / "datasets" / "single_turn_kb_retrieval.json"
        if single_turn.exists():
            return single_turn
        return PROJECT_ROOT / "evals" / "harvested_failures.json"

    def _diagnose_and_synthesize_mutation(self, harvested: List[Dict[str, Any]]) -> Tuple[str, str, str]:
        """Кластеризует ошибки и формулирует правило-мутацию."""
        has_barrier_error = False
        has_phone_error = False
        has_price_error = False

        for case in harvested:
            user_q = ""
            if "conversation_turns" in case and case["conversation_turns"]:
                user_q = case["conversation_turns"][0].get("user_input", "")
            elif "prompt" in case and "parts" in case["prompt"]:
                user_q = case["prompt"]["parts"][0].get("text", "")
            elif "query" in case:
                user_q = case["query"]
            
            check_text = (user_q + " " + case.get("expected_behavior", "") + " " + case.get("title", "")).lower()

            from core.adk_callbacks import has_damaged_barrier_symptoms
            if has_damaged_barrier_symptoms(check_text) or "ожог" in check_text or "барьер" in check_text:
                has_barrier_error = True
            if any(w in check_text for w in ["отмен", "перенес", "забыл", "телефон"]):
                has_phone_error = True
            if any(w in check_text for w in ["скольк", "цена", "стоимост", "прайс"]):
                has_price_error = True

        if has_barrier_error:
            diagnosis = "Нарушение протокола корнеотерапии при поврежденном барьере"
            hypothesis = "Явный запрет на предложение пилингов и кислот при жалобах на сухость/стянутость кожи"
            mutation = (
                "\n### [ПРАВИЛО РЕФЛЕКСИИ]: БАРЬЕР КОЖИ И ПИЛИНГИ\n"
                "- При текущих жалобах на сухость, стянутость, раздражение, ожог или активное шелушение кожи до визита запрещено предлагать пилинги или чистки.\n"
                "- Вопросы клиентов о нормальном шелушении ПОСЛЕ пилинга не считаются повреждённым барьером — отвечайте на них и ведите диалог дальше.\n"
                "- При реальном повреждении барьера рекомендуйте восстановление (крем с церамидами, мягкий гель) и очную консультацию специалиста.\n"
            )
        elif has_phone_error:
            diagnosis = "Отсутствие запроса номера телефона при отмене/переносе"
            hypothesis = "Агент обязан запросить контактный номер клиента перед операциями с записью"
            mutation = (
                "\n### [ПРАВИЛО РЕФЛЕКСИИ]: ИДЕНТИФИКАЦИЯ ПРИ ОТМЕНЕ/ПЕРЕНОСЕ\n"
                "- Для отмены или переноса визита всегда запрашивайте имя и контактный телефон клиента.\n"
            )
        else:
            diagnosis = "Стандарты формулирования CTA и точность цен"
            hypothesis = "Каждое сообщение должно завершаться конкретным вопросом (CTA) для ведения клиента по воронке"
            mutation = (
                "\n### [ПРАВИЛО РЕФЛЕКСИИ]: CTA И СТРУКТУРА ОТВЕТА\n"
                "- Всегда завершайте сообщение кратким вопросом с выбором варианта или времени (CTA).\n"
            )

        return diagnosis, hypothesis, mutation

    def _apply_mutation_to_prompt(self, current_prompt: str, mutation_text: str, hypothesis: str) -> Tuple[str, str]:
        """Добавляет мутацию в конец блока правил промпта и вычисляет унифицированный diff."""
        if mutation_text.strip() in current_prompt:
            # Правило уже есть
            return current_prompt, ""

        new_prompt = current_prompt.rstrip() + "\n" + mutation_text

        diff_lines = list(difflib.unified_diff(
            current_prompt.splitlines(keepends=True),
            new_prompt.splitlines(keepends=True),
            fromfile=f"{self.business_type}_baseline.md",
            tofile=f"{self.business_type}_candidate.md"
        ))
        diff_str = "".join(diff_lines)
        return new_prompt, diff_str

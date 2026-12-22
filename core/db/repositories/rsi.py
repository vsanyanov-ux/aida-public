import logging
import json
from typing import Optional, Dict, Any, List
from core.db.base import DatabaseConnection

logger = logging.getLogger("ai_admin.db.rsi")


class RSIRepository:
    """Репозиторий для хранения истории итераций Recursive Self-Improvement (RSI)."""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def create_iteration(
        self,
        business_type: str,
        hypothesis: str = "",
        mutation_summary: str = "",
        prompt_diff: str = "",
        previous_prompt_path: str = "",
        active_prompt_path: str = "",
        baseline_score: float = 0.0,
        tenant_id: int = 1
    ) -> int:
        """Создает запись о новой итерации RSI."""
        with self.db.connect() as conn:
            # Получаем номер последней итерации
            row = conn.execute(
                "SELECT MAX(iteration_number) FROM rsi_iterations WHERE business_type = ?",
                (business_type,)
            ).fetchone()
            last_iter = row[0] if (row and row[0] is not None) else 0
            iteration_num = last_iter + 1

            cursor = conn.execute(
                """
                INSERT INTO rsi_iterations (
                    business_type, iteration_number, status, baseline_score,
                    hypothesis, mutation_summary, prompt_diff,
                    previous_prompt_path, active_prompt_path, tenant_id
                ) VALUES (?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    business_type, iteration_num, baseline_score,
                    hypothesis, mutation_summary, prompt_diff,
                    previous_prompt_path, active_prompt_path, tenant_id
                )
            )
            conn.commit()
            iter_id = cursor.lastrowid
            logger.info(f"[RSI] Создана итерация #{iteration_num} (id={iter_id}) для {business_type}")
            return iter_id

    def update_iteration_result(
        self,
        iteration_id: int,
        status: str,
        candidate_score: float,
        regressions_count: int,
        eval_results_json: Optional[str] = None
    ) -> bool:
        """Обновляет статус и результаты бенчмарка итерации."""
        updates = ["status = ?", "candidate_score = ?", "regressions_count = ?"]
        params = [status, float(candidate_score), int(regressions_count)]

        if eval_results_json is not None:
            updates.append("eval_results_json = ?")
            params.append(eval_results_json)

        params.append(iteration_id)
        query = f"UPDATE rsi_iterations SET {', '.join(updates)} WHERE id = ?"

        with self.db.connect() as conn:
            cursor = conn.execute(query, tuple(params))
            conn.commit()
            return cursor.rowcount > 0

    def get_iteration(self, iteration_id: int) -> Optional[Dict[str, Any]]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM rsi_iterations WHERE id = ?", (iteration_id,)).fetchone()
            return dict(row) if row else None

    def get_latest_iteration(self, business_type: str) -> Optional[Dict[str, Any]]:
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM rsi_iterations WHERE business_type = ? ORDER BY iteration_number DESC LIMIT 1",
                (business_type,)
            ).fetchone()
            return dict(row) if row else None

    def list_iterations(
        self,
        business_type: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        query = "SELECT * FROM rsi_iterations WHERE 1=1"
        params = []
        if business_type:
            query += " AND business_type = ?"
            params.append(business_type)
        if status:
            query += " AND status = ?"
            params.append(status)

        query += " ORDER BY iteration_number DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self.db.connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [dict(r) for r in rows]

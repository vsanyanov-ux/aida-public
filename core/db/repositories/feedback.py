import logging
import json
from typing import Optional, Dict, Any, List
from core.db.base import DatabaseConnection

logger = logging.getLogger("ai_admin.db.feedback")


class FeedbackRepository:
    """Репозиторий для сбора оценок, комментариев и эталонных правок операторов."""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def save_feedback(
        self,
        session_id: str,
        user_query: str,
        bot_response: str,
        feedback_type: str = "positive",  # "positive", "negative", "correction"
        score: float = 1.0,
        correction_text: Optional[str] = None,
        comment: Optional[str] = None,
        operator_id: Optional[str] = None,
        business_type: str = "gladkaya",
        channel: str = "web",
        message_id: Optional[str] = None,
        dialog_context: Optional[str] = None,
        tenant_id: int = 1
    ) -> int:
        """Сохраняет запись обратной связи и возвращает ID созданной записи."""
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO dialog_feedback (
                    session_id, message_id, user_query, dialog_context, bot_response,
                    feedback_type, score, correction_text, comment,
                    operator_id, business_type, channel, is_promoted_to_few_shot, tenant_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    session_id, message_id, user_query, dialog_context, bot_response,
                    feedback_type, score, correction_text, comment,
                    operator_id, business_type, channel, tenant_id
                )
            )
            conn.commit()
            feedback_id = cursor.lastrowid
            logger.info(f"[Feedback] Сохранен фидбек #{feedback_id} (type={feedback_type}, score={score}) для сессии {session_id}")
            return feedback_id

    def get_feedback(self, feedback_id: int) -> Optional[Dict[str, Any]]:
        """Получает запись фидбека по ID."""
        with self.db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM dialog_feedback WHERE id = ?",
                (feedback_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_feedback(
        self,
        business_type: Optional[str] = None,
        feedback_type: Optional[str] = None,
        min_score: Optional[float] = None,
        max_score: Optional[float] = None,
        limit: int = 50,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """Возвращает список записей фидбека с гибкой фильтрацией."""
        query = "SELECT * FROM dialog_feedback WHERE 1=1"
        params = []

        if business_type:
            query += " AND business_type = ?"
            params.append(business_type)
        if feedback_type:
            query += " AND feedback_type = ?"
            params.append(feedback_type)
        if min_score is not None:
            query += " AND score >= ?"
            params.append(min_score)
        if max_score is not None:
            query += " AND score <= ?"
            params.append(max_score)

        query += " ORDER BY created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self.db.connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def mark_promoted(self, feedback_id: int):
        """Отмечает запись как успешно продвинутую в Few-Shot базу."""
        with self.db.connect() as conn:
            conn.execute(
                "UPDATE dialog_feedback SET is_promoted_to_few_shot = 1 WHERE id = ?",
                (feedback_id,)
            )
            conn.commit()

    def delete_feedback(self, feedback_id: int) -> bool:
        """Удаляет запись фидбека по ID."""
        with self.db.connect() as conn:
            cursor = conn.execute("DELETE FROM dialog_feedback WHERE id = ?", (feedback_id,))
            conn.commit()
            return cursor.rowcount > 0


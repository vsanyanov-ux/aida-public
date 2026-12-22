import logging
import json
from typing import Optional, Dict, Any, List
from core.db.base import DatabaseConnection

logger = logging.getLogger("ai_admin.db.few_shot")


DEFAULT_FEW_SHOT_SEEDS = [
    # Gladkaya (Лазерная эпиляция и косметология)
    {
        "business_type": "gladkaya",
        "category": "pricing_and_booking",
        "user_query": "Сколько стоит лазерная эпиляция глубокого бикини и когда можно записаться?",
        "ideal_response": "Глубокое бикини стоит 1400 ₽. Процедура проводится на премиальном диодном аппарате безболезненно. Ближайшие свободные окна есть на завтра в 11:00 и 15:30. Какое время вам удобнее?",
        "tool_calls_json": json.dumps([{"name": "check_free_slots", "args": {"service": "глубокое бикини"}}], ensure_ascii=False),
        "quality_score": 1.0,
        "is_verified": 1,
        "source": "seed"
    },
    {
        "business_type": "gladkaya",
        "category": "past_date_rejection",
        "user_query": "Запишите меня на вчера в 14:00",
        "ideal_response": "К сожалению, записаться на прошедшую дату нельзя. Могу предложить свободные окошки на сегодня или на завтра. В какой день вам будет удобно прийти?",
        "tool_calls_json": "[]",
        "quality_score": 1.0,
        "is_verified": 1,
        "source": "seed"
    },
    {
        "business_type": "gladkaya",
        "category": "reschedule_appointment",
        "user_query": "Я записана на субботу, но не успеваю. Можно перенести?",
        "ideal_response": "Конечно, давайте подберем другое удобное время! Уточните, пожалуйста, ваш номер телефона или имя, на которое оформлена запись, и на какой день хотите перенести?",
        "tool_calls_json": "[]",
        "quality_score": 1.0,
        "is_verified": 1,
        "source": "seed"
    },
    {
        "business_type": "gladkaya",
        "category": "cosmetics_inquiry",
        "user_query": "У вас есть крем для лица Sesderma с витамином С?",
        "ideal_response": "Да, у нас в наличии оригинальный крем-флюид Sesderma C-Vit с витамином С (50 мл) — 4900 ₽. Он отлично увлажняет и придает коже сияние. Могу забронировать для вас флакон?",
        "tool_calls_json": json.dumps([{"name": "search_kb", "args": {"query": "Sesderma C-Vit"}}], ensure_ascii=False),
        "quality_score": 1.0,
        "is_verified": 1,
        "source": "seed"
    }
]


class FewShotRepository:
    """Репозиторий динамических эталонных примеров Few-Shot."""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self._ensure_seed()

    def _ensure_seed(self):
        """Автоматическая инициализация базовыми проверенными примерами при пустой таблице."""
        try:
            with self.db.connect() as conn:
                count = conn.execute("SELECT COUNT(*) FROM few_shot_examples").fetchone()[0]
                if count == 0:
                    for seed in DEFAULT_FEW_SHOT_SEEDS:
                        conn.execute(
                            """
                            INSERT INTO few_shot_examples (
                                business_type, category, user_query, ideal_response,
                                tool_calls_json, quality_score, is_verified, source
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                seed["business_type"],
                                seed["category"],
                                seed["user_query"],
                                seed["ideal_response"],
                                seed.get("tool_calls_json", "[]"),
                                seed.get("quality_score", 1.0),
                                seed.get("is_verified", 1),
                                seed.get("source", "seed")
                            )
                        )
                    conn.commit()
                    logger.info(f"[FewShot] Загружено {len(DEFAULT_FEW_SHOT_SEEDS)} базовых эталонных примеров.")
        except Exception as e:
            logger.warning(f"[FewShot] Ошибка инициализации seed-данных: {e}")

    def add_example(
        self,
        business_type: str,
        user_query: str,
        ideal_response: str,
        category: str = "general",
        tool_calls_json: str = "[]",
        quality_score: float = 1.0,
        is_verified: int = 1,
        source: str = "manual",
        tenant_id: int = 1
    ) -> int:
        """Добавляет новый проверенный Few-Shot пример."""
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO few_shot_examples (
                    business_type, category, user_query, ideal_response,
                    tool_calls_json, quality_score, is_verified, source, tenant_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    business_type, category, user_query.strip(), ideal_response.strip(),
                    tool_calls_json, quality_score, is_verified, source, tenant_id
                )
            )
            conn.commit()
            example_id = cursor.lastrowid
            logger.info(f"[FewShot] Добавлен пример #{example_id} для {business_type} (category={category})")
            return example_id

    def list_examples(
        self,
        business_type: Optional[str] = None,
        category: Optional[str] = None,
        is_verified: Optional[int] = 1,
        limit: int = 50,
        offset: int = 0
    ) -> List[Dict[str, Any]]:
        """Возвращает список сохраненных Few-Shot примеров."""
        query = "SELECT * FROM few_shot_examples WHERE 1=1"
        params = []

        if business_type:
            query += " AND business_type = ?"
            params.append(business_type)
        if category:
            query += " AND category = ?"
            params.append(category)
        if is_verified is not None:
            query += " AND is_verified = ?"
            params.append(is_verified)

        query += " ORDER BY quality_score DESC, created_at DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])

        with self.db.connect() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
            return [dict(r) for r in rows]

    def get_example(self, example_id: int) -> Optional[Dict[str, Any]]:
        with self.db.connect() as conn:
            row = conn.execute("SELECT * FROM few_shot_examples WHERE id = ?", (example_id,)).fetchone()
            return dict(row) if row else None

    def delete_example(self, example_id: int) -> bool:
        with self.db.connect() as conn:
            cursor = conn.execute("DELETE FROM few_shot_examples WHERE id = ?", (example_id,))
            conn.commit()
            return cursor.rowcount > 0

    def update_example(
        self,
        example_id: int,
        user_query: Optional[str] = None,
        ideal_response: Optional[str] = None,
        category: Optional[str] = None,
        quality_score: Optional[float] = None,
        is_verified: Optional[int] = None,
        tool_calls_json: Optional[str] = None
    ) -> bool:
        """Обновляет существующий Few-Shot пример."""
        updates = []
        params = []
        if user_query is not None:
            updates.append("user_query = ?")
            params.append(user_query.strip())
        if ideal_response is not None:
            updates.append("ideal_response = ?")
            params.append(ideal_response.strip())
        if category is not None:
            updates.append("category = ?")
            params.append(category.strip())
        if quality_score is not None:
            updates.append("quality_score = ?")
            params.append(float(quality_score))
        if is_verified is not None:
            updates.append("is_verified = ?")
            params.append(int(is_verified))
        if tool_calls_json is not None:
            updates.append("tool_calls_json = ?")
            params.append(tool_calls_json)

        if not updates:
            return False

        params.append(example_id)
        query = f"UPDATE few_shot_examples SET {', '.join(updates)} WHERE id = ?"

        with self.db.connect() as conn:
            cursor = conn.execute(query, tuple(params))
            conn.commit()
            success = cursor.rowcount > 0
            if success:
                logger.info(f"[FewShot] Обновлен пример #{example_id}")
            return success


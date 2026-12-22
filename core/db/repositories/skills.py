# -*- coding: utf-8 -*-
"""Репозиторий навыков реактивации (изолирован по тенанту в SQLite)."""

import logging
import re
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from core.db.base import DatabaseConnection

logger = logging.getLogger("ai_admin.db.skills")

WINBACK_SKILL_SEED: Dict[str, str] = {
    "skill_id": "winback_reactivation",
    "title": "💌 Забота без акций (Care-First)",
    "badge": "Care-First / MAX",
    "description": (
        "Мягкий личный чекин о самочувствии кожи без скидок, ссылок и спам-триггеров. "
        "Акции и цены только по прямому запросу клиента."
    ),
    "stage1_template": (
        "{имя}, здравствуйте! Давно не виделись — подскажите, как сейчас чувствует себя кожа, "
        "всё ли комфортно с домашним уходом? Если появятся вопросы или захочется что-то освежить — "
        "напишите, я на связи 🌿"
    ),
    "stage2_template": "",
}

WINBACK_TEST_STAGE1_TEMPLATE = (
    "{имя}, здравствуйте! Меня зовут Владимир, я виртуальный ассистент (ИИ-помощник) косметолога Александры. "
    "Заметил, что мы давно с вами не виделись — ещё с прошлого года. Подскажите, как сейчас чувствует себя кожа, "
    "всё ли комфортно с уходом? Если появятся вопросы или захочется что-то освежить — я на связи и с радостью помогу 🌿"
)


def _get_seed_stage1_template(seed: Dict[str, str], business_type: str) -> str:
    if seed["skill_id"] == "winback_reactivation" and business_type == "test":
        return WINBACK_TEST_STAGE1_TEMPLATE
    return seed["stage1_template"]


DEFAULT_SKILLS_SEEDS: List[Dict[str, str]] = [
    WINBACK_SKILL_SEED,
    {
        "skill_id": "reactivation_choice",
        "title": "Навык 1: Реактивация через выбор",
        "badge": "Массаж vs Губы",
        "description": (
            "Мягкое первое касание с выбором приоритета без продажи в лоб. "
            "Агент сам переводит ответ в нужную акцию (2 500 ₽ или 6 000 ₽)."
        ),
        "stage1_template": (
            "{имя}, здравствуйте! Это студия Александры. Вы были у нас около года назад — "
            "сейчас формируем расписание и закрытые условия для постоянных гостей. "
            "Подскажите, что для вас сейчас актуальнее, если выбирать для себя: "
            "больше хочется расслабиться (массаж/уход) или освежить образ (губы/косметология)?"
        ),
        "stage2_template": (
            "{имя}, добрый день! Не буду отвлекать, просто чтобы не потерялось: для тех, кто был у нас "
            "в прошлом году, Александра до конца недели оставила спеццену на скульптурный массаж (2 500 ₽) "
            "и губы (6 000 ₽). Если интересно — напишите «+», скину детали и свободные окошки."
        ),
    },
    {
        "skill_id": "reactivation_checkin",
        "title": "Навык 2: Реактивация через чекин",
        "badge": "Цифры 1 / 2 / 3",
        "description": (
            "Сверхлёгкий вход ответом 1/2/3 для максимального % откликов. "
            "Сегментирует базу на готовых, на паузе и неактуальных."
        ),
        "stage1_template": (
            "{имя}, добрый день! Это студия Александры. Мы наводим порядок в базе — вы были у нас примерно год назад. "
            "Подскажите, пожалуйста, вы сейчас ходите на процедуры или пока на паузе? Можно просто цифрой:\n"
            "1 — хожу регулярно\n"
            "2 — на паузе, но планирую вернуться\n"
            "3 — пока неактуально"
        ),
        "stage2_template": (
            "{имя}, добрый день! Не буду отвлекать, просто чтобы не потерялось: для тех, кто был у нас "
            "в прошлом году, Александра до конца недели оставила спеццену на скульптурный массаж (2 500 ₽) "
            "и губы (6 000 ₽). Если интересно — напишите «+», скину детали и свободные окошки."
        ),
    },
]

_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9_]+")


def sanitize_skill_id(raw_id: str) -> str:
    """Преобразует строку в безопасный slug-идентификатор навыка."""
    cleaned = str(raw_id or "").strip().lower().replace("-", "_")
    cleaned = _SLUG_CLEAN_RE.sub("_", cleaned).strip("_")
    return cleaned


class SkillsRepository:
    """Репозиторий кастомных и базовых навыков реактивации для конкретного тенанта."""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self._ensure_table()

    def _ensure_table(self) -> None:
        create_sql = """
        CREATE TABLE IF NOT EXISTS reactivation_skills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            skill_id TEXT NOT NULL UNIQUE,
            business_type TEXT NOT NULL,
            title TEXT NOT NULL,
            badge TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            stage1_template TEXT NOT NULL DEFAULT '',
            stage2_template TEXT NOT NULL DEFAULT '',
            content TEXT NOT NULL DEFAULT '',
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT,
            updated_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_reactivation_skills_biz
            ON reactivation_skills(business_type, is_active);
        CREATE TABLE IF NOT EXISTS reactivation_skills_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
        try:
            with self.db.connect() as conn:
                conn.executescript(create_sql)
                conn.commit()
        except Exception as e:
            logger.warning(f"[SkillsDB] Ошибка инициализации таблицы reactivation_skills: {e}")

    def ensure_default_seeds(self, business_type: str, prompt_loader) -> None:
        """Однократно засевает базовые навыки для конкретного кабинета, если ещё не засевались."""
        seed_key = f"seeded_v1:{business_type}"
        winback_seed_key = f"seeded_winback_v1:{business_type}"
        try:
            with self.db.connect() as conn:
                row = conn.execute(
                    "SELECT value FROM reactivation_skills_meta WHERE key = ?",
                    (seed_key,),
                ).fetchone()
                if not row:
                    existing_count = conn.execute(
                        "SELECT COUNT(*) FROM reactivation_skills WHERE business_type = ?",
                        (business_type,),
                    ).fetchone()[0]

                    if existing_count == 0:
                        now = datetime.now().isoformat()
                        for seed in DEFAULT_SKILLS_SEEDS:
                            content = prompt_loader(seed["skill_id"]) or ""
                            conn.execute(
                                """
                                INSERT OR IGNORE INTO reactivation_skills (
                                    skill_id, business_type, title, badge, description,
                                    stage1_template, stage2_template, content, is_active,
                                    created_at, updated_at
                                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                                """,
                                (
                                    seed["skill_id"],
                                    business_type,
                                    seed["title"],
                                    seed["badge"],
                                    seed["description"],
                                    _get_seed_stage1_template(seed, business_type),
                                    seed["stage2_template"],
                                    content,
                                    now,
                                    now,
                                ),
                            )

                    conn.execute(
                        "INSERT OR REPLACE INTO reactivation_skills_meta (key, value) VALUES (?, ?)",
                        (seed_key, datetime.now().isoformat()),
                    )

                winback_row = conn.execute(
                    "SELECT value FROM reactivation_skills_meta WHERE key = ?",
                    (winback_seed_key,),
                ).fetchone()
                if not winback_row:
                    now = datetime.now().isoformat()
                    wb = WINBACK_SKILL_SEED
                    wb_content = prompt_loader(wb["skill_id"]) or ""
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO reactivation_skills (
                            skill_id, business_type, title, badge, description,
                            stage1_template, stage2_template, content, is_active,
                            created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                        """,
                        (
                            wb["skill_id"],
                            business_type,
                            wb["title"],
                            wb["badge"],
                            wb["description"],
                            _get_seed_stage1_template(wb, business_type),
                            wb["stage2_template"],
                            wb_content,
                            now,
                            now,
                        ),
                    )
                    conn.execute(
                        "INSERT OR REPLACE INTO reactivation_skills_meta (key, value) VALUES (?, ?)",
                        (winback_seed_key, datetime.now().isoformat()),
                    )

                conn.commit()
        except Exception as e:
            logger.warning(f"[SkillsDB] Ошибка засева базовых навыков для {business_type}: {e}")

    @staticmethod
    def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        d["id"] = d["skill_id"]
        d["db_id"] = row["id"]
        return d

    def list_skills(self, business_type: str, active_only: bool = True) -> List[Dict[str, Any]]:
        """Возвращает навыки только указанного кабинета."""
        try:
            with self.db.connect() as conn:
                conn.row_factory = sqlite3.Row
                if active_only:
                    cur = conn.execute(
                        "SELECT * FROM reactivation_skills WHERE business_type = ? AND is_active = 1 ORDER BY id ASC",
                        (business_type,),
                    )
                else:
                    cur = conn.execute(
                        "SELECT * FROM reactivation_skills WHERE business_type = ? ORDER BY id ASC",
                        (business_type,),
                    )
                return [self._row_to_dict(r) for r in cur.fetchall()]
        except Exception as e:
            logger.error(f"[SkillsDB] Ошибка чтения навыков для {business_type}: {e}")
            return []

    def get_skill(self, business_type: str, skill_id: str) -> Optional[Dict[str, Any]]:
        """Возвращает навык по skill_id строго в рамках указанного кабинета."""
        try:
            with self.db.connect() as conn:
                conn.row_factory = sqlite3.Row
                cur = conn.execute(
                    "SELECT * FROM reactivation_skills WHERE business_type = ? AND skill_id = ?",
                    (business_type, skill_id),
                )
                row = cur.fetchone()
                return self._row_to_dict(row) if row else None
        except Exception as e:
            logger.error(f"[SkillsDB] Ошибка получения навыка {skill_id} ({business_type}): {e}")
            return None

    def create_skill(
        self,
        business_type: str,
        skill_id: str,
        title: str,
        badge: str = "",
        description: str = "",
        stage1_template: str = "",
        stage2_template: str = "",
        content: str = "",
        is_active: int = 1,
    ) -> Dict[str, Any]:
        """Создаёт навык строго в БД указанного кабинета."""
        now = datetime.now().isoformat()
        clean_id = sanitize_skill_id(skill_id)
        if not clean_id:
            clean_id = f"skill_{int(datetime.now().timestamp())}"

        with self.db.connect() as conn:
            conn.row_factory = sqlite3.Row
            existing = conn.execute(
                "SELECT 1 FROM reactivation_skills WHERE skill_id = ?",
                (clean_id,),
            ).fetchone()
            if existing:
                clean_id = f"{clean_id}_{int(datetime.now().timestamp())}"

            conn.execute(
                """
                INSERT INTO reactivation_skills (
                    skill_id, business_type, title, badge, description,
                    stage1_template, stage2_template, content, is_active,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_id,
                    business_type,
                    title.strip(),
                    badge.strip(),
                    description.strip(),
                    stage1_template.strip(),
                    stage2_template.strip(),
                    content.strip(),
                    int(is_active),
                    now,
                    now,
                ),
            )
            conn.commit()
            cur = conn.execute(
                "SELECT * FROM reactivation_skills WHERE business_type = ? AND skill_id = ?",
                (business_type, clean_id),
            )
            return self._row_to_dict(cur.fetchone())

    def update_skill(
        self,
        business_type: str,
        skill_id: str,
        title: Optional[str] = None,
        badge: Optional[str] = None,
        description: Optional[str] = None,
        stage1_template: Optional[str] = None,
        stage2_template: Optional[str] = None,
        content: Optional[str] = None,
        is_active: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Обновляет навык строго в рамках указанного кабинета."""
        fields = []
        values: List[Any] = []
        mapping = {
            "title": title,
            "badge": badge,
            "description": description,
            "stage1_template": stage1_template,
            "stage2_template": stage2_template,
            "content": content,
        }
        for col, val in mapping.items():
            if val is not None:
                fields.append(f"{col} = ?")
                values.append(val.strip())
        if is_active is not None:
            fields.append("is_active = ?")
            values.append(int(is_active))

        if not fields:
            return self.get_skill(business_type, skill_id)

        fields.append("updated_at = ?")
        values.append(datetime.now().isoformat())
        values.extend([business_type, skill_id])

        with self.db.connect() as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                f"UPDATE reactivation_skills SET {', '.join(fields)} WHERE business_type = ? AND skill_id = ?",
                values,
            )
            conn.commit()
            if cur.rowcount == 0:
                return None
            row = conn.execute(
                "SELECT * FROM reactivation_skills WHERE business_type = ? AND skill_id = ?",
                (business_type, skill_id),
            ).fetchone()
            return self._row_to_dict(row) if row else None

    def delete_skill(self, business_type: str, skill_id: str) -> bool:
        """Удаляет навык строго из БД указанного кабинета."""
        with self.db.connect() as conn:
            cur = conn.execute(
                "DELETE FROM reactivation_skills WHERE business_type = ? AND skill_id = ?",
                (business_type, skill_id),
            )
            conn.commit()
            return cur.rowcount > 0

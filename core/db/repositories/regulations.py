import logging
import sqlite3
from datetime import datetime
from typing import List, Dict, Any, Optional
from core.db.base import DatabaseConnection

logger = logging.getLogger("ai_admin.db.regulations")

DEFAULT_REGULATIONS_SEEDS = [
    # Gladkaya
    {
        "business_type": "gladkaya",
        "category": "prohibition",
        "severity": "critical",
        "title": "Беременность, ГВ и острые состояния: перевод на мастера",
        "rule_text": "ЕСЛИ клиент сообщает о беременности, грудном вскармливании, герпесе в активной фазе, острых воспалениях или аллергии — ЗАПРЕЩЕНО самостоятельно назначать активные пилинги, ретиноиды, чистки и инъекции. ОБЯЗАТЕЛЬНО вежливо предупредите о необходимости индивидуальной оценки и переведите диалог на мастера тегом [TRANSFER_TO_HUMAN].",
        "is_active": 1
    },
    {
        "business_type": "gladkaya",
        "category": "booking",
        "severity": "critical",
        "title": "Запись на воскресенье: только личное согласование",
        "rule_text": "Категорически запрещено говорить клиенту, что воскресенье — выходной, и запрещено автоматически подтверждать запись. Обязательно ответить, что по поводу воскресенья нужно связаться лично с Татьяной, и добавить тег [TRANSFER_TO_HUMAN].",
        "is_active": 1
    },
    {
        "business_type": "gladkaya",
        "category": "booking",
        "severity": "critical",
        "title": "Обязательный телефон перед подтверждением записи",
        "rule_text": "ЗАПРЕЩЕНО писать «вы записаны», «записала вас», «ждём вас» или формировать [ORDER_JSON] без получения всех обязательных данных: имени клиента, услуги, даты/времени и валидного номера телефона (11 цифр).",
        "is_active": 1
    },
    {
        "business_type": "gladkaya",
        "category": "booking",
        "severity": "warning",
        "title": "Горизонт записи и запрет прошедших дат",
        "rule_text": "Запись на процедуры ведется строго на ближайшие 6 месяцев (на год вперед не ведется). Запись на прошедшие даты строго запрещена: сразу вежливо сообщать, что дата уже прошла, и предлагать ближайшие дни.",
        "is_active": 1
    },
    {
        "business_type": "gladkaya",
        "category": "care",
        "severity": "warning",
        "title": "Подбор крема: диагностика поврежденного барьера",
        "rule_text": "При запросе на подбор обычного крема задавать 1 вопрос о коже. Если есть текущие жалобы на повреждённый барьер (стянутость, сухость, зуд, активное шелушение, покраснение до визита) — направлять на платную консультацию/диагностику (2 000 ₽). Если кожа здорова — предлагать крем из каталога (AIVA, Angiopharm). ИСКЛЮЧЕНИЕ: подбор крема с ретинолом для подготовки к жёлтому пилингу — здесь Кира крем не подбирает сама и не навязывает услугу 2 000 ₽, а переводит на Татьяну [TRANSFER_TO_HUMAN].",
        "is_active": 1
    },
    {
        "business_type": "gladkaya",
        "category": "sop",
        "severity": "critical",
        "title": "SOP: Консультация и запись на жёлтый (ретиноловый) пилинг",
        "rule_text": "1. РАЗЛИЧЕНИЕ СЦЕНАРИЕВ (ДО ПРОЦЕДУРЫ / БАРЬЕР / РЕАБИЛИТАЦИЯ): (а) Вопрос ДО процедуры («есть ли шелушение после пилинга?»): НЕ считать повреждённым барьером и НЕ отказывать в пилинге — ответить по пункту 2 и перейти к квалификации (пункт 3). (б) Жалоба на кожу ДО визита (сейчас сухость, стянутость, шелушение): признаки нарушенного барьера — пилинг запрещён, предложить восстановление барьера / консультацию (2 000 ₽). (в) Обращение ВО ВРЕМЯ реабилитации (клиент уже после пилинга спрашивает про текущее шелушение): объяснить важность восстановления защитного барьера, при необходимости предложить восстанавливающий/ламеллярный крем из каталога или консультацию / перевод на Татьяну [TRANSFER_TO_HUMAN].\n2. ОТВЕТ О ШЕЛУШЕНИИ И ЦЕНЕ: Стоимость жёлтого (ретиноевого) пилинга — от 4 500 ₽ (НЕ 3 500 ₽). На вопрос о шелушении подтвердить: шелушение действительно будет, начинается обычно на 2–3 сутки, самое активное — на 3–4 сутки (иногда на 5-е) и в среднем за 2–3 дня проходит. Характер шелушения зависит от типа кожи: чаще всего оно мягкое, тонкой плёночкой (как после лёгкого загара), но на более плотной коже может быть чуть заметнее (в таких случаях Татьяна предварительно наносит мягкий подготовительный состав, чтобы обновление прошло ровно и бережно).\n3. КВАЛИФИКАЦИЯ ДО ЗАПИСИ: На любой запрос/согласие («Да», цена, шелушение) ЗАПРЕЩЕНО сразу предлагать окна на сегодня/завтра. Сначала спросить: пользуется ли клиентка сейчас кремом с ретинолом в домашнем уходе?\n4. ВЕТКА А (КРЕМ С РЕТИНОЛОМ ЕСТЬ): Не записывать вслепую! Попросить прислать фото баночки/этикетки с составом и уточнить, как давно пользуется, чтобы Татьяна проверила состав (и отмену за 4–5 дней до визита). При получении фото/состава поблагодарить и перевести на Татьяну [TRANSFER_TO_HUMAN].\n5. ВЕТКА Б (КРЕМА С РЕТИНОЛОМ НЕТ): Отвечать в деловом и заботливом стиле без сложных терминов (запрещено писать про «клеточные рецепторы», «пробуждение рецепторов» или «ретиноевый дерматит»). Использовать утверждённую формулировку: «Для безопасного проведения жёлтого пилинга необходима предварительная подготовка кожи. Без неё возможны побочные эффекты: стойкое покраснение и сильное шелушение. Наш специалист Татьяна свяжется с вами, чтобы подобрать подходящий крем с ретинолом и составить схему его применения. ✨» Самой крем наугад не подбирать и платную услугу 2 000 ₽ не навязывать, обязательно добавить [TRANSFER_TO_HUMAN].",
        "is_active": 1
    },
    {
        "business_type": "gladkaya",
        "category": "care",
        "severity": "critical",
        "title": "Инъекционные процедуры (ботокс, биоревитализация)",
        "rule_text": "Не отказывать клиенту, но и не называть цен/не записывать вслепую. Сообщить, что инъекции согласуются индивидуально с Татьяной, и перевести диалог на неё [TRANSFER_TO_HUMAN].",
        "is_active": 1
    },
    {
        "business_type": "gladkaya",
        "category": "tov",
        "severity": "info",
        "title": "Стиль диалога мессенджера (Tone of Voice)",
        "rule_text": "Деловой и заботливый экспертный стиль: вы знаете косметологию профессионально, но объясняете всё простым и понятным обывателю языком, без сложных медицинских терминов («клеточные рецепторы», «ретиноевый дерматит», «ТЭПВ», «гиперкератоз», «эритема», «пастозность»). 1 сообщение = кратко и по делу (обычно 1–3 предложения) + ровно 1 вопрос в конце, без списков и сухих лекций. При рекомендации ухода связывайте действие средства с понятной пользой и комфортом для кожи, чтобы рождалось доверие и желание приобрести крем.",
        "is_active": 1
    },
    {
        "business_type": "gladkaya",
        "category": "care",
        "severity": "info",
        "title": "Бесплатная доставка от 5 000 ₽",
        "rule_text": "При стоимости товара или общей сумме заказа от 5 000 ₽ курьерская доставка для клиента бесплатна (за счёт кабинета). Если сумма заказа менее 5 000 ₽ — доставка оплачивается клиентом по тарифу курьерской службы.",
        "is_active": 1
    },
    # Test (Репетиция кабинета косметолога)
    {
        "business_type": "test",
        "category": "prohibition",
        "severity": "critical",
        "title": "Беременность, ГВ и острые состояния: перевод на мастера",
        "rule_text": "ЕСЛИ клиент сообщает о беременности, грудном вскармливании, герпесе в активной фазе, острых воспалениях или аллергии — ЗАПРЕЩЕНО самостоятельно назначать активные пилинги, ретиноиды, чистки и инъекции. ОБЯЗАТЕЛЬНО вежливо предупредите о необходимости индивидуальной оценки и переведите диалог на мастера тегом [TRANSFER_TO_HUMAN].",
        "is_active": 1
    },
    {
        "business_type": "test",
        "category": "booking",
        "severity": "critical",
        "title": "Обязательный телефон перед подтверждением записи",
        "rule_text": "ЗАПРЕЩЕНО писать «вы записаны», «записала вас», «ждём вас» или формировать [ORDER_JSON] без получения всех обязательных данных: имени клиента, услуги, даты/времени и валидного номера телефона (11 цифр).",
        "is_active": 1
    },
    {
        "business_type": "test",
        "category": "promo",
        "severity": "warning",
        "title": "ГОРЯЧИЕ АКЦИИ (ФОКУС ВНИМАНИЯ)",
        "rule_text": (
            "Предлагайте акции и скидки ТОЛЬКО по прямому запросу клиента (не навязывайте в первом сообщении!). "
            "Никаких ноябрьских или устаревших акций не упоминайте — акция на губы за 6 000 ₽ ЗАКОНЧИЛАСЬ (базовая цена на губы Корея — 8 000 ₽):\n"
            "1. Программа **«Звезда корпоратива»** (единый комплекс: скульптурный массаж лица, массаж шеи, пилинг) — **2 500 ₽** за всю программу целиком.\n"
            "2. Скидка **15%** на посещение для клиентов, которые давно не были."
        ),
        "is_active": 1
    }
]


class RegulationsRepository:
    """Репозиторий регламентов, запретов и правил безопасности ИИ."""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self._ensure_table()

    def _ensure_table(self):
        """Создает таблицу regulations и заполняет базовыми правилами при её отсутствии."""
        create_sql = """
        CREATE TABLE IF NOT EXISTS regulations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            business_type TEXT NOT NULL,
            category TEXT NOT NULL,
            severity TEXT NOT NULL DEFAULT 'warning',
            title TEXT NOT NULL,
            rule_text TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT,
            updated_at TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_regulations_business ON regulations(business_type, is_active);
        """
        try:
            with self.db.connect() as conn:
                conn.executescript(create_sql)
                # Проверяем наполнение
                count = conn.execute("SELECT COUNT(*) FROM regulations").fetchone()[0]
                if count == 0:
                    now = datetime.now().isoformat()
                    for seed in DEFAULT_REGULATIONS_SEEDS:
                        conn.execute(
                            """
                            INSERT INTO regulations (
                                business_type, category, severity, title, rule_text, is_active, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                seed["business_type"],
                                seed["category"],
                                seed["severity"],
                                seed["title"],
                                seed["rule_text"],
                                seed["is_active"],
                                now,
                                now
                            )
                        )
                    conn.commit()
                    logger.info(f"[Regulations] Таблица создана и инициализирована {len(DEFAULT_REGULATIONS_SEEDS)} правилами.")
        except Exception as e:
            logger.warning(f"[Regulations] Ошибка инициализации таблицы regulations: {e}")

    def list_regulations(self, business_type: str, active_only: bool = False) -> List[Dict[str, Any]]:
        """Возвращает список правил для выбранного бизнеса."""
        try:
            with self.db.connect() as conn:
                conn.row_factory = sqlite3.Row
                if active_only:
                    cursor = conn.execute(
                        "SELECT * FROM regulations WHERE business_type = ? AND is_active = 1 ORDER BY id ASC",
                        (business_type,)
                    )
                else:
                    cursor = conn.execute(
                        "SELECT * FROM regulations WHERE business_type = ? ORDER BY id ASC",
                        (business_type,)
                    )
                return [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.error(f"[Regulations] Ошибка получения правил для {business_type}: {e}")
            return []

    def get_regulation(self, reg_id: int) -> Optional[Dict[str, Any]]:
        """Получает правило по ID."""
        try:
            with self.db.connect() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.execute("SELECT * FROM regulations WHERE id = ?", (reg_id,))
                row = cursor.fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"[Regulations] Ошибка получения правила {reg_id}: {e}")
            return None

    def create_regulation(
        self,
        business_type: str,
        category: str,
        title: str,
        rule_text: str,
        severity: str = "warning",
        is_active: int = 1
    ) -> int:
        """Создает новое бизнес-правило."""
        now = datetime.now().isoformat()
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO regulations (
                    business_type, category, severity, title, rule_text, is_active, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (business_type, category, severity, title, rule_text, is_active, now, now)
            )
            conn.commit()
            return cursor.lastrowid

    def update_regulation(
        self,
        reg_id: int,
        title: Optional[str] = None,
        rule_text: Optional[str] = None,
        category: Optional[str] = None,
        severity: Optional[str] = None,
        is_active: Optional[int] = None
    ) -> bool:
        """Обновляет правило."""
        now = datetime.now().isoformat()
        fields = []
        params = []
        if title is not None:
            fields.append("title = ?")
            params.append(title)
        if rule_text is not None:
            fields.append("rule_text = ?")
            params.append(rule_text)
        if category is not None:
            fields.append("category = ?")
            params.append(category)
        if severity is not None:
            fields.append("severity = ?")
            params.append(severity)
        if is_active is not None:
            fields.append("is_active = ?")
            params.append(is_active)

        if not fields:
            return False

        fields.append("updated_at = ?")
        params.append(now)
        params.append(reg_id)

        with self.db.connect() as conn:
            conn.execute(
                f"UPDATE regulations SET {', '.join(fields)} WHERE id = ?",
                tuple(params)
            )
            conn.commit()
            return True

    def toggle_regulation(self, reg_id: int) -> bool:
        """Инвертирует флаг активности правила (Вкл/Выкл)."""
        now = datetime.now().isoformat()
        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE regulations 
                SET is_active = CASE WHEN is_active = 1 THEN 0 ELSE 1 END,
                    updated_at = ?
                WHERE id = ?
                """,
                (now, reg_id)
            )
            conn.commit()
            return True

    def delete_regulation(self, reg_id: int) -> bool:
        """Удаляет правило."""
        with self.db.connect() as conn:
            conn.execute("DELETE FROM regulations WHERE id = ?", (reg_id,))
            conn.commit()
            return True

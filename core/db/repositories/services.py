import os
import logging
from typing import Optional, List, Dict, Any
from core.db.base import DatabaseConnection

logger = logging.getLogger(__name__)

DEFAULT_GLADKAYA_SERVICES = [
    {
        "category": "Консультации и подбор",
        "name": "Подбор ухода за кожей лица",
        "price": 2000.0,
        "duration_min": 60,
        "description": "Персональный подбор уходовой косметики (кремы, сыворотки, тоники, умывалки, SPF) с учётом типа, состояния кожи, возраста и индивидуальных особенностей.",
        "indications": "Сухость, реактивность, высыпания, подбор эффективного домашнего ухода.",
        "contraindications": "Нет"
    },
    {
        "category": "Консультации и подбор",
        "name": "Консультация по определению типа и состояния кожи лица",
        "price": 2000.0,
        "duration_min": 45,
        "description": "Профессиональная очная/онлайн диагностика типа кожи (сухая, жирная, комбинированная, чувствительная, реактивная, обезвоженная) и составление плана терапии.",
        "indications": "Непонимание типа кожи, неэффективность текущих средств, появление стянутости или высыпаний.",
        "contraindications": "Нет"
    },
    {
        "category": "Консультации и подбор",
        "name": "Разбор текущего ухода",
        "price": 2000.0,
        "duration_min": 45,
        "description": "Подробный анализ домашней косметички клиента, выявление комедогенных, аллергенных или пересушивающих компонентов и коррекция ежедневной рутины.",
        "indications": "Большое количество баночек без видимого эффекта, подозрение на контактный дерматит или забитые поры.",
        "contraindications": "Нет"
    },
    {
        "category": "Консультации и подбор",
        "name": "Подбор ухода за проблемной кожей (Акне / Розацеа)",
        "price": 2000.0,
        "duration_min": 60,
        "description": "Анализ причин воспалений, акне, розацеа, покраснений и подбор деликатных себорегулирующих и восстанавливающих средств без привязки к брендам.",
        "indications": "Папуло-пустулезная сыпь, розацеа, купероз, сальные нити, повышенная чувствительность.",
        "contraindications": "Острые инфекционные дерматиты."
    },
    {
        "category": "Консультации и подбор",
        "name": "Подбор по уходу за волосами и кожей головы",
        "price": 2000.0,
        "duration_min": 45,
        "description": "Диагностика состояния волос, подбор бальзамов, масок, спреев-детанглеров, термозащиты и масел с консультацией по сушке и расчесыванию.",
        "indications": "Ломкость, сухость, спутывание, повреждение после окрашиваний или термоукладок.",
        "contraindications": "Нет"
    },
    {
        "category": "Пилинги и уходы",
        "name": "Пилинг лица индивидуальный (состав подбирается на месте)",
        "price": 3500.0,
        "duration_min": 60,
        "description": "Глубокое отшелушивание ороговевшего слоя кожи, освежение лица, выравнивание тона и рельефа, очищение сальных нитей и подготовка к эффективному домашнему уходу.",
        "indications": "Черные точки, сальные нити, широкие поры, гиперкератоз, жирный блеск, тусклый цвет лица.",
        "contraindications": "Поврежденный липидный барьер (стянутость, шелушение, раздражение, острая реактивность) — требуется сначала восстановить барьер церамидами!"
    },
    {
        "category": "Пилинги и уходы",
        "name": "Всесезонный пилинг BioRePeel",
        "price": 4000.0,
        "duration_min": 60,
        "description": "Двухфазный инновационный пилинг с биостимулирующим, ревитализирующим и отшелушивающим эффектом без периода длительной реабилитации.",
        "indications": "Снижение тонуса, постакне, расширенные поры, фотостарение.",
        "contraindications": "Беременность (с осторожностью), поврежденный барьер, аллергия на компоненты."
    },
    {
        "category": "Пилинги и уходы",
        "name": "Азелаиновый пилинг (Azelac / Sesderma)",
        "price": 3500.0,
        "duration_min": 50,
        "description": "Терапевтический пилинг для кожи с розацеа, куперозом, акне и гиперпигментацией. Снижает красноту и нормализует выработку кожного сала.",
        "indications": "Розацеа, купероз, фолликулит, жирная проблемная кожа, пигментные пятна.",
        "contraindications": "Индивидуальная непереносимость азелаиновой кислоты, открытые раны."
    },
    {
        "category": "Пилинги и уходы",
        "name": "Миндальный пилинг (Mandelac M)",
        "price": 3500.0,
        "duration_min": 50,
        "description": "Мягкий всесезонный эксфолиант для чувствительной и тонкой кожи. Бережно очищает поры и осветляет постакне.",
        "indications": "Чувствительная кожа, первые признаки фотостарения, неровный микрорельеф.",
        "contraindications": "Герпес в активной фазе, нарушение целостности кожи."
    },
    {
        "category": "Пилинги и уходы",
        "name": "Неинвазивная Карбокситерапия",
        "price": 3500.0,
        "duration_min": 60,
        "description": "Насыщение клеток кожи углекислым газом CO2, мощная активация микроциркуляции, лимфодренаж, снятие отечности и детокс.",
        "indications": "Отечный и деформационный морфотип, тусклый цвет лица, «кожа курильщика», подготовка к важным мероприятиям.",
        "contraindications": "Острые воспалительные процессы на лице."
    },
    {
        "category": "Пилинги и уходы",
        "name": "Ретиноловый (Желтый) пилинг — Золотой стандарт омоложения",
        "price": 4500.0,
        "duration_min": 60,
        "description": "Проникает глубоко в дерму и работает напрямую с живой клеткой. Стимулирует синтез коллагена, разглаживает морщины, убирает стойкую пигментацию и лечит акне.",
        "indications": "Возрастные изменения (30+), морщины, стойкая пигментация, акне взрослого возраста, гиперкератоз.",
        "contraindications": "Беременность и период лактации (СТРОГО), поврежденный барьер, активный загар за 3 недели."
    }
]


class ServicesRepository:
    """Репозиторий каталога услуг и процедур салона / косметологии."""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self._ensure_seeded()

    def _ensure_seeded(self):
        """Гарантирует начальное наполнение каталога услуг при первом запуске."""
        try:
            db_path = getattr(self.db, "db_path", "") or ""
            db_name = os.path.basename(str(db_path)).lower()
            # Сеем дефолтные процедуры только в основную базу gladkaya.db / crm.db или in-memory
            if db_name and db_name not in ("gladkaya.db", "crm.db", ":memory:"):
                return
            with self.db.connect() as conn:
                count = conn.execute("SELECT COUNT(*) FROM services WHERE business_type = 'gladkaya'").fetchone()[0]
                if count == 0:
                    for s in DEFAULT_GLADKAYA_SERVICES:
                        conn.execute(
                            """
                            INSERT INTO services (business_type, category, name, price, duration_min, description, indications, contraindications, is_active, tenant_id)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                "gladkaya",
                                s["category"],
                                s["name"],
                                float(s["price"]),
                                int(s.get("duration_min", 60)),
                                s.get("description", ""),
                                s.get("indications", ""),
                                s.get("contraindications", ""),
                                1,
                                1
                            )
                        )
                    conn.commit()
                    logger.info(f"[ServicesRepository] Успешно загружен стартовый каталог услуг ({len(DEFAULT_GLADKAYA_SERVICES)} процедур).")
        except Exception as e:
            logger.debug(f"[ServicesRepository] _ensure_seeded exception: {e}")

    def get_services(
        self,
        business_type: str = "gladkaya",
        category: Optional[str] = None,
        search: Optional[str] = None,
        only_active: bool = True,
        tenant_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Возвращает список услуг с возможностью фильтрации по категории и поиску."""
        try:
            with self.db.connect() as conn:
                query = "SELECT * FROM services WHERE 1=1"
                params: List[Any] = []

                if business_type:
                    query += " AND business_type = ?"
                    params.append(business_type)

                if only_active:
                    query += " AND is_active = 1"

                if category and category.lower() != "all":
                    query += " AND category = ?"
                    params.append(category)

                if search and search.strip():
                    term = f"%{search.strip().lower()}%"
                    query += " AND (LOWER(name) LIKE ? OR LOWER(description) LIKE ? OR LOWER(indications) LIKE ?)"
                    params.extend([term, term, term])

                if tenant_id is not None:
                    query += " AND tenant_id = ?"
                    params.append(tenant_id)

                query += " ORDER BY category ASC, id ASC"

                rows = conn.execute(query, tuple(params)).fetchall()
                return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"[ServicesRepository] get_services failed: {e}")
            return []

    def get_service_by_id(self, service_id: int) -> Optional[Dict[str, Any]]:
        """Возвращает услугу по ID."""
        try:
            with self.db.connect() as conn:
                row = conn.execute("SELECT * FROM services WHERE id = ?", (service_id,)).fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"[ServicesRepository] get_service_by_id failed for {service_id}: {e}")
            return None

    def add_service(
        self,
        name: str,
        price: float,
        price_max: Optional[float] = None,
        category: str = "Услуги",
        duration_min: int = 60,
        description: str = "",
        indications: str = "",
        contraindications: str = "",
        business_type: str = "gladkaya",
        is_active: int = 1,
        tenant_id: int = 1
    ) -> int:
        """Добавляет новую услугу в каталог."""
        with self.db.connect() as conn:
            p_max = float(price_max) if price_max is not None and float(price_max) > float(price) else None
            cursor = conn.execute(
                """
                INSERT INTO services (business_type, category, name, price, price_max, duration_min, description, indications, contraindications, is_active, tenant_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (business_type, category.strip(), name.strip(), float(price), p_max, int(duration_min), description.strip(), indications.strip(), contraindications.strip(), int(is_active), tenant_id)
            )
            conn.commit()
            return cursor.lastrowid

    def update_service(self, service_id: int, **kwargs) -> bool:
        """Обновляет поля услуги."""
        allowed_fields = {"name", "category", "price", "price_max", "duration_min", "description", "indications", "contraindications", "is_active", "business_type"}
        updates = []
        params = []
        for k, v in kwargs.items():
            if k in allowed_fields and v is not None:
                updates.append(f"{k} = ?")
                params.append(v)

        if not updates:
            return False

        params.append(service_id)
        try:
            with self.db.connect() as conn:
                conn.execute(f"UPDATE services SET {', '.join(updates)} WHERE id = ?", tuple(params))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[ServicesRepository] update_service failed for {service_id}: {e}")
            return False

    def delete_service(self, service_id: int) -> bool:
        """Удаляет услугу из каталога (или деактивирует)."""
        try:
            with self.db.connect() as conn:
                conn.execute("DELETE FROM services WHERE id = ?", (service_id,))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[ServicesRepository] delete_service failed for {service_id}: {e}")
            return False

    def get_categories(self, business_type: str = "gladkaya") -> List[str]:
        """Возвращает список уникальных категорий услуг."""
        try:
            with self.db.connect() as conn:
                rows = conn.execute("SELECT DISTINCT category FROM services WHERE business_type = ? ORDER BY category ASC", (business_type,)).fetchall()
                return [r["category"] for r in rows if r["category"]]
        except Exception as e:
            logger.error(f"[ServicesRepository] get_categories failed: {e}")
            return []

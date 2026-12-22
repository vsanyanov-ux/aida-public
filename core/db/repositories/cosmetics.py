import os
import logging
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from core.db.base import DatabaseConnection
from core.phone_utils import normalize_phone

logger = logging.getLogger(__name__)

from core.db.repositories.cosmetics_catalog_data import DEFAULT_GLADKAYA_COSMETICS_CATALOG



class CosmeticsRepository:
    """Репозиторий для каталога косметики, учета покупок и автоматического контроля пополнений."""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self._ensure_catalog_seeded()

    def _ensure_catalog_seeded(self):
        """Гарантирует стартовое наполнение каталога профессиональной косметики."""
        try:
            db_path = getattr(self.db, "db_path", "") or ""
            db_name = os.path.basename(str(db_path)).lower()
            # Сеем дефолтную косметику только в основную базу gladkaya.db / crm.db или in-memory
            if db_name and db_name not in ("gladkaya.db", "crm.db", ":memory:"):
                return
            with self.db.connect() as conn:
                count = conn.execute("SELECT COUNT(*) FROM cosmetics_catalog WHERE business_type = 'gladkaya'").fetchone()[0]
                if count == 0:
                    for item in DEFAULT_GLADKAYA_COSMETICS_CATALOG:
                        conn.execute(
                            """
                            INSERT INTO cosmetics_catalog 
                            (business_type, brand, name, product_type, volume, price, skin_types, active_ingredients, description, usage_protocol, lifecycle_days, image_url, in_stock, tenant_id)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
                            """,
                            (
                                "gladkaya",
                                item["brand"],
                                item["name"],
                                item.get("product_type", "cream"),
                                item.get("volume", "30 мл"),
                                float(item["price"]),
                                item.get("skin_types", ""),
                                item.get("active_ingredients", ""),
                                item.get("description", ""),
                                item.get("usage_protocol", ""),
                                int(item.get("lifecycle_days", 45)),
                                item.get("image_url", ""),
                                1
                            )
                        )
                    conn.commit()
                    logger.info(f"[CosmeticsRepository] Успешно загружен каталог косметики ({len(DEFAULT_GLADKAYA_COSMETICS_CATALOG)} позиций).")
        except Exception as e:
            logger.debug(f"[CosmeticsRepository] _ensure_catalog_seeded exception: {e}")

    # =========================================================================
    # МЕТОДЫ КАТАЛОГА ТОВАРОВ
    # =========================================================================
    def get_catalog(
        self,
        business_type: str = "gladkaya",
        brand: Optional[str] = None,
        product_type: Optional[str] = None,
        skin_type: Optional[str] = None,
        search: Optional[str] = None,
        in_stock_only: bool = False,
        tenant_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Возвращает каталог косметических средств с расширенной фильтрацией."""
        try:
            with self.db.connect() as conn:
                query = "SELECT * FROM cosmetics_catalog WHERE 1=1"
                params: List[Any] = []

                if business_type:
                    query += " AND business_type = ?"
                    params.append(business_type)

                if in_stock_only:
                    query += " AND in_stock = 1"

                if brand and brand.lower() != "all":
                    query += " AND brand = ?"
                    params.append(brand)

                if product_type and product_type.lower() != "all":
                    query += " AND product_type = ?"
                    params.append(product_type)

                if skin_type and skin_type.lower() != "all":
                    term = f"%{skin_type.strip().lower()}%"
                    query += " AND LOWER(skin_types) LIKE ?"
                    params.append(term)

                if search and search.strip():
                    term = f"%{search.strip().lower()}%"
                    query += " AND (LOWER(name) LIKE ? OR LOWER(brand) LIKE ? OR LOWER(active_ingredients) LIKE ? OR LOWER(description) LIKE ?)"
                    params.extend([term, term, term, term])

                if tenant_id is not None:
                    query += " AND tenant_id = ?"
                    params.append(tenant_id)

                query += " ORDER BY brand ASC, name ASC"

                rows = conn.execute(query, tuple(params)).fetchall()
                return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"[CosmeticsRepository] get_catalog failed: {e}")
            return []

    def get_catalog_item(self, item_id: int) -> Optional[Dict[str, Any]]:
        """Возвращает товар по ID."""
        try:
            with self.db.connect() as conn:
                row = conn.execute("SELECT * FROM cosmetics_catalog WHERE id = ?", (item_id,)).fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"[CosmeticsRepository] get_catalog_item failed for {item_id}: {e}")
            return None

    def add_catalog_item(
        self,
        brand: str,
        name: str,
        price: float,
        product_type: str = "cream",
        volume: str = "",
        skin_types: str = "",
        active_ingredients: str = "",
        description: str = "",
        usage_protocol: str = "",
        lifecycle_days: int = 45,
        image_url: str = "",
        in_stock: int = 1,
        business_type: str = "gladkaya",
        tenant_id: int = 1
    ) -> int:
        """Добавляет новый товар в каталог."""
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO cosmetics_catalog 
                (business_type, brand, name, product_type, volume, price, skin_types, active_ingredients, description, usage_protocol, lifecycle_days, image_url, in_stock, tenant_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (business_type, brand.strip(), name.strip(), product_type.strip(), volume.strip(), float(price), skin_types.strip(), active_ingredients.strip(), description.strip(), usage_protocol.strip(), int(lifecycle_days), (image_url or "").strip(), int(in_stock), tenant_id)
            )
            conn.commit()
            return cursor.lastrowid

    def update_catalog_item(self, item_id: int, **kwargs) -> bool:
        """Обновляет параметры товара в каталоге."""
        allowed_fields = {"brand", "name", "product_type", "volume", "price", "skin_types", "active_ingredients", "description", "usage_protocol", "lifecycle_days", "image_url", "in_stock", "business_type"}
        updates = []
        params = []
        for k, v in kwargs.items():
            if k in allowed_fields and v is not None:
                updates.append(f"{k} = ?")
                params.append(v)

        if not updates:
            return False

        params.append(item_id)
        try:
            with self.db.connect() as conn:
                conn.execute(f"UPDATE cosmetics_catalog SET {', '.join(updates)} WHERE id = ?", tuple(params))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[CosmeticsRepository] update_catalog_item failed for {item_id}: {e}")
            return False

    def delete_catalog_item(self, item_id: int) -> bool:
        """Удаляет товар из каталога."""
        try:
            with self.db.connect() as conn:
                conn.execute("DELETE FROM cosmetics_catalog WHERE id = ?", (item_id,))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[CosmeticsRepository] delete_catalog_item failed for {item_id}: {e}")
            return False

    def get_brands(self, business_type: str = "gladkaya") -> List[str]:
        """Возвращает список доступных брендов косметики."""
        try:
            with self.db.connect() as conn:
                rows = conn.execute("SELECT DISTINCT brand FROM cosmetics_catalog WHERE business_type = ? ORDER BY brand ASC", (business_type,)).fetchall()
                return [r["brand"] for r in rows if r["brand"]]
        except Exception as e:
            logger.error(f"[CosmeticsRepository] get_brands failed: {e}")
            return []

    # =========================================================================
    # МЕТОДЫ УЧЕТА ПОКУПОК И КОНТРОЛЯ ПОПОЛНЕНИЙ КЛИЕНТОВ
    # =========================================================================
    def add_cosmetic_purchase(
        self,
        client_name: str,
        client_phone: str,
        product_name: str,
        product_type: str = "cream",
        purchase_date: Optional[str] = None,
        lifecycle_days: Optional[int] = None,
        client_id: Optional[int] = None,
        notes: str = "",
        price: float = 0.0,
        tenant_id: int = 1
    ) -> int:
        """Регистрирует покупку косметического средства и рассчитывает дату напоминания."""
        from core.utils import get_msk_now
        from services.proactive_care_service import get_cosmetic_lifecycle_days, infer_cosmetic_product_type

        if not product_type or product_type == "cream":
            product_type = infer_cosmetic_product_type(product_name, default_type=product_type or "cream")
        if lifecycle_days is None:
            lifecycle_days = get_cosmetic_lifecycle_days(product_name, product_type)

        if not purchase_date:
            purchase_date = get_msk_now().strftime("%Y-%m-%d")

        try:
            p_dt = datetime.strptime(purchase_date.strip(), "%Y-%m-%d")
        except ValueError:
            p_dt = get_msk_now()
            purchase_date = p_dt.strftime("%Y-%m-%d")

        reminder_date = (p_dt + timedelta(days=lifecycle_days)).strftime("%Y-%m-%d")

        # Защита от дубликатов: если в последние 30 дней уже зарегистрирована покупка этого средства для данного клиента
        try:
            norm_p = normalize_phone(client_phone)
            p_core = norm_p[-10:] if len(norm_p) >= 10 else norm_p
            cutoff_date = (p_dt - timedelta(days=30)).strftime("%Y-%m-%d")
            with self.db.connect() as conn:
                existing = conn.execute(
                    """
                    SELECT id FROM cosmetic_purchases 
                    WHERE client_phone LIKE ? AND LOWER(TRIM(product_name)) = ? AND purchase_date >= ? AND status = 'active'
                    LIMIT 1
                    """,
                    (f"%{p_core}%", product_name.strip().lower(), cutoff_date)
                ).fetchone()
                if existing:
                    logger.info(f"[CosmeticsRepository] Пропуск дубликата покупки: {product_name} уже куплен {client_phone} (ID {existing['id']})")
                    return existing["id"]
        except Exception as dup_err:
            logger.debug(f"[CosmeticsRepository] Ошибка проверки дубликата: {dup_err}")

        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO cosmetic_purchases 
                (client_id, client_name, client_phone, product_name, product_type, purchase_date, lifecycle_days, reminder_date, notes, price, tenant_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (client_id, client_name.strip(), client_phone.strip(), product_name.strip(), product_type, purchase_date, lifecycle_days, reminder_date, notes, float(price), tenant_id)
            )
            conn.commit()
            return cursor.lastrowid

    def has_recent_cosmetic_reminder(self, client_phone: str, days: int = 30) -> bool:
        """Проверяет, отправлялось ли клиенту напоминание о косметике за последние N дней."""
        if not client_phone:
            return False
        try:
            from core.utils import get_msk_now
            norm = normalize_phone(client_phone)
            p_core = norm[-10:] if len(norm) >= 10 else norm
            cutoff = (get_msk_now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
            with self.db.connect() as conn:
                row = conn.execute(
                    """
                    SELECT id FROM cosmetic_purchases 
                    WHERE client_phone LIKE ? AND reminder_sent = 1 AND reminder_sent_at >= ?
                    LIMIT 1
                    """,
                    (f"%{p_core}%", cutoff)
                ).fetchone()
                return row is not None
        except Exception as e:
            logger.error(f"[CosmeticsRepository] has_recent_cosmetic_reminder failed: {e}")
            return False

    def get_due_cosmetic_purchases(self, target_date: Optional[str] = None, tenant_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Возвращает список покупок, по которым подошел срок напоминания."""
        if not target_date:
            from core.utils import get_msk_now
            target_date = get_msk_now().strftime("%Y-%m-%d")

        try:
            with self.db.connect() as conn:
                if tenant_id is not None:
                    rows = conn.execute(
                        """
                        SELECT * FROM cosmetic_purchases 
                        WHERE reminder_date <= ? AND reminder_sent = 0 AND status = 'active' AND tenant_id = ?
                        ORDER BY reminder_date ASC, id ASC
                        """,
                        (target_date, tenant_id)
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT * FROM cosmetic_purchases 
                        WHERE reminder_date <= ? AND reminder_sent = 0 AND status = 'active'
                        ORDER BY reminder_date ASC, id ASC
                        """,
                        (target_date,)
                    ).fetchall()
                return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"[CosmeticsRepository] get_due_cosmetic_purchases failed: {e}")
            return []

    def mark_cosmetic_reminder_sent(self, purchase_id: int) -> bool:
        """Отмечает, что напоминание о косметике отправлено клиенту."""
        from core.utils import get_msk_now
        now_ts = get_msk_now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            with self.db.connect() as conn:
                conn.execute(
                    "UPDATE cosmetic_purchases SET reminder_sent = 1, reminder_sent_at = ? WHERE id = ?",
                    (now_ts, purchase_id)
                )
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[CosmeticsRepository] mark_cosmetic_reminder_sent failed: {e}")
            return False

    def get_all_cosmetic_purchases(self, client_phone: Optional[str] = None, client_id: Optional[int] = None, tenant_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Возвращает историю всех покупок косметики."""
        try:
            with self.db.connect() as conn:
                query = "SELECT * FROM cosmetic_purchases"
                params = []
                clauses = []
                if client_id is not None:
                    clauses.append("client_id = ?")
                    params.append(client_id)
                elif client_phone:
                    norm = normalize_phone(client_phone)
                    p_core = norm[-10:] if len(norm) >= 10 else norm
                    clauses.append("client_phone LIKE ?")
                    params.append(f"%{p_core}%")
                if tenant_id is not None:
                    clauses.append("tenant_id = ?")
                    params.append(tenant_id)

                if clauses:
                    query += " WHERE " + " AND ".join(clauses)
                query += " ORDER BY purchase_date DESC, id DESC"

                rows = conn.execute(query, params).fetchall()
                res = []
                today_dt = datetime.now().date()
                for r in rows:
                    d = dict(r)
                    # Расчет оставшихся дней и прогресса расхода
                    try:
                        p_dt = datetime.strptime(d.get("purchase_date", "").strip(), "%Y-%m-%d").date()
                        days_passed = (today_dt - p_dt).days
                        lifecycle = d.get("lifecycle_days") or 45
                        days_left = max(0, lifecycle - days_passed)
                        percent_used = min(100, int((days_passed / lifecycle) * 100)) if lifecycle > 0 else 100
                        d["days_passed"] = days_passed
                        d["days_left"] = days_left
                        d["percent_used"] = percent_used
                        d["is_due"] = days_passed >= lifecycle
                    except Exception:
                        d["days_passed"] = 0
                        d["days_left"] = 45
                        d["percent_used"] = 0
                        d["is_due"] = False
                    res.append(d)
                return res
        except Exception as e:
            logger.error(f"[CosmeticsRepository] get_all_cosmetic_purchases failed: {e}")
            return []

    def delete_cosmetic_purchase(self, purchase_id: int) -> bool:
        """Удаляет запись о покупке косметики."""
        try:
            with self.db.connect() as conn:
                conn.execute("DELETE FROM cosmetic_purchases WHERE id = ?", (purchase_id,))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[CosmeticsRepository] delete_cosmetic_purchase failed: {e}")
            return False

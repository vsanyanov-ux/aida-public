import re
import json
import logging
from typing import Optional, List, Dict, Any
from core.db.base import DatabaseConnection
from core.phone_utils import normalize_phone, get_phone_variants

logger = logging.getLogger(__name__)


class ClientsRepository:
    """Репозиторий для управления клиентами салона/клиники и их 360° карточками."""

    def __init__(self, db: DatabaseConnection):
        self.db = db
        self._ensure_kb_cards_synced()

    def _ensure_kb_cards_synced(self):
        # СТРОГАЯ МУЛЬТИ-ТЕНАНТНАЯ ИЗОЛЯЦИЯ: База знаний Гладкой импортируется ТОЛЬКО в gladkaya.db
        import os
        db_name = os.path.basename(str(self.db.db_path)).lower()
        if 'gladkaya' not in db_name and 'crm.db' not in db_name:
            return
        """Автоматически синхронизирует и обогащает профили клиентов из оцифрованной базы знаний 05_client_cards.txt."""
        try:
            import os
            kb_file = os.path.join(os.path.dirname(__file__), "..", "..", "..", "knowledge_base", "gladkaya", "05_client_cards.txt")
            if os.path.exists(kb_file):
                self.sync_from_knowledge_base(os.path.abspath(kb_file))
        except Exception as e:
            logger.debug(f"[ClientsRepository] sync_from_knowledge_base exception on init: {e}")

    def add_client(
        self,
        name: str,
        phone: str,
        balance: str = "0.00",
        source: str = "direct",
        skin_profile: str = "",
        home_care: str = "",
        birth_date: str = "",
        notes: str = "",
        photos_json: str = "[]",
        tenant_id: int = 1
    ) -> int:
        """
        Создает или обновляет запись клиента по номеру телефона (UPSERT).
        Автоматически нормализует телефон к каноническому формату 7XXXXXXXXXX.
        """
        clean_phone = normalize_phone(phone) if phone else ""
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO clients (name, phone, balance, source, skin_profile, home_care, birth_date, notes, photos_json, tenant_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(phone) DO UPDATE SET
                    name = CASE WHEN excluded.name != '' THEN excluded.name ELSE clients.name END,
                    balance = excluded.balance,
                    source = excluded.source,
                    skin_profile = CASE WHEN excluded.skin_profile != '' THEN excluded.skin_profile ELSE clients.skin_profile END,
                    home_care = CASE WHEN excluded.home_care != '' THEN excluded.home_care ELSE clients.home_care END,
                    birth_date = CASE WHEN excluded.birth_date != '' THEN excluded.birth_date ELSE clients.birth_date END,
                    notes = CASE WHEN excluded.notes != '' THEN excluded.notes ELSE clients.notes END,
                    tenant_id = excluded.tenant_id
                """,
                (
                    name.strip() if name else "",
                    clean_phone,
                    str(balance or "0.00"),
                    source or "direct",
                    skin_profile.strip() if skin_profile else "",
                    home_care.strip() if home_care else "",
                    birth_date.strip() if birth_date else "",
                    notes.strip() if notes else "",
                    photos_json or "[]",
                    tenant_id
                )
            )
            conn.commit()
            client_id = cursor.lastrowid
            if not client_id and clean_phone:
                row = conn.execute("SELECT id FROM clients WHERE phone = ?", (clean_phone,)).fetchone()
                if row:
                    client_id = row["id"]
            return client_id or 0

    def get_client_by_phone(self, phone: str, tenant_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """
        Находит клиента по номеру телефона со всесторонней поддержкой всех форматов
        (+7..., 8..., 7..., без +).
        """
        if not phone:
            return None
        variants = list(get_phone_variants(phone))
        if not variants:
            variants = [str(phone).strip()]

        placeholders = " OR ".join("phone = ?" for _ in variants)
        try:
            with self.db.connect() as conn:
                if tenant_id is not None:
                    query = f"SELECT * FROM clients WHERE ({placeholders}) AND tenant_id = ?"
                    params = (*variants, tenant_id)
                else:
                    query = f"SELECT * FROM clients WHERE {placeholders}"
                    params = tuple(variants)

                row = conn.execute(query, params).fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"[ClientsRepository] get_client_by_phone failed for '{phone}': {e}")
            return None

    def get_client_by_id(self, client_id: int) -> Optional[Dict[str, Any]]:
        """Возвращает клиента по первичному ключу ID."""
        try:
            with self.db.connect() as conn:
                row = conn.execute("SELECT * FROM clients WHERE id = ?", (client_id,)).fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"[ClientsRepository] get_client_by_id failed for ID {client_id}: {e}")
            return None

    def get_all_clients(self, tenant_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Возвращает полный список клиентов со всеми полями профиля."""
        try:
            with self.db.connect() as conn:
                if tenant_id is not None:
                    rows = conn.execute("SELECT * FROM clients WHERE tenant_id = ? ORDER BY id ASC", (tenant_id,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM clients ORDER BY id ASC").fetchall()
                return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"[ClientsRepository] get_all_clients failed: {e}")
            return []

    def update_client(
        self,
        client_id: int,
        name: Optional[str] = None,
        phone: Optional[str] = None,
        balance: Optional[str] = None,
        source: Optional[str] = None,
        skin_profile: Optional[str] = None,
        home_care: Optional[str] = None,
        birth_date: Optional[str] = None,
        notes: Optional[str] = None,
        photos_json: Optional[str] = None
    ) -> bool:
        """
        Обновляет любые поля клиента и каскадно синхронизирует имя/телефон в связанных бронированиях.
        """
        try:
            with self.db.connect() as conn:
                updates = []
                params = []
                if name is not None:
                    updates.append("name = ?")
                    params.append(name.strip())
                if phone is not None:
                    clean_phone = normalize_phone(phone)
                    updates.append("phone = ?")
                    params.append(clean_phone)
                if balance is not None:
                    updates.append("balance = ?")
                    params.append(str(balance))
                if source is not None:
                    updates.append("source = ?")
                    params.append(source)
                if skin_profile is not None:
                    updates.append("skin_profile = ?")
                    params.append(skin_profile.strip())
                if home_care is not None:
                    updates.append("home_care = ?")
                    params.append(home_care.strip())
                if birth_date is not None:
                    updates.append("birth_date = ?")
                    params.append(birth_date.strip())
                if notes is not None:
                    updates.append("notes = ?")
                    params.append(notes.strip())
                if photos_json is not None:
                    updates.append("photos_json = ?")
                    params.append(photos_json)

                if not updates:
                    return True

                params.append(client_id)
                conn.execute(f"UPDATE clients SET {', '.join(updates)} WHERE id = ?", params)

                # Каскадное обновление в таблице бронирований
                booking_updates = []
                b_params = []
                if name is not None:
                    booking_updates.append("client_name = ?")
                    b_params.append(name.strip())
                if phone is not None:
                    clean_phone = normalize_phone(phone)
                    booking_updates.append("client_phone = ?")
                    b_params.append(clean_phone)

                if booking_updates:
                    b_params.append(client_id)
                    conn.execute(f"UPDATE bookings SET {', '.join(booking_updates)} WHERE client_id = ?", b_params)

                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[ClientsRepository] update_client failed for ID {client_id}: {e}")
            return False

    def delete_client(self, client_id: int) -> bool:
        """Удаляет клиента из базы данных."""
        try:
            with self.db.connect() as conn:
                conn.execute("DELETE FROM clients WHERE id = ?", (client_id,))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[ClientsRepository] delete_client failed for ID {client_id}: {e}")
            return False

    def search_clients(self, query_str: str, tenant_id: Optional[int] = None, limit: int = 50) -> List[Dict[str, Any]]:
        """Быстрый полнотекстовый поиск по имени, телефону, типу кожи или заметкам."""
        if not query_str:
            return self.get_all_clients(tenant_id)[:limit]
        
        q = f"%{query_str.strip().lower()}%"
        try:
            with self.db.connect() as conn:
                if tenant_id is not None:
                    query = """
                        SELECT * FROM clients 
                        WHERE (LOWER(name) LIKE ? OR phone LIKE ? OR LOWER(skin_profile) LIKE ? OR LOWER(home_care) LIKE ? OR LOWER(notes) LIKE ?) 
                        AND tenant_id = ? 
                        ORDER BY id DESC LIMIT ?
                    """
                    params = (q, q, q, q, q, tenant_id, limit)
                else:
                    query = """
                        SELECT * FROM clients 
                        WHERE (LOWER(name) LIKE ? OR phone LIKE ? OR LOWER(skin_profile) LIKE ? OR LOWER(home_care) LIKE ? OR LOWER(notes) LIKE ?) 
                        ORDER BY id DESC LIMIT ?
                    """
                    params = (q, q, q, q, q, limit)
                rows = conn.execute(query, params).fetchall()
                return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"[ClientsRepository] search_clients failed: {e}")
            return []

    def get_client_360_card(self, client_id: int, tenant_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """
        Возвращает полное 360° досье клиента:
        1. Основные данные профиля, анамнез и тип кожи
        2. Все визиты и записи на процедуры
        3. Историю покупок косметики и текущий статус расхода средств
        4. Статистику LTV и общей суммы чеков
        """
        client = self.get_client_by_id(client_id)
        if not client:
            return None

        phone = client.get("phone", "")
        clean_phone = normalize_phone(phone) if phone else ""

        # 1. Получение записей клиента
        bookings = []
        try:
            with self.db.connect() as conn:
                if clean_phone:
                    b_rows = conn.execute(
                        "SELECT * FROM bookings WHERE client_id = ? OR client_phone = ? ORDER BY booking_date DESC, booking_time DESC",
                        (client_id, clean_phone)
                    ).fetchall()
                else:
                    b_rows = conn.execute(
                        "SELECT * FROM bookings WHERE client_id = ? ORDER BY booking_date DESC, booking_time DESC",
                        (client_id,)
                    ).fetchall()
                bookings = [dict(r) for r in b_rows]
        except Exception as e:
            logger.error(f"[ClientsRepository] get_client_360_card bookings error: {e}")

        # 2. Получение купленной косметики и прогресса
        cosmetics = []
        try:
            from core.db.repositories.cosmetics import CosmeticsRepository
            cosm_repo = CosmeticsRepository(self.db)
            cosmetics = cosm_repo.get_all_cosmetic_purchases(client_phone=clean_phone, client_id=client_id, tenant_id=tenant_id)
        except Exception as e:
            logger.error(f"[ClientsRepository] get_client_360_card cosmetics error: {e}")

        # 3. Финансовая сводка (LTV, количество визитов)
        total_spent = sum(float(b.get("amount") or 0.0) for b in bookings if b.get("status") == "completed")
        total_cosm_spent = sum(float(c.get("price") or 0.0) for c in cosmetics)
        completed_visits_count = sum(1 for b in bookings if b.get("status") == "completed")

        return {
            "client": client,
            "bookings": bookings,
            "cosmetics": cosmetics,
            "stats": {
                "total_ltv": round(total_spent + total_cosm_spent, 2),
                "services_spent": round(total_spent, 2),
                "cosmetics_spent": round(total_cosm_spent, 2),
                "completed_visits_count": completed_visits_count,
                "total_bookings_count": len(bookings),
                "active_cosmetics_count": len(cosmetics)
            }
        }

    def bulk_import(self, clients_list: list) -> int:
        """
        Массовый импорт клиентов из списка словарей.
        """
        count = 0
        for c in clients_list:
            res = self.add_client(
                name=c.get("name", ""),
                phone=c.get("phone", ""),
                balance=c.get("balance", "0.00"),
                source=c.get("source", "import"),
                tenant_id=c.get("tenant_id")
            )
            if res:
                count += 1
        return count

    def sync_from_knowledge_base(self, kb_file_path: str) -> int:
        """
        Парсит текстовый файл карточек клиентов (05_client_cards.txt) и обогащает базу данных.
        """
        try:
            with open(kb_file_path, "r", encoding="utf-8") as f:
                content = f.read()

            blocks = re.split(r"Клиент\s*№\d+:\s*", content)
            synced_count = 0

            for block in blocks[1:]:
                lines = [l.strip() for l in block.strip().split("\n") if l.strip()]
                if not lines:
                    continue

                name = lines[0].strip()
                phone = ""
                skin_profile = ""
                home_care = ""
                birth_date = ""
                notes = ""

                for l in lines[1:]:
                    if "Телефон:" in l:
                        p_val = l.split("Телефон:")[1].strip()
                        if p_val and p_val != "—":
                            phone = p_val
                    elif "Дата рождения:" in l:
                        birth_date = l.split("Дата рождения:")[1].strip()
                    elif "Профиль кожи / Запрос:" in l:
                        skin_profile = l.split("Профиль кожи / Запрос:")[1].strip()
                    elif "Назначения и уход:" in l:
                        home_care = l.split("Назначения и уход:")[1].strip()
                    elif "Примечания / Логистика:" in l:
                        notes = l.split("Примечания / Логистика:")[1].strip()

                if name:
                    # Ищем существующего клиента по имени или телефону
                    existing = None
                    if phone:
                        existing = self.get_client_by_phone(phone)
                    
                    if not existing:
                        # Поиск по точному имени
                        with self.db.connect() as conn:
                            row = conn.execute("SELECT * FROM clients WHERE name = ?", (name,)).fetchone()
                            if row:
                                existing = dict(row)

                    if existing:
                        # Обновляем профиль существующего
                        self.update_client(
                            client_id=existing["id"],
                            skin_profile=skin_profile or existing.get("skin_profile", ""),
                            home_care=home_care or existing.get("home_care", ""),
                            birth_date=birth_date or existing.get("birth_date", ""),
                            notes=notes or existing.get("notes", "")
                        )
                        synced_count += 1
                    elif phone:
                        # Добавляем нового
                        self.add_client(
                            name=name,
                            phone=phone,
                            balance="0.00",
                            source="kb_sync",
                            skin_profile=skin_profile,
                            home_care=home_care,
                            birth_date=birth_date,
                            notes=notes
                        )
                        synced_count += 1

            logger.info(f"[ClientsRepository] Успешно синхронизировано {synced_count} карточек клиентов из базы знаний.")
            return synced_count
        except Exception as e:
            logger.error(f"[ClientsRepository] sync_from_knowledge_base failed: {e}")
            return 0

    def anonymize_client(self, client_id: int) -> Optional[Dict[str, Any]]:
        """
        Обезличивает персональные данные клиента по 152-ФЗ (ст. 21):
        заменяет ФИО, телефон, профиль кожи, домашний уход, дату рождения, заметки и фото
        в карточке клиента и связанных таблицах, сохраняя финансовую статистику.
        """
        import hashlib
        client = self.get_client_by_id(client_id)
        if not client:
            return None

        old_phone = str(client.get("phone") or "").strip()
        anon_label = f"Обезличенный клиент #{client_id}"
        anon_suffix = hashlib.sha256(f"anon:{client_id}:{old_phone}".encode("utf-8")).hexdigest()[:8]
        anon_phone = f"anon_{client_id}_{anon_suffix}"
        phone_variants = list(get_phone_variants(old_phone)) if old_phone else []

        with self.db.connect() as conn:
            conn.execute(
                """
                UPDATE clients
                SET name = ?, phone = ?, skin_profile = '', home_care = '',
                    birth_date = '', notes = 'Обезличено по запросу (152-ФЗ)', photos_json = '[]'
                WHERE id = ?
                """,
                (anon_label, anon_phone, client_id),
            )
            conn.execute(
                "UPDATE bookings SET client_name = ?, client_phone = ?, notes = '' WHERE client_id = ?",
                (anon_label, anon_phone, client_id),
            )
            conn.execute(
                "UPDATE cosmetic_purchases SET client_name = ?, client_phone = ?, notes = '' WHERE client_id = ?",
                (anon_label, anon_phone, client_id),
            )
            if phone_variants:
                placeholders = " OR ".join("client_phone = ?" for _ in phone_variants)
                conn.execute(
                    f"UPDATE bookings SET client_name = ?, client_phone = ?, notes = '' WHERE {placeholders}",
                    (anon_label, anon_phone, *phone_variants),
                )
                conn.execute(
                    f"UPDATE cosmetic_purchases SET client_name = ?, client_phone = ?, notes = '' WHERE {placeholders}",
                    (anon_label, anon_phone, *phone_variants),
                )
                ord_placeholders = " OR ".join("phone = ?" for _ in phone_variants)
                conn.execute(
                    f"UPDATE orders SET name = ?, phone = ?, address = '' WHERE {ord_placeholders}",
                    (anon_label, anon_phone, *phone_variants),
                )
                conn.execute(
                    f"DELETE FROM dialog_logs WHERE {placeholders}",
                    tuple(phone_variants),
                )
            conn.commit()

        return {
            "client_id": client_id,
            "anonymized_label": anon_label,
            "old_phone": old_phone,
        }

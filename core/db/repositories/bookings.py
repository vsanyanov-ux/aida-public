import logging
from typing import Optional, List, Dict, Any
from core.db.base import DatabaseConnection

logger = logging.getLogger(__name__)


class BookingsRepository:
    """Репозиторий для управления записями на прием и бронированиями."""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def add_booking(
        self,
        client_name: str,
        client_phone: str,
        service_name: str,
        booking_date: str,
        booking_time: str,
        client_id: Optional[int] = None,
        status: str = "new",
        notes: str = "",
        tenant_id: int = 1,
        amount: float = 0.0,
        source: str = "ai_assistant"
    ) -> int:
        """Создает новую запись на прием."""
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO bookings 
                (client_id, client_name, client_phone, service_name, booking_date, booking_time, status, notes, tenant_id, amount, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (client_id, client_name, client_phone, service_name, booking_date, booking_time, status, notes, tenant_id, float(amount or 0.0), source or "ai_assistant")
            )
            conn.commit()
            return cursor.lastrowid

    def get_all_bookings(self, tenant_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Возвращает все записи в хронологическом порядке."""
        try:
            with self.db.connect() as conn:
                if tenant_id is not None:
                    rows = conn.execute("SELECT * FROM bookings WHERE tenant_id = ? ORDER BY booking_date DESC, booking_time ASC, id DESC", (tenant_id,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM bookings ORDER BY booking_date DESC, booking_time ASC, id DESC").fetchall()
                return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"[BookingsRepository] get_all_bookings failed: {e}")
            return []

    def get_booking_by_id(self, booking_id: int) -> Optional[Dict[str, Any]]:
        """Возвращает запись по ID."""
        try:
            with self.db.connect() as conn:
                row = conn.execute("SELECT * FROM bookings WHERE id = ?", (booking_id,)).fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"[BookingsRepository] get_booking_by_id failed for ID {booking_id}: {e}")
            return None

    def update_booking_status(self, booking_id: int, status: str, amount: Optional[float] = None) -> bool:
        """
        Обновляет статус записи. Если статус завершающий, а сумма не задана —
        автоматически оценивает стоимость процедуры по прайс-листу.
        """
        try:
            with self.db.connect() as conn:
                if amount is not None:
                    conn.execute("UPDATE bookings SET status = ?, amount = ? WHERE id = ?", (status, float(amount), booking_id))
                else:
                    row = conn.execute("SELECT service_name, amount FROM bookings WHERE id = ?", (booking_id,)).fetchone()
                    if row and (row["amount"] is None or float(row["amount"]) == 0.0) and str(status).lower() in ("completed", "confirmed", "оплачено", "проведено", "завершен"):
                        try:
                            from core.utils import estimate_service_price
                            auto_amount = estimate_service_price(row["service_name"] or "")
                        except Exception:
                            auto_amount = 0.0
                        if auto_amount > 0:
                            conn.execute("UPDATE bookings SET status = ?, amount = ? WHERE id = ?", (status, auto_amount, booking_id))
                        else:
                            conn.execute("UPDATE bookings SET status = ? WHERE id = ?", (status, booking_id))
                    else:
                        conn.execute("UPDATE bookings SET status = ? WHERE id = ?", (status, booking_id))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[BookingsRepository] update_booking_status failed: {e}")
            return False

    def update_booking_amount(self, booking_id: int, amount: float) -> bool:
        """Обновляет сумму бронирования."""
        try:
            with self.db.connect() as conn:
                conn.execute("UPDATE bookings SET amount = ? WHERE id = ?", (float(amount or 0.0), booking_id))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[BookingsRepository] update_booking_amount failed: {e}")
            return False

    def update_booking(
        self,
        booking_id: int,
        client_name: Optional[str] = None,
        client_phone: Optional[str] = None,
        service_name: Optional[str] = None,
        booking_date: Optional[str] = None,
        booking_time: Optional[str] = None,
        status: Optional[str] = None,
        notes: Optional[str] = None,
        amount: Optional[float] = None,
        source: Optional[str] = None
    ) -> bool:
        """Обновляет любые поля бронирования."""
        try:
            with self.db.connect() as conn:
                updates = []
                params = []
                if client_name is not None:
                    updates.append("client_name = ?")
                    params.append(client_name.strip())
                if client_phone is not None:
                    from core.phone_utils import normalize_phone
                    updates.append("client_phone = ?")
                    params.append(normalize_phone(client_phone))
                if service_name is not None:
                    updates.append("service_name = ?")
                    params.append(service_name.strip())
                if booking_date is not None:
                    updates.append("booking_date = ?")
                    params.append(booking_date.strip())
                if booking_time is not None:
                    updates.append("booking_time = ?")
                    params.append(booking_time.strip())
                if status is not None:
                    updates.append("status = ?")
                    params.append(status.strip())
                if notes is not None:
                    updates.append("notes = ?")
                    params.append(notes.strip())
                if amount is not None:
                    updates.append("amount = ?")
                    params.append(float(amount))
                if source is not None:
                    updates.append("source = ?")
                    params.append(source.strip())

                if booking_date is not None or booking_time is not None:
                    cur_row = conn.execute(
                        "SELECT booking_date, booking_time FROM bookings WHERE id = ?",
                        (booking_id,),
                    ).fetchone()
                    if cur_row:
                        new_d = booking_date.strip() if booking_date is not None else (cur_row["booking_date"] or "")
                        new_t = booking_time.strip() if booking_time is not None else (cur_row["booking_time"] or "")
                        if new_d != (cur_row["booking_date"] or "") or new_t != (cur_row["booking_time"] or ""):
                            updates.extend(["reminder_sent_24h = 0", "reminder_sent_2h = 0", "reminder_sent_noshow = 0"])

                if not updates:
                    return True

                params.append(booking_id)
                query = f"UPDATE bookings SET {', '.join(updates)} WHERE id = ?"
                conn.execute(query, params)
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[BookingsRepository] update_booking failed for ID {booking_id}: {e}")
            return False

    def mark_reminder_sent_24h(self, booking_id: int) -> bool:
        """Отмечает отправку 24-часового напоминания о записи."""
        try:
            with self.db.connect() as conn:
                conn.execute("UPDATE bookings SET reminder_sent_24h = 1 WHERE id = ?", (booking_id,))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[BookingsRepository] mark_reminder_sent_24h failed: {e}")
            return False

    def mark_reminder_sent_2h(self, booking_id: int) -> bool:
        """Отмечает отправку 2-часового напоминания о записи."""
        try:
            with self.db.connect() as conn:
                conn.execute("UPDATE bookings SET reminder_sent_2h = 1 WHERE id = ?", (booking_id,))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[BookingsRepository] mark_reminder_sent_2h failed: {e}")
            return False

    def mark_reminder_sent_noshow(self, booking_id: int) -> bool:
        """Отмечает отправку фоллоу-апа заботы при неявке (No-Show)."""
        try:
            with self.db.connect() as conn:
                conn.execute("UPDATE bookings SET reminder_sent_noshow = 1 WHERE id = ?", (booking_id,))
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[BookingsRepository] mark_reminder_sent_noshow failed: {e}")
            return False

    def mark_booking_reminder_sent(self, booking_id: int, reminder_type: str = "24h") -> bool:
        """Алиас для отметки отправленного напоминания о записи (24h, 2h или noshow)."""
        r_type = str(reminder_type).lower().strip()
        if r_type in ("2h", "2_hours", "2hours", "2 часа"):
            return self.mark_reminder_sent_2h(booking_id)
        elif r_type in ("noshow", "no_show", "no-show", "неявка", "пропуск"):
            return self.mark_reminder_sent_noshow(booking_id)
        return self.mark_reminder_sent_24h(booking_id)

    def _cleanup_journey_confirmations(self, conn, phone: str, tenant_id: Optional[int] = None) -> None:
        """Удаляет события BOOKING_CONFIRMED из journey_events, если у клиента не осталось активных записей."""
        if not phone:
            return
        from core.phone_utils import get_phone_variants
        variants = list(get_phone_variants(phone)) or [str(phone).strip()]
        placeholders = ",".join("?" for _ in variants)
        params: List[Any] = list(variants)
        tenant_clause = ""
        if tenant_id is not None:
            tenant_clause = " AND tenant_id = ?"
            params.append(tenant_id)

        remaining = conn.execute(
            f"SELECT COUNT(*) FROM bookings WHERE client_phone IN ({placeholders}){tenant_clause}",
            tuple(params)
        ).fetchone()[0]
        if remaining == 0:
            try:
                conn.execute(
                    f"DELETE FROM journey_events WHERE stage = 'BOOKING_CONFIRMED' AND client_phone IN ({placeholders}){tenant_clause}",
                    tuple(params)
                )
            except Exception as exc:
                # В минимальных тестовых БД таблица journey_events может отсутствовать
                logger.debug(f"[BookingsRepository] journey_events cleanup skipped: {exc}")

    def delete_booking(self, booking_id: int) -> bool:
        """Удаляет запись и синхронизирует воронку journey_events."""
        try:
            with self.db.connect() as conn:
                row = conn.execute(
                    "SELECT client_phone, tenant_id FROM bookings WHERE id = ?",
                    (booking_id,)
                ).fetchone()
                conn.execute("DELETE FROM bookings WHERE id = ?", (booking_id,))
                if row and row["client_phone"]:
                    self._cleanup_journey_confirmations(conn, row["client_phone"], row["tenant_id"])
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[BookingsRepository] delete_booking failed for ID {booking_id}: {e}")
            return False

    def delete_bookings_by_phone(self, phone: str) -> bool:
        """Удаляет все бронирования клиента по номеру телефона и синхронизирует воронку journey_events."""
        from core.phone_utils import get_phone_variants
        try:
            variants = list(get_phone_variants(phone))
            if not variants:
                variants = [str(phone).strip()]
            with self.db.connect() as conn:
                placeholders = ",".join("?" for _ in variants)
                conn.execute(f"DELETE FROM bookings WHERE client_phone IN ({placeholders})", tuple(variants))
                self._cleanup_journey_confirmations(conn, phone)
                conn.commit()
                return True
        except Exception as e:
            logger.error(f"[BookingsRepository] delete_bookings_by_phone failed for {phone}: {e}")
            return False


    def get_client_bookings(
        self,
        phone: Optional[str] = None,
        name: Optional[str] = None,
        tenant_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """Возвращает все записи конкретного клиента по телефону и/или имени."""
        from core.phone_utils import normalize_phone
        try:
            norm_p = normalize_phone(phone) if phone else ""
            p_core = norm_p[-10:] if len(norm_p) >= 10 else norm_p
            name_clean = (name or "").strip()

            if not p_core and not name_clean:
                return []

            with self.db.connect() as conn:
                clauses = []
                params = []
                if p_core:
                    clauses.append("client_phone LIKE ?")
                    params.append(f"%{p_core}%")
                elif name_clean and name_clean.lower() not in ("клиент", "пользователь", "оператор"):
                    clauses.append("client_name LIKE ?")
                    params.append(f"%{name_clean}%")

                where_sql = " AND ".join(clauses) if clauses else "1=1"
                if tenant_id is not None:
                    sql = f"SELECT * FROM bookings WHERE ({where_sql}) AND tenant_id = ? ORDER BY booking_date DESC, booking_time ASC, id DESC"
                    params.append(tenant_id)
                else:
                    sql = f"SELECT * FROM bookings WHERE ({where_sql}) ORDER BY booking_date DESC, booking_time ASC, id DESC"

                rows = conn.execute(sql, params).fetchall()
                return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"[BookingsRepository] get_client_bookings failed: {e}")
            return []

    def get_client_bookings_summary(
        self,
        phone: Optional[str] = None,
        name: Optional[str] = None,
        tenant_id: Optional[int] = None
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        Возвращает структурированную сводку записей клиента:
        - 'active': активные предстоящие записи (статусы 'new', 'confirmed', 'ожидает', 'подтверждена')
        - 'completed': завершенные/проведенные процедуры (статусы 'completed', 'проведено', 'выполнено')
        - 'cancelled': отмененные записи (статусы 'cancelled', 'отменено', 'отменен', 'отменена')
        """
        all_client_bookings = self.get_client_bookings(phone=phone, name=name, tenant_id=tenant_id)
        
        summary = {
            "active": [],
            "completed": [],
            "cancelled": []
        }
        
        for b in all_client_bookings:
            st = str(b.get("status", "")).strip().lower()
            if st in ("completed", "проведено", "выполнен", "выполнено", "завершен", "завершено", "оплачено"):
                summary["completed"].append(b)
            elif st in ("cancelled", "отменен", "отменено", "отменена"):
                summary["cancelled"].append(b)
            else:
                summary["active"].append(b)
                
        return summary


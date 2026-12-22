import json
import logging
import re
from datetime import datetime
from typing import Optional, List, Dict, Any
from core.db.base import DatabaseConnection
from core.phone_utils import normalize_phone, get_phone_variants

logger = logging.getLogger(__name__)


class OrdersRepository:
    """Репозиторий для управления заказами корзины и заявок."""

    def __init__(self, db: DatabaseConnection, clients_repo=None, bookings_repo=None, cosmetics_repo=None):
        self.db = db
        self.clients_repo = clients_repo
        self.bookings_repo = bookings_repo
        self.cosmetics_repo = cosmetics_repo

    def set_repositories(self, clients_repo, bookings_repo, cosmetics_repo):
        self.clients_repo = clients_repo
        self.bookings_repo = bookings_repo
        self.cosmetics_repo = cosmetics_repo

    def _get_default_cabinet_address(self) -> str:
        try:
            db_path = getattr(self.db, "db_path", "")
            if db_path:
                import os
                from core.tenant import resolve_business_type, get_tenant_cabinet_address
                base = os.path.basename(str(db_path)).replace(".db", "")
                b_type = resolve_business_type(business_type=base)
                cab = get_tenant_cabinet_address(b_type)
                if cab:
                    if cab.startswith("🏢"):
                        return cab
                    if cab == "Кабинет":
                        return "🏢 Кабинет"
                    return f"🏢 Кабинет: {cab}"
        except Exception as e:
            logger.debug(f"[OrdersRepository] Failed to get cabinet address: {e}")
        return "🏢 Кабинет"

    @classmethod
    def _format_address_candidate(cls, address: str, descr: str, service_name: str, default_cabinet_address: str = "") -> str:
        clean_addr = address
        if "Услуга:" in clean_addr:
            clean_addr = clean_addr.split("Услуга:")[0].strip()
        if "Время записи:" in clean_addr:
            clean_addr = clean_addr.split("Время записи:")[0].strip()
        clean_addr = clean_addr.strip(" |.")

        if not clean_addr and descr:
            m = re.search(r"(?:Адрес/Способ получения|Способ получения|Адрес доставки|Доставка):\s*([^|\n]+)", descr, flags=re.IGNORECASE)
            if m:
                clean_addr = m.group(1).split("|")[0].strip()
            elif any(w in descr.lower() for w in ("самовывоз", "в кабинете")):
                m2 = re.search(r"(?:🏢\s*)?([^\n|]*(?:самовывоз|в кабинете)[^\n|]*)", descr, flags=re.IGNORECASE)
                if m2:
                    clean_addr = m2.group(1).split("|")[0].strip()
            elif any(w in descr.lower() for w in ("доставк", "ул.", "пр.", "д.", "кв.", "пер.", "бул.")):
                m2 = re.search(r"(?:🚚\s*)?([^\n|]*(?:доставк|ул\.|пр\.|д\.|кв\.)[^\n|]*)", descr, flags=re.IGNORECASE)
                if m2:
                    clean_addr = m2.group(1).split("|")[0].strip()

        from core.utils import is_procedure_or_service
        is_proc = is_procedure_or_service(service_name or "")
        if not clean_addr:
            if is_proc:
                if default_cabinet_address:
                    return default_cabinet_address if default_cabinet_address.startswith("🏢") else f"🏢 {default_cabinet_address}"
                return "🏢 Кабинет"
            return ""

        clean_addr_pure = re.sub(r"^[🏢🚚\s]+", "", clean_addr).strip()
        if is_proc:
            if clean_addr.startswith("🚚") or any(w in clean_addr_pure.lower() for w in ("доставк", "ул.", "пер.", "кв.")):
                pass
            elif clean_addr.startswith("🏢"):
                return clean_addr
            elif default_cabinet_address:
                return default_cabinet_address if default_cabinet_address.startswith("🏢") else f"🏢 {default_cabinet_address}"
            elif clean_addr_pure:
                return f"🏢 {clean_addr_pure}" if not clean_addr_pure.startswith("Кабинет") else f"🏢 {clean_addr_pure}"
            else:
                return default_cabinet_address or "🏢 Кабинет"

        if clean_addr.startswith("🏢") or clean_addr.startswith("🚚"):
            return clean_addr
        if any(w in clean_addr_pure.lower() for w in ("кабинет", "в кабинете", "самовывоз")):
            return f"🏢 {clean_addr_pure}"
        if any(w in clean_addr_pure.lower() for w in ("доставк", "ул.", "пр.", "д.", "кв.", "пер.", "бул.")) or (re.search(r"\d+[-/]\d+", clean_addr_pure) and not re.search(r"^\d{1,2}[-:]\d{2}$", clean_addr_pure)):
            if "яндекс" in clean_addr_pure.lower():
                clean_addr_without_brackets = re.sub(r"^(?:🚚\s*)?(?:яндекс\s+доставка|доставка\s+яндекс|доставка)\s*[:\-]?\s*", "", clean_addr_pure, flags=re.IGNORECASE).strip()
                clean_addr_without_brackets = re.sub(r"\s*\([^)]*яндекс[^)]*\)", "", clean_addr_without_brackets, flags=re.IGNORECASE).strip()
                return f"🚚 Яндекс Доставка: {clean_addr_without_brackets}"
            elif "сдэк" in clean_addr_pure.lower() or "cdek" in clean_addr_pure.lower():
                clean_addr_without_brackets = re.sub(r"^(?:🚚\s*)?(?:сдэк|доставка\s+сдэк)\s*[:\-]?\s*", "", clean_addr_pure, flags=re.IGNORECASE).strip()
                clean_addr_without_brackets = re.sub(r"\s*\([^)]*(?:сдэк|cdek)[^)]*\)", "", clean_addr_without_brackets, flags=re.IGNORECASE).strip()
                return f"🚚 СДЭК: {clean_addr_without_brackets}"
            else:
                addr_prefix = "" if clean_addr_pure.lower().startswith("доставк") else "🚚 Доставка: "
                return f"{addr_prefix}{clean_addr_pure}"
        return clean_addr_pure

    @staticmethod
    def _extract_descr_subparts(descr: str, clean_addr: str, service_name: str) -> list[str]:
        clean_descr = descr
        clean_descr = re.sub(r"\(Время/Детали:[^)]*\)", "", clean_descr).strip()
        clean_descr = re.sub(r"Время/Детали:[^|.]*", "", clean_descr).strip()
        clean_descr = re.sub(r"Время записи:[^|.]*", "", clean_descr).strip()
        if clean_addr:
            clean_descr = re.sub(re.escape(clean_addr), "", clean_descr, flags=re.IGNORECASE)
            pure_addr = re.sub(r"^[🏢🚚\s]+", "", clean_addr).strip()
            if pure_addr:
                clean_descr = re.sub(re.escape(pure_addr), "", clean_descr, flags=re.IGNORECASE)
        clean_descr = re.sub(r"(?:Адрес/Способ получения|Способ получения|Адрес доставки|Доставка):\s*", "", clean_descr, flags=re.IGNORECASE)
        if service_name:
            clean_descr = re.sub(re.escape(service_name), "", clean_descr, flags=re.IGNORECASE)
        clean_descr = re.sub(r"(?:Товар|Услуга|Косметика|Выбранный курс):\s*", "", clean_descr, flags=re.IGNORECASE)
        if clean_addr:
            clean_descr = clean_descr.replace("🏢", "").replace("🚚", "")
        clean_descr = re.sub(r"^[ |.,;:\-]+", "", clean_descr)
        clean_descr = re.sub(r"[ |.,;:\-]+$", "", clean_descr).strip()
        if not clean_descr:
            return []

        sub_parts = [p.strip(" |.,;:-") for p in clean_descr.split("|") if p.strip(" |.,;:-")]
        seen_sub, unique_subs = set(), []
        for sp in sub_parts:
            sp_clean = re.sub(r"^[ |.,;:\-]+", "", sp)
            sp_clean = re.sub(r"[ |.,;:\-]+$", "", sp_clean).strip()
            if sp_clean and sp_clean.lower() not in seen_sub:
                seen_sub.add(sp_clean.lower())
                unique_subs.append(sp_clean)

        res = []
        for us in unique_subs:
            d_low = us.lower()
            a_low = clean_addr.lower()
            s_low = service_name.lower()
            if re.match(r"^(?:на|в|к|до)?\s*\d{1,2}(?::\d{2})?$", d_low, re.IGNORECASE):
                continue
            if re.match(r"^(?:на|в|к)?\s*(?:понедельник|вторник|сред[ау]|четверг|пятниц[ау]|суббот[ау]|воскресень[ея]|сегодня|завтра|\d{1,2}\s*(?:янв|фев|мар|апр|ма[яе]|июн|июл|авг|сен|окт|ноя|дек)[а-я]*)", d_low, re.IGNORECASE):
                continue
            if d_low in ("на", "в", "к", "до", "запись", "заявка", "услуга", "товар", "консультация"):
                continue
            if d_low != a_low and d_low != s_low and (not a_low or d_low not in a_low) and (not s_low or d_low not in s_low):
                res.append(us)
        return res

    @classmethod
    def format_booking_notes(cls, address: str = "", descr: str = "", service_name: str = "", default_cabinet_address: str = "") -> str:
        """Формирует читаемую, структурированную заметку без дубликатов."""
        address = (address or "").strip()
        descr = (descr or "").strip()
        service_name = (service_name or "").strip()

        formatted_addr = cls._format_address_candidate(address, descr, service_name, default_cabinet_address=default_cabinet_address)
        notes_parts = [formatted_addr] if formatted_addr else []

        sub_notes = cls._extract_descr_subparts(descr, formatted_addr, service_name)
        for sn in sub_notes:
            if sn not in notes_parts:
                notes_parts.append(sn)

        if not notes_parts:
            if formatted_addr and not re.match(r"^(?:на|в|к)?\s*\d+", formatted_addr, re.I):
                return formatted_addr
            return ""

        return " | ".join(notes_parts)

    @staticmethod
    def _resolve_service_name(order: dict) -> str:
        address = (order.get("address") or "").strip()
        descr = (order.get("descr") or "").strip()
        status_raw = order.get("status", "")
        raw_products = order.get("products") or []
        products = []
        if isinstance(raw_products, str):
            try:
                products = json.loads(raw_products)
            except Exception:
                products = [raw_products]
        elif isinstance(raw_products, list):
            products = raw_products

        raw_service = str(order.get("service") or "").strip()
        if raw_service and not raw_service.startswith("(") and not raw_service.startswith("Время/Детали:"):
            service_name = raw_service
        elif products:
            prod_names = []
            for p in products:
                if isinstance(p, dict):
                    p_name = p.get("name") or p.get("title") or p.get("product_name") or ""
                    if p_name:
                        prod_names.append(p_name)
                elif isinstance(p, str) and p.strip():
                    prod_names.append(p.strip())
            service_name = ", ".join(prod_names) if prod_names else ""
        else:
            service_name = ""

        if not service_name or service_name.startswith("(") or service_name.startswith("Время/Детали:"):
            if "Услуга:" in address:
                parts = address.split("Услуга:")
                service_name = parts[1].split("|")[0].strip() if len(parts) > 1 else ""
            elif "Пробный урок" in address or "пробный" in status_raw.lower():
                service_name = "Пробный урок"
            elif descr and "Выбранный курс:" in descr:
                service_name = descr.split("Выбранный курс:")[1].strip()
            elif descr and "Товар:" in descr:
                service_name = descr.split("Товар:")[1].split(".")[0].strip()
            elif descr and "Косметика:" in descr:
                service_name = descr.split("Косметика:")[1].split(".")[0].strip()
            elif descr and not descr.startswith("(") and not descr.startswith("Время/Детали:") and not descr.startswith("Новая запись"):
                service_name = descr.split(".")[0].strip()
            else:
                service_name = "Запись / Консультация"

        cleaned_srv = re.sub(r"^(?:заказ(?:\s+(?:крема|товара|косметики|продукции))?|покупка(?:\s+(?:крема|товара|косметики))?|оформление(?:\s+заказа)?)\s*[:\-]?\s*", "", service_name, flags=re.IGNORECASE).strip()
        return cleaned_srv if cleaned_srv else service_name

    @staticmethod
    def _resolve_booking_date_and_time(order: dict) -> tuple[str, str]:
        try:
            from core.utils import get_msk_now, resolve_date_from_trial_time, extract_normalized_time
            today_str = get_msk_now().strftime("%Y-%m-%d")
            parsed_date = (
                resolve_date_from_trial_time(order.get("booking_time") or "") or
                resolve_date_from_trial_time(order.get("address") or "") or
                resolve_date_from_trial_time(order.get("descr") or "")
            )
            extracted_time = (
                extract_normalized_time(order.get("booking_time") or "") or
                extract_normalized_time(order.get("descr") or "") or
                extract_normalized_time(order.get("address") or "")
            )
        except Exception:
            today_str = datetime.now().strftime("%Y-%m-%d")
            parsed_date = None
            extracted_time = None
        booking_date = parsed_date or today_str
        booking_time = extracted_time or "12:00"
        return booking_date, booking_time

    def _merge_existing_booking_notes(self, existing: dict, service_name: str, clean_addr: str) -> tuple[str, str]:
        existing_srv = str(existing["service_name"] or "").strip()
        existing_notes = str(existing["notes"] or "").strip()
        srv_low = service_name.lower()
        is_existing_proc = any(kw in existing_srv.lower() for kw in ("чистк", "пилинг", "карбокси", "консультац", "диагностик", "урок", "стрижк", "массаж", "прием"))
        # 'подбор домашнего ухода' / 'комплексный уход' — это услуга, а не баночка товара!
        is_care_service = any(kw in srv_low for kw in ("подбор домашнего ухода", "подбор ухода", "консультац", "диагностик", "комплексный уход", "уходовая процедур")) and "товар:" not in srv_low
        is_new_cosmetic = (not is_care_service) and any(
            kw in srv_low for kw in ("крем", "сыворотк", "лосьон", "флюид", "шампунь", "бальзам", "aiva", "celimax", "sesderma", "ute", "myrica", "virgin", "angio", "bioderma", "товар:")
        )
        
        if not (is_existing_proc and is_new_cosmetic):
            return service_name, clean_addr

        base_proc = existing_srv
        for sep in (" + Товар:", " + товар:", " + крем", " + сыворотк", " + косметика", " + уход", " + "):
            if sep in base_proc:
                base_proc = base_proc.split(sep)[0].strip()
        if not base_proc or not any(kw in base_proc.lower() for kw in ("чистк", "пилинг", "карбокси", "консультац", "диагностик", "урок", "стрижк", "массаж", "прием")):
            if " + " in service_name:
                cand_proc = service_name.split(" + ")[0].strip()
                if any(kw in cand_proc.lower() for kw in ("чистк", "пилинг", "карбокси", "консультац", "диагностик", "урок", "стрижк", "массаж", "прием")):
                    base_proc = cand_proc
        if not base_proc:
            base_proc = "Процедура"

        pure_product = service_name
        if " + Товар:" in pure_product:
            pure_product = pure_product.split(" + Товар:")[1].strip()
        elif " + товар:" in pure_product:
            pure_product = pure_product.split(" + товар:")[1].strip()
        elif " + " in pure_product:
            parts = pure_product.split(" + ")
            cosm_parts = [p.strip() for p in parts if any(kw in p.lower() for kw in ("крем", "сыворотк", "лосьон", "флюид", "шампунь", "бальзам", "маск", "aiva", "celimax", "sesderma", "ute", "myrica", "virgin"))]
            pure_product = cosm_parts[-1] if cosm_parts else parts[-1].strip()

        pure_product = re.sub(r"^(?:Товар|Услуга|Косметика|Выдача товара)\s*[:\-]?\s*", "", pure_product, flags=re.IGNORECASE).strip()
        if base_proc and base_proc.lower() in pure_product.lower():
            pure_product = re.sub(re.escape(base_proc), "", pure_product, flags=re.IGNORECASE).strip(" +:-")

        merged_service = f"{base_proc} + Товар: {pure_product}" if pure_product else base_proc
        base_address = self._get_default_cabinet_address()
        if "🏢" in existing_notes or "Кабинет" in existing_notes:
            addr_cand = existing_notes.split("|")[0].strip()
            if addr_cand:
                base_address = addr_cand
        elif clean_addr:
            base_address = clean_addr

        merged_notes = f"{base_address} | Выдача товара: {pure_product}" if pure_product else base_address
        return merged_service, merged_notes

    # Маркеры явного переноса записи (единственный случай, когда допустимо
    # переписать дату уже существующей брони клиента).
    _RESCHEDULE_MARKERS = (
        "перенос", "перенес", "перенести", "перезапис", "перенести запись",
        "reschedul", "reschedule",
    )

    @classmethod
    def _is_reschedule_order(cls, order: dict) -> bool:
        """Определяет, что заказ является ПЕРЕНОСОМ существующей записи, а не новой записью."""
        if order.get("is_reschedule") or order.get("reschedule") or order.get("rescheduled_from"):
            return True
        status_low = str(order.get("status") or "").lower()
        if any(m in status_low for m in ("reschedul", "перенос")):
            return True
        text = " ".join(
            str(order.get(key) or "") for key in ("descr", "notes", "address")
        ).lower()
        return any(marker in text for marker in cls._RESCHEDULE_MARKERS)

    @staticmethod
    def _normalize_service_key(value: str) -> str:
        """Нормализует название услуги для сравнения (без товаров, регистра и пунктуации)."""
        text = str(value or "").lower().replace("ё", "е")
        for sep in (" + товар:", " + крем", " + сыворотк", " + косметика", " + уход", " + маск"):
            if sep in text:
                text = text.split(sep)[0]
        text = re.sub(r"[^a-zа-я0-9 ]+", " ", text)
        return " ".join(text.split())

    @classmethod
    def _is_same_service(cls, existing_service: str, new_service: str) -> bool:
        """Сравнивает услуги: 'Чистка лица + крем' и 'Чистка лица' считаются одной процедурой."""
        base = cls._normalize_service_key(existing_service)
        candidate = cls._normalize_service_key(new_service)
        if not base or not candidate:
            return False
        return base == candidate or base in candidate or candidate in base

    def _sync_order_to_booking(self, order: dict, tenant_id: int = 1):
        """Автоматическая синхронизация заказа со списком бронирований/записей."""
        try:
            business_type = order.get("business_type", "direct")
            name = (order.get("name") or order.get("client_name") or "Клиент").strip()
            phone = (order.get("phone") or "").strip()
            if not phone:
                return

            client_id = None
            if self.clients_repo:
                client_id = self.clients_repo.add_client(name=name, phone=phone, source=f"bot_{business_type}", tenant_id=tenant_id)

            address = (order.get("address") or "").strip()
            descr = (order.get("descr") or "").strip()
            status_raw = order.get("status", "")
            service_name = self._resolve_service_name(order)
            booking_date, booking_time = self._resolve_booking_date_and_time(order)

            st_low = status_raw.lower()
            if any(s in st_low for s in ("cancelled", "отменен", "отменено", "отменена")):
                status = "cancelled"
            elif any(s in st_low for s in ("отправлено в crm", "урок создан", "подтверждена", "подтверждено", "confirmed")):
                status = "confirmed"
            else:
                status = "new"

            notes = self.format_booking_notes(address=address, descr=descr, service_name=service_name, default_cabinet_address=self._get_default_cabinet_address())
            norm_p = normalize_phone(phone)
            p_core = norm_p[-10:] if len(norm_p) >= 10 else norm_p

            order_amount = order.get("amount") or order.get("price") or 0.0
            if not order_amount:
                try:
                    from core.utils import estimate_service_price
                    from core.tenant import resolve_business_type
                    t_biz = order.get("business_type")
                    if not t_biz or t_biz == "direct":
                        db_path = getattr(self.db, "db_path", "")
                        if db_path:
                            import os
                            base_slug = os.path.basename(str(db_path)).replace(".db", "")
                            t_biz = resolve_business_type(business_type=base_slug)
                    order_amount = estimate_service_price(service_name, business_type=t_biz or "test")
                except Exception:
                    order_amount = 0.0
            order_amount = float(order_amount or 0.0)

            with self.db.connect() as conn:
                active_filter = "status NOT IN ('cancelled', 'completed', 'отменен', 'отменено', 'отменена', 'проведено', 'выполнен', 'выполнено')"
                owner_field = "client_phone LIKE ?" if p_core else "client_name LIKE ?"
                owner_value = f"%{p_core}%" if p_core else f"%{name}%"
                select_fields = "SELECT id, service_name, notes, amount, booking_date, booking_time, status FROM bookings"

                # 1. Та же дата — это уточнение/дополнение уже существующей записи (дедупликация).
                existing = conn.execute(
                    f"{select_fields} WHERE {owner_field} AND booking_date = ? AND {active_filter} ORDER BY id DESC",
                    (owner_value, booking_date)
                ).fetchone()

                if not existing:
                    # 2. Другая дата: перезаписывать существующую бронь можно ТОЛЬКО если это
                    # перенос (явный маркер) или та же самая процедура. Иначе это НОВАЯ
                    # независимая запись клиента — старая бронь должна остаться в расписании.
                    candidates = conn.execute(
                        f"{select_fields} WHERE {owner_field} AND {active_filter} ORDER BY booking_date ASC, id ASC",
                        (owner_value,)
                    ).fetchall()
                    if candidates:
                        same_service = next(
                            (c for c in candidates if self._is_same_service(c["service_name"], service_name)),
                            None
                        )
                        if same_service is not None:
                            existing = same_service
                        elif self._is_reschedule_order(order):
                            existing = candidates[0]

                if existing:
                    logger.info(
                        "[_sync_order_to_booking] booking #%s updated: (%s '%s') -> (%s %s '%s') phone=%s",
                        existing["id"],
                        existing["booking_date"],
                        existing["service_name"],
                        booking_date,
                        booking_time,
                        service_name,
                        phone,
                    )
                    final_srv, final_notes = self._merge_existing_booking_notes(existing, service_name, notes)
                    slot_moved = (
                        str(existing["booking_date"] or "").strip() != str(booking_date or "").strip()
                        or str(existing["booking_time"] or "").strip() != str(booking_time or "").strip()
                    )
                    if slot_moved:
                        conn.execute(
                            """
                            UPDATE bookings 
                            SET service_name = ?, booking_date = ?, booking_time = ?, status = ?, notes = ?, client_name = ?, client_phone = ?,
                                reminder_sent_24h = 0, reminder_sent_2h = 0, reminder_sent_noshow = 0,
                                amount = CASE WHEN (amount IS NULL OR amount = 0) AND ? > 0 THEN ? ELSE amount END
                            WHERE id = ?
                            """,
                            (final_srv, booking_date, booking_time, status, final_notes, name, phone, order_amount, order_amount, existing["id"])
                        )
                    else:
                        conn.execute(
                            """
                            UPDATE bookings 
                            SET service_name = ?, booking_date = ?, booking_time = ?, status = ?, notes = ?, client_name = ?, client_phone = ?,
                                amount = CASE WHEN (amount IS NULL OR amount = 0) AND ? > 0 THEN ? ELSE amount END
                            WHERE id = ?
                            """,
                            (final_srv, booking_date, booking_time, status, final_notes, name, phone, order_amount, order_amount, existing["id"])
                        )
                    conn.commit()
                else:
                    if self.bookings_repo:
                        self.bookings_repo.add_booking(
                            client_name=name, client_phone=phone, service_name=service_name,
                            booking_date=booking_date, booking_time=booking_time, client_id=client_id,
                            status=status, notes=notes, tenant_id=tenant_id, amount=order_amount
                        )
        except Exception as e:
            logger.error(f"[OrdersRepository] Error syncing order to booking: {e}")

    def _sync_order_to_cosmetic_purchase(self, order: dict, tenant_id: int = 1):
        """Автоматическая синхронизация заказа косметики с циклами напоминаний."""
        try:
            name = (order.get("name") or order.get("client_name") or "Клиент").strip()
            phone = (order.get("phone") or "").strip()
            if not phone:
                return

            products = order.get("products", [])
            descr = order.get("descr", "") or ""
            address = order.get("address", "") or ""

            detected_items = []
            if isinstance(products, list):
                for p in products:
                    if isinstance(p, dict):
                        p_name = p.get("name") or p.get("title") or p.get("product_name") or ""
                        if p_name:
                            detected_items.append(p_name)
                    elif isinstance(p, str) and p.strip():
                        detected_items.append(p.strip())

            # Маркеры чистых салонных процедур (не являются баночками домашнего ухода)
            service_only_markers = (
                "чистка", "консультация", "подбор ухода", "подбор домашнего ухода",
                "массаж", "депиляция", "шугаринг", "ботокс", "мезотерапия", "биоревитализация",
                "урок", "занятие", "курс", "прием", "запись", "первичный", "осмотр"
            )
            # Маркеры реальных домашних косметических продуктов
            genuine_cosmetic_markers = (
                "крем", "сыворотк", "лосьон", "флюид", "тоник", "шампунь", "бальзам", "маск",
                "aiva", "celimax", "sesderma", "ute", "myrica", "virgin hair", "angio", "dermatime", "atopalm", "гепарин", "spf"
            )

            # Если в products ничего нет, проверяем descr или service на наличие конкретных косметических средств
            if not detected_items:
                combined_text = f"{descr} {address} {order.get('service', '')}".lower()
                has_cosmetics = any(kw in combined_text for kw in genuine_cosmetic_markers)
                is_only_service = any(sm in combined_text for sm in service_only_markers) and not has_cosmetics
                if has_cosmetics and not is_only_service:
                    clean_descr = descr.split(".")[0].strip() if descr else ""
                    if any(kw in clean_descr.lower() for kw in genuine_cosmetic_markers):
                        detected_items.append(clean_descr)

            # Фильтрация и очистка: не записывать услуги ("Чистка лица") как баночки косметики
            final_cosmetic_items = []
            for item in detected_items:
                item_str = str(item).strip()
                item_low = item_str.lower()
                has_product = any(cm in item_low for cm in genuine_cosmetic_markers) or "товар:" in item_low
                is_service = any(sm in item_low for sm in service_only_markers) and not has_product
                if is_service:
                    continue

                if "товар:" in item_low:
                    parts = re.split(r"товар:\s*", item_str, flags=re.IGNORECASE)
                    if len(parts) > 1 and parts[1].strip():
                        item_str = parts[1].strip()

                clean_name = item_str.strip(" +:-|")
                if clean_name and clean_name not in final_cosmetic_items:
                    final_cosmetic_items.append(clean_name)

            if final_cosmetic_items and self.cosmetics_repo:
                today_str = datetime.now().strftime("%Y-%m-%d")
                for item in final_cosmetic_items:
                    prod_type = "hair" if any(w in item.lower() for w in ("шампун", "бальзам", "волос", "ute", "myrica")) else "cream"
                    self.cosmetics_repo.add_cosmetic_purchase(
                        client_name=name,
                        client_phone=phone,
                        product_name=item,
                        product_type=prod_type,
                        purchase_date=today_str,
                        lifecycle_days=45,
                        tenant_id=tenant_id
                    )
        except Exception as e:
            logger.error(f"[OrdersRepository] Error syncing order to cosmetic purchase: {e}")

    def add_or_update_order(self, order: dict, tenant_id: int = 1, session_order_id: Optional[int] = None) -> tuple[int, bool]:
        """
        Добавляет новый заказ или обновляет существующий заказ для текущей сессии диалога.
        Предотвращает создание дубликатов заявок при повторных/уточняющих репликах в рамках одного диалога.
        Возвращает (order_id, is_new).
        """
        phone = order.get("phone", "")
        norm_p = normalize_phone(phone) if phone else ""
        p_core = norm_p[-10:] if len(norm_p) >= 10 else norm_p
        
        name = (order.get("name") or order.get("client_name") or "").strip()
        new_products = order.get("products", [])
        if isinstance(new_products, str):
            new_products = [new_products]
        new_descr = order.get("descr", "") or ""
        new_address = order.get("address", "") or ""
        
        with self.db.connect() as conn:
            existing = None
            if session_order_id:
                existing = conn.execute(
                    """
                    SELECT id, name, phone, address, products_json, descr, status
                    FROM orders 
                    WHERE id = ? AND (tenant_id = ? OR tenant_id IS NULL)
                    """,
                    (session_order_id, tenant_id)
                ).fetchone()

            if not existing and p_core:
                candidate = conn.execute(
                    """
                    SELECT id, name, phone, address, products_json, descr, status
                    FROM orders
                    WHERE phone LIKE ?
                      AND (status IS NULL OR status = '' OR status NOT IN ('cancelled', 'completed', 'отменен', 'отменено', 'проведено'))
                      AND (tenant_id = ? OR tenant_id IS NULL)
                    ORDER BY id DESC LIMIT 1
                    """,
                    (f"%{p_core}%", tenant_id)
                ).fetchone()
                if candidate:
                    # Склеивать заявки можно только если это уточнение ТОЙ ЖЕ записи:
                    # совпадает дата визита или услуга. Иначе новая запись клиента
                    # (другая процедура / другая дата) должна стать отдельным заказом,
                    # а не перезаписывать историю предыдущей записи.
                    if self._is_reschedule_order(order):
                        existing = candidate
                    else:
                        new_date, _ = self._resolve_booking_date_and_time(order)
                        candidate_date, _ = self._resolve_booking_date_and_time({
                            "booking_time": "",
                            "descr": candidate["descr"] or "",
                            "address": candidate["address"] or "",
                        })
                        candidate_service = ""
                        try:
                            cand_products = json.loads(candidate["products_json"]) if candidate["products_json"] else []
                            if isinstance(cand_products, list) and cand_products:
                                first_prod = cand_products[0]
                                candidate_service = first_prod.get("name", "") if isinstance(first_prod, dict) else str(first_prod)
                        except Exception:
                            candidate_service = ""
                        new_service = order.get("service") or ""
                        if new_date == candidate_date or self._is_same_service(candidate_service, new_service):
                            existing = candidate

            if existing:
                order_id = existing["id"]
                # Объединяем продукты и описание, если пришли новые уточняющие данные
                old_prods = json.loads(existing["products_json"]) if existing["products_json"] else []
                merged_prods = list(old_prods) if isinstance(old_prods, list) else [str(old_prods)]
                for np in new_products:
                    if np and np not in merged_prods:
                        # Если новый продукт содержит более детальное описание, заменяем общее
                        replaced = False
                        for idx, op in enumerate(merged_prods):
                            if isinstance(op, str) and isinstance(np, str) and (op.lower() in np.lower() or np.lower() in op.lower()):
                                merged_prods[idx] = np if len(np) >= len(op) else op
                                replaced = True
                                break
                        if not replaced:
                            merged_prods.append(np)

                final_address = new_address or existing["address"]
                final_descr = new_descr or existing["descr"]
                
                conn.execute(
                    """
                    UPDATE orders
                    SET name = ?, phone = ?, address = ?, products_json = ?, descr = ?
                    WHERE id = ?
                    """,
                    (
                        name or existing["name"],
                        phone or existing["phone"],
                        final_address,
                        json.dumps(merged_prods, ensure_ascii=False),
                        final_descr,
                        order_id
                    )
                )
                conn.commit()
                self._sync_order_to_booking(order, tenant_id=tenant_id)
                self._sync_order_to_cosmetic_purchase(order, tenant_id=tenant_id)
                return order_id, False
            else:
                cursor = conn.execute(
                    """
                    INSERT INTO orders (business_type, name, phone, address, products_json, descr, status, tenant_id, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        order.get("business_type", ""),
                        order.get("name", ""),
                        order.get("phone", ""),
                        order.get("address", ""),
                        json.dumps(new_products, ensure_ascii=False),
                        order.get("descr", ""),
                        order.get("status", "new"),
                        tenant_id,
                        order.get("created_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    )
                )
                conn.commit()
                last_id = cursor.lastrowid
                self._sync_order_to_booking(order, tenant_id=tenant_id)
                self._sync_order_to_cosmetic_purchase(order, tenant_id=tenant_id)
                return last_id, True

    def add_order(self, order: dict, tenant_id: int = 1) -> int:
        """Добавляет заказ (или обновляет существующий активный для устранения дублей) и синхронизирует."""
        order_id, _ = self.add_or_update_order(order, tenant_id)
        return order_id

    def get_all_orders(self, tenant_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Возвращает все заказы."""
        try:
            with self.db.connect() as conn:
                if tenant_id is not None:
                    rows = conn.execute("SELECT * FROM orders WHERE tenant_id = ? ORDER BY id DESC", (tenant_id,)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
                orders = []
                for row in rows:
                    orders.append({
                        "id": row["id"],
                        "tenant_id": row["tenant_id"] if "tenant_id" in row.keys() else 1,
                        "business_type": row["business_type"],
                        "name": row["name"],
                        "phone": row["phone"],
                        "address": row["address"],
                        "products": json.loads(row["products_json"]) if row["products_json"] else [],
                        "descr": row["descr"],
                        "status": row["status"],
                        "amount": row["amount"] if "amount" in row.keys() else 0.0,
                        "source": row["source"] if "source" in row.keys() else "ai_assistant",
                        "created_at": row["created_at"] if "created_at" in row.keys() else None
                    })
                return orders
        except Exception as e:
            logger.error(f"[OrdersRepository] get_all_orders failed: {e}")
            return []

    def clear_orders(self):
        """Очищает таблицу заказов и сбрасывает счетчик ID."""
        with self.db.connect() as conn:
            conn.execute("DELETE FROM orders")
            conn.execute("INSERT OR REPLACE INTO sqlite_sequence (name, seq) VALUES ('orders', 1000)")
            conn.commit()

    def delete_order(self, order_id: int) -> bool:
        """Удаляет заказ по ID."""
        with self.db.connect() as conn:
            cur = conn.execute("DELETE FROM orders WHERE id = ?", (order_id,))
            conn.commit()
            return cur.rowcount > 0

    def delete_orders_by_phone(self, phone: str):
        """Удаляет все заказы клиента по номеру телефона."""
        variants = list(get_phone_variants(phone))
        if not variants:
            variants = [str(phone).strip()]
        with self.db.connect() as conn:
            placeholders = ",".join("?" for _ in variants)
            conn.execute(f"DELETE FROM orders WHERE phone IN ({placeholders})", tuple(variants))
            conn.commit()

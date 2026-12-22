import time
import threading
import logging
from datetime import datetime, timedelta

from alfacrm_api import get_lessons_for_date, _get_alfacrm_token
from core.config import (
    ALFACRM_HOSTNAME, ALFACRM_EMAIL, ALFACRM_API_KEY,
    ALFACRM_BRANCH_ID, MAX_CONCURRENT_LESSONS
)

logger = logging.getLogger("ai_admin")

_slots_cache = {}
_slots_fetching = False
_slots_fetch_lock = threading.Lock()
CACHE_TTL_SECONDS = 300  # 5 минут

# Расписание работы:
SLOTS_WEEKDAY = ["09:00", "10:00", "11:00", "12:00", "13:00", "14:00", "15:00", "16:00", "17:00", "18:00", "19:00"]
SLOTS_WEEKEND = ["10:00", "11:00", "12:00", "13:00", "14:00", "15:00", "16:00", "17:00", "18:00"]

def get_slots_for_date(date_str: str, business_type: str = "gladkaya") -> list[str]:
    """Возвращает список допустимых временных слотов для указанной даты (YYYY-MM-DD)"""
    try:
        dt = datetime.strptime(date_str, "%Y-%m-%d")
        if dt.weekday() < 5:  # Пн=0 … Пт=4
            return SLOTS_WEEKDAY
        else:                  # Сб=5, Вс=6
            return SLOTS_WEEKEND
    except Exception:
        return SLOTS_WEEKDAY


_CABINET_PROCEDURE_MARKERS = (
    "чистк", "пилинг", "карбокси", "консультац", "диагностик", "разбор",
    "урок", "занят", "стрижк", "окрашиван", "маникюр", "педикюр", "подолог",
    "массаж", "прием", "приём", "биоплазм", "мезо", "биоревитал", "увеличен",
    "губ", "ботокс", "диспорт", "липолитик", "эпиляц", "шугаринг", "бров",
    "ресниц", "уход", "процедур", "prx", "biorepeel", "биорепил", "джесснер",
)

_PURE_RETAIL_OR_DELIVERY_MARKERS = (
    "доставк", "сдэк", "cdek", "курьер", "крем", "сыворотк", "лосьон",
    "флюид", "тоник", "шампунь", "бальзам", "aiva", "celimax", "sesderma",
    "ute", "myrica", "virgin", "angiopharm", "bioderma", "m.aklive", "atopalm",
)


def _is_non_blocking_retail_delivery(booking: dict) -> bool:
    """
    Чистая курьерская доставка или покупка баночки косметики без процедуры в кабинете
    не занимает кресло мастера на 1 час и не должна блокировать слот для записи на процедуры.
    """
    srv_low = str(booking.get("service_name") or "").lower()
    notes_low = str(booking.get("notes") or "").lower()

    # Убираем общие слова 'домашний уход' / 'уходовая косметика', чтобы проверить наличие реальной процедуры
    srv_for_proc = srv_low.replace("косметика:", "").replace("товар:", "")
    # Если явно указан только крем/сыворотка/шампунь без кабинетной процедуры
    strict_proc_markers = tuple(m for m in _CABINET_PROCEDURE_MARKERS if m != "уход")
    has_strict_proc = any(m in srv_for_proc for m in strict_proc_markers) or (
        "уход" in srv_for_proc and any(w in srv_for_proc for w in ("подбор", "комплексн", "кабинетн", "лиц", "проблемн"))
        and not any(w in srv_for_proc for w in ("крем", "сыворотк", "шампунь", "бальзам", "тоник", "флюид"))
    )
    if has_strict_proc:
        return False

    if "🚚" in notes_low or any(m in f"{srv_low} {notes_low}" for m in _PURE_RETAIL_OR_DELIVERY_MARKERS):
        return True
    return False


def _time_to_minutes(hhmm: str) -> int | None:
    try:
        h, m = map(int, hhmm.split(":")[:2])
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h * 60 + m
    except Exception:
        pass
    return None


def _minutes_to_time(total_min: int) -> str:
    total_min = max(0, min(23 * 60 + 59, int(total_min)))
    return f"{total_min // 60:02d}:{total_min % 60:02d}"


def estimate_procedure_duration_minutes(service_name: str, store=None, business_type: str = "gladkaya") -> int:
    """
    Определяет длительность процедуры в минутах (по каталогу услуг CRM или безопасным эвристикам).
    По умолчанию стандартный слот — 60 минут.
    """
    if not service_name:
        return 60
    s_norm = str(service_name).lower().strip().replace("ё", "е")
    for sep in (" + товар:", " + крем", " + сыворотк", " + косметика"):
        if sep in s_norm:
            s_norm = s_norm.split(sep)[0].strip()

    if store is not None:
        try:
            services = []
            if hasattr(store, "services") and hasattr(store.services, "get_services"):
                services = store.services.get_services(business_type=business_type or "gladkaya", only_active=False) or []
            if not services and hasattr(store, "get_services"):
                services = store.get_services() or []
            for srv in services:
                srv_name = str(srv.get("name") or "").lower().strip().replace("ё", "е")
                if srv_name and (srv_name == s_norm or s_norm in srv_name or srv_name in s_norm):
                    dur = int(srv.get("duration_min") or 60)
                    if 15 <= dur <= 360:
                        return dur
        except Exception:
            pass

    if any(k in s_norm for k in ("кератин", "нанопластик", "airtouch", "сложное окрашиван")):
        return 180
    if "чистк" in s_norm and "пилинг" in s_norm:
        return 90
    if "комплексн" in s_norm and ("чистк" in s_norm or "уход" in s_norm):
        return 90
    return 60


def get_local_crm_slots(
    store,
    date_str: str,
    exclude_phone: str = None,
    exclude_name: str = None,
    requested_duration_min: int = 60,
    business_type: str = "gladkaya",
) -> tuple[list[str], list[str], list[dict]]:
    """
    Анализирует расписание в локальной базе данных SQLite (таблица bookings) на дату date_str.
    Учитывает длительность процедур (>60 мин) и нечасовые записи (например, 14:30).
    Возвращает (free_slots, busy_slots, active_bookings).
    """
    all_slots = get_slots_for_date(date_str, business_type=business_type)
    busy_slots = []
    active_bookings = []
    busy_intervals: list[tuple[int, int]] = []
    
    if not store:
        return all_slots, [], []

    excl_core = ""
    if exclude_phone:
        from core.phone_utils import normalize_phone
        norm_excl = normalize_phone(exclude_phone)
        excl_core = norm_excl[-10:] if len(norm_excl) >= 10 else norm_excl
    excl_name = (exclude_name or "").strip().lower()

    try:
        from core.phone_utils import normalize_phone
        all_bookings = store.get_all_bookings()
        for b in all_bookings:
            b_date = b.get("booking_date", "")
            if b_date != date_str:
                continue
                
            b_status = str(b.get("status", "")).strip().lower()
            if b_status in ("cancelled", "отменен", "отменено", "отменена", "no_show"):
                continue

            if _is_non_blocking_retail_delivery(b):
                continue

            if excl_core:
                b_phone = normalize_phone(b.get("client_phone", ""))
                b_core = b_phone[-10:] if len(b_phone) >= 10 else b_phone
                if b_core and b_core == excl_core:
                    continue
            if excl_name and len(excl_name) >= 3:
                b_cname = str(b.get("client_name", "")).strip().lower()
                if b_cname and (excl_name == b_cname or excl_name in b_cname or b_cname in excl_name):
                    continue
                
            b_time = str(b.get("booking_time", "")).strip()
            # Нормализация времени (например: '18:00', '18:00:00', '18.00', '18 00')
            time_match = re_search_time(b_time)
            if time_match:
                norm_time = time_match
                srv_title = b.get("service_name", "Процедура")
                dur_min = max(30, int(b.get("duration_min") or estimate_procedure_duration_minutes(srv_title, store=store, business_type=business_type)))
                start_min = _time_to_minutes(norm_time)
                end_min = (start_min + dur_min) if start_min is not None else None
                busy_slots.append(norm_time)
                if start_min is not None and end_min is not None:
                    busy_intervals.append((start_min, end_min))
                    for grid_slot in all_slots:
                        gs_min = _time_to_minutes(grid_slot)
                        if gs_min is not None and start_min < gs_min + 60 and gs_min < end_min:
                            busy_slots.append(grid_slot)
                active_bookings.append({
                    "id": b.get("id"),
                    "time": norm_time,
                    "end_time": _minutes_to_time(end_min) if end_min is not None else norm_time,
                    "duration_min": dur_min,
                    "client_name": b.get("client_name", "Клиент"),
                    "service_name": srv_title,
                    "status": b.get("status", "confirmed")
                })
    except Exception as e:
        logger.error(f"[SlotsService] Error querying local CRM bookings for {date_str}: {e}")

    # Дедупликация и сортировка с учётом длительности запрашиваемой услуги и публичных слотов YClients
    req_dur = max(30, int(requested_duration_min or 60))
    busy_set = set(busy_slots)

    from services.yclients_slots import fetch_yclients_bookable_times

    yclients_free = fetch_yclients_bookable_times(date_str, business_type=business_type)
    candidate_slots = yclients_free if yclients_free is not None else all_slots

    if yclients_free is not None:
        yc_set = set(yclients_free)
        for grid_slot in all_slots:
            if grid_slot not in yc_set:
                busy_set.add(grid_slot)

    free_slots = []
    for s in candidate_slots:
        if s in busy_set:
            continue
        s_min = _time_to_minutes(s)
        if s_min is not None:
            s_end = s_min + req_dur
            if any(b_start < s_end and s_min < b_end for b_start, b_end in busy_intervals):
                continue
        free_slots.append(s)
    sorted_busy = sorted(list(busy_set))

    # КРИТИЧЕСКИ ВАЖНО: Фильтрация слотов в прошлом
    try:
        from core.utils import get_msk_now
        now_msk = get_msk_now()
        today_str = now_msk.strftime("%Y-%m-%d")
        if date_str < today_str:
            # Для прошедших дат свободных окон нет
            free_slots = []
        elif date_str == today_str:
            # Для сегодняшней даты исключаем слоты, которые уже начались или вот-вот начнутся (буфер 30 мин)
            min_available_time = (now_msk + timedelta(minutes=30)).strftime("%H:%M")
            free_slots = [s for s in free_slots if s >= min_available_time]
    except Exception as fe:
        logger.error(f"[SlotsService] Error filtering past slots for {date_str}: {fe}")

    return free_slots, sorted_busy, active_bookings


def re_search_time(time_str: str) -> str | None:
    """Извлекает и нормализует время в формат HH:MM."""
    if not time_str:
        return None
    from core.utils import extract_normalized_time
    return extract_normalized_time(str(time_str))


def get_busy_and_free_slots(lessons: list, date_str: str = "") -> list[str]:
    """Анализирует список занятий из AlfaCRM за день и возвращает список свободных слотов."""
    slots = get_slots_for_date(date_str) if date_str else SLOTS_WEEKDAY
    free_slots = []
    for slot in slots:
        slot_start = slot
        try:
            h, m = map(int, slot.split(":"))
            slot_end = f"{h+1:02d}:{m:02d}"
        except Exception:
            slot_end = slot
            
        count = 0
        for lesson in lessons:
            time_from_raw = lesson.get("time_from", "")
            time_to_raw = lesson.get("time_to", "")
            if not time_from_raw or not time_to_raw:
                continue
                
            t_from = ":".join(time_from_raw.split()[-1].split(":")[:2])
            t_to = ":".join(time_to_raw.split()[-1].split(":")[:2])
            
            if t_from < slot_end and slot_start < t_to:
                count += 1
                
        if count < MAX_CONCURRENT_LESSONS:
            free_slots.append(slot)
            
    # Фильтрация слотов в прошлом
    if date_str:
        try:
            from core.utils import get_msk_now
            now_msk = get_msk_now()
            today_str = now_msk.strftime("%Y-%m-%d")
            if date_str < today_str:
                return []
            elif date_str == today_str:
                min_available_time = (now_msk + timedelta(minutes=30)).strftime("%H:%M")
                free_slots = [s for s in free_slots if s >= min_available_time]
        except Exception as fe:
            logger.error(f"[SlotsService] Error filtering past slots for AlfaCRM: {fe}")

    return free_slots


def get_slots_for_business(business_type: str, date_str: str, store = None, exclude_phone: str = None) -> tuple[list[str], list[str]]:
    """
    Получает свободные и занятые слоты из локальной базы SQLite (bookings) активного кабинета.
    Возвращает (free_slots, busy_slots).
    """
    biz = (business_type or "gladkaya").lower().strip()
    if not store:
        from database import get_store
        store = get_store(biz)
    free_slots, busy_slots, _ = get_local_crm_slots(store, date_str, exclude_phone=exclude_phone, business_type=biz)
    return free_slots, busy_slots


def start_background_slots_fetch(dates: list[str]):
    """Запускает фоновый поток для обновления кэша слотов AlfaCRM"""
    global _slots_fetching
    with _slots_fetch_lock:
        if _slots_fetching:
            return
        _slots_fetching = True
        
    def worker():
        global _slots_fetching
        try:
            logger.info(f"Фоновый поток: Начало обновления слотов для дат {dates}")
            _get_alfacrm_token(ALFACRM_HOSTNAME, ALFACRM_EMAIL, ALFACRM_API_KEY)
            
            for d in dates:
                try:
                    lessons = get_lessons_for_date(
                        hostname=ALFACRM_HOSTNAME,
                        email=ALFACRM_EMAIL,
                        api_key=ALFACRM_API_KEY,
                        branch_id=ALFACRM_BRANCH_ID,
                        date_str=d
                    )
                    slots = get_busy_and_free_slots(lessons, d)
                    _slots_cache[d] = (time.time(), slots)
                    logger.info(f"Фоновый поток: Успешно обновлены слоты для {d}: {slots}")
                except Exception as ex:
                    logger.error(f"Фоновый поток: Ошибка обновления слотов для {d}: {ex}")
        finally:
            with _slots_fetch_lock:
                _slots_fetching = False
                
    t = threading.Thread(target=worker, daemon=True)
    t.start()


def get_free_slots_cached(date_str: str) -> list[str]:
    """Возвращает список свободных слотов для даты YYYY-MM-DD из кэша."""
    now = time.time()
    if date_str in _slots_cache:
        cached_time, slots = _slots_cache[date_str]
        if now - cached_time < CACHE_TTL_SECONDS:
            return slots
        else:
            start_background_slots_fetch([date_str])
            return slots
    else:
        start_background_slots_fetch([date_str])
        return []


def get_multiple_free_slots(dates: list[str], business_type: str = "gladkaya", store = None) -> dict[str, list[str]]:
    """Получает свободные слоты для нескольких дат мгновенно."""
    biz = (business_type or "gladkaya").lower().strip()
    if not store:
        from database import get_store
        store = get_store(biz)
    results = {}
    for d in dates:
        free_slots, _, _ = get_local_crm_slots(store, d, business_type=biz)
        results[d] = free_slots
    return results


def get_upcoming_saturday_str(today_dt) -> str:
    """Возвращает строку даты YYYY-MM-DD для ближайшей субботы."""
    days_ahead = 5 - today_dt.weekday()
    if days_ahead < 0:
        days_ahead += 7
    return (today_dt + timedelta(days=days_ahead)).strftime("%Y-%m-%d")

# -*- coding: utf-8 -*-
"""Парсинг русских дат и времени, валидация горизонта записи и защита от прошедших дат."""

import logging
import re
import sys
from datetime import datetime, timedelta

try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

logger = logging.getLogger("ai_admin")
MSK_TZ = ZoneInfo("Europe/Moscow")


def _now_msk() -> datetime:
    cu = sys.modules.get("core.utils")
    if cu is not None and hasattr(cu, "get_msk_now"):
        return cu.get_msk_now()
    return datetime.now(MSK_TZ).replace(tzinfo=None)


_MONTHS_PREFIX_MAP = {
    "янв": 1, "фев": 2, "мар": 3, "апр": 4, "май": 5, "мая": 5, "мае": 5,
    "июн": 6, "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12,
}

_WEEKDAY_MAP = {
    "понедельник": 0, "понедельника": 0, "понедельнику": 0, "понедельником": 0, "понедельнике": 0,
    "вторник": 1, "вторника": 1, "вторнику": 1, "вторником": 1, "вторнике": 1,
    "среда": 2, "среды": 2, "среду": 2, "средой": 2, "средою": 2, "среде": 2,
    "четверг": 3, "четверга": 3, "четвергу": 3, "четвергом": 3, "четверге": 3,
    "пятница": 4, "пятницы": 4, "пятницу": 4, "пятницей": 4, "пятницею": 4, "пятнице": 4,
    "суббота": 5, "субботы": 5, "субботу": 5, "субботой": 5, "субботою": 5, "субботе": 5, "суббоы": 5,
    "воскресенье": 6, "воскресенья": 6, "воскресенью": 6, "воскресеньем": 6, "воскресении": 6,
    "воскресение": 6, "воскресения": 6, "воскресению": 6,
}

_SHORT_WEEKDAY_MAP = {"пн": 0, "вт": 1, "ср": 2, "чт": 3, "пт": 4, "сб": 5, "вс": 6}


def _infer_date_with_year_rollover(month: int, day: int, today):
    """Определяет календарную дату для (month, day) без явно указанного года."""
    try:
        dt_curr = datetime(today.year, month, day).date()
    except ValueError:
        try:
            return datetime(today.year + 1, month, day).date()
        except ValueError:
            return None

    if dt_curr < today and (today - dt_curr).days > 180:
        try:
            return datetime(today.year + 1, month, day).date()
        except ValueError:
            return dt_curr
    return dt_curr


def extract_normalized_time(text: str) -> str | None:
    """Надёжно извлекает время визита и нормализует его в формат HH:MM."""
    if not text:
        return None

    s = re.sub(r"\[клиент прислал фото.*?\]", " ", str(text), flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r"\b\d{4}-\d{2}-\d{2}\b", " ", s)
    s = re.sub(r"\b\d{1,2}[\.\/]\d{1,2}[\.\/](?:20)?\d{2}\b", " ", s)
    s = re.sub(r"\b(0?[1-9]|[12]\d|3[01])\/(0?[1-9]|1[0-2])\b", " ", s)
    s = re.sub(
        r"\b\d{1,2}\s*(?:янв|фев|мар|апр|май|мая|мае|июн|июл|авг|сен|окт|ноя|дек)[а-яё]*\b",
        " ",
        s,
        flags=re.IGNORECASE,
    )

    m_colon = re.search(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)", s)
    if m_colon:
        return f"{int(m_colon.group(1)):02d}:{int(m_colon.group(2)):02d}"

    unit_tail = r"(?!\s*(?:мин\w*|сек\w*|дн\w*|ден\w*|лет\b|год\w*|недел\w*|мес\w*|тыс\w*|руб\w*|₽|мл\b|мг\b|гр\b|г\b|кг\b|шт\w*|%))"
    for m_sep in re.finditer(
        r"(?<![\d\.])([01]?\d|2[0-3])([\.\-])([0-5]\d)(?![\d\.%a-zа-яё])" + unit_tail,
        s,
        flags=re.IGNORECASE,
    ):
        h = int(m_sep.group(1))
        sep = m_sep.group(2)
        mins = int(m_sep.group(3))
        prefix = s[:m_sep.start()].lower()
        has_time_prep = bool(re.search(r"(?:^|\s)(?:в|во|на|к|ко|около|после|до|время)\s*$", prefix))
        if sep == "-":
            if mins in (0, 15, 20, 30, 40, 45) or has_time_prep:
                return f"{h:02d}:{mins:02d}"
        else:
            if mins == 0 or mins > 12:
                return f"{h:02d}:{mins:02d}"

    m_space = re.search(
        r"(?:(?:\b(?:в|во|на|к|ко|около)\s+)([01]?\d|2[0-3])\s+(00|15|20|30|40|45)\b|\b([01]?\d|2[0-3])\s+(00)\b)",
        s,
        flags=re.IGNORECASE,
    )
    if m_space:
        h = int(m_space.group(1) or m_space.group(3))
        mins = int(m_space.group(2) or m_space.group(4))
        return f"{h:02d}:{mins:02d}"

    non_time_noun = (
        r"(?![\.\d/:])"
        r"(?!\s*(?:числ\w*|человек\w*|день|дня|дней|недел\w*|месяц\w*|раз\w*|процедур\w*|"
        r"минут\w*|мин\b|сек\w*|лет\b|год\w*|шт\w*|мл\b|мг\b|гр\b|г\b|кг\b|руб\w*|₽|%|"
        r"зон\w*|част\w*|этап\w*|сеанс\w*|курс\w*|урок\w*|занят\w*|"
        r"янв|фев|мар|апр|ма[йяе]|июн|июл|авг|сен|окт|ноя|дек))"
    )
    for m_hour in re.finditer(
        r"\b(в|во|на|к|ко)\s+([01]?\d|2[0-3])(\s*(?:час\w*|ч\.?|утра|дня|вечера))?\b" + non_time_noun,
        s,
        flags=re.IGNORECASE,
    ):
        prep = m_hour.group(1).lower()
        h = int(m_hour.group(2))
        has_explicit_unit = bool(m_hour.group(3))
        if has_explicit_unit or prep in ("в", "во", "к", "ко") and 7 <= h <= 23 or (8 <= h <= 22):
            return f"{h:02d}:00"

    return None


def _weekday_to_iso(target_weekday: int, now: datetime, checked_date: str = None, raw_label: str = "") -> str:
    days_ru = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
    if checked_date:
        try:
            cd = datetime.strptime(checked_date, "%Y-%m-%d")
            if cd.weekday() == target_weekday:
                logger.info(f"resolve_date: checked_date {checked_date} соответствует дню недели '{raw_label}' — OK")
                return checked_date
            logger.warning(
                f"resolve_date: checked_date {checked_date} ({days_ru[cd.weekday()]}) "
                f"НЕ соответствует дню из trial_time '{raw_label}' (ожидался {days_ru[target_weekday]}). "
                "Пересчитываем дату."
            )
        except Exception as e:
            logger.debug(f"resolve_date: не удалось проверить соответствие checked_date '{checked_date}': {e}")

    days_ahead = (target_weekday - now.weekday()) % 7
    if days_ahead == 0:
        days_ahead = 7
    target_date = now + timedelta(days=days_ahead)
    result = target_date.strftime("%Y-%m-%d")
    logger.info(f"resolve_date: пересчитана дата {result} ({days_ru[target_weekday]}) для trial_time='{raw_label}'")
    return result


def resolve_date_from_trial_time(trial_time: str, checked_date: str = None) -> str | None:
    if not trial_time:
        return checked_date

    trial_lower = str(trial_time).lower().strip()
    trial_lower = re.sub(r"\[клиент прислал фото.*?\]", " ", trial_lower, flags=re.DOTALL).strip()
    if not trial_lower:
        return checked_date

    m_iso = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", trial_lower)
    if m_iso:
        return m_iso.group(1)

    now = _now_msk()
    today = now.date()

    for m_dot in re.finditer(
        r"(?<![\d\w])(0?[1-9]|[12]\d|3[01])([\.\/])(0?[1-9]|1[0-2])(?:[\.\/]((?:20)?\d{2}))?(?![\d%млгрктыс])\b",
        trial_lower,
    ):
        day = int(m_dot.group(1))
        sep = m_dot.group(2)
        month = int(m_dot.group(3))
        raw_year = m_dot.group(4)
        prefix = trial_lower[:m_dot.start()]
        if sep == "." and not raw_year and re.search(r"(?:^|\s)(?:в|во|к|ко)\s*$", prefix):
            continue
        if raw_year:
            year = int(raw_year) if len(raw_year) == 4 else int(f"20{raw_year}")
            try:
                return datetime(year, month, day).strftime("%Y-%m-%d")
            except ValueError:
                continue
        else:
            inferred = _infer_date_with_year_rollover(month, day, today)
            if inferred:
                return inferred.strftime("%Y-%m-%d")

    for m_month in re.finditer(
        r"(?<!\d)(\d{1,2})\s*(янв[а-яё]*|фев[а-яё]*|мар[а-яё]*|апр[а-яё]*|ма[йяе][а-яё]*|"
        r"июн[а-яё]*|июл[а-яё]*|авг[а-яё]*|сен[а-яё]*|окт[а-яё]*|ноя[а-яё]*|дек[а-яё]*)\b"
        r"(?:\s*(20\d{2}))?",
        trial_lower,
    ):
        day = int(m_month.group(1))
        month_prefix = m_month.group(2)[:3]
        explicit_year = m_month.group(3)
        month = _MONTHS_PREFIX_MAP.get(month_prefix)
        if month and 1 <= day <= 31:
            if explicit_year:
                try:
                    return datetime(int(explicit_year), month, day).strftime("%Y-%m-%d")
                except ValueError:
                    continue
            inferred = _infer_date_with_year_rollover(month, day, today)
            if inferred:
                return inferred.strftime("%Y-%m-%d")

    m_dom = re.search(
        r"\b(?:на\s+)?(0?[1-9]|[12]\d|3[01])\s*(?:-\s*(?:е|ое|го)\b(?:\s*числ\w*)?|го\s+числ\w*|\s+числ[аоуе]\b)",
        trial_lower,
    )
    if m_dom:
        day = int(m_dom.group(1))
        if day >= today.day:
            try:
                return datetime(today.year, today.month, day).strftime("%Y-%m-%d")
            except ValueError:
                pass
        next_m = 1 if today.month == 12 else today.month + 1
        next_y = today.year + 1 if today.month == 12 else today.year
        try:
            return datetime(next_y, next_m, day).strftime("%Y-%m-%d")
        except ValueError:
            pass

    if re.search(r"\bпослезавтра\b", trial_lower) and not re.search(r"\bне\s+послезавтра\b", trial_lower):
        return (now + timedelta(days=2)).strftime("%Y-%m-%d")

    if re.search(r"\bчерез\s+недел[юи]\b", trial_lower):
        return (now + timedelta(days=7)).strftime("%Y-%m-%d")

    m_in_days = re.search(r"\bчерез\s+(\d{1,2}|пару|два|две|три|четыре|пять)\s*(?:день|дня|дней|сут\w*)\b", trial_lower)
    if m_in_days:
        raw_num = m_in_days.group(1)
        word_nums = {"пару": 2, "два": 2, "две": 2, "три": 3, "четыре": 4, "пять": 5}
        offset = word_nums.get(raw_num) if raw_num in word_nums else int(raw_num)
        return (now + timedelta(days=offset)).strftime("%Y-%m-%d")

    has_tomorrow = bool(re.search(r"\bзавтра\b", trial_lower))
    negated_tomorrow = bool(re.search(r"(?:\bне\s+завтра\b|\bзавтра\s+не\b|\bвместо\s+завтра\b|\bс\s+завтра\b)", trial_lower))
    has_today = bool(re.search(r"\bсегодня\b", trial_lower))
    negated_today = bool(re.search(r"(?:\bне\s+сегодня\b|\bсегодня\s+не\b|\bвместо\s+сегодня\b)", trial_lower))

    if has_tomorrow and not negated_tomorrow:
        return (now + timedelta(days=1)).strftime("%Y-%m-%d")
    if has_today and not negated_today:
        return now.strftime("%Y-%m-%d")

    wd_words_pattern = "|".join(sorted(_WEEKDAY_MAP.keys(), key=len, reverse=True))
    wd_matches = []
    for m_wd in re.finditer(rf"\b({wd_words_pattern})\b", trial_lower):
        wd_val = _WEEKDAY_MAP[m_wd.group(1)]
        before = trial_lower[max(0, m_wd.start() - 35):m_wd.start()]
        is_source_or_neg = bool(
            re.search(
                r"(?:\bс|\bсо|\bвместо|\bкроме|\bне|\bне\s+в|\bне\s+во|\bне\s+на|"
                r"записан\w*\s+(?:в\s+|во\s+|на\s+)?|была?\s+запись\s+на)\s*$",
                before,
            )
        )
        wd_matches.append((wd_val, is_source_or_neg))

    for m_swd in re.finditer(r"\b(пн|вт|ср|чт|пт|сб|вс)\b", trial_lower):
        wd_val = _SHORT_WEEKDAY_MAP[m_swd.group(1)]
        before = trial_lower[max(0, m_swd.start() - 25):m_swd.start()]
        is_source_or_neg = bool(re.search(r"(?:\bс|\bсо|\bвместо|\bкроме|\bне|\bне\s+в|\bне\s+на)\s*$", before))
        wd_matches.append((wd_val, is_source_or_neg))

    target_weekday = None
    if wd_matches:
        non_source = [wd for wd, is_src in wd_matches if not is_src]
        target_weekday = non_source[-1] if non_source else wd_matches[-1][0]
    elif re.search(r"\bвыходн(?:ые|ых|ой|ом)\b", trial_lower):
        target_weekday = 5

    if target_weekday is not None:
        return _weekday_to_iso(target_weekday, now, checked_date=checked_date, raw_label=trial_time)

    return checked_date


def extract_all_dates_from_text(text: str) -> list[str]:
    """Извлекает все упомянутые даты и дни недели из сообщения."""
    if not text:
        return []

    text_lower = re.sub(r"\[клиент прислал фото.*?\]", " ", str(text).lower(), flags=re.DOTALL)
    now = _now_msk()
    today = now.date()
    found: list[str] = []

    def _add(d_str: str | None):
        if d_str and d_str not in found:
            found.append(d_str)

    for m_iso in re.finditer(r"\b(\d{4}-\d{2}-\d{2})\b", text_lower):
        _add(m_iso.group(1))

    for m_dot in re.finditer(
        r"(?<![\d\w])(0?[1-9]|[12]\d|3[01])[\.\/](0?[1-9]|1[0-2])(?:[\.\/]((?:20)?\d{2}))?(?![\d%млгрктыс])\b",
        text_lower,
    ):
        day, month, raw_year = int(m_dot.group(1)), int(m_dot.group(2)), m_dot.group(3)
        if raw_year:
            year = int(raw_year) if len(raw_year) == 4 else int(f"20{raw_year}")
            try:
                _add(datetime(year, month, day).strftime("%Y-%m-%d"))
            except ValueError:
                pass
        else:
            inferred = _infer_date_with_year_rollover(month, day, today)
            if inferred:
                _add(inferred.strftime("%Y-%m-%d"))

    for m_month in re.finditer(
        r"(?<!\d)(\d{1,2})\s*(янв[а-яё]*|фев[а-яё]*|мар[а-яё]*|апр[а-яё]*|ма[йяе][а-яё]*|"
        r"июн[а-яё]*|июл[а-яё]*|авг[а-яё]*|сен[а-яё]*|окт[а-яё]*|ноя[а-яё]*|дек[а-яё]*)\b",
        text_lower,
    ):
        day = int(m_month.group(1))
        month = _MONTHS_PREFIX_MAP.get(m_month.group(2)[:3])
        if month and 1 <= day <= 31:
            inferred = _infer_date_with_year_rollover(month, day, today)
            if inferred:
                _add(inferred.strftime("%Y-%m-%d"))

    primary = resolve_date_from_trial_time(text)
    _add(primary)

    wd_words_pattern = "|".join(sorted(_WEEKDAY_MAP.keys(), key=len, reverse=True))
    for m_wd in re.finditer(rf"\b({wd_words_pattern})\b", text_lower):
        _add(_weekday_to_iso(_WEEKDAY_MAP[m_wd.group(1)], now, raw_label=m_wd.group(1)))
    for m_swd in re.finditer(r"\b(пн|вт|ср|чт|пт|сб|вс)\b", text_lower):
        _add(_weekday_to_iso(_SHORT_WEEKDAY_MAP[m_swd.group(1)], now, raw_label=m_swd.group(1)))

    return found


def get_booking_horizon_info(business_type: str = "gladkaya") -> tuple[int, str]:
    """Извлекает горизонт записи из активных регламентов в CRM."""
    try:
        from core.db import get_store

        store = get_store(business_type)
        rules = store.regulations.list_regulations(business_type, active_only=True)
        for r in rules:
            text = f"{r.get('title', '')} {r.get('rule_text', '')}".lower()
            if "горизонт" in text or "запис" in text:
                m_months = re.search(r"(\d+)\s*(?:месяц|мес)", text)
                if m_months:
                    months = int(m_months.group(1))
                    return months * 30, f"{months} мес."
                m_weeks = re.search(r"(?:(\d+)\s*[–\-]\s*)?(\d+)\s*(?:недел)", text)
                if m_weeks:
                    weeks = int(m_weeks.group(2))
                    return weeks * 7, f"{m_weeks.group(0)}"
                m_days = re.search(r"(\d+)\s*(?:дней|дня|день)", text)
                if m_days:
                    days = int(m_days.group(1))
                    return days, f"{days} дн."
    except Exception as e:
        logger.debug(f"[Utils] Error reading booking horizon: {e}")
    return 180, "6 месяцев"


def validate_booking_date_range(
    trial_time: str,
    max_days_ahead: int | None = None,
    business_type: str = "gladkaya",
) -> tuple[bool, str, str | None]:
    """Проверяет, что дата/время записи не в прошлом и не за горизонтом записи."""
    if not trial_time:
        return True, "OK", None

    resolved_date = resolve_date_from_trial_time(trial_time)
    if not resolved_date:
        return True, "OK", None

    try:
        dt = datetime.strptime(resolved_date, "%Y-%m-%d").date()
        now_msk = _now_msk()
        today = now_msk.date()

        if max_days_ahead is None:
            max_days_ahead, horizon_desc = get_booking_horizon_info(business_type)
        else:
            horizon_desc = f"{max_days_ahead} дней"

        months_ru = {
            1: "января", 2: "февраля", 3: "марта", 4: "апреля", 5: "мая", 6: "июня",
            7: "июля", 8: "августа", 9: "сентября", 10: "октября", 11: "ноября", 12: "декабря",
        }

        if dt < today:
            passed_str = f"{dt.day} {months_ru.get(dt.month, '')}"
            today_str = f"{today.day} {months_ru.get(today.month, '')}"
            return (
                False,
                f"Указанная дата ({passed_str}) уже прошла (сегодня {today_str}). Запись на прошедшие даты невозможна.",
                resolved_date,
            )

        if dt == today:
            req_time = extract_normalized_time(str(trial_time))
            if req_time:
                now_time = now_msk.strftime("%H:%M")
                if req_time <= now_time:
                    today_str = f"{today.day} {months_ru.get(today.month, '')}"
                    return (
                        False,
                        f"Указанное время ({req_time}) на сегодня ({today_str}) уже прошло (сейчас {now_time} МСК). Запись на прошедшее время невозможна.",
                        resolved_date,
                    )

        if dt > today + timedelta(days=max_days_ahead):
            return (
                False,
                f"Указанная дата ({resolved_date}) находится слишком далеко в будущем (горизонт записи — {horizon_desc}). Запись на год вперед не ведется, запись открыта только на ближайшие даты.",
                resolved_date,
            )

        return True, "OK", resolved_date
    except Exception as e:
        logger.error(f"validate_booking_date_range error: {e}")
        return True, "OK", resolved_date


def detect_past_or_invalid_date_in_text(
    text: str,
    max_days_ahead: int | None = None,
    business_type: str = "gladkaya",
) -> tuple[bool, str | None, str | None]:
    """Сканирует текст на прошедшие или слишком далёкие даты."""
    if not text:
        return False, None, None

    text_lower = text.lower()
    clean_text = re.sub(r"\[клиент прислал фото.*?\]", "", text_lower, flags=re.DOTALL).strip()
    if not clean_text:
        clean_text = text_lower

    now = _now_msk()
    today = now.date()

    if max_days_ahead is None:
        max_days_ahead, _ = get_booking_horizon_info(business_type)

    for m_month in re.finditer(
        r"\b(\d{1,2})\s*(янв[а-яё]*|фев[а-яё]*|мар[а-яё]*|апр[а-яё]*|ма[йяе][а-яё]*|"
        r"июн[а-яё]*|июл[а-яё]*|авг[а-яё]*|сен[а-яё]*|окт[а-яё]*|ноя[а-яё]*|дек[а-яё]*)\b"
        r"(?:\s*(20\d{2}))?",
        clean_text,
    ):
        day = int(m_month.group(1))
        month = _MONTHS_PREFIX_MAP.get(m_month.group(2)[:3])
        explicit_year = m_month.group(3)
        if month and 1 <= day <= 31:
            if explicit_year:
                try:
                    dt = datetime(int(explicit_year), month, day).date()
                except ValueError:
                    continue
            else:
                dt = _infer_date_with_year_rollover(month, day, today)
                if not dt:
                    continue
            if dt < today:
                return True, "past", m_month.group(0)
            if dt > today + timedelta(days=max_days_ahead):
                return True, "far_future", m_month.group(0)

    for m_dot in re.finditer(
        r"(?<![\d\w])(0?[1-9]|[12]\d|3[01])([\.\/])(0?[1-9]|1[0-2])(?:[\.\/]((?:20)?\d{2}))?(?![\d%млгрктыс])\b",
        clean_text,
    ):
        day = int(m_dot.group(1))
        sep = m_dot.group(2)
        month = int(m_dot.group(3))
        raw_year = m_dot.group(4)
        prefix = clean_text[:m_dot.start()]
        if sep == "." and not raw_year and re.search(r"(?:^|\s)(?:в|во|к|ко)\s*$", prefix):
            continue
        if raw_year:
            year = int(raw_year) if len(raw_year) == 4 else int(f"20{raw_year}")
            try:
                dt = datetime(year, month, day).date()
            except ValueError:
                continue
        else:
            dt = _infer_date_with_year_rollover(month, day, today)
            if not dt:
                continue
        if dt < today:
            return True, "past", m_dot.group(0)
        if dt > today + timedelta(days=max_days_ahead):
            return True, "far_future", m_dot.group(0)

    if re.search(r"\bсегодня\b", clean_text) and not re.search(r"\bне\s+сегодня\b|\bсегодня\s+не\b", clean_text):
        req_time = extract_normalized_time(clean_text)
        if req_time:
            now_time = now.strftime("%H:%M")
            if req_time <= now_time:
                return True, "past", f"сегодня на {req_time}"

    return False, None, None

# -*- coding: utf-8 -*-
"""Загрузка системных промптов, кэширование, регламенты ЛК и сборка эффективного промпта."""

import logging
import os
import time
from datetime import timedelta
from pathlib import Path

logger = logging.getLogger("llm")

PROMPTS_DIR = Path(__file__).resolve().parent.parent.parent / "prompts"

_prompt_cache = {}
_prompt_cache_time = {}
PROMPT_CACHE_TTL_SECONDS = 300.0  # 5 minutes TTL


def _neutral_isolated_prompt(business_type: str) -> str:
    try:
        from core.tenant import get_tenant_config
        cfg = get_tenant_config(business_type)
        display_name = cfg.get("display_name") or business_type
        specialist = str(cfg.get("specialist_name") or "").strip()
        spec_line = f" Специалист/мастер кабинета: {specialist}." if specialist else ""
    except Exception:
        display_name = business_type
        spec_line = ""
    return (
        f"# Роль: Виртуальный ассистент ({display_name})\n\n"
        f"Ты вежливый и компетентный администратор.{spec_line} "
        "Помогай клиентам с подбором услуг, уточнением свободного времени и записью, "
        "опираясь строго на базу знаний и регламенты данного кабинета.\n"
    )


def load_prompt_from_file(business_type: str) -> str:
    """
    Загружает промпт из локального файла prompts/<business_type>.md.
    Для строго изолированных тенантов никогда не подставляет промпт gladkaya.md.
    """
    b_norm = (business_type or "gladkaya").strip().lower()
    if b_norm in ("salon", "cosmetology"):
        b_norm = "gladkaya"

    file_path = PROMPTS_DIR / f"{b_norm}.md"
    if file_path.exists():
        try:
            return file_path.read_text(encoding="utf-8")
        except Exception as e:
            logger.error(f"Ошибка при чтении файла промпта {file_path}: {e}")

    try:
        from core.tenant import is_strictly_isolated_tenant
        if is_strictly_isolated_tenant(b_norm):
            fallback_isolated = PROMPTS_DIR / "test.md"
            if fallback_isolated.exists():
                try:
                    return fallback_isolated.read_text(encoding="utf-8")
                except Exception as e:
                    logger.warning(f"Не удалось прочитать изолированный шаблон промпта {fallback_isolated}: {e}")
            return _neutral_isolated_prompt(b_norm)
    except Exception as e:
        logger.debug(f"Ошибка проверки изоляции тенанта для промпта {b_norm}: {e}")

    default_path = PROMPTS_DIR / "gladkaya.md"
    if default_path.exists():
        try:
            return default_path.read_text(encoding="utf-8")
        except Exception as e:
            logger.warning(f"Не удалось прочитать запасной промпт {default_path}: {e}")
    return ""


def format_regulations_block(business_type: str) -> str:
    """Формирует динамический блок активных регламентов и SOP из Личного Кабинета."""
    try:
        from database import get_store

        store = get_store(business_type)
        rules = store.regulations.list_regulations(business_type, active_only=True)
        if not rules:
            return ""

        sop_rules = [r for r in rules if r.get("category") == "sop"]
        promo_rules = [r for r in rules if r.get("category") == "promo"]
        standard_rules = [r for r in rules if r.get("category") not in ("sop", "promo")]

        lines = [
            "\n\n## 🛡️ АКТУАЛЬНЫЕ БИЗНЕС-РЕГЛАМЕНТЫ (ИЗ ЛИЧНОГО КАБИНЕТА CRM):",
            "> ⚠️ **ВНИМАНИЕ:** Правила ниже имеют АБСОЛЮТНЫЙ ПРИОРИТЕТ (OVERRIDE). Если любое правило из данного блока отличается от базовых инструкций (например, горизонт записи, стоп-факторы или скрипты) — БЕЗОГОВОРОЧНО следовать правилу из этого блока!\n",
        ]

        for r in standard_rules:
            sev_icon = "🛑" if r.get("severity") == "critical" else ("⚠️" if r.get("severity") == "warning" else "ℹ️")
            lines.append(f"- {sev_icon} **{r.get('title')}:** {r.get('rule_text')}")

        if promo_rules:
            lines.append("\n### 🔥 АКТУАЛЬНЫЕ ГОРЯЧИЕ АКЦИИ (ФОКУС ВНИМАНИЯ ИЗ ЛК):")
            lines.append("> 💡 Предлагайте ТОЛЬКО перечисленные ниже актуальные акции (никаких устаревших акций не упоминайте!):\n")
            for r in promo_rules:
                lines.append(f"- 🔥 **{r.get('title')}:** {r.get('rule_text')}")

        if sop_rules:
            lines.append("\n### 🎯 ПОШАГОВЫЕ СТАНДАРТЫ И SOP ДОВЕДЕНИЯ ДО ЗАПИСИ (ИЗ ЛК):")
            lines.append("> 💡 При запросе клиентом соответствующей услуги или процедуры СТРОГО вести диалог по этапам указанного SOP:\n")
            for r in sop_rules:
                lines.append(f"#### 📌 {r.get('title')}:")
                lines.append(f"{r.get('rule_text')}\n")

        return "\n".join(lines)
    except Exception as e:
        logger.debug(f"Could not format dynamic regulations: {e}")
        return ""


def get_system_prompt(business_type: str) -> str:
    """
    Пытается получить промпт из Phoenix Prompt Registry с кэшированием в памяти.
    При недоступности делает фолбек на локальный файл + динамические регламенты из БД.
    """
    now = time.time()

    if business_type in _prompt_cache:
        cached_time = _prompt_cache_time[business_type]
        if now - cached_time < PROMPT_CACHE_TTL_SECONDS:
            logger.debug(f"Получен промпт '{business_type}' из локального кэша.")
            return _prompt_cache[business_type]

    if os.getenv("USE_PHOENIX_PROMPT_REGISTRY", "false").lower() in ("true", "1", "yes"):
        try:
            from metrics import get_phoenix_prompt

            prompt_name = f"crm-ai-admin-{business_type}"
            phoenix_prompt = get_phoenix_prompt(prompt_name)
            if phoenix_prompt:
                _prompt_cache[business_type] = phoenix_prompt
                _prompt_cache_time[business_type] = now
                return phoenix_prompt
        except Exception as e:
            logger.debug(f"Не удалось получить промпт '{business_type}' из Phoenix Prompt Registry: {e}")

    local_prompt = load_prompt_from_file(business_type)
    reg_block = format_regulations_block(business_type)
    if "{regulations_block}" in local_prompt:
        local_prompt = local_prompt.replace("{regulations_block}", reg_block)
    elif reg_block:
        local_prompt += reg_block
    _prompt_cache[business_type] = local_prompt
    _prompt_cache_time[business_type] = now
    return local_prompt


class DynamicSystemPrompts:
    """Словареподобный фасад для динамической загрузки промптов."""

    def get(self, business_type: str, default: str = "") -> str:
        val = get_system_prompt(business_type)
        return val if val else default

    def __getitem__(self, item: str) -> str:
        val = get_system_prompt(item)
        if not val:
            raise KeyError(item)
        return val


SYSTEM_PROMPTS = DynamicSystemPrompts()


def clear_prompt_cache(business_type: str = None):
    if business_type:
        _prompt_cache.pop(business_type, None)
        _prompt_cache_time.pop(business_type, None)
        logger.info(f"Cleared prompt cache for: {business_type}")
    else:
        _prompt_cache.clear()
        _prompt_cache_time.clear()
        logger.info("Cleared all prompt caches.")
    try:
        from metrics import clear_prompt_cache as phoenix_clear

        phoenix_clear(business_type)
    except Exception as e:
        logger.debug(f"Очистка Phoenix кэша пропущена: {e}")


def construct_effective_system_prompt(
    business_type: str = "salon",
    session_id: str = None,
    additional_context: str = None,
) -> str:
    """
    Строит и обогащает системный промпт:
    - Инжектирует текущую дату и день недели (МСК)
    - Инжектирует справочник 7 дней для тегов [CHECK_SLOT]
    - Инжектирует накопленные сущности клиента из session_state
    - Присоединяет дополнительный контекст (RAG, каталог, расписание)
    """
    prompt = SYSTEM_PROMPTS.get(business_type, "") or SYSTEM_PROMPTS.get("salon", "")

    from core.utils import get_msk_now

    now_dt = get_msk_now()
    weekdays_ru = {
        0: "понедельник",
        1: "вторник",
        2: "среда",
        3: "четверг",
        4: "пятница",
        5: "суббота",
        6: "воскресенье",
    }
    current_date = f"{now_dt.strftime('%Y-%m-%d')} ({weekdays_ru[now_dt.weekday()]})"
    current_time = f"{now_dt.strftime('%H:%M')} МСК"
    prompt = prompt.replace("{current_date}", current_date)
    prompt = prompt.replace("{current_time}", current_time)

    from agent_manager import agent_manager

    agent = agent_manager.get_agent(business_type)

    if "check_slot" in agent.features:
        try:
            weekdays_list_ru = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
            lines = []
            for i in range(7):
                dt = now_dt + timedelta(days=i)
                day_name = weekdays_list_ru[dt.weekday()]
                if i == 0:
                    label = f"{day_name} (сегодня)"
                elif i == 1:
                    label = f"{day_name} (завтра)"
                elif i == 2:
                    label = f"{day_name} (послезавтра)"
                else:
                    label = day_name
                lines.append(f"- {label}: {dt.strftime('%Y-%m-%d')}")

            date_mapping = (
                "### [СПРАВОЧНИК ДАТ ДЛЯ ТЕГОВ CHECK_SLOT]\n"
                "Используй этот справочник для точного определения даты YYYY-MM-DD при формировании тега [CHECK_SLOT]:\n"
                + "\n".join(lines)
            )
            prompt += f"\n\n{date_mapping}"
        except Exception as de:
            logger.error(f"Ошибка при генерации справочника дат: {de}")

    if session_id:
        try:
            from database import get_store

            state = get_store(business_type).get_session_state(session_id)
            if state:
                active_state = {k: v for k, v in state.items() if v is not None and v != ""}
                if active_state:
                    state_lines = []
                    for k, v in active_state.items():
                        label = k
                        if k in ("name", "client_name", "parent_name"):
                            label = "Имя контакта"
                        elif k == "phone":
                            label = "Телефон"
                        elif k in ("street", "trial_time", "booking_time"):
                            label = "Время / Улица доставки"
                        elif k in ("home", "child_age", "property_type", "service"):
                            label = "Дом / Возраст ребенка / Услуга"
                        elif k in ("apart", "child_name", "budget"):
                            label = "Квартира / Имя ребенка / Бюджет"

                        state_lines.append(f"- {label}: {v}")

                    state_text = (
                        "\n\n### [ТЕКУЩИЕ ИЗВЕСТНЫЕ ДАННЫЕ КЛИЕНТА]\n"
                        + "\n".join(state_lines)
                        + "\n(Используй эти данные при подтверждении. Ни в коем случае не запрашивай их повторно!)"
                    )
                    prompt += state_text
                    logger.info(f"Сессия {session_id}. Инжектированы сущности в промпт: {active_state}")
        except Exception as e:
            logger.error(f"Ошибка при инжекции session_state в промпт: {e}")

    if additional_context:
        prompt += f"\n\n{additional_context}"

    return prompt

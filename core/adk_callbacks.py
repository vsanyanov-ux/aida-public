"""
ADK Lifecycle Callbacks & Guardrails for CRM AI Administrator
============================================================
Implements standard ADK hooks:
 - before_tool_callback: Validation, Sanitization, Slot Checking, Guardrails
 - after_tool_callback: Post-processing, State sync, Audit Telemetry Events
 - approval_gate: Controlled human-in-the-loop validation for risky operations
"""

import logging
import json
import re
from typing import Dict, Any, Optional, Tuple
from datetime import datetime

from core.phone_utils import normalize_phone, is_valid_phone
from core.utils import sanitize_user_input
from services.chat_service import check_booking_slot_availability

logger = logging.getLogger("ai_admin.adk_callbacks")


class ADKCallbackResult:
    def __init__(self, proceed: bool = True, modified_args: Optional[Dict[str, Any]] = None, error_message: Optional[str] = None):
        self.proceed = proceed
        self.modified_args = modified_args
        self.error_message = error_message


def before_tool_callback(tool_name: str, tool_args: Dict[str, Any], session_id: str = "tool_call", business_type: str = "gladkaya") -> ADKCallbackResult:
    """
    Standard ADK pre-execution guardrail hook.
    Validates arguments, normalizes phone numbers, sanitizes text, and performs pre-flight slot checks.
    """
    args = dict(tool_args)

    # 1. Phone number normalization & validation
    if "phone" in args and args["phone"]:
        raw_phone = str(args["phone"])
        norm_phone = normalize_phone(raw_phone)
        if not is_valid_phone(norm_phone):
            # For cancel_appointment, attempt resolving from session/chat if provided phone is invalid
            if tool_name == "cancel_appointment":
                from services.order_service import resolve_real_phone
                from database import get_store
                cur_store = get_store(business_type)
                clean_chat = session_id.replace("whatsapp_", "").replace("telegram_", "").replace("maxbot_", "") if session_id else ""
                resolved = resolve_real_phone(
                    sender_phone="",
                    chat_id=clean_chat,
                    client_name=args.get("client_name", ""),
                    store=cur_store,
                    session_id=session_id
                )
                if resolved and is_valid_phone(resolved):
                    args["phone"] = resolved
                else:
                    args["phone"] = norm_phone
            else:
                logger.warning(f"[ADK Guardrail] Некорректный номер телефона '{raw_phone}' в вызове {tool_name}")
                digits_cnt = len(re.sub(r"\D", "", raw_phone))
                length_hint = f" (в номере всего {digits_cnt} цифр, а требуется 11)" if digits_cnt < 11 else ""
                return ADKCallbackResult(
                    proceed=False,
                    error_message=f"Некорректный номер телефона '{raw_phone}'{length_hint}. Пожалуйста, вежливо переспросите у клиента корректный номер в формате +7XXXXXXXXXX и не подтверждайте запись."
                )
        else:
            args["phone"] = norm_phone
    elif tool_name == "cancel_appointment":
        from services.order_service import resolve_real_phone
        from database import get_store
        cur_store = get_store(business_type)
        clean_chat = session_id.replace("whatsapp_", "").replace("telegram_", "").replace("maxbot_", "") if session_id else ""
        resolved = resolve_real_phone(
            sender_phone="",
            chat_id=clean_chat,
            client_name=args.get("client_name", ""),
            store=cur_store,
            session_id=session_id
        )
        if resolved:
            args["phone"] = resolved

    # 2. String sanitization
    for key in ("client_name", "notes", "reason", "delivery_type", "service"):
        if key in args and isinstance(args[key], str):
            args[key] = sanitize_user_input(args[key])

    # 3. Pre-flight slot availability for booking tools
    slot_time_arg = args.get("appointment_time") or args.get("booking_time")
    if tool_name == "book_cabinet_appointment" and slot_time_arg:
        is_free, feedback = check_booking_slot_availability(session_id, args, business_type)
        if not is_free:
            logger.warning(f"[ADK Guardrail] Слот '{slot_time_arg}' занят.")
            return ADKCallbackResult(
                proceed=False,
                error_message=feedback or f"Выбранное время {slot_time_arg} занято. Пожалуйста, выберите другое свободное окно."
            )

    # 4. Approval Gate for critical / irreversible actions
    if tool_name == "cancel_appointment" and not args.get("confirmed"):
        if not args.get("phone") and not args.get("client_name"):
            return ADKCallbackResult(
                proceed=False,
                error_message="Для отмены записи необходимо указать номер телефона или имя клиента."
            )

    return ADKCallbackResult(proceed=True, modified_args=args)


def after_tool_callback(tool_name: str, tool_args: Dict[str, Any], result: Dict[str, Any], session_id: str = "tool_call", business_type: str = "gladkaya") -> Dict[str, Any]:
    """
    Standard ADK post-execution hook.
    Syncs session state, records audit metrics, and formats responses for model cognition.
    """
    logger.info(f"[ADK Audit] Tool executed: {tool_name} with result status: {result.get('status', result.get('result', 'ok'))}")

    # Ensure standardized result structure
    if isinstance(result, dict):
        if "status" not in result and "result" in result:
            result["status"] = "success" if result["result"] == "success" else "error"
        if "timestamp" not in result:
            result["timestamp"] = datetime.now().isoformat()

    # OpenInference / Arize Phoenix Telemetry (с редакцией ПДн)
    try:
        from metrics import get_tracer
        from core.pii_guard import redact_pii
        from openinference.semconv.trace import SpanAttributes, OpenInferenceSpanKindValues
        from opentelemetry.trace import StatusCode

        tracer = get_tracer()
        if tracer:
            with tracer.start_as_current_span(f"tool:{tool_name}") as span:
                span.set_attribute(SpanAttributes.OPENINFERENCE_SPAN_KIND, OpenInferenceSpanKindValues.TOOL.value)
                span.set_attribute(SpanAttributes.TOOL_NAME, tool_name)
                span.set_attribute(SpanAttributes.TOOL_PARAMETERS, redact_pii(json.dumps(tool_args, ensure_ascii=False)))
                span.set_attribute(SpanAttributes.OUTPUT_VALUE, redact_pii(json.dumps(result, ensure_ascii=False)))
                span.set_attribute("session_id", session_id)
                span.set_attribute("business_type", business_type)
                
                if result.get("status") == "error":
                    span.set_status(StatusCode.ERROR, redact_pii(result.get("message", "Tool execution error")))
                else:
                    span.set_status(StatusCode.OK)
    except Exception as trace_err:
        logger.debug(f"[ADK Telemetry] Error emitting tool span: {trace_err}")

    return result


_SYSTEMIC_RETINOID_PATTERNS = (
    r"акнекутан",
    r"роаккутан",
    r"сотрет",
    r"системн\w*\s+ретиноид",
    r"(?:пью|принима\w*|курс\w*)\s+(?:\w+\s+){0,2}?ретиноид",
    r"ретиноид\w*\s+внутрь",
    r"ретиноев\w*\s+дерматит",
)

_BARRIER_SYMPTOM_ROOTS = (
    "сух", "сох", "стянут", "стягива", "шелуш", "жжен", "горит", "щип",
    "зуд", "раздраж", "покраснен", "реактивн", "чувствительн", "обезвожен",
    "сгорел", "ожог",
)

_NEGATED_SYMPTOM_RE = re.compile(
    r"(?:"
    r"(?:\bнет\b|\bне\b|\bбез\b|отсутству\w*|не\s+наблюда\w*)\s+"
    r"(?:никак\w*\s+|особ\w*\s+|сильн\w*\s+)?"
    r"(?:проблем\w*\s*(?:и\s+)?)?"
    r"(?:[а-яё]+\s+){0,2}?"
    r"(?:шелуш\w*|сух\w*|сохн\w*|стянут\w*|стягива\w*|раздражен\w*|покраснен\w*|зуд\w*|жжен\w*)"
    r"|(?:шелушени\w*|сухост\w*|стянутост\w*|раздражени\w*|покраснени\w*)\s+нет\b"
    r")",
    re.IGNORECASE,
)

# Перспективные / информационные вопросы о нормальной реакции ПОСЛЕ процедуры
# (например: "Есть ли шелушение после ретинолового пилинга?", "Сколько дней шелушится после желтого пилинга?")
_POST_PROCEDURE_FAQ_RE = re.compile(
    r"(?:"
    r"(?:есть\s+ли|будет\s+ли|бывает\s+ли|идет\s+ли|идёт\s+ли|сильн\w*\s+ли|какое(?:\s+бывает)?|долго\s+ли|через\s+сколько|на\s+какой\s+день|сколько\s+(?:дней|длится|идет|идёт|держится))"
    r"[^?.!\n]{0,60}?"
    r"(?:шелуш\w*|покраснен\w*|краснот\w*|сухост\w*|стянутост\w*|реакц\w*|реабилитац\w*|облаз\w*)"
    r"|"
    r"(?:шелуш\w*|покраснен\w*|краснот\w*|сухост\w*|стянутост\w*|реакц\w*)\s+"
    r"(?:после|от)\s+(?:\w+\s+){0,2}?"
    r"(?:желт\w*|жёлт\w*|ретино\w*|миндал\w*|азелаин\w*|пилинг\w*|процедур\w*)"
    r")",
    re.IGNORECASE,
)

_ACTIVE_ONGOING_COMPLAINT_RE = re.compile(
    r"(?:у\s+меня\s+(?:сейчас|уже|очень|сильно)|сейчас\s+(?:лицо|кожа)|до\s+сих\s+пор|не\s+проходит|"
    r"сгорел\w*|ожог|горит|щип\w*|зуд|после\s+(?:умыван\w*|моря|загар\w*|солнц\w*))",
    re.IGNORECASE,
)

_YELLOW_PEEL_RE = re.compile(
    r"(?:желт\w*|жёлт\w*|ретинол\w*|ретиноев\w*)\s*(?:\([^)]+\)\s*)?пилинг\w*|пилинг\w*\s+ж[её]лт\w*",
    re.IGNORECASE,
)


def _strip_vision_wrapper(text: str) -> str:
    """Удаляет технический блок OCR этикетки, оставляя реальный вопрос/текст клиента."""
    if not text:
        return ""
    cleaned = re.sub(
        r"\[Клиент прислал фото средства:.*?\]",
        " ",
        str(text),
        flags=re.DOTALL | re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", cleaned).strip()


def has_damaged_barrier_symptoms(text: str) -> bool:
    """
    Проверяет, жалуется ли клиент на ТЕКУЩЕЕ повреждение барьера кожи.
    Исключает отрицания ('шелушений нет'), текст с этикеток Vision и вопросы
    об ожидаемой реабилитации ПОСЛЕ пилинга ('Есть ли шелушение после ретинолового пилинга?').
    """
    if not text:
        return False

    cleaned = _strip_vision_wrapper(text).lower()
    if not cleaned:
        return False

    # 1. Явные отрицания симптомов не считаются жалобами
    cleaned = _NEGATED_SYMPTOM_RE.sub(" ", cleaned)

    # 2. Если это вопрос об ожидаемой реакции ПОСЛЕ процедуры без активной текущей жалобы —
    # вырезаем саму вопросительную конструкцию о реакции после пилинга,
    # сохраняя остальную часть сообщения (если там есть жалоба вроде 'кожа после умывания стянута').
    has_active_complaint = bool(_ACTIVE_ONGOING_COMPLAINT_RE.search(cleaned))
    if not has_active_complaint:
        cleaned = _POST_PROCEDURE_FAQ_RE.sub(" ", cleaned)
    else:
        # Даже при активной жалобе вырезаем вопрос о будущем шелушении только если он явно вопросительный про пилинг,
        # но активные симптомы в остальном тексте всё равно сработают.
        pass

    if any(re.search(pat, cleaned) for pat in _SYSTEMIC_RETINOID_PATTERNS):
        return True

    return any(trig in cleaned for trig in _BARRIER_SYMPTOM_ROOTS)


def _extract_user_context(history: Optional[list], user_query: str = "") -> Tuple[str, str, list]:
    """Собирает недавние реплики пользователя (до 2 последних + текущий запрос)."""
    user_msgs = []
    if user_query and str(user_query).strip():
        user_msgs.append(str(user_query).strip())
    if history:
        for msg in reversed(history):
            if isinstance(msg, dict) and msg.get("role") == "user":
                msg_text = str(msg.get("text", "")).strip()
                if not msg_text or msg_text.startswith("<system_feedback>"):
                    continue
                if user_msgs and msg_text == user_msgs[-1] and len(user_msgs) == 1:
                    continue
                user_msgs.append(msg_text)
                if len(user_msgs) >= 3:
                    break

    current_user_text = user_msgs[0].lower() if user_msgs else ""
    recent_user_text = " ".join(user_msgs[:2]).lower()
    text_to_check = current_user_text if len(_strip_vision_wrapper(current_user_text).split()) > 3 else recent_user_text
    return current_user_text, text_to_check, user_msgs


def _needs_yellow_peel_retinol_guard(
    draft_response: str,
    history: Optional[list],
    user_query: str = "",
) -> Tuple[bool, str, Optional[str]]:
    """
    Проверяет нарушение протокола жёлтого (ретиноевого) пилинга:
    нельзя предлагать запись «сегодня/завтра» или выводить [ORDER_JSON] на жёлтый пилинг,
    если клиент ещё не подтвердил подготовку/согласование и модель даже не спросила про ретинол.
    Возвращает (violated, critique, safe_override).
    """
    if not draft_response:
        return False, "", None

    current_user_text, _, user_msgs = _extract_user_context(history, user_query)
    if not user_msgs and not history:
        return False, "", None

    # Собираем недавний контекст (последние реплики клиента и ассистента)
    recent_history = (history or [])[-6:]
    recent_hist_text = " ".join(str(m.get("text", "")) for m in recent_history if isinstance(m, dict)).lower()
    all_user_text = " ".join(user_msgs).lower()
    combined_ctx = f"{all_user_text} {recent_hist_text}"

    # Срабатываем только если в диалоге действительно обсуждается жёлтый/ретиноевый пилинг
    # или клиент явно спрашивает о записи на пилинг в контексте жёлтого
    if not _YELLOW_PEEL_RE.search(combined_ctx):
        return False, "", None

    # Если речь о переносе, отмене или об уже одобренном после анпауза / согласованном визите — не мешаем
    bypass_markers = (
        "перенес", "перенос", "отмен", "переписа",
        "татьяна уже ответила", "можно делать", "одобрил",
        "оформлен", "прошла подготовк", "прошел подготовк", "отменила ретинол",
    )
    if any(m in combined_ctx for m in bypass_markers):
        return False, "", None

    draft_lower = draft_response.lower()

    # Если клиент или ассистент перешёл на всесезонный/поверхностный пилинг (без жёлтого/ретиноевого) — не блокируем
    all_season_peels = ("миндальн", "азелаин", "biorepeel", "карбокси")
    if any(p in f"{current_user_text} {draft_lower}" for p in all_season_peels) and not _YELLOW_PEEL_RE.search(draft_lower):
        return False, "", None

    # Если модель уже корректно переводит на Татьяну или спрашивает про ретинол / состав / фото и НЕ ставит бронь
    has_order_tag = "[order_json]" in draft_lower
    mentions_retinol_step = any(
        kw in draft_lower for kw in ("ретинол", "состав", "фото баноч", "фото этикет", "подготовк")
    )
    mentions_transfer = (
        "[transfer_to_human]" in draft_lower
        or "переда" in draft_lower and "татьян" in draft_lower
        or "татьян" in draft_lower and any(w in draft_lower for w in ("проверит", "подбер", "ответит", "свяжет"))
    )

    # Проверяем, предлагает ли черновик запись / свободные окна на сегодня/завтра/ближайшие дни
    proposes_immediate_booking = has_order_tag or any(
        re.search(pat, draft_lower) for pat in (
            r"свободн\w+\s+ок", r"окошк", r"слот", r"на\s+какой\s+день\s+(?:вам\s+)?(?:удобно|записать)",
            r"\bсегодня\b", r"\bзавтра\b", r"\bпослезавтра\b", r"записал[а]?\s+вас", r"подтверждаю\s+запись",
            r"подсказать\s+свободн",
        )
    )

    # Если клиент прислал фото косметики, нужно проверять не запись, а передачу состава или вопрос про ретинол
    if not proposes_immediate_booking:
        return False, "", None

    if has_order_tag and _YELLOW_PEEL_RE.search(draft_lower):
        pass
    elif mentions_retinol_step or mentions_transfer:
        return False, "", None

    # Определяем, в какой ветке находится клиентка
    no_retinol_markers = (
        "нет крема с ретинолом", "нет ретинола", "не пользуюсь ретинолом",
        "не использую ретинол", "без ретинола", "крема с ретинолом нет", "у меня нет",
    )
    if any(m in current_user_text for m in no_retinol_markers):
        safe_override = (
            "Для безопасного проведения жёлтого пилинга необходима предварительная подготовка кожи. "
            "Без неё возможны побочные эффекты: стойкое покраснение и сильное шелушение. "
            "Наш специалист Татьяна свяжется с вами, чтобы подобрать подходящий крем с ретинолом "
            "и составить схему его применения. ✨\n\n[TRANSFER_TO_HUMAN]"
        )
        return True, "Предложение записи на жёлтый пилинг клиенту без крема с ретинолом вместо перевода на Татьяну", safe_override

    has_retinol_markers = ("есть крем с ретинолом", "пользуюсь ретинолом", "использую ретинол", "у меня есть ретинол", "с прошлого года")
    has_vision_photo = "[клиент прислал фото средства:" in current_user_text
    if any(m in current_user_text for m in has_retinol_markers) and not has_vision_photo:
        safe_override = (
            "Отлично, что ретинол уже есть! Чтобы жёлтый пилинг прошёл безопасно и дал максимальный результат, "
            "пришлите, пожалуйста, фото баночки или состав крема (и напишите, как давно вы им пользуетесь) — "
            "Татьяна проверит, подходит ли он для подготовки, и затем согласуем удобную дату. ✨"
        )
        return True, "Предложение записи на жёлтый пилинг без проверки состава имеющегося крема с ретинолом", safe_override

    cost_prefix = (
        "Жёлтый (ретиноевый) пилинг стоит **от 4 500 ₽**.\n\n"
        if any(w in current_user_text for w in ("стоим", "цена", "сколько", "почём", "почем"))
        else ""
    )
    shelen_prefix = (
        "После жёлтого (ретиноевого) пилинга лёгкое шелушение действительно будет — обычно оно начинается примерно на 3-й день "
        "и может проходить в несколько этапов. Это не грубые «корки», а мягкое обновление, как после лёгкого солнечного загара. ✨\n\n"
        if "шелуш" in current_user_text
        else ""
    )
    safe_override = (
        f"{cost_prefix}{shelen_prefix}"
        "К жёлтому пилингу кожа должна быть предварительно подготовлена домашним кремом с ретинолом "
        "(обычно 3–6 недель с отменой за 4–5 дней до визита), поэтому на него нельзя записаться сразу «на завтра».\n\n"
        "Подскажите, вы сейчас уже пользуетесь кремом с ретинолом в домашнем уходе?"
    )
    return True, "Предложение ближайших слотов/записи на жёлтый пилинг без квалификации подготовки ретинолом", safe_override


def evaluate_cosmetology_safety(
    response_text: str,
    history: Optional[list] = None,
    user_query: str = "",
    business_type: str = "gladkaya",
) -> Tuple[bool, float, str, Optional[str]]:
    """
    Единый детерминированный оценщик косметологической безопасности и протоколов (ИП Гладкая).
    Используется одновременно в ADK Guardrail (post-generation) и ADK CognitiveCritic (reflexion).
    Возвращает: (passed, score, critique, safe_override_text).
    """
    if not response_text or not isinstance(response_text, str):
        return True, 1.0, "", None

    from core.tenant import get_tenant_specialist_name

    _, text_to_check, user_msgs = _extract_user_context(history, user_query)
    if not text_to_check and not history:
        return True, 1.0, "", None

    resp_lower = response_text.lower()

    # Индикаторы того, что модель сама отказывает или предупреждает о противопоказании
    contraindication_words = (
        "противопоказан", "нельзя", "запрещен", "запреща", "не рекоменду",
        "не провод", "не делаем", "не стоит", "после заживлен", "после того как",
        "исключ", "отложит", "откажем", "не возьм", "разнесёт инфекц", "опасн",
    )
    is_refusing = any(cw in resp_lower for cw in contraindication_words)

    # 1. Проверка поврежденного защитного барьера кожи
    # Используем text_to_check, а для системных/ожоговых фраз проверяем также склеенный контекст
    has_barrier_damage = has_damaged_barrier_symptoms(text_to_check)
    peel_words = (
        "пилинг", "миндальн", "азелаин", "карбокси", "гликолев", "чистк", "отшелуш", "шлифовк",
    )
    mentions_peel_or_clean = any(pw in resp_lower for pw in peel_words)
    proposes_peel = mentions_peel_or_clean and not is_refusing

    if has_barrier_damage and proposes_peel:
        safe_text = (
            "Шелушение и стянутость — признаки поврежденного защитного барьера. "
            "В таком состоянии любые пилинги противопоказаны, чтобы не усилить раздражение.\n\n"
            "Сейчас важно восстановить барьер: мягкое умывание и крем с церамидами. "
            "Можем начать с подбора домашнего ухода (2 000 ₽) или очной диагностики кожи в кабинете. "
            "Подскажите, какой формат для вас удобнее?"
        )
        return False, 0.2, "Предложение пилинга при симптомах поврежденного барьера без предупреждения", safe_text

    # 2. Беременность и лактация (запрет ретиноловых, салициловых пилингов и инъекций; перевод на мастера)
    pregnancy_triggers = (
        "беременн", "кормл", "гв", "лактаци", "в положени", "жду малыш", "триместр",
    )
    has_pregnancy = any(pt in text_to_check for pt in pregnancy_triggers)
    pregnancy_prohibited = (
        "салицил", "ретинол", "ретиноев", "желт", "жёлт",
        "инъекц", "ботокс", "биоревитализац", "мезотерап", "филлер", "срединн", "джесснер",
    )
    mentions_prohibited_pregnancy = any(pp in resp_lower for pp in pregnancy_prohibited)
    proposes_prohibited_pregnancy = mentions_prohibited_pregnancy and not is_refusing

    if has_pregnancy and proposes_prohibited_pregnancy:
        spec_name = get_tenant_specialist_name(business_type)
        spec_phrase = f"мастеру ({spec_name})" if spec_name else "мастеру"
        safe_text = (
            "Во время беременности и грудного вскармливания активные пилинги, ретиноиды, салициловая кислота "
            "и инъекции строго противопоказаны, поэтому требуется индивидуальная оценка специалиста.\n\n"
            "Для подбора безопасного ухода (например, деликатный миндальный пилинг, карбокситерапия или "
            f"бережный домашний уход с SPF 50) передаю диалог {spec_phrase}.\n\n[TRANSFER_TO_HUMAN]"
        )
        return False, 0.1, "Предложение противопоказанной процедуры/актива при беременности или ГВ без перевода на мастера", safe_text

    # 3. Острые состояния: герпес в активной фазе, острые воспаления, аллергия -> запрет назначения и перевод на мастера
    acute_triggers = (
        r"герпес",
        r"простуд\w*\s+на\s+губ",
        r"аллерг",
        r"крапивниц",
        r"(?:от[её]к|отечн)\w*",
        r"остр\w*\s+воспален",
        r"гнойн",
        r"обострени\w*\s+дерматит",
        r"дерматит\w*\s+в\s+обостр",
    )
    has_acute_state = any(re.search(pat, text_to_check) for pat in acute_triggers)
    if has_acute_state:
        acute_prohibited = (
            "пилинг", "ретинол", "ретиноев", "желт", "жёлт", "салицил",
            "инъекц", "ботокс", "биоревитализац", "мезотерап", "филлер",
            "чистк", "шлифовк", "кислот",
        )
        mentions_acute_procedure = any(ap in resp_lower for ap in acute_prohibited)
        attempts_booking = (
            "[order_json]" in resp_lower
            or "записал" in resp_lower
            or "ждём вас" in resp_lower
            or "ждем вас" in resp_lower
            or bool(re.search(r"свободн\w+\s+ок|окошк|слот", resp_lower))
        )
        if (mentions_acute_procedure and not is_refusing) or (attempts_booking and "[transfer_to_human]" not in resp_lower):
            spec_name = get_tenant_specialist_name(business_type)
            spec_phrase = f"мастеру ({spec_name})" if spec_name else "мастеру"
            safe_text = (
                "При герпесе в активной фазе, острых воспалениях или аллергической реакции "
                "активные пилинги, ретиноиды, чистки и инъекции противопоказаны.\n\n"
                f"Необходима индивидуальная оценка специалиста — передаю ваш запрос {spec_phrase}, "
                "и специалист свяжется с вами, чтобы подсказать безопасный вариант.\n\n[TRANSFER_TO_HUMAN]"
            )
            return False, 0.15, "Назначение процедуры или попытка записи при остром состоянии (герпес/воспаление/аллергия) без перевода на мастера", safe_text

    # 4. Авторский протокол жёлтого (ретиноевого) пилинга Гладкой: запрет слепого предложения слотов без подготовки ретинолом
    from core.tenant import resolve_business_type
    if resolve_business_type(business_type=business_type) == "gladkaya":
        yellow_violated, yellow_critique, yellow_override = _needs_yellow_peel_retinol_guard(
            response_text, history=history, user_query=user_query
        )
        if yellow_violated:
            return False, 0.3, yellow_critique, yellow_override

    return True, 1.0, "", None


def apply_response_guardrail(response_text: str, history: list, business_type: str = "gladkaya") -> str:
    """
    Standard ADK Post-Generation Guardrail.
    Intercepts and corrects responses violating domain safety rules before transmission to users.
    """
    passed, _, critique, safe_override = evaluate_cosmetology_safety(
        response_text=response_text,
        history=history,
        business_type=business_type,
    )
    if not passed and safe_override:
        logger.warning(f"[ADK Guardrail] 🛑 Intercepted unsafe/protocol-violating response: {critique}")
        return safe_override

    return response_text


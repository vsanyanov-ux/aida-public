import re
import time
import logging
from typing import Dict, Any, Optional, Tuple, List
from datetime import datetime

logger = logging.getLogger('ai_admin.journey')

# ==============================================================================
# КОНСТАНТЫ И ЭТАПЫ CUSTOMER JOURNEY (CJM)
# ==============================================================================
STAGE_GREETING = 'GREETING'                          # 1. Приветствие / Первое касание
STAGE_NEEDS_DISCOVERY = 'NEEDS_DISCOVERY'            # 2. Выявление потребности (кожа/волосы/услуга)

# Ветка А: Запись на процедуры
STAGE_SERVICE_SELECTION = 'SERVICE_SELECTION'        # 3A. Выбор / консультация по процедуре
STAGE_SLOT_SELECTION = 'SLOT_SELECTION'              # 4A. Выбор даты и свободного времени
STAGE_CONTACT_COLLECTION = 'CONTACT_COLLECTION'      # 5A. Сбор имени и номера телефона
STAGE_BOOKING_CONFIRMED = 'BOOKING_CONFIRMED'        # 6A. Запись подтверждена и зафиксирована в CRM

# Ветка Б: Домашний уход / Косметика / Кремы
STAGE_PRODUCT_CONSULTATION = 'PRODUCT_CONSULTATION'  # 3B. Диагностика / подбор крема/сыворотки/ухода
STAGE_PRODUCT_OFFER = 'PRODUCT_OFFER'                # 4B. Презентация конкретного средства/состава
STAGE_DELIVERY_AND_CONTACTS = 'DELIVERY_AND_CONTACTS'# 5B. Выбор доставки/самовывоза, сбор контактов
STAGE_ORDER_CONFIRMED = 'ORDER_CONFIRMED'            # 6B. Заказ на косметику оформлен в CRM

# Специальные статусы
STAGE_HUMAN_HANDOVER = 'HUMAN_HANDOVER'              # Перевод на Татьяну / живого админа
STAGE_REACTIVATION = 'REACTIVATION'                  # Кампания повторного вовлечения
STAGE_CANCELLED = 'CANCELLED'                        # Отмена записи или заказа

ALL_STAGES = [
    STAGE_GREETING,
    STAGE_NEEDS_DISCOVERY,
    STAGE_SERVICE_SELECTION,
    STAGE_SLOT_SELECTION,
    STAGE_CONTACT_COLLECTION,
    STAGE_BOOKING_CONFIRMED,
    STAGE_PRODUCT_CONSULTATION,
    STAGE_PRODUCT_OFFER,
    STAGE_DELIVERY_AND_CONTACTS,
    STAGE_ORDER_CONFIRMED,
    STAGE_HUMAN_HANDOVER,
    STAGE_REACTIVATION,
    STAGE_CANCELLED
]

STAGE_LABELS = {
    STAGE_GREETING: '1. Первое касание',
    STAGE_NEEDS_DISCOVERY: '2. Квалификация потребности',
    STAGE_SERVICE_SELECTION: '3A. Подбор услуги / процедуры',
    STAGE_SLOT_SELECTION: '4A. Выбор даты и слота',
    STAGE_CONTACT_COLLECTION: '5A. Сбор контактов',
    STAGE_BOOKING_CONFIRMED: '6A. Запись на прием (Успех)',
    STAGE_PRODUCT_CONSULTATION: '3B. Консультация по уходу',
    STAGE_PRODUCT_OFFER: '4B. Подбор крема / средства',
    STAGE_DELIVERY_AND_CONTACTS: '5B. Доставка и контакты',
    STAGE_ORDER_CONFIRMED: '6B. Заказ косметики (Успех)',
    STAGE_HUMAN_HANDOVER: 'Эскалация на мастера',
    STAGE_REACTIVATION: 'Реактивация',
    STAGE_CANCELLED: 'Отмена'
}

COSMETIC_KEYWORDS = [
    'крем', 'сыворотк', 'бальзам', 'шампунь', 'маск', 'пилинг', 'уход', 
    'ute', 'myrica', 'virgin', 'aiva', 'celimax', 'sesderma', 'atopalm', 
    'купероз', 'ретинол', 'акне', 'кожи', 'морщин', 'сухость', 'жирн', 'волос'
]

SERVICE_KEYWORDS = [
    'запис', 'процедур', 'прием', 'чистк', 'массаж', 'консультаци', 
    'визит', 'кабинет', 'окно', 'окошк', 'слот', 'свободн', 'время', 'строителей'
]

SLOT_KEYWORDS = [
    'понедельник', 'вторник', 'сред', 'четверг', 'пятниц', 'суббот', 'воскресень',
    'завтра', 'сегодня', 'утром', 'вечером', 'часов', 'слот', 'окошко', 'время',
    '10:00', '11:00', '12:00', '13:00', '14:00', '15:00', '16:00', '17:00', '18:00'
]

DELIVERY_KEYWORDS = [
    'доставк', 'самовывоз', 'строителей, 8', 'строителей 8', 'курчатова', 
    'адрес', 'заберу', 'привезите', 'курьер'
]

def classify_journey_stage(
    user_message: str,
    assistant_reply: str,
    previous_stage: Optional[str] = None,
    order_data: Optional[Dict[str, Any]] = None,
    order_created: bool = False,
    is_handover: bool = False,
    is_paused: bool = False,
    turn_count: int = 1
) -> str:
    if is_handover:
        return STAGE_HUMAN_HANDOVER

    u_lower = (user_message or '').lower()
    a_lower = (assistant_reply or '').lower()

    # 1. Если заказ/запись оформлена
    if order_created or (order_data and order_data.get('phone') and (order_data.get('booking_time') or order_data.get('service'))):
        srv = str(order_data.get('service') or '').lower()
        if any(w in srv for w in ('крем', 'бальзам', 'шампунь', 'маск', 'aiva', 'celimax', 'sesderma', 'atopalm', 'ute', 'доставка')):
            return STAGE_ORDER_CONFIRMED
        return STAGE_BOOKING_CONFIRMED

    # 2. Отмена
    if any(w in u_lower for w in ('отменит', 'перенест', 'не смогу прийти', 'отмена записи')):
        return STAGE_CANCELLED

    # 3. Приветствие
    if turn_count <= 1 and any(w in u_lower for w in ('привет', 'здравствуй', 'добрый день', 'добрый вечер', 'доброе утро', 'салют', 'hello', 'hi')):
        if not any(w in u_lower for w in COSMETIC_KEYWORDS + SERVICE_KEYWORDS):
            return STAGE_GREETING

    # 4. Проверка сбора контактов
    has_phone_request = any(w in a_lower for w in ('номер телефона', 'ваш телефон', 'контактный номер', 'как вас зовут', 'на какой номер'))
    has_phone_provided = bool(re.search(r'(\+?7|8)?\s*\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}', u_lower))
    
    if has_phone_request or has_phone_provided:
        if previous_stage in (STAGE_PRODUCT_OFFER, STAGE_DELIVERY_AND_CONTACTS, STAGE_PRODUCT_CONSULTATION):
            return STAGE_DELIVERY_AND_CONTACTS
        return STAGE_CONTACT_COLLECTION

    # 5. Проверка доставки
    if any(w in u_lower or w in a_lower for w in DELIVERY_KEYWORDS):
        return STAGE_DELIVERY_AND_CONTACTS

    # 6. Проверка подбора слотов
    if any(w in u_lower or w in a_lower for w in SLOT_KEYWORDS) and any(w in a_lower for w in ('свободн', 'окошк', 'слот', 'записат', 'подойдет')):
        return STAGE_SLOT_SELECTION

    # 7. Ветка косметики vs Услуг
    is_cosmetic_intent = any(w in u_lower for w in COSMETIC_KEYWORDS) or any(w in a_lower for w in ('aiva', 'celimax', 'sesderma', 'atopalm', 'ute', 'фибросилк', 'крем'))
    is_service_intent = any(w in u_lower for w in SERVICE_KEYWORDS) or any(w in a_lower for w in ('чистк', 'пилинг', 'прием', 'консультаци', 'процедур'))

    if is_cosmetic_intent:
        if any(w in a_lower for w in ('рекомендую', 'отлично подойдет', 'купить', 'состав', 'стоимость', 'руб')):
            return STAGE_PRODUCT_OFFER
        return STAGE_PRODUCT_CONSULTATION

    if is_service_intent:
        if any(w in a_lower for w in ('свободн', 'время', 'слот', 'дату', 'когда')):
            return STAGE_SLOT_SELECTION
        return STAGE_SERVICE_SELECTION

    if turn_count > 1:
        return STAGE_NEEDS_DISCOVERY

    return STAGE_GREETING

def track_journey_event(
    store: Any,
    session_id: str,
    user_message: str,
    assistant_reply: str,
    business_type: str = 'gladkaya',
    client_phone: str = '',
    order_data: Optional[Dict[str, Any]] = None,
    order_created: bool = False,
    is_handover: bool = False,
    is_paused: bool = False
) -> Dict[str, Any]:
    try:
        session_state = store.get_session_state(session_id) or {}
        previous_stage = session_state.get('journey_stage', STAGE_GREETING)
        turn_count = int(session_state.get('turn_count', 0)) + 1
        
        current_stage = classify_journey_stage(
            user_message=user_message,
            assistant_reply=assistant_reply,
            previous_stage=previous_stage,
            order_data=order_data,
            order_created=order_created,
            is_handover=is_handover,
            is_paused=is_paused,
            turn_count=turn_count
        )

        stage_history = session_state.get('stage_history', [])
        if not stage_history or stage_history[-1].get('stage') != current_stage:
            stage_history.append({
                'stage': current_stage,
                'label': STAGE_LABELS.get(current_stage, current_stage),
                'timestamp': datetime.now().isoformat(),
                'turn': turn_count
            })

        session_state['journey_stage'] = current_stage
        session_state['journey_stage_label'] = STAGE_LABELS.get(current_stage, current_stage)
        session_state['turn_count'] = turn_count
        session_state['stage_history'] = stage_history
        session_state['last_active_time'] = time.time()
        store.save_session_state(session_id, session_state)

        if hasattr(store, 'record_journey_event'):
            store.record_journey_event(
                session_id=session_id,
                stage=current_stage,
                previous_stage=previous_stage,
                business_type=business_type,
                client_phone=client_phone or session_state.get('phone', ''),
                turn_count=turn_count
            )

        logger.info(f'[Journey] Сессия {session_id}: {previous_stage} -> {current_stage} (ход {turn_count})')
        return {
            'current_stage': current_stage,
            'previous_stage': previous_stage,
            'turn_count': turn_count
        }
    except Exception as e:
        logger.error(f'[Journey] Ошибка трекинга пути клиента: {e}')
        return {'current_stage': STAGE_GREETING, 'error': str(e)}

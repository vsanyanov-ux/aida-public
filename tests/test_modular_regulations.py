import pytest
from database import get_store
import llm

@pytest.fixture(autouse=True)
def cleanup_cache():
    llm.clear_prompt_cache('gladkaya')
    yield
    llm.clear_prompt_cache('gladkaya')


def test_modular_regulations_injection_and_no_duplicates():
    store = get_store('gladkaya')
    prompt = llm.get_system_prompt('gladkaya')
    
    # 1. Проверяем, что плейсхолдер был успешно заменен
    assert '{regulations_block}' not in prompt
    
    # 2. Проверяем наличие заголовка высшего приоритета (Override)
    assert '## 🛡️ АКТУАЛЬНЫЕ БИЗНЕС-РЕГЛАМЕНТЫ (ИЗ ЛИЧНОГО КАБИНЕТА CRM):' in prompt
    assert 'АБСОЛЮТНЫЙ ПРИОРИТЕТ' in prompt
    
    # 3. Проверяем, что в промпте присутствует актуальное правило на 6 месяцев
    assert '6 месяцев' in prompt
    
    # 4. Проверяем, что старый захардкоженный дубль 2-4 недели полностью отсутствует
    assert '2–4 недели' not in prompt
    assert '2-4 недели' not in prompt


def test_modular_regulations_dynamic_update_in_prompt():
    store = get_store('gladkaya')
    reg = store.regulations.get_regulation(4)
    original_text = reg['rule_text']
    
    try:
        # Обновляем текст правила
        test_text = 'Тестовый горизонт записи на 9 месяцев экспериментально.'
        store.regulations.update_regulation(
            reg_id=4,
            title=reg['title'],
            rule_text=test_text,
            category=reg['category'],
            severity=reg['severity'],
            is_active=1
        )
        llm.clear_prompt_cache('gladkaya')
        
        # Получаем обновленный промпт
        updated_prompt = llm.get_system_prompt('gladkaya')
        assert test_text in updated_prompt
        assert '6 месяцев' not in updated_prompt
    finally:
        # Возвращаем исходный текст
        store.regulations.update_regulation(
            reg_id=4,
            title=reg['title'],
            rule_text=original_text,
            category=reg['category'],
            severity=reg['severity'],
            is_active=1
        )
        llm.clear_prompt_cache('gladkaya')


def test_modular_regulations_toggle_off_excludes_rule():
    store = get_store('gladkaya')
    reg = store.regulations.get_regulation(4)
    
    try:
        # Выключаем правило 4
        store.regulations.toggle_regulation(4)
        llm.clear_prompt_cache('gladkaya')
        
        prompt = llm.get_system_prompt('gladkaya')
        assert 'Горизонт записи и запрет прошедших дат' not in prompt
    finally:
        # Включаем обратно
        store.regulations.toggle_regulation(4)
        llm.clear_prompt_cache('gladkaya')
        
        prompt = llm.get_system_prompt('gladkaya')
        assert 'Горизонт записи и запрет прошедших дат' in prompt


def test_dynamic_booking_horizon_from_regulations():
    from datetime import datetime, timedelta
    from core.utils import get_booking_horizon_info, detect_past_or_invalid_date_in_text

    # 1. При регламенте «6 месяцев» горизонт должен быть ~180 дней
    days, desc = get_booking_horizon_info('gladkaya')
    assert days == 180
    assert 'мес' in desc or 'месяц' in desc

    # 2. Дата через 30 дней не должна быть far_future при горизонте 6 месяцев
    future_dt = datetime.now() + timedelta(days=30)
    months_gen = {
        1: 'января', 2: 'февраля', 3: 'марта', 4: 'апреля',
        5: 'мая', 6: 'июня', 7: 'июля', 8: 'августа',
        9: 'сентября', 10: 'октября', 11: 'ноября', 12: 'декабря',
    }
    future_str = f"консультацию на {future_dt.day} {months_gen[future_dt.month]}"
    is_invalid, reason, _ = detect_past_or_invalid_date_in_text(
        future_str,
        max_days_ahead=days,
        business_type='gladkaya'
    )
    assert is_invalid is False
    assert reason is None


def test_sop_regulations_injection():
    """Проверяет, что регламенты категории 'sop' корректно форматируются в секцию скриптов продаж."""
    store = get_store('gladkaya')
    prompt = llm.get_system_prompt('gladkaya')
    
    # 1. Проверяем наличие специального заголовка для SOP
    assert '### 🎯 ПОШАГОВЫЕ СТАНДАРТЫ И SOP ДОВЕДЕНИЯ ДО ЗАПИСИ (ИЗ ЛК):' in prompt
    
    # 2. Проверяем наличие тестового SOP на пилинг
    assert 'SOP: Доведение до записи на пилинг' in prompt
    assert 'ВЫБОР БЕЗ ВЫБОРА' in prompt


def test_kira_free_delivery_regulation_injection():
    """Проверяет, что регламент бесплатной доставки от 5 000 ₽ активен и попадает в системный промпт Киры."""
    store = get_store('gladkaya')
    prompt = llm.get_system_prompt('gladkaya')

    # Проверяем наличие правила бесплатной доставки от 5 000 ₽ в промпте Киры
    assert 'Бесплатная доставка от 5 000 ₽' in prompt
    assert 'от 5 000 ₽' in prompt
    assert 'доставка для клиента бесплатна' in prompt or 'доставка осуществляется бесплатно' in prompt or 'доставка бесплатна' in prompt



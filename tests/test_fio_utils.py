# -*- coding: utf-8 -*-
"""
tests/test_fio_utils.py — Модульные тесты для интеллектуального извлечения имени клиента (fio_utils.py)
и генерации рассылочных шаблонов с правильным обращением по имени.
"""

import pytest
from core.fio_utils import extract_first_name, is_patronymic, is_surname, format_name
from services.reactivation_service import generate_personalized_message_salon


def test_extract_first_name_surname_first():
    """Тестирование извлечения имени из записей формата 'Фамилия Имя'."""
    assert extract_first_name("Боброва Марина") == "Марина"
    assert extract_first_name("Бердукаева Татьяна") == "Татьяна"
    assert extract_first_name("Булкова Алиса") == "Алиса"
    assert extract_first_name("Домина Мария") == "Мария"
    assert extract_first_name("Дешёвых Екатерина") == "Екатерина"
    assert extract_first_name("Разоренова Юлия") == "Юлия"
    assert extract_first_name("Белитская Анастасия") == "Анастасия"
    assert extract_first_name("Кириеня Надежда") == "Надежда"
    assert extract_first_name("Седаева Марина") == "Марина"
    assert extract_first_name("Чиркова Марина") == "Марина"
    assert extract_first_name("Попова Юлия") == "Юлия"


def test_extract_first_name_first_name_first():
    """Тестирование извлечения имени из записей формата 'Имя Фамилия'."""
    assert extract_first_name("Наташа Аксенова") == "Наташа"
    assert extract_first_name("Елена Потапова") == "Елена"
    assert extract_first_name("Дмитрий Попов") == "Дмитрий"
    assert extract_first_name("Света Кобцева") == "Света"
    assert extract_first_name("Екатерина Смирнова") == "Екатерина"


def test_extract_first_name_with_patronymic_and_fio():
    """Тестирование извлечения имени из полных ФИО с отчеством."""
    assert extract_first_name("Чёрная Юлия Сергеевна") == "Юлия"
    assert extract_first_name("Устик Светлана Сергеевна") == "Светлана"
    assert extract_first_name("Анна Ивановна КС") == "Анна"
    assert extract_first_name("Мария Ивановна") == "Мария"


def test_extract_first_name_with_crm_notes_and_tags():
    """Тестирование очистки от служебных меток, процедур, болезней и городов."""
    assert extract_first_name("Виктория Акне") == "Виктория"
    assert extract_first_name("Наташа Кожа") == "Наташа"
    assert extract_first_name("Екатерина Уход") == "Екатерина"
    assert extract_first_name("Марина (Чистка)") == "Марина"
    assert extract_first_name("Ирина (Новочеркасск)") == "Ирина"
    assert extract_first_name("Настя (Маникюр Грация)") == "Настя"
    assert extract_first_name("Наталия (Ультразвуковая чистка)") == "Наталия"
    assert extract_first_name("Анна (Ботулинотерапия / Токсин)") == "Анна"
    assert extract_first_name("Клиент (+7 988 946-37-79)") == "Клиент"
    assert extract_first_name("Лид со звонка (6655)") == "Клиент"


def test_extract_first_name_formatting():
    """Проверка правильной капитализации и обработки дефисов."""
    assert extract_first_name("анна-мария") == "Анна-Мария"
    assert extract_first_name("марина боброва") == "Марина"
    assert extract_first_name("") == "Клиент"
    assert extract_first_name(None) == "Клиент"


def test_generate_personalized_message_with_smart_name():
    """Тестирование генерации сообщения для клиента 'Боброва Марина'."""
    client = {
        "name": "Боброва Марина",
        "phone": "79885303777",
        "balance": "Депозит: 0,00 р."
    }
    prompt = "Пришла осень — идеальное время для крема с ретинолом. Ждем вас на процедуру!"
    
    # 1. По умолчанию с именем: должно быть 'Здравствуйте, Марина! 🌸', а НЕ 'Боброва'!
    msg = generate_personalized_message_salon(client, prompt=prompt, business_type="gladkaya")
    assert "Здравствуйте, Марина! 🌸" in msg
    assert "Боброва" not in msg

    # 2. С явным тегом {имя}
    prompt_tag = "Привет, {имя}! Рады вас видеть."
    msg_tag = generate_personalized_message_salon(client, prompt=prompt_tag, business_type="gladkaya")
    assert "Привет, Марина!" in msg_tag
    assert "Боброва" not in msg_tag

    # 3. При include_name=False (чекбокс 'По имени' снят)
    msg_no_name = generate_personalized_message_salon(client, prompt=prompt, business_type="gladkaya", include_name=False)
    assert "Здравствуйте! 🌸" in msg_no_name
    assert "Марина" not in msg_no_name
    assert "Боброва" not in msg_no_name


def test_extract_first_name_case_normalization_and_order():
    """
    Тестирование нормализации косвенных падежей и произвольного порядка слов:
    - 'Иванова Татьяна' / 'Татьяна Иванова'
    - 'Иванова Татьяны' / 'Ивановой Татьяны' / 'Татьяне Ивановой'
    - Нетипичные фамилии: 'Гончар Татьяна', 'Шевченко Татьяна'
    - Защита имен на -ина: 'Дарина Иванова', 'Иванова Дарина'
    - Мужские падежи: 'Смирнова Сергея', 'Сергею Смирнову'
    """
    # Пользовательский сценарий: «Иванова Татьяны» -> «Татьяна»
    assert extract_first_name("Иванова Татьяна") == "Татьяна"
    assert extract_first_name("Татьяна Иванова") == "Татьяна"
    assert extract_first_name("Иванова Татьяны") == "Татьяна"
    assert extract_first_name("Ивановой Татьяны") == "Татьяна"
    assert extract_first_name("Татьяне Ивановой") == "Татьяна"
    assert extract_first_name("Иванову Татьяну") == "Татьяна"

    # Нетипичные фамилии (без стандартных суффиксов)
    assert extract_first_name("Гончар Татьяна") == "Татьяна"
    assert extract_first_name("Татьяна Гончар") == "Татьяна"
    assert extract_first_name("Коваль Татьяна") == "Татьяна"
    assert extract_first_name("Шевченко Татьяна") == "Татьяна"
    assert extract_first_name("Папкова Татьяна Геннадьевна уч") == "Татьяна"

    # Защита от ложного распознавания имен на -ина как фамилий
    assert extract_first_name("Дарина Иванова") == "Дарина"
    assert extract_first_name("Иванова Дарина") == "Дарина"
    assert extract_first_name("Регина Петрова") == "Регина"
    assert extract_first_name("Полина Смирнова") == "Полина"
    assert extract_first_name("Марина Соколова") == "Марина"

    # Мужские имена в косвенных падежах
    assert extract_first_name("Смирнова Сергея") == "Сергей"
    assert extract_first_name("Сергею Смирнову") == "Сергей"
    assert extract_first_name("Иваном Петровым") == "Иван"
    assert extract_first_name("Алексея Сидорова") == "Алексей"


def test_generate_personalized_message_for_ivanova_tatyany():
    """Тестирование генерации черновика для реального кейса пользователя: 'Иванова Татьяны'."""
    client = {
        "name": "Иванова Татьяны",
        "phone": "79991234567",
        "balance": "Депозит: 0,00 р."
    }
    prompt = "Для вас действует специальное предложение на уход за кожей!"

    # Должно подставляться нормализованное имя Татьяна в именительном падеже
    msg = generate_personalized_message_salon(client, prompt=prompt, business_type="gladkaya")
    assert "Здравствуйте, Татьяна! 🌸" in msg
    assert "Иванова" not in msg
    assert "Татьяны" not in msg

    # Подстановка в тег {имя}
    prompt_with_tag = "Добрый день, {имя}! Рады сообщить о новинках."
    msg_with_tag = generate_personalized_message_salon(client, prompt=prompt_with_tag, business_type="gladkaya")
    assert "Добрый день, Татьяна!" in msg_with_tag
    assert "Иванова" not in msg_with_tag


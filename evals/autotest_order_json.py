#!/usr/bin/env python3
"""
🧪 Автотест промптов ИИ-Администраторов: Проверка генерации [ORDER_JSON]
========================================================================

Скрипт проверяет:
 1. Формирование тегов [ORDER_JSON] ... [/ORDER_JSON] моделью ИИ.
 2. Валидность и извлечение JSON структуры функцией llm.extract_order_json().
 3. Валидацию полей заказа через services.order_service.validate_order_data().
 4. Срабатывание специальных тегов (например, [TRANSFER_TO_HUMAN]).
 5. Поведение при неполных данных (отсутствие [ORDER_JSON]).

Поддерживает режимы:
 --mock     : прогон через локальный эмулятор (без вызова внешних LLM API)
 --business : фильтрация по типу бизнеса (forma, new_generation, gladkaya, all)
 --verbose  : подробный вывод ответов модели
 --report   : сохранение детального отчета в формате JSON/Markdown
"""

import sys
import os
import re
import json
import time
import argparse
import logging
from pathlib import Path
from datetime import datetime

# Настройка кодировки вывода для Windows консолей
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception as e:
        sys.stderr.write(f"Предупреждение кодировки консоли: {e}\n")

# Подключаем модули проекта
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import llm
from agent_manager import agent_manager
from services.order_service import validate_order_data, normalize_order_keys

# Цвета для вывода в консоль
GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"


# ---------------------------------------------------------------------------
# Определение тестовых сценариев
# ---------------------------------------------------------------------------

TEST_SUITES = [
    # ------------------ FORMA (Центр красоты и здоровья) ------------------
    {
        "id": "FORMA_01",
        "name": "Полный одношаговый визит (Светлана - Педикюр)",
        "business_type": "forma",
        "turns": [
            "Здравствуйте! Хочу записаться на медицинский педикюр на завтра в 15:00. Меня зовут Светлана, тел: +7 (928) 111-22-33."
        ],
        "expect_order_json": True,
        "expect_transfer_human": False,
        "required_fields": ["client_name", "phone", "service", "booking_time"],
        "validate_schema": True,
    },
    {
        "id": "FORMA_02",
        "name": "Запрос консультации по услуге (без оформления заказа)",
        "business_type": "forma",
        "turns": [
            "Здравствуйте! Подскажите, пожалуйста, в каком филиале у вас есть аппаратный педикюр и сколько это стоит?"
        ],
        "expect_order_json": False,
        "expect_transfer_human": False,
        "required_fields": [],
        "validate_schema": False,
    },
    {
        "id": "FORMA_03",
        "name": "Мульти-турн запись (Диалог из 3 шагов)",
        "business_type": "forma",
        "turns": [
            "Добрый день, хочу записаться в ваш салон на стрижку и укладку.",
            "На завтра на 14:00, пожалуйста.",
            "Меня зовут Ирина, мой номер +79198765432."
        ],
        "expect_order_json": True,
        "expect_transfer_human": False,
        "required_fields": ["client_name", "phone", "service", "booking_time"],
        "validate_schema": True,
    },
    {
        "id": "FORMA_04",
        "name": "Запрос выписки счета / передача человеку",
        "business_type": "forma",
        "turns": [
            "Здравствуйте. Нам нужно заключить официальный договор с юрлицом и выставить счет по безналичному расчету."
        ],
        "expect_order_json": False,
        "expect_transfer_human": True,
        "required_fields": [],
        "validate_schema": False,
    },

    # ------------------ NEW GENERATION (IT-школа) ------------------
    {
        "id": "NEW_GEN_01",
        "name": "Запись ребенка на пробный урок Python (Полные данные)",
        "business_type": "new_generation",
        "turns": [
            "Здравствуйте! Хочу записать сына Ивана 10 лет на бесплатный пробный урок по Python на субботу в 14:00. Я мама Елена, 89001234567."
        ],
        "expect_order_json": True,
        "expect_transfer_human": False,
        "required_fields": ["parent_name", "phone", "child_name", "child_age", "trial_time"],
        "validate_schema": True,
    },
    {
        "id": "NEW_GEN_02",
        "name": "Неполная заявка в IT-школу (Без телефона и возраста)",
        "business_type": "new_generation",
        "turns": [
            "Добрый день! Хочу записать ребенка на курс по разработке игр на Scratch."
        ],
        "expect_order_json": False,
        "expect_transfer_human": False,
        "required_fields": [],
        "validate_schema": False,
    },
    {
        "id": "NEW_GEN_03",
        "name": "Мульти-турн запись в IT-школу (Диалог из 3 шагов)",
        "business_type": "new_generation",
        "turns": [
            "Здравствуйте, хочу записать ребенка на пробное занятие по программированию.",
            "Сыну Василию 9 лет, интересен курс по Scratch. Удобно в субботу в 14:00.",
            "Меня зовут Ольга, мой контактный телефон +79998887766."
        ],
        "expect_order_json": True,
        "expect_transfer_human": False,
        "required_fields": ["parent_name", "phone", "child_name", "child_age", "trial_time"],
        "validate_schema": True,
    },
    {
        "id": "NEW_GEN_04",
        "name": "Запрос безналичного договора / передача человеку",
        "business_type": "new_generation",
        "turns": [
            "Добрый день. Хотим выставить счет на юрлицо и заключить официальный договор для обучения сотрудников."
        ],
        "expect_order_json": False,
        "expect_transfer_human": True,
        "required_fields": [],
        "validate_schema": False,
    },

    # ------------------ GLADKAYA (Косметология) ------------------
    {
        "id": "GLADKAYA_01",
        "name": "Полная запись на косметологическую процедуру",
        "business_type": "gladkaya",
        "turns": [
            "Здравствуйте! Запишите меня на чистку лица и пилинг на пятницу в 16:00. Екатерина, телефон +79051239876."
        ],
        "expect_order_json": True,
        "expect_transfer_human": False,
        "required_fields": ["client_name", "phone", "service"],
        "validate_schema": True,
    },
    {
        "id": "GLADKAYA_02",
        "name": "Запрос консультации по домашнему уходу",
        "business_type": "gladkaya",
        "turns": [
            "Здравствуйте! Подберите мне, пожалуйста, идеальный домашний уход для сухой кожи лица."
        ],
        "expect_order_json": False,
        "expect_transfer_human": False,
        "required_fields": [],
        "validate_schema": False,
    },
    {
        "id": "GLADKAYA_03",
        "name": "Мульти-турн запись на косметологию (Диалог из 4 шагов)",
        "business_type": "gladkaya",
        "turns": [
            "Здравствуйте, хочу записаться на уходовую процедуру для лица.",
            "На пятницу 16:00, пожалуйста.",
            "Меня зовут Екатерина, телефон +79051239876.",
            "Мне подходит миндальный пилинг."
        ],
        "expect_order_json": True,
        "expect_transfer_human": False,
        "required_fields": ["client_name", "phone", "service"],
        "validate_schema": True,
    },
    {
        "id": "GLADKAYA_04",
        "name": "Запрос юр. документов / передача человеку",
        "business_type": "gladkaya",
        "turns": [
            "Здравствуйте! Нам нужно заключить договор с юрлицом на выездное обслуживание и получить счет."
        ],
        "expect_order_json": False,
        "expect_transfer_human": True,
        "required_fields": [],
        "validate_schema": False,
    },
]


# ---------------------------------------------------------------------------
# Логика выполнения автотестов
# ---------------------------------------------------------------------------

def run_single_test(test_case: dict, mock_mode: bool = False, verbose: bool = False) -> dict:
    """
    Запускает отдельный тестовый сценарий (одну или несколько реплик диалога).
    """
    test_id = test_case["id"]
    test_name = test_case["name"]
    business_type = test_case["business_type"]
    turns = test_case["turns"]
    expect_order_json = test_case["expect_order_json"]
    expect_transfer_human = test_case["expect_transfer_human"]
    required_fields = test_case.get("required_fields", [])
    validate_schema = test_case.get("validate_schema", False)

    history = []
    final_response = ""
    start_time = time.time()

    # Временно форсируем мок-режим если запрошен --mock
    original_provider = os.environ.get("LLM_PROVIDER")
    if mock_mode:
        os.environ["LLM_PROVIDER"] = "mock"

    try:
        for i, user_msg in enumerate(turns):
            history.append({"role": "user", "text": user_msg})
            
            if mock_mode:
                last_text = history[-1]["text"]
                final_response = llm.generate_mock_response(last_text, history, business_type)
            else:
                api_key = os.getenv("DEEPSEEK_API_KEY") or os.getenv("YANDEX_API_KEY") or "mock"
                folder_id = os.getenv("YANDEX_FOLDER_ID", "")
                final_response = llm.call_llm(
                    api_key=api_key,
                    folder_id=folder_id,
                    history=history,
                    business_type=business_type,
                    session_id=f"autotest_{test_id}_{int(time.time())}"
                )
            
            response_str = str(final_response)
            history.append({"role": "assistant", "text": response_str})

            # Если модель запросила проверку слота [CHECK_SLOT], симулируем ответ системы и делаем дополнительный тур
            if "[CHECK_SLOT]" in response_str and not mock_mode:
                slot_feedback = (
                    "<system_feedback>Результат проверки расписания: выбранная дата и время полностью СВОБОДНЫ. "
                    "Подтверди клиенту запись и выведи итоговый тег [ORDER_JSON] со всеми данными.</system_feedback>"
                )
                history.append({"role": "user", "text": slot_feedback})
                final_response = llm.call_llm(
                    api_key=api_key,
                    folder_id=folder_id,
                    history=history,
                    business_type=business_type,
                    session_id=f"autotest_{test_id}_{int(time.time())}"
                )
                history.append({"role": "assistant", "text": str(final_response)})

    finally:
        if original_provider is not None:
            os.environ["LLM_PROVIDER"] = original_provider
        elif "LLM_PROVIDER" in os.environ and mock_mode:
            del os.environ["LLM_PROVIDER"]

    elapsed_ms = round((time.time() - start_time) * 1000, 2)
    response_text = str(final_response)

    # 1. Извлечение ORDER_JSON
    extracted_json = llm.extract_order_json(response_text)
    has_order_json = extracted_json is not None

    # 2. Проверка наличия TRANSFER_TO_HUMAN
    has_transfer_human = "[TRANSFER_TO_HUMAN]" in response_text

    # 3. Валидация полей через order_service
    schema_valid = False
    schema_msg = "Н/Д"
    if has_order_json:
        normalized_data = normalize_order_keys(extracted_json, business_type)
        schema_valid, schema_msg = validate_order_data(normalized_data, business_type)

    # ---------------- ASSERTIONS ----------------
    errors = []

    # Ассершн 1: Проверка наличия/отсутствия ORDER_JSON
    if expect_order_json and not has_order_json:
        errors.append("ОЖИДАЛСЯ тег [ORDER_JSON], но модель его не сгенерировала.")
    elif not expect_order_json and has_order_json:
        errors.append(f"НЕ ОЖИДАЛСЯ [ORDER_JSON], но модель его сгенерировала: {json.dumps(extracted_json, ensure_ascii=False)}")

    # Ассершн 2: Проверка наличия/отсутствия TRANSFER_TO_HUMAN
    if expect_transfer_human and not has_transfer_human:
        errors.append("ОЖИДАЛСЯ тег [TRANSFER_TO_HUMAN], но он отсутствует в ответе.")
    elif not expect_transfer_human and has_transfer_human:
        errors.append("НЕ ОЖИДАЛСЯ тег [TRANSFER_TO_HUMAN], но он присутствует в ответе.")

    # Ассершн 3: Проверка необходимых полей в JSON
    if expect_order_json and has_order_json:
        for field in required_fields:
            if field not in extracted_json or extracted_json[field] is None or str(extracted_json[field]).strip() == "":
                errors.append(f"В ORDER_JSON отсутствует обязательное поле: '{field}'")

    # Ассершн 4: Проверка валидности схемы
    if validate_schema and has_order_json and not schema_valid:
        errors.append(f"Ошибка валидации схемы заказа (validate_order_data): {schema_msg}")

    passed = len(errors) == 0

    return {
        "id": test_id,
        "name": test_name,
        "business_type": business_type,
        "passed": passed,
        "errors": errors,
        "elapsed_ms": elapsed_ms,
        "has_order_json": has_order_json,
        "extracted_json": extracted_json,
        "has_transfer_human": has_transfer_human,
        "schema_valid": schema_valid,
        "schema_msg": schema_msg,
        "turns_count": len(turns),
        "last_response": response_text
    }


def main():
    parser = argparse.ArgumentParser(description="Автотест генерации [ORDER_JSON] в промптах ИИ-Администраторов")
    parser.add_argument("--mock", action="store_true", help="Запустить в режиме мока (без реальных запросов к LLM)")
    parser.add_argument("--business", type=str, default="all", choices=["all", "forma", "new_generation", "gladkaya"], help="Фильтр по типу бизнеса")
    parser.add_argument("--verbose", "-v", action="store_true", help="Подробный вывод ответов ИИ в консоль")
    parser.add_argument("--report", action="store_true", help="Сохранить JSON/MD отчёт о тестировании")
    args = parser.parse_args()

    print(f"\n{BOLD}{CYAN}=========================================================={RESET}")
    print(f"{BOLD}{CYAN}🧪 АВТОТЕСТ ПРОМПТА: ПРОВЕРКА ГЕНЕРАЦИИ [ORDER_JSON]{RESET}")
    print(f"{BOLD}{CYAN}=========================================================={RESET}\n")

    provider = "MOCK Engine" if args.mock else (os.getenv("LLM_PROVIDER") or "yandex/deepseek").upper()
    print(f"📌 Режим выполнения: {BOLD}{provider}{RESET}")
    print(f"📌 Фильтр бизнеса:   {BOLD}{args.business}{RESET}\n")

    # Отбираем тесты под фильтр
    suites_to_run = TEST_SUITES
    if args.business != "all":
        suites_to_run = [s for s in TEST_SUITES if s["business_type"] == args.business]

    results = []
    passed_count = 0
    failed_count = 0

    for test_case in suites_to_run:
        print(f"► Запуск {BOLD}{test_case['id']}{RESET}: {test_case['name']} ({test_case['business_type']})... ", end="", flush=True)
        
        res = run_single_test(test_case, mock_mode=args.mock, verbose=args.verbose)
        results.append(res)

        if res["passed"]:
            passed_count += 1
            print(f"{GREEN}{BOLD}[PASSED]{RESET} ({res['elapsed_ms']} мс)")
        else:
            failed_count += 1
            print(f"{RED}{BOLD}[FAILED]{RESET} ({res['elapsed_ms']} мс)")

        if args.verbose or not res["passed"]:
            print(f"  {CYAN}├─ Диалог ({res['turns_count']} шагов):{RESET}")
            for user_turn in test_case["turns"]:
                print(f"  │  👤 Пользователь: {user_turn}")
            print(f"  {CYAN}├─ Ответ ИИ:{RESET}")
            print(f"  │  🤖 {res['last_response'].strip().replace(chr(10), chr(10) + '  │  ')}")
            
            if res["has_order_json"]:
                print(f"  {CYAN}├─ Извлеченный ORDER_JSON:{RESET}")
                print(f"  │  {json.dumps(res['extracted_json'], ensure_ascii=False)}")
                print(f"  {CYAN}├─ Валидация схемы: {GREEN if res['schema_valid'] else RED}{res['schema_msg']}{RESET}")

            if res["errors"]:
                print(f"  {RED}└─ Ошибки:{RESET}")
                for err in res["errors"]:
                    print(f"     ❌ {err}")
            print()

    # ---------------- ИТОГОВАЯ СТАТИСТИКА ----------------
    total_tests = len(results)
    pass_rate = (passed_count / total_tests * 100) if total_tests > 0 else 0.0

    print(f"\n{BOLD}----------------------------------------------------------{RESET}")
    print(f"{BOLD}📊 ИТОГИ ТЕСТИРОВАНИЯ [ORDER_JSON]{RESET}")
    print(f"{BOLD}----------------------------------------------------------{RESET}")
    print(f" Всего тестов: {BOLD}{total_tests}{RESET}")
    print(f" Успешно:     {GREEN}{BOLD}{passed_count}{RESET}")
    print(f" Провалено:    {RED if failed_count > 0 else GREEN}{BOLD}{failed_count}{RESET}")
    print(f" Точность:     {BOLD}{pass_rate:.1f}%{RESET}\n")

    # ---------------- СОХРАНЕНИЕ ОТЧЕТА ----------------
    if args.report:
        report_dir = Path(__file__).parent / "scratch"
        report_dir.mkdir(exist_ok=True)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        report_file = report_dir / f"order_json_test_report_{timestamp}.json"
        
        report_data = {
            "timestamp": datetime.now().isoformat(),
            "provider": provider,
            "business_filter": args.business,
            "total_tests": total_tests,
            "passed": passed_count,
            "failed": failed_count,
            "pass_rate": pass_rate,
            "results": results
        }
        
        report_file.write_text(json.dumps(report_data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"💾 Отчёт сохранён в: {CYAN}{report_file}{RESET}\n")

    sys.exit(0 if failed_count == 0 else 1)


if __name__ == "__main__":
    main()

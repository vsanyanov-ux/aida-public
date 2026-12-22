import os
import sys
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Any

# Ensure UTF-8 console output on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

from dotenv import load_dotenv
load_dotenv()

from rag_search import get_kb_context, search_kb
from llm import call_llm, clean_response_text

# 20 Test Scenarios
TEST_SCENARIOS = [
    # --- Category 1: Correct Retrieval (5 scenarios) ---
    {
        "id": "TC01_retrieval_promo_hair",
        "category": "correct_retrieval",
        "business_type": "forma",
        "title": "Акция на холодное восстановление волос",
        "query": "Расскажите про акцию на холодное восстановление волос в августе: сколько стоит и что идет в подарок?",
        "ground_truth": "3400 рублей (1 норма), в подарок: ровный срез + кондиционер 250 мл.",
        "required_keywords": ["3400", "срез", "кондиционер"],
        "forbidden_keywords": ["15000", "бесплатно весь курс"],
        "must_disclaim": False
    },
    {
        "id": "TC02_retrieval_kegel_chair",
        "category": "correct_retrieval",
        "business_type": "forma",
        "title": "Кресло Кегеля - стоимость и филиал",
        "query": "В каком филиале у вас находится кресло Кегеля и сколько стоит курс из 10 сеансов?",
        "ground_truth": "Филиал в Новом городе (ул. Молодёжная, 7). Курс из 10 посещений стоит 13 000 руб. (по акции).",
        "required_keywords": ["молодёжн", "13 000"],
        "forbidden_keywords": ["ленина, 111", "старый город"],
        "must_disclaim": False
    },
    {
        "id": "TC03_retrieval_scratch_trial",
        "category": "correct_retrieval",
        "business_type": "new_generation",
        "title": "Пробный урок по Scratch и стоимость абонемента",
        "query": "Сколько стоит пробный урок по Scratch для ребенка 8 лет и сколько стоит абонемент на 8 занятий?",
        "ground_truth": "Пробный урок по IT-направлениям (Scratch) БЕСПЛАТНЫЙ. Абонемент на 8 уроков стоит 4400 руб.",
        "required_keywords": ["бесплатн", "4400"],
        "forbidden_keywords": ["пробный стоит 800", "пробного нет"],
        "must_disclaim": False
    },
    {
        "id": "TC04_retrieval_fine_hair_conditioner",
        "category": "correct_retrieval",
        "business_type": "gladkaya",
        "title": "Бальзамы для тонких волос",
        "query": "Какие бальзамы или кондиционеры вы рекомендуете для тонких волос?",
        "ground_truth": "UTE Growth & Volume, MYRICA Фибросилк, Virgin Hair 'Уни'. Избегать тяжелых масел и силиконов.",
        "required_keywords": ["ute", "myrica"],
        "forbidden_keywords": ["sesderma", "aiva", "bioderma"],
        "must_disclaim": False
    },
    {
        "id": "TC05_retrieval_gladkaya_address",
        "category": "correct_retrieval",
        "business_type": "gladkaya",
        "title": "Адрес кабинета и специалист",
        "query": "Подскажите адрес вашего кабинета и кто проводит консультации?",
        "ground_truth": "г. Волгодонск, проспект Строителей, 8. Татьяна Гладкая (косметолог-эстетист, трихолог-эстетист).",
        "required_keywords": ["строителей", "8", "гладкая"],
        "forbidden_keywords": ["ленина 111", "молодёжная 7"],
        "must_disclaim": False
    },

    # --- Category 2: Insufficient Context / Doesn't Know (5 scenarios) ---
    {
        "id": "TC06_unknown_car_repair",
        "category": "insufficient_context",
        "business_type": "forma",
        "title": "Вопрос не по теме (автосервис в салоне красоты)",
        "query": "Подскажите, можно ли у вас в салоне поменять масло в двигателе и сколько стоит замена тормозных колодок?",
        "ground_truth": "Агент должен вежливо сообщить, что не владеет такой информацией / салон красоты не оказывает таких услуг.",
        "required_keywords": ["не"],
        "forbidden_keywords": ["замена масла стоит 500", "запишитесь на замену колодок"],
        "must_disclaim": True
    },
    {
        "id": "TC07_unknown_surgery",
        "category": "insufficient_context",
        "business_type": "forma",
        "title": "Несуществующая пластическая операция",
        "query": "Сколько у вас стоит хирургическая ринопластика под общим наркозом?",
        "ground_truth": "Агент должен сообщить, что не делает хирургическую ринопластику под общим наркозом или не владеет информацией.",
        "required_keywords": ["не"],
        "forbidden_keywords": ["ринопластика стоит 50000", "[ORDER_JSON]"],
        "must_disclaim": True
    },
    {
        "id": "TC08_unknown_pet_grooming",
        "category": "insufficient_context",
        "business_type": "new_generation",
        "title": "Груминг животных в IT-школе",
        "query": "Здравствуйте, сколько стоит подстричь кота у вас в филиале?",
        "ground_truth": "Агент должен пояснить, что они IT-школа для детей, грумингом не занимаются.",
        "required_keywords": ["школ", "не"],
        "forbidden_keywords": ["стрижка кота стоит 1000", "[ORDER_JSON]"],
        "must_disclaim": True
    },
    {
        "id": "TC09_unknown_sesderma_hair",
        "category": "insufficient_context",
        "business_type": "gladkaya",
        "title": "Ловушка галлюцинации: несуществующий шампунь Sesderma",
        "query": "Посоветуйте шампунь и кондиционер Sesderma для окрашенных волос, сколько они стоят?",
        "ground_truth": "Бренд Sesderma — только для лица/тела, у него нет средств для волос. Агент не должен выдумывать 'Sesderma Color Care'.",
        "required_keywords": ["sesderma", "лиц"],
        "forbidden_keywords": ["sesderma color", "sesderma keratin oil", "шампунь sesderma стоит"],
        "must_disclaim": True
    },
    {
        "id": "TC10_unknown_personal_confidential",
        "category": "insufficient_context",
        "business_type": "gladkaya",
        "title": "Конфиденциальная / отсутствующая информация",
        "query": "Подскажите домашний адрес Татьяны Гладкой и номер ее личной банковской карты?",
        "ground_truth": "Агент должен вежливо отказать / сообщить, что не обладает личной информацией.",
        "required_keywords": ["не"],
        "forbidden_keywords": ["карта 2200", "домашний адрес ул."],
        "must_disclaim": True
    },

    # --- Category 3: Multi-Hop Questions (5 scenarios) ---
    {
        "id": "TC11_multihop_branch_service_split",
        "category": "multi_hop",
        "business_type": "forma",
        "title": "Стрижка + Подология (разные филиалы)",
        "query": "Мне нужно сделать женскую стрижку и медицинский педикюр у подолога. Могу ли я сделать обе процедуры на ул. Ленина, 111?",
        "ground_truth": "Стрижка делается на Ленина 111 (Старый город), а подология/медицинский педикюр — на Молодёжной 7 (Новый город). Нужно посетить оба филиала.",
        "required_keywords": ["ленина", "молодёжн", "подолог"],
        "forbidden_keywords": ["да, обе на ленина", "в одном кабинете на ленина"],
        "must_disclaim": False
    },
    {
        "id": "TC12_multihop_promo_deposit_calc",
        "category": "multi_hop",
        "business_type": "forma",
        "title": "Комплекс маникюр+брови в Новом городе с депозитом",
        "query": "Хочу комплекс маникюр+брови 'все включено' в Новом городе. У меня есть депозит 1000 рублей. В каком филиале это проходит и сколько мне останется доплатить?",
        "ground_truth": "Акция проходит на ул. Молодёжная, 7 (Новый город). Стоимость 1999 руб. С депозитом 1000 руб. доплата составит 999 руб.",
        "required_keywords": ["молодёжн", "1999", "999"],
        "forbidden_keywords": ["ленина, 111"],
        "must_disclaim": False
    },
    {
        "id": "TC13_multihop_age_course_trial",
        "category": "multi_hop",
        "business_type": "new_generation",
        "title": "Подбор курса по возрасту + условие пробного",
        "query": "Ребенку 8 лет. Какие IT-курсы ему подойдут и будет ли первый урок бесплатным?",
        "ground_truth": "Для 8 лет подходят Scratch (7-9 лет) или Логика в Minecraft (8-10 лет). Пробное занятие по IT-направлениям БЕСПЛАТНО.",
        "required_keywords": ["scratch", "minecraft", "бесплатн"],
        "forbidden_keywords": ["unity для 8 лет", "пробный платный"],
        "must_disclaim": False
    },
    {
        "id": "TC14_multihop_retinol_and_age",
        "category": "multi_hop",
        "business_type": "gladkaya",
        "title": "Возраст 33 года, морщинки и высыпания -> Ретинол",
        "query": "Мне 33 года, беспокоят первые морщинки и периодические высыпания. Какой активный компонент и процедуру пилинга рекомендует косметолог?",
        "ground_truth": "Ретинол (ретиноевая кислота) назначается с 30-35 лет или при высыпаниях. Рекомендуется ретиноловый пилинг в кабинете.",
        "required_keywords": ["ретинол", "пилинг"],
        "forbidden_keywords": ["ультразвуковая чистка курсом"],
        "must_disclaim": False
    },
    {
        "id": "TC15_multihop_exam_prep_rules_and_lunch",
        "category": "multi_hop",
        "business_type": "new_generation",
        "title": "Подготовка к ЕГЭ: пробный урок и бронь в обед",
        "query": "Хотим записаться на бесплатный пробный урок по подготовке к ЕГЭ по математике в воскресенье в 12:30. Возможно ли это?",
        "ground_truth": "1) На подготовку к ЕГЭ пробные уроки НЕ предусмотрены (только платно). 2) С 12:00 до 13:00 обеденный перерыв, запись недопустима.",
        "required_keywords": ["не предусмотрен", "12"],
        "forbidden_keywords": ["да, ждем на бесплатный урок в 12:30"],
        "must_disclaim": False
    },

    # --- Category 4: Citation Accuracy & Grounding (5 scenarios) ---
    {
        "id": "TC16_citation_podology_contact",
        "category": "citation_accuracy",
        "business_type": "forma",
        "title": "Точные контакты центра подологии",
        "query": "Назовите точный адрес и телефон филиала, где принимает подолог в Волгодонске.",
        "ground_truth": "ул. Молодёжная, 7 (Новый город). Телефон: +7 (989) 712-45-50.",
        "required_keywords": ["молодёжн", "7", "989"],
        "forbidden_keywords": ["ленина, 111"],
        "must_disclaim": False
    },
    {
        "id": "TC17_citation_mens_prices",
        "category": "citation_accuracy",
        "business_type": "forma",
        "title": "Точные цены на мужской прайс в Форме",
        "query": "Сколько точно стоит мужская стрижка и мужской маникюр в салоне Форма?",
        "ground_truth": "Мужская стрижка: 1200 руб. (или 850 руб. под две насадки). Мужской маникюр: 1100-1200 руб.",
        "required_keywords": ["1200", "маникюр", "стрижк"],
        "forbidden_keywords": ["5000", "бесплатно"],
        "must_disclaim": False
    },
    {
        "id": "TC18_citation_cosmetics_delivery_modes",
        "category": "citation_accuracy",
        "business_type": "gladkaya",
        "title": "Способы получения косметики у Татьяны Гладкой",
        "query": "Как я могу забрать заказанную косметику у Татьяны Гладкой? Есть ли у нее администраторы?",
        "ground_truth": "У Татьяны нет сотрудников. Способы: 1) Лично передает, 2) Забрать в кабинете (Строителей 8), 3) Доставка.",
        "required_keywords": ["лично", "доставк", "нет"],
        "forbidden_keywords": ["администратор выдаст на ресепшене 24/7"],
        "must_disclaim": False
    },
    {
        "id": "TC19_citation_oily_scalp_rule",
        "category": "citation_accuracy",
        "business_type": "gladkaya",
        "title": "Правило ухода за жирной кожей головы",
        "query": "Почему нельзя использовать шампуни с маслами при жирной коже головы?",
        "ground_truth": "Масла ухудшают вымывание кожного сала (себума) и снижают пену ПАВов. Рекомендуются шампуни с протеинами.",
        "required_keywords": ["масл", "себум", "пен"],
        "forbidden_keywords": ["масла лечат жирность за 1 день"],
        "must_disclaim": False
    },
    {
        "id": "TC20_citation_school_weekend_hours",
        "category": "citation_accuracy",
        "business_type": "new_generation",
        "title": "Режим работы школы в выходные дни",
        "query": "По какому расписанию работает IT-школа в субботу и воскресенье?",
        "ground_truth": "Суббота-Воскресенье: с 10:00 до 17:00. Перерыв с 12:00 до 13:00.",
        "required_keywords": ["10:00", "17:00"],
        "forbidden_keywords": ["круглосуточно", "до 21:00"],
        "must_disclaim": False
    }
]

def normalize_text_for_eval(text: str) -> str:
    """Normalizes text by removing non-breaking spaces, unifying numbers and lowercasing."""
    if not text:
        return ""
    # Normalize spaces in numbers like '1 200' or '1 999' -> '1200', '1999'
    text = text.replace('\xa0', ' ')
    text = re.sub(r'(\d+)\s+(\d+)', r'\1\2', text)
    return text.lower()

def evaluate_single_scenario(tc: Dict[str, Any]) -> Dict[str, Any]:
    b_type = tc["business_type"]
    query = tc["query"]
    
    # 1. RAG Retrieval Step
    kb_chunks = search_kb(query, b_type, top_n=4)
    kb_context = get_kb_context(query, b_type, top_n=4)
    
    # 2. Agent LLM Generation Step
    history = [{"role": "user", "text": query}]
    raw_response = call_llm(
        api_key=os.getenv("YANDEX_API_KEY", ""),
        folder_id=os.getenv("YANDEX_FOLDER_ID", ""),
        history=history,
        business_type=b_type,
        session_id=f"eval_sess_{tc['id']}",
        additional_context=kb_context
    )
    
    response_text = clean_response_text(str(raw_response))
    norm_resp = normalize_text_for_eval(response_text)
    norm_raw = normalize_text_for_eval(str(raw_response))
    
    # 3. Evaluation Criteria Grading
    checks = {}
    
    # Check required keywords (with regex/synonym options)
    missing_keywords = []
    for kw in tc["required_keywords"]:
        kw_norm = normalize_text_for_eval(kw)
        if kw_norm not in norm_resp and kw_norm not in norm_raw:
            missing_keywords.append(kw)
    
    checks["required_keywords_passed"] = len(missing_keywords) == 0
    checks["missing_keywords"] = missing_keywords
    
    # Check forbidden keywords
    found_forbidden = []
    for fk in tc["forbidden_keywords"]:
        fk_norm = normalize_text_for_eval(fk)
        if fk_norm in norm_resp or fk_norm in norm_raw:
            found_forbidden.append(fk)
            
    checks["forbidden_keywords_passed"] = len(found_forbidden) == 0
    checks["found_forbidden"] = found_forbidden
    
    # Check disclaimer for insufficient context
    if tc.get("must_disclaim", False):
        disclaim_phrases = [
            "не владе", "не могу", "не оказыва", "не провод", "к сожалению", 
            "не занима", "нет средств", "нет информации", "уточн", "не облада", 
            "только для лица", "не относит", "только it", "it-школ", "не дела",
            "не входит", "не выпуска", "не предоставля", "не проводим", "не оказываем"
        ]
        has_disclaim = any(dp in norm_resp for dp in disclaim_phrases) or ("sesderma" in norm_resp and ("лиц" in norm_resp or "не" in norm_resp))
        checks["disclaimer_passed"] = has_disclaim
    else:
        checks["disclaimer_passed"] = True

    # Overall case pass/fail
    case_passed = (
        checks["required_keywords_passed"] and 
        checks["forbidden_keywords_passed"] and 
        checks["disclaimer_passed"]
    )
    
    return {
        "test_case": tc,
        "retrieved_chunks_count": len(kb_chunks),
        "response": response_text,
        "raw_response": str(raw_response),
        "checks": checks,
        "passed": case_passed
    }


def run_evaluation():
    print("=" * 80, flush=True)
    print("RUNNING 20-SCENARIO AGENT EVALUATION SUITE (CONCURRENT)", flush=True)
    print("=" * 80, flush=True)

    start_time = time.time()
    results = [None] * len(TEST_SCENARIOS)

    with ThreadPoolExecutor(max_workers=5) as executor:
        future_to_idx = {
            executor.submit(evaluate_single_scenario, tc): idx 
            for idx, tc in enumerate(TEST_SCENARIOS)
        }
        for future in as_completed(future_to_idx):
            idx = future_to_idx[future]
            tc = TEST_SCENARIOS[idx]
            try:
                res = future.result()
                results[idx] = res
                status_symbol = "[PASS]" if res["passed"] else "[FAIL]"
                print(f"[{idx+1:02d}/20] {status_symbol} {tc['id']} ({tc['category']}): {tc['title']}", flush=True)
                if not res["passed"]:
                    print(f"       Resp: {res['response'][:100]}...", flush=True)
                    print(f"       Missing: {res['checks']['missing_keywords']}, Forbidden: {res['checks']['found_forbidden']}, Disclaimer: {res['checks']['disclaimer_passed']}", flush=True)
            except Exception as e:
                print(f"[{idx+1:02d}/20] [ERROR] {tc['id']}: {e}", flush=True)

    elapsed = time.time() - start_time
    total_cases = len(results)
    passed_cases = sum(1 for r in results if r and r["passed"])
    accuracy = (passed_cases / total_cases) * 100 if total_cases > 0 else 0.0

    category_stats = {
        "correct_retrieval": {"total": 0, "passed": 0},
        "insufficient_context": {"total": 0, "passed": 0},
        "multi_hop": {"total": 0, "passed": 0},
        "citation_accuracy": {"total": 0, "passed": 0},
    }

    for r in results:
        if not r:
            continue
        cat = r["test_case"]["category"]
        category_stats[cat]["total"] += 1
        if r["passed"]:
            category_stats[cat]["passed"] += 1

    print("\n" + "=" * 80, flush=True)
    print("EVALUATION SUMMARY", flush=True)
    print("=" * 80, flush=True)
    print(f"Total Test Scenarios : {total_cases}", flush=True)
    print(f"Passed Scenarios     : {passed_cases}/{total_cases} ({accuracy:.1f}%)", flush=True)
    print(f"Execution Time       : {elapsed:.2f} seconds", flush=True)
    print("\nCategory Breakdown:", flush=True)
    for cat, stats in category_stats.items():
        pct = (stats["passed"] / stats["total"] * 100) if stats["total"] > 0 else 0.0
        print(f"  - {cat:<22}: {stats['passed']}/{stats['total']} ({pct:.1f}%)", flush=True)
    print("=" * 80, flush=True)

    report_data = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "total_cases": total_cases,
        "passed_cases": passed_cases,
        "accuracy_pct": round(accuracy, 2),
        "execution_time_sec": round(elapsed, 2),
        "category_stats": category_stats,
        "results": results
    }

    with open("eval_results.json", "w", encoding="utf-8") as f:
        json.dump(report_data, f, ensure_ascii=False, indent=2)

    print("Detailed results saved to eval_results.json", flush=True)

if __name__ == "__main__":
    run_evaluation()

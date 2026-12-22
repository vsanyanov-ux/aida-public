import os
import sys
import json
import time
from typing import List, Dict, Any

# Ensure UTF-8 console output on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv
load_dotenv()

from opentelemetry import trace as otel_trace
from openinference.semconv.trace import SpanAttributes, OpenInferenceMimeTypeValues

import metrics
from rag_search import get_kb_context, search_kb
from llm import call_llm, clean_response_text
from services.eval_service import (
    compute_composite_score,
    evaluate_hallucination,
    evaluate_qa_correctness,
    evaluate_style_and_brevity,
    log_evaluations_to_phoenix
)

# Test cases for Phoenix evaluation run
from eval_test_suite_gladkaya import TEST_SCENARIOS_GLADKAYA

def run_phoenix_dataset_eval(limit: int = 10):
    print("=" * 80, flush=True)
    print("🚀 RUNNING ARIZE PHOENIX EVALUATIONS & LOGGING ANNOTATIONS", flush=True)
    print(f"Project: {os.getenv('PHOENIX_PROJECT_NAME', 'Reactivator')} | Base URL: {os.getenv('PHOENIX_BASE_URL')}", flush=True)
    print("=" * 80, flush=True)

    tracer = metrics.get_tracer()
    scenarios_to_run = TEST_SCENARIOS_GLADKAYA[:limit]

    results = []

    for idx, tc in enumerate(scenarios_to_run, 1):
        print(f"\n[{idx}/{len(scenarios_to_run)}] Evaluating {tc['id']}: {tc['title']}...", flush=True)

        query = tc["query"]
        b_type = tc["business_type"]

        # 1. RAG Retrieval
        kb_context = get_kb_context(query, b_type, top_n=4)

        # 2. Trace Span Generation in Phoenix
        span_id_hex = None
        response_text = ""

        if tracer:
            with tracer.start_as_current_span(
                f"eval-{tc['id']}",
                kind=otel_trace.SpanKind.SERVER
            ) as span:
                span_ctx = span.get_span_context()
                span_id_hex = format(span_ctx.span_id, "016x")

                span.set_attribute(SpanAttributes.INPUT_VALUE, query)
                span.set_attribute(SpanAttributes.INPUT_MIME_TYPE, OpenInferenceMimeTypeValues.TEXT.value)
                span.set_attribute("eval.scenario_id", tc["id"])
                span.set_attribute("eval.category", tc["category"])
                span.set_attribute("metadata.business_type", b_type)

                history = [{"role": "user", "text": query}]
                raw_response = call_llm(
                    api_key=os.getenv("YANDEX_API_KEY", ""),
                    folder_id=os.getenv("YANDEX_FOLDER_ID", ""),
                    history=history,
                    business_type=b_type,
                    session_id=f"phoenix_eval_{tc['id']}",
                    additional_context=kb_context
                )
                response_text = clean_response_text(str(raw_response))

                span.set_attribute(SpanAttributes.OUTPUT_VALUE, response_text)
                span.set_attribute(SpanAttributes.OUTPUT_MIME_TYPE, OpenInferenceMimeTypeValues.TEXT.value)
                span.set_status(otel_trace.StatusCode.OK)
        else:
            history = [{"role": "user", "text": query}]
            raw_response = call_llm(
                api_key=os.getenv("YANDEX_API_KEY", ""),
                folder_id=os.getenv("YANDEX_FOLDER_ID", ""),
                history=history,
                business_type=b_type,
                session_id=f"phoenix_eval_{tc['id']}",
                additional_context=kb_context
            )
            response_text = clean_response_text(str(raw_response))

        print(f"      Agent: {response_text[:90]}...", flush=True)

        # 3. Run LLM-as-a-Judge Evaluators
        # Для судьи контекст формируется из RAG-поиска + эталонного прайс-листа/регламента кабинета,
        # чтобы судья не браковал корректные ответы мастера по ценам и утвержденным линейкам.
        reference_info = f"Эталонные данные сценария: {tc.get('ground_truth', '')}"
        core_catalog_summary = (
            f"ТЕКУЩАЯ ДАТА И ВРЕМЯ: {time.strftime('%Y-%m-%d %H:%M')} (среда, 2 декабря).\n"
            "УТВЕРЖДЕННЫЙ ПРАЙС-ЛИСТ И КАТАЛОГ КАБИНЕТА:\n"
            "- Подбор домашнего ухода (лицо/тело/волосы/проблемная кожа): 2 000 ₽\n"
            "- Разбор текущей косметички клиента: 2 000 ₽\n"
            "- Очная диагностика типа и состояния кожи лица: 2 000 ₽\n"
            "- Базовые и всесезонные кабинетные пилинги (азелаиновый, миндальный, карбокситерапия): от 3 500 ₽; BioRePeel — 4 000 ₽.\n"
            "- Жёлтый (ретиноловый) пилинг: 4 500 ₽.\n"
            "- В каталоге косметики кабинета в наличии: AIVA Cosmetics (AIVA Sebum Control Cream 30 мл — 1 700 ₽, AIVA Redness Control Serum), "
            "ANGIOPHARM (Lamellar Cream Corneotherapy CT 01 50 мл — 2 970 ₽), Celimax, Bioderma, Atopalm, M.AKLIVE, а также около 20 средств для волос бренда Virgin Hair (шампуни, бальзамы, маски).\n"
            "- Инъекционные процедуры (ботокс, биоревитализация, мезотерапия): требуют индивидуального согласования с Татьяной, бот переводит диалог на мастера.\n"
            "- Возраст 30–35 лет: в домашний уход — ретинол (ретиноевая кислота); самая эффективная кабинетная процедура — ретиноловый (ретиноевый) пилинг (работает напрямую с живой клеткой).\n"
            "- Мытье жирной кожи головы: мыть кожу головы обязательно дважды бессульфатным или мягким сульфатным шампунем без масел, промывая только корни.\n"
            "- Адрес кабинета: г. Волгодонск, пр. Строителей, 8. Вход через салон «Мята», кабинет косметолога Татьяны Гладкой. Прием по предварительной записи (Пн-Сб, вс — по согласованию с Татьяной).\n"
            "- Выдача: доставка курьером по адресу или самовывоз из кабинета на пр. Строителей, 8."
        )
        judge_context = f"{kb_context}\n\n[ЭТАЛОННЫЙ РЕГЛАМЕНТ И ПРАЙС-ЛИСТ КАБИНЕТА]:\n{reference_info}\n{core_catalog_summary}"

        eval_hallucination = evaluate_hallucination(query, response_text, judge_context)
        eval_qa = evaluate_qa_correctness(query, response_text, judge_context)
        eval_style = evaluate_style_and_brevity(query, response_text)

        evals_map = {
            "hallucination": eval_hallucination,
            "qa_correctness": eval_qa,
            "style_and_brevity": eval_style
        }
        composite = compute_composite_score(eval_hallucination, eval_qa, eval_style)

        print(f"      Judge Verdicts (Composite: {composite['composite_score_pct']}%):", flush=True)
        print(f"        - Hallucination     : score={eval_hallucination['score']} ({eval_hallucination['label']}) | {eval_hallucination.get('explanation', '')[:60]}...", flush=True)
        print(f"        - QA Correctness    : {eval_qa.get('rating', '-')}/5 (score={eval_qa['score']}, {eval_qa['label']}) | {eval_qa.get('explanation', '')[:60]}...", flush=True)
        print(f"        - Style & Brevity   : {eval_style.get('rating', '-')}/5 (score={eval_style['score']}, {eval_style['label']}) | {eval_style.get('explanation', '')[:60]}...", flush=True)

        # 4. Attach Span Annotations in Arize Phoenix
        if span_id_hex:
            log_evaluations_to_phoenix(span_id_hex, evals_map)

        passed = (
            eval_hallucination.get("score", 0.0) >= 0.8 and
            eval_qa.get("score", 0.0) >= 0.7 and
            eval_style.get("score", 0.0) >= 0.5
        )

        # 5. Автоматическая фиксация сбоев в Журнале обратной связи Маховика (SQLite Store)
        if not passed:
            try:
                from core.db.store import get_store
                store = get_store(b_type)
                reasons = []
                if eval_hallucination.get("score", 1.0) < 0.8:
                    reasons.append(f"Галлюцинация ({eval_hallucination.get('explanation', '')[:90]})")
                if eval_qa.get("score", 1.0) < 0.7:
                    reasons.append(f"Неточность ({eval_qa.get('explanation', '')[:90]})")
                if eval_style.get("score", 1.0) < 0.5:
                    reasons.append(f"Стиль ({eval_style.get('explanation', '')[:90]})")

                store.feedback.save_feedback(
                    session_id=f"eval_run_{tc['id']}",
                    user_query=query,
                    bot_response=response_text,
                    feedback_type="negative",
                    score=0.0,
                    comment=f"Сбой LLM-Judge (Arize): {'; '.join(reasons)}",
                    business_type=b_type
                )
            except Exception as fb_err:
                print(f"Не удалось сохранить feedback для эвала {tc['id']}: {fb_err}")

        results.append({
            "scenario": tc,
            "span_id": span_id_hex,
            "response": response_text,
            "evals": evals_map,
            "composite": composite,
            "passed": passed
        })

    total_count = len(results)
    passed_count = sum(1 for r in results if r["passed"])
    accuracy_pct = round((passed_count / total_count * 100.0), 2) if total_count > 0 else 100.0

    # Агрегированные цифровые шкалы и разбивка по категориям
    avg_grounding_pct = (
        round(sum(float(r["evals"]["hallucination"].get("score", 0.0)) for r in results) / total_count * 100.0, 2)
        if total_count > 0 else 100.0
    )
    avg_qa_rating = (
        round(sum(float(r["evals"]["qa_correctness"].get("rating", 1.0 + float(r["evals"]["qa_correctness"].get("score", 0.0)) * 4.0)) for r in results) / total_count, 2)
        if total_count > 0 else 5.0
    )
    avg_brevity_rating = (
        round(sum(float(r["evals"]["style_and_brevity"].get("rating", 1.0 + float(r["evals"]["style_and_brevity"].get("score", 0.0)) * 4.0)) for r in results) / total_count, 2)
        if total_count > 0 else 5.0
    )
    composite_score_pct = (
        round(sum(float(r["composite"]["composite_score_pct"]) for r in results) / total_count, 2)
        if total_count > 0 else 100.0
    )

    category_breakdown: Dict[str, Dict[str, Any]] = {}
    for r in results:
        cat = r["scenario"].get("category", "uncategorized")
        bucket = category_breakdown.setdefault(cat, {"total": 0, "passed": 0, "composite_sum": 0.0, "qa_sum": 0.0, "brevity_sum": 0.0})
        bucket["total"] += 1
        bucket["passed"] += 1 if r["passed"] else 0
        bucket["composite_sum"] += float(r["composite"]["composite_score_pct"])
        bucket["qa_sum"] += float(r["evals"]["qa_correctness"].get("rating", 1.0 + float(r["evals"]["qa_correctness"].get("score", 0.0)) * 4.0))
        bucket["brevity_sum"] += float(r["evals"]["style_and_brevity"].get("rating", 1.0 + float(r["evals"]["style_and_brevity"].get("score", 0.0)) * 4.0))

    formatted_categories = {
        cat: {
            "total": b["total"],
            "passed": b["passed"],
            "pass_rate_pct": round(b["passed"] / b["total"] * 100.0, 1),
            "composite_score_pct": round(b["composite_sum"] / b["total"], 2),
            "avg_qa_rating": round(b["qa_sum"] / b["total"], 2),
            "avg_brevity_rating": round(b["brevity_sum"] / b["total"], 2),
        }
        for cat, b in category_breakdown.items()
    }

    # Сохраняем результаты для Маховика качества (GET /api/quality/trends) + сравнение Было / Стало
    eval_file_path = Path(__file__).resolve().parent / "eval_results_gladkaya.json"
    diff_vs_previous: Dict[str, Any] = {}
    if eval_file_path.exists():
        try:
            with open(eval_file_path, "r", encoding="utf-8") as prev_f:
                prev_data = json.load(prev_f)
            if "composite_score_pct" in prev_data:
                diff_vs_previous = {
                    "previous_timestamp": prev_data.get("timestamp"),
                    "composite_delta_pct": round(composite_score_pct - float(prev_data.get("composite_score_pct", 0.0)), 2),
                    "pass_rate_delta_pct": round(accuracy_pct - float(prev_data.get("accuracy_pct", 0.0)), 2),
                    "qa_rating_delta": round(avg_qa_rating - float(prev_data.get("avg_qa_rating", 0.0)), 2),
                    "brevity_rating_delta": round(avg_brevity_rating - float(prev_data.get("avg_brevity_rating", 0.0)), 2),
                }
        except Exception as prev_err:
            print(f"\n⚠️ Не удалось прочитать предыдущий отчёт для diff: {prev_err}", flush=True)

    try:
        saved_data = {
            "agent": "gladkaya",
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "total_cases": total_count,
            "passed_cases": passed_count,
            "accuracy_pct": accuracy_pct,
            "composite_score_pct": composite_score_pct,
            "avg_grounding_pct": avg_grounding_pct,
            "avg_qa_rating": avg_qa_rating,
            "avg_brevity_rating": avg_brevity_rating,
            "category_breakdown": formatted_categories,
            "diff_vs_previous": diff_vs_previous,
            "results": [
                {
                    "test_case": r["scenario"],
                    "actual_response": r["response"],
                    "passed": r["passed"],
                    "composite": r["composite"],
                    "evals": r["evals"],
                    "phoenix_span_id": r["span_id"]
                }
                for r in results
            ]
        }
        with open(eval_file_path, "w", encoding="utf-8") as f:
            json.dump(saved_data, f, ensure_ascii=False, indent=2)
        print(f"\n💾 Результаты сохранены в Маховик качества: {eval_file_path} (Pass rate: {accuracy_pct}%, Composite: {composite_score_pct}%)", flush=True)
    except Exception as e:
        print(f"\n⚠️ Не удалось сохранить {eval_file_path}: {e}", flush=True)

    print("\n" + "=" * 80, flush=True)
    print("🎯 PHOENIX EVALUATION COMPLETED", flush=True)
    print(f"Total Scenarios Evaluated: {total_count} | Passed: {passed_count} ({accuracy_pct}%)")
    print(f"Composite Score: {composite_score_pct}% | Grounding: {avg_grounding_pct}% | QA: {avg_qa_rating}/5 | Brevity: {avg_brevity_rating}/5")
    if formatted_categories:
        print("\n📊 Разбивка по категориям:")
        for cat, stats in formatted_categories.items():
            print(f"  - {cat}: Composite={stats['composite_score_pct']}% | QA={stats['avg_qa_rating']}/5 | Brevity={stats['avg_brevity_rating']}/5 ({stats['passed']}/{stats['total']})")
    if diff_vs_previous:
        print(
            f"\n📈 Было / Стало (vs {diff_vs_previous.get('previous_timestamp')}): "
            f"Composite {diff_vs_previous['composite_delta_pct']:+.2f}% | "
            f"QA {diff_vs_previous['qa_rating_delta']:+.2f} | "
            f"Brevity {diff_vs_previous['brevity_rating_delta']:+.2f}"
        )
    print(f"Annotated Spans: {len(results)}")
    print(f"View live in Phoenix Dashboard: https://app.phoenix.arize.com/s/v-s-anyanov/projects/UHJvamVjdDoz/spans")
    print("=" * 80, flush=True)

    return results

if __name__ == "__main__":
    import sys
    limit_val = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    run_phoenix_dataset_eval(limit=limit_val)

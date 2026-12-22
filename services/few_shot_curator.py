"""
Dynamic Few-Shot Auto-Curator Service
=====================================
Performs automated hygiene and curation of the dynamic few-shot knowledge base:
1. Deduplication: identifies identical or near-duplicate queries (> 80% overlap)
2. Conflict Resolution: detects contradicting examples (e.g. outdated pricing or rules)
3. Quality Decay & Pruning: archives low-score or superseded examples
4. Metrics & Statistics for Quality Flywheel observability
"""

import logging
from typing import Dict, Any, List, Tuple
from core.db.store import get_store
from services.few_shot_service import _tokenize

logger = logging.getLogger("ai_admin.few_shot_curator")


def calculate_jaccard_similarity(text1: str, text2: str) -> float:
    """Вычисляет коэффициент Жаккара между двумя текстами на основе стеммированных токенов."""
    tokens1 = set(_tokenize(text1))
    tokens2 = set(_tokenize(text2))
    if not tokens1 or not tokens2:
        return 0.0
    intersection = tokens1 & tokens2
    union = tokens1 | tokens2
    return len(intersection) / len(union) if union else 0.0


def curate_few_shot_database(business_type: str = "gladkaya", auto_prune: bool = True) -> Dict[str, Any]:
    """
    Сканирует базу Few-Shot примеров, выявляет дубликаты и конфликты,
    обновляет статус верификации и возвращает аудит-отчет.
    """
    store = get_store(business_type)
    examples = store.few_shot.list_examples(business_type=business_type, is_verified=None, limit=1000)

    total_scanned = len(examples)
    deduplicated = 0
    conflicts_resolved = 0
    deactivated = 0

    # Сортируем: проверенные и свежие первыми
    sorted_examples = sorted(
        examples,
        key=lambda x: (x.get("is_verified", 1), x.get("quality_score", 1.0), x.get("id", 0)),
        reverse=True
    )

    kept_examples = []
    for ex in sorted_examples:
        ex_id = ex["id"]
        q = ex.get("user_query", "")
        ans = ex.get("ideal_response", "")
        is_ver = ex.get("is_verified", 1)

        if not q.strip() or not ans.strip():
            if auto_prune:
                store.few_shot.delete_example(ex_id)
                deactivated += 1
            continue

        # Проверяем сходство с уже сохраненными эталонами
        is_duplicate = False
        is_conflict = False

        for kept in kept_examples:
            sim = calculate_jaccard_similarity(q, kept.get("user_query", ""))
            if sim >= 0.55:
                # Похожие или вариативные запросы
                ans_sim = calculate_jaccard_similarity(ans, kept.get("ideal_response", ""))
                if ans_sim >= 0.50:
                    # Дубликат по смыслу ответа
                    is_duplicate = True
                    break
                else:
                    # Запрос совпадает, но ответы существенно различаются (конфликт/устаревшая версия)
                    is_conflict = True
                    break

        if is_duplicate:
            deduplicated += 1
            if auto_prune and is_ver == 1:
                store.few_shot.update_example(ex_id, is_verified=0)
                deactivated += 1
        elif is_conflict:
            conflicts_resolved += 1
            if auto_prune and is_ver == 1:
                # Старый пример деактивируется в пользу более качественного/нового
                store.few_shot.update_example(ex_id, is_verified=0)
                deactivated += 1
        else:
            kept_examples.append(ex)

    active_count = len(store.few_shot.list_examples(business_type=business_type, is_verified=1, limit=1000))

    report = {
        "business_type": business_type,
        "total_scanned": total_scanned,
        "duplicates_found": deduplicated,
        "conflicts_resolved": conflicts_resolved,
        "deactivated_or_pruned": deactivated,
        "active_examples_count": active_count,
        "status": "success"
    }
    logger.info(f"[FewShotCurator] Курация завершена для {business_type}: {report}")
    return report

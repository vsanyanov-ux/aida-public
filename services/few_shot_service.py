import logging
import re
from typing import List, Dict, Any, Optional

from core.db.store import get_store

logger = logging.getLogger("ai_admin.few_shot_service")

# Russian stop words for token matching
STOP_WORDS = {
    "и", "в", "во", "не", "что", "он", "на", "я", "с", "со", "как", "а", "то", "все", "она",
    "так", "его", "но", "да", "ты", "к", "у", "же", "вы", "за", "бы", "по", "только", "ее",
    "мне", "было", "вот", "от", "меня", "еще", "нет", "о", "из", "ему", "теперь", "когда",
    "даже", "вдруг", "ли", "если", "уже", "или", "ни", "быть", "был", "него", "до", "вас",
    "вам", "ведь", "там", "потом", "себя", "ей", "они", "тут", "где", "есть", "надо", "ней",
    "для", "мы", "тебя", "их", "чем", "была", "сам", "чтоб", "без", "привет", "здравствуйте",
    "пожалуйста", "скажите", "подскажите", "добрый", "день"
}

try:
    from nltk.stem.snowball import RussianStemmer
    _stemmer = RussianStemmer()
except ImportError:
    _stemmer = None


def _tokenize(text: str) -> List[str]:
    """Токенизирует текст с фильтрацией стоп-слов и стеммингом."""
    if not text:
        return []
    words = re.findall(r'[a-zA-Zа-яА-ЯёЁ0-9]+', text.lower())
    tokens = []
    for w in words:
        if w in STOP_WORDS or len(w) < 2:
            continue
        stem = _stemmer.stem(w) if _stemmer else w[:5]
        tokens.append(stem)
    return tokens


def find_relevant_few_shots(
    user_query: str,
    business_type: str = "gladkaya",
    top_k: int = 2,
    min_score_threshold: float = 0.1
) -> List[Dict[str, Any]]:
    """
    Находит наиболее релевантные Few-Shot примеры для заданного запроса пользователя.
    Использует взвешенное пересечение стеммированных токенов (Jaccard / Token Overlap).
    """
    if not user_query:
        return []

    store = get_store(business_type)
    examples = store.few_shot.list_examples(business_type=business_type, is_verified=1, limit=500)
    if not examples:
        return []

    query_tokens = set(_tokenize(user_query))
    if not query_tokens:
        return []

    scored_examples = []
    for ex in examples:
        ex_query_tokens = set(_tokenize(ex.get("user_query", "")))
        ex_category_tokens = set(_tokenize(ex.get("category", "")))
        all_ex_tokens = ex_query_tokens | ex_category_tokens

        if not all_ex_tokens:
            continue

        intersection = query_tokens & all_ex_tokens
        union = query_tokens | all_ex_tokens
        
        # Jaccard similarity score
        jaccard_score = len(intersection) / len(union) if union else 0.0
        
        # Boost for quality score
        final_score = jaccard_score * float(ex.get("quality_score", 1.0))

        if final_score >= min_score_threshold:
            scored_examples.append((final_score, ex))

    # Сортируем по убыванию соответствия
    scored_examples.sort(key=lambda x: x[0], reverse=True)
    return [item[1] for item in scored_examples[:top_k]]


def get_dynamic_few_shot_prompt(
    user_query: str,
    business_type: str = "gladkaya",
    top_k: int = 2
) -> str:
    """
    Генерирует готовый текстовый блок эталонов для внедрения в системный промпт.
    """
    try:
        relevant_examples = find_relevant_few_shots(user_query, business_type=business_type, top_k=top_k)
        if not relevant_examples:
            return ""

        lines = ["\n[ПРОВЕРЕННЫЕ ЭТАЛОННЫЕ ПРИМЕРЫ (DYNAMIC FEW-SHOT)]:"]
        for idx, ex in enumerate(relevant_examples, 1):
            q = ex.get("user_query", "").strip()
            ans = ex.get("ideal_response", "").strip()
            lines.append(f"Пример {idx}:")
            lines.append(f"Вопрос клиента: \"{q}\"")
            lines.append(f"Эталонный ответ ассистента: \"{ans}\"")
            lines.append("")

        lines.append("Следуйте структуре, лаконичности и стандартам сервиса из эталонных примеров выше.\n")
        return "\n".join(lines)
    except Exception as e:
        logger.warning(f"[FewShotService] Ошибка формирования dynamic few-shot промпта: {e}")
        return ""

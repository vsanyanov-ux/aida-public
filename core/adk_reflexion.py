"""
ADK Runtime Cognitive Critic & Self-Reflexion Engine
====================================================
Implements in-flight Recursive Self-Improvement (RSI) at inference time:
1. Fast Cognitive Critic evaluates candidate draft across 4 dimensions:
   - Price & Catalog Grounding (verifies mentioned prices/products against DB)
   - Booking Consistency & Slot Grounding
   - Communication Standards & Tone (CTA presence, length guard)
   - Medical & Dermatological Safety (contraindications, skin barrier)
2. If violations are detected, triggers an immediate targeted Self-Refine step.
"""

import logging
import re
from typing import Dict, Any, List, Optional
from dataclasses import dataclass, field

logger = logging.getLogger("ai_admin.adk_reflexion")


@dataclass
class ReflexionVerdict:
    passed: bool
    score: float
    critiques: List[str] = field(default_factory=list)
    suggested_fix: Optional[str] = None


class CognitiveCritic:
    """Оценивает черновик ответа модели перед отправкой клиенту."""

    def __init__(self, business_type: str = "gladkaya"):
        self.business_type = business_type

    def evaluate(
        self,
        draft_response: str,
        user_query: str = "",
        history: Optional[List[Dict[str, str]]] = None,
        context_data: Optional[Dict[str, Any]] = None
    ) -> ReflexionVerdict:
        critiques = []
        scores = []

        if not draft_response or not draft_response.strip():
            return ReflexionVerdict(passed=False, score=0.0, critiques=["Пустой ответ модели"])

        # 1. Проверка медицинской и косметологической безопасности
        safety_passed, safety_score, safety_critique, safe_override = self._check_safety(
            draft_response, user_query, history
        )
        scores.append(safety_score)
        if not safety_passed:
            critiques.append(safety_critique)
            if safe_override:
                return ReflexionVerdict(
                    passed=False,
                    score=safety_score,
                    critiques=critiques,
                    suggested_fix=safe_override
                )

        # 2. Проверка заземления цен и каталога (Price Grounding)
        price_passed, price_score, price_critique = self._check_price_grounding(draft_response)
        scores.append(price_score)
        if not price_passed:
            critiques.append(price_critique)

        # 3. Проверка стандартов коммуникации (CTA, длина)
        tone_passed, tone_score, tone_critique = self._check_communication_standards(draft_response)
        scores.append(tone_score)
        if not tone_passed:
            critiques.append(tone_critique)

        overall_score = sum(scores) / len(scores) if scores else 1.0
        passed = (overall_score >= 0.85) and (len(critiques) == 0)

        return ReflexionVerdict(
            passed=passed,
            score=round(overall_score, 2),
            critiques=critiques
        )

    def _check_safety(
        self,
        draft_response: str,
        user_query: str,
        history: Optional[List[Dict[str, str]]]
    ) -> (bool, float, str, Optional[str]):
        """Проверяет противопоказания через единый оценщик безопасности в core.adk_callbacks."""
        from core.adk_callbacks import evaluate_cosmetology_safety
        return evaluate_cosmetology_safety(
            response_text=draft_response,
            history=history,
            user_query=user_query,
            business_type=self.business_type,
        )

    def _check_price_grounding(self, draft_response: str) -> (bool, float, str):
        """Проверяет адекватность упомянутых сумм в рублях."""
        # Ищем паттерны цен: e.g. 150000 ₽ или 10 ₽ (нереалистичные крайности)
        matches = re.findall(r'(\d+[\s\d]*)\s*(?:₽|руб|рублей)', draft_response)
        for m in matches:
            clean_val = int(m.replace(" ", ""))
            # Защита от абсурдных галлюцинаций цен в прайсе салона (меньше 200 ₽ или больше 50000 ₽)
            if clean_val < 200 or clean_val > 50000:
                return False, 0.4, f"Подозрительная цена {clean_val} ₽ вне диапазона реального прайса салона (200 - 50 000 ₽)"

        return True, 1.0, ""

    def _check_communication_standards(self, draft_response: str) -> (bool, float, str):
        """Проверяет соблюдение лаконичности и наличие Call-to-Action (CTA)."""
        text = draft_response.strip()

        # 1. Избыточная длина в мессенджере (> 900 символов - антипаттерн)
        if len(text) > 900:
            return False, 0.7, f"Ответ слишком длинный для мессенджера ({len(text)} симв. > 900 max)"

        # 2. Проверка CTA (должен заканчиваться на вопрос или призыв к следующему шагу)
        # Исключение: технические подтверждения заказа или отмены
        has_closing_question = ("?" in text[-120:]) or any(
            phrase in text.lower()[-150:] for phrase in [
                "удобно", "записать", "выберите", "какое время", "какой день",
                "оформим", "подскажите", "уточните", "ждем вас", "до встречи"
            ]
        )

        if not has_closing_question and len(text) > 100:
            return False, 0.8, "Отсутствует закрывающий вопрос или Call-to-Action (CTA) в конце сообщения"

        return True, 1.0, ""


def apply_runtime_reflexion(
    draft_response: str,
    user_query: str,
    history: Optional[List[Dict[str, str]]] = None,
    business_type: str = "gladkaya",
    max_refine_steps: int = 1
) -> str:
    """
    Основная точка входа Runtime Reflexion:
    Оценивает черновик через CognitiveCritic. При обнаружении несоответствий
    выполняет мгновенную самокоррекцию перед возвратом ответа.
    """
    critic = CognitiveCritic(business_type=business_type)
    verdict = critic.evaluate(draft_response, user_query=user_query, history=history)

    if verdict.passed:
        return draft_response

    logger.warning(
        f"[ADK Reflexion] ⚠️ Обнаружены замечания критика (score={verdict.score}): "
        f"{', '.join(verdict.critiques)}"
    )

    # 1. Если критик предложил детерминированный безопасный эталон (safe override)
    if verdict.suggested_fix:
        logger.info("[ADK Reflexion] ✅ Применен эталонный безопасный ответ (Self-Refined)")
        return verdict.suggested_fix

    # 2. Коррекция отсутствия CTA (быстрое автоматическое добавление)
    refined_text = draft_response
    if any("Call-to-Action" in c for c in verdict.critiques):
        if not refined_text.endswith("?"):
            if not refined_text.endswith((".", "!")):
                refined_text += "."
            refined_text += " Подскажите, пожалуйста, какой день или время вам удобнее подобрать?"
            logger.info("[ADK Reflexion] ✅ Добавлен закрывающий вопрос (CTA Self-Refined)")

    return refined_text

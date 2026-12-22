"""Расчёт стоимости LLM-запросов."""

import os
import logging

from metrics import calculate_cost_rub

logger = logging.getLogger(__name__)


def calculate_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> tuple[float, float]:
    """
    Calculate LLM cost directly in USD.
    Uses model-specific pricing and converts RUB to USD if needed.
    """
    usd_rate = float(os.getenv("USD_TO_RUB_RATE", 74.77))
    input_cost_rub, output_cost_rub = calculate_cost_rub(model_name, input_tokens, output_tokens)
    input_cost_usd = input_cost_rub / usd_rate
    output_cost_usd = output_cost_rub / usd_rate
    return input_cost_usd, output_cost_usd
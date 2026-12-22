"""
Модуль services/vision_service.py — Сервис компьютерного зрения для распознавания косметических средств.
Обеспечивает анализ фотографий косметики (баночки, флаконы, этикетки, составы),
присылаемых клиентками в Telegram и WhatsApp.

Архитектура:
1. Primary: deepseek-v4-flash-vision-exp (1M контекст, семейство DeepSeek V4)
"""

import os
import base64
import logging
import requests
from typing import Optional, Dict, Any
from core.config import AITUNNEL_API_KEY, AITUNNEL_BASE_URL

logger = logging.getLogger("ai_admin.vision")

COSMETICS_VISION_PROMPT = (
    "Ты — экспертный ассистент врача-косметолога. "
    "Перед тобой фотография косметического средства (упаковка, флакон, тюбик или состав на этикетке), "
    "которую прислала клиентка косметологического кабинета.\n\n"
    "Внимательно изучи изображение и выдели ключевую информацию в компактном структурированном виде:\n"
    "1. Бренд (Brand): точное название марки.\n"
    "2. Название продукта (Product Name): точное название средства на упаковке.\n"
    "3. Категория и тип (Type): например, сыворотка с гиалуроновой кислотой, увлажняющий крем, энзимная пудра, кислотный пилинг, бессульфатный шампунь, маска для волос и т.д.\n"
    "4. Назначение и тип кожи/волос (Target): для сухой/жирной/проблемной кожи, для осветленных волос, антивозрастной уход и т.д.\n"
    "5. Активные компоненты и состав INCI (Actives & Composition): ключевые активы и их концентрация/процент (если указаны на упаковке — особенно форма и % ретинола: Retinol, Retinyl Palmitate, Retinaldehyde, AHA/BHA, ниацинамид, церамиды, пептиды и др.), а также видимый перечень состава (Ingredients).\n\n"
    "Если это не косметика или изображение неразборчиво, честно напиши, что изображено или что фото смазано.\n"
    "Ответ должен быть кратким, четким, без лишней воды."
)


def _call_vision_model(model_name: str, base64_image: str, mime_type: str = "image/jpeg", timeout: int = 25) -> Optional[str]:
    """
    Вызов Vision-модели через API AI-Tunnel.
    """
    api_key = AITUNNEL_API_KEY or os.getenv("DEEPSEEK_API_KEY", "")
    if not api_key:
        logger.error("[Vision] Отсутствует API-ключ для AI Tunnel (AITUNNEL_API_KEY / DEEPSEEK_API_KEY).")
        return None

    base_url = (AITUNNEL_BASE_URL or "https://api.aitunnel.ru/v1").rstrip("/")
    url = f"{base_url}/chat/completions"

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    # Формируем data URL
    data_url = f"data:{mime_type};base64,{base64_image}"

    payload = {
        "model": model_name,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": COSMETICS_VISION_PROMPT},
                    {"type": "image_url", "image_url": {"url": data_url}}
                ]
            }
        ],
        "max_tokens": 400,
        "temperature": 0.2
    }

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=timeout)
        if response.status_code == 200:
            data = response.json()
            choices = data.get("choices", [])
            if choices and "message" in choices[0]:
                content = choices[0]["message"].get("content", "").strip()
                if content:
                    return content
            logger.warning(f"[Vision] Модель {model_name} вернула пустой результат: {data}")
        else:
            logger.warning(f"[Vision] Ошибка вызова {model_name}: HTTP {response.status_code} - {response.text[:200]}")
    except Exception as e:
        logger.warning(f"[Vision] Исключение при обращении к {model_name}: {e}")

    return None


def describe_cosmetics_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> Optional[str]:
    """
    Основной метод распознавания косметического средства по байтам изображения.
    Использует primary vision-модель deepseek-v4-flash-vision-exp.
    """
    if not image_bytes or len(image_bytes) < 100:
        logger.warning("[Vision] Передан пустой или слишком маленький поток байтов.")
        return None

    try:
        base64_image = base64.b64encode(image_bytes).decode("utf-8")
    except Exception as e:
        logger.error(f"[Vision] Ошибка кодирования изображения в base64: {e}")
        return None

    # 1. Primary: deepseek-v4-flash-vision-exp
    logger.info(f"[Vision] Распознавание косметики через primary-модель: deepseek-v4-flash-vision-exp ({len(image_bytes)} байт)...")
    result = _call_vision_model("deepseek-v4-flash-vision-exp", base64_image, mime_type=mime_type, timeout=25)
    if result:
        logger.info("[Vision] Успешно распознано через deepseek-v4-flash-vision-exp!")
        return result

    logger.warning("[Vision] Распознавание изображений через deepseek-v4-flash-vision-exp не вернуло результат.")
    return None


async def async_describe_cosmetics_image(image_bytes: bytes, mime_type: str = "image/jpeg") -> Optional[str]:
    """
    Асинхронная неблокирующая обертка для распознавания косметических средств в пуле потоков.
    Исключает задержки Event Loop при сетевых запросах к Vision API (DeepSeek V4 Vision).
    """
    import asyncio
    return await asyncio.to_thread(describe_cosmetics_image, image_bytes, mime_type=mime_type)


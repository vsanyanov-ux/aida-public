"""
Тест пайплайна компьютерного зрения (Vision Pipeline)
=====================================================
Проверяет:
1. Корректность распознавания косметических средств через services/vision_service.py
2. Обработку фотографий в диалоге Киры (process_dialog_turn) с анализом совместимости
"""

import os
import sys
import asyncio
from pathlib import Path

# Принудительно устанавливаем кодировку utf-8 для вывода в консоли Windows
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# Добавляем корень проекта в sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

from unittest.mock import patch
from services.vision_service import describe_cosmetics_image
from services.dialog_engine import process_dialog_turn
from database import store

def test_cosmetics_image_recognition():
    """Тест прямого распознавания фотографии косметического средства (изолированный от сети mock)."""
    img_path = Path("Tatyana/Правки от 14-08-26/Кондиционеры для тонких волос/IMG_1568.PNG")
    assert img_path.exists(), f"Тестовое изображение не найдено: {img_path}"

    with open(img_path, "rb") as f:
        img_bytes = f.read()

    mock_response = (
        "1. Бренд: UTE\n"
        "2. Название продукта: Growth & Volume Conditioner\n"
        "3. Категория и тип: Кондиционер для объема\n"
        "4. Назначение: Тонкие волосы\n"
        "5. Активные компоненты: Протеины шелка, розмарин"
    )

    with patch("services.vision_service._call_vision_model", return_value=mock_response) as mock_call:
        description = describe_cosmetics_image(img_bytes, mime_type="image/png")
        assert mock_call.called, "Модель не была вызвана"
        # Проверяем, что вызывается только deepseek-v4-flash-vision-exp (никаких платных gpt-4o-mini)
        called_model = mock_call.call_args[0][0]
        assert called_model == "deepseek-v4-flash-vision-exp", f"Ожидалась deepseek-v4-flash-vision-exp, вызвано: {called_model}"

    assert description is not None, "Vision-модель вернула None"
    assert len(description.strip()) > 20, "Описание слишком короткое"
    
    desc_lower = description.lower()
    print("\n--- Результат распознавания фото ---")
    print(description)
    print("------------------------------------\n")

    # Проверяем, что модель выявила ключевые признаки средства (UTE / кондиционер)
    assert "ute" in desc_lower or "conditioner" in desc_lower or "кондиционер" in desc_lower, (
        "Модель не распознала бренд или тип средства"
    )
    print("✅ Тест распознавания фото косметики: PASSED")


def test_dialog_turn_with_vision_context():
    """Тест диалогового ответа Киры на распознанное фото средства с вопросом клиентки."""
    session_id = "test_vision_dialog_session_001"
    store.clear_session(session_id)

    # Клиентка прислала фото и спрашивает:
    client_message = (
        "[Клиент прислал фото средства:\n"
        "1. Бренд: UTE\n"
        "2. Название: Growth & Volume Conditioner\n"
        "3. Категория: Кондиционер для объема\n"
        "4. Назначение: Тонкие волосы, лишенные объема\n"
        "5. Активы: Протеины шелка, розмарин]\n"
        "Вопрос клиента: Здравствуйте! Подскажите, пожалуйста, подойдет ли мне такой кондиционер? У меня тонкие волосы."
    )

    async def run_turn():
        return await process_dialog_turn(
            session_id=session_id,
            user_message=client_message,
            business_type="gladkaya",
            channel="telegram",
            chat_id="test_chat_vision",
            client_name="Анна"
        )

    mock_reply = "Здравствуйте, Анна! Кондиционер UTE отлично подойдет для тонких волос и придаст объем."
    with patch("services.dialog.engine.get_call_yandex_gpt", return_value=lambda *args, **kwargs: mock_reply), \
         patch("services.dialog._compat.get_call_yandex_gpt", return_value=lambda *args, **kwargs: mock_reply):
        result = asyncio.run(run_turn())
    assert result.reply_text, "Кира вернула пустой ответ"
    
    reply_lower = result.reply_text.lower()
    print("\n--- Ответ Киры клиентке ---")
    print(result.reply_text)
    print("---------------------------\n")

    # Проверяем, что Кира обратилась по имени, упомянула средство/бренд или назначение, и дала совет
    assert "анна" in reply_lower or "здравствуйте" in reply_lower, "Кира не поприветствовала клиентку"
    assert "ute" in reply_lower or "кондиционер" in reply_lower or "объем" in reply_lower, (
        "Кира не упомянула распознанное средство или его категорию"
    )
    print("✅ Тест диалогового ответа Киры на фото: PASSED")


if __name__ == "__main__":
    test_cosmetics_image_recognition()
    test_dialog_turn_with_vision_context()
    print("\n🎉 Все тесты Vision Pipeline успешно пройдены!")

import os
import io
import logging
import tempfile
import subprocess
import shutil
import base64
import requests
from core.config import AITUNNEL_API_KEY, AITUNNEL_BASE_URL, YANDEX_API_KEY, YANDEX_FOLDER_ID

logger = logging.getLogger("ai_admin")

def convert_audio_to_ogg_opus(audio_bytes: bytes, source_ext: str = ".tmp") -> bytes | None:
    """
    Конвертирует входной поток аудио любых форматов (aac, m4a, mp3, wav, etc.)
    в формат Ogg Opus (16kHz, mono) с помощью ffmpeg для передачи в STT.
    """
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        logger.warning("[STT] ffmpeg не найден в системе. Передаем аудио без конвертации.")
        return audio_bytes

    in_path = None
    out_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=source_ext) as in_f:
            in_f.write(audio_bytes)
            in_path = in_f.name
        out_path = in_path + ".ogg"

        cmd = [
            ffmpeg_path,
            "-y",
            "-i", in_path,
            "-c:a", "libopus",
            "-b:a", "16k",
            "-ac", "1",
            "-ar", "16000",
            out_path
        ]
        res = subprocess.run(cmd, capture_output=True, timeout=15)
        if res.returncode == 0 and os.path.exists(out_path):
            with open(out_path, "rb") as out_f:
                return out_f.read()
        else:
            logger.warning(f"[STT] ffmpeg conversion warning: {res.stderr.decode('utf-8', errors='ignore')}")
            return audio_bytes
    except Exception as e:
        logger.error(f"[STT] Ошибка при конвертации аудио в ffmpeg: {e}")
        return audio_bytes
    finally:
        for p in (in_path, out_path):
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except Exception as e:
                    logger.debug(f"[STT] Временный файл {p} не удален: {e}")


def transcribe_audio_aitunnel(audio_bytes: bytes, mime_type: str = "") -> str | None:
    """
    Основное распознавание речи через AI Tunnel (OpenAI Whisper endpoint: whisper-large-v3-turbo / whisper-1).
    """
    api_key = AITUNNEL_API_KEY or os.getenv("DEEPSEEK_API_KEY", "")
    if not api_key:
        logger.warning("[STT] API-ключ AI Tunnel (DEEPSEEK_API_KEY / AITUNNEL_API_KEY) не найден.")
        return None

    base_url = AITUNNEL_BASE_URL or "https://api.aitunnel.ru/v1"
    url = f"{base_url}/audio/transcriptions"
    headers = {
        "Authorization": f"Bearer {api_key}"
    }

    filename = "voice.ogg"
    content_type = "audio/ogg"
    if "aac" in (mime_type or "").lower():
        filename = "voice.aac"
        content_type = "audio/aac"
    elif "mp3" in (mime_type or "").lower() or "mpeg" in (mime_type or "").lower():
        filename = "voice.mp3"
        content_type = "audio/mpeg"
    elif "wav" in (mime_type or "").lower():
        filename = "voice.wav"
        content_type = "audio/wav"
    elif "mp4" in (mime_type or "").lower() or "m4a" in (mime_type or "").lower():
        filename = "voice.m4a"
        content_type = "audio/mp4"

    # Пробуем whisper-large-v3-turbo (быстрая и точная), затем whisper-1
    models = ["whisper-large-v3-turbo", "whisper-1"]
    for model in models:
        try:
            files = {
                "file": (filename, audio_bytes, content_type)
            }
            data = {
                "model": model,
                "language": "ru"
            }
            resp = requests.post(url, headers=headers, files=files, data=data, timeout=25)
            if resp.status_code == 200:
                result_text = resp.json().get("text", "").strip()
                if result_text:
                    logger.info(f"🎤 [STT AI Tunnel] ({model}) Успешно распознано: '{result_text}'")
                    return result_text
            else:
                logger.warning(f"[STT AI Tunnel] ({model}) Ответ {resp.status_code}: {resp.text}")
        except Exception as e:
            logger.error(f"[STT AI Tunnel] Ошибка запроса ({model}): {e}")

    return None


def transcribe_audio_yandex(audio_bytes: bytes, mime_type: str = "") -> str | None:
    """
    Резервное распознавание речи через Yandex SpeechKit REST API v1.
    """
    if not YANDEX_API_KEY or not YANDEX_FOLDER_ID:
        return None

    is_ogg = "ogg" in (mime_type or "").lower() or (len(audio_bytes) > 4 and audio_bytes[:4] == b"OggS")
    payload = audio_bytes
    if not is_ogg:
        ext = ".aac" if "aac" in (mime_type or "").lower() or "mp4" in (mime_type or "").lower() else ".tmp"
        converted = convert_audio_to_ogg_opus(audio_bytes, source_ext=ext)
        if converted:
            payload = converted

    url = "https://stt.api.cloud.yandex.net/speech/v1/stt:recognize"
    headers = {
        "Authorization": f"Api-Key {YANDEX_API_KEY}",
        "Content-Type": "application/x-www-form-urlencoded"
    }
    params = {
        "folderId": YANDEX_FOLDER_ID,
        "lang": "ru-RU",
        "topic": "general",
        "format": "oggopus"
    }

    try:
        resp = requests.post(url, headers=headers, params=params, data=payload, timeout=20)
        if resp.status_code == 200:
            data = resp.json()
            recognized_text = data.get("result", "").strip()
            return recognized_text
    except Exception as e:
        logger.error(f"[STT Yandex] Ошибка запроса: {e}")
        return None

    return None


def is_strict_rf_stt(business_type: str = "") -> bool:
    """
    152-ФЗ / Медицинская тайна: определяет, заблокирован ли вызов зарубежного Whisper
    и требуется ли строгое использование отечественного Yandex SpeechKit.
    
    Условия активации строгого режима:
    1. Переменные окружения:
       - STT_PROVIDER in ("yandex", "speechkit", "rf")
       - STT_FORCE_YANDEX == "true"
       - STT_ALLOW_FOREIGN == "false"
       - STRICT_RF_ONLY == "true"
    2. Флаги в конфигурации тенанта (config/tenants.yaml):
       - is_medical: true
       - stt_provider: "yandex"
       - strict_rf_only: true
    3. Тип бизнеса содержит маркеры медицинской организации:
       - "med", "clinic", "стомат", "клиник", "мед", "doctor", "госпитал"
    """
    # 1. Глобальные ENV
    stt_provider = os.getenv("STT_PROVIDER", "").strip().lower()
    if stt_provider in ("yandex", "speechkit", "rf"):
        return True

    if os.getenv("STT_FORCE_YANDEX", "").strip().lower() in ("1", "true", "yes"):
        return True

    if os.getenv("STT_ALLOW_FOREIGN", "true").strip().lower() in ("0", "false", "no"):
        return True

    if os.getenv("STRICT_RF_ONLY", "").strip().lower() in ("1", "true", "yes"):
        return True

    # 2. Проверка по тенанту
    if business_type:
        b_low = str(business_type).strip().lower()
        try:
            from core.tenant import get_tenant_config
            cfg = get_tenant_config(b_low)
            if cfg.get("is_medical") or cfg.get("strict_rf_only") or cfg.get("stt_provider") == "yandex":
                return True
        except Exception:
            pass

        # 3. Эвристика по наименованию тенанта
        med_keywords = (
            "med", "clinic", "клиник", "стомат", "мед", "doctor", "госпитал",
            "dent", "stomatol", "hospital", "health", "врач"
        )
        if any(kw in b_low for kw in med_keywords):
            return True

    return False


def transcribe_audio(audio_bytes: bytes, mime_type: str = "", business_type: str = "") -> str | None:
    """
    Основная функция транскрибации аудио:
    1. Для медклиник / 152-ФЗ строгого режима: ИСКЛЮЧИТЕЛЬНО Yandex SpeechKit (Whisper заблокирован).
    2. Для обычных тенантов: AI Tunnel (Whisper large-v3-turbo / whisper-1)
       с автоматическим Fallback на Yandex SpeechKit при сбое.
    """
    if not audio_bytes or len(audio_bytes) < 100:
        logger.warning("[STT] Аудиофайл пуст или слишком мал для распознавания.")
        return None

    # Проверка строгой изоляции ПДн / медклиники
    if is_strict_rf_stt(business_type):
        logger.info(
            f"🔒 [STT 152-ФЗ / Медклиника] Включен строгий отечественный режим (tenant='{business_type}'). "
            "Аудио направляется исключительно в Yandex SpeechKit (Whisper AI Tunnel отключен)."
        )
        return transcribe_audio_yandex(audio_bytes, mime_type=mime_type)

    # 1. Приоритет: AI Tunnel Whisper
    text = transcribe_audio_aitunnel(audio_bytes, mime_type=mime_type)
    if text:
        return text

    # 2. Фолбек: Yandex SpeechKit (если доступен)
    text = transcribe_audio_yandex(audio_bytes, mime_type=mime_type)
    if text:
        return text

    return None


async def async_transcribe_audio(audio_bytes: bytes, mime_type: str = "", business_type: str = "") -> str | None:
    """
    Асинхронная неблокирующая обертка для распознавания речи в системном пуле потоков.
    Гарантирует отсутствие блокировок Event Loop FastAPI при вызове Yandex SpeechKit или Whisper.
    """
    import asyncio
    return await asyncio.to_thread(transcribe_audio, audio_bytes, mime_type=mime_type, business_type=business_type)


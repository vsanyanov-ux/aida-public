#!/usr/bin/env python3
import os
import sys
import argparse
import logging
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("campaign_cli")

from services.campaign_manager import load_salon_clients, generate_personal_message
from services.whatsapp_service import send_whatsapp_message, get_whatsapp_provider, get_whatsapp_bridge_status

def main():
    parser = argparse.ArgumentParser(description="Автономный скрипт рассылки реактивации базы клиентов в WhatsApp.")
    parser.add_argument("--file", type=str, default="database/forma/cleaned_clients_july.csv", help="Путь к файлу базы клиентов")
    parser.add_argument("--dry-run", action="store_true", help="Симуляция рассылки без реальной отправки сообщений")
    parser.add_argument("--limit", type=int, default=0, help="Ограничение по количеству отправляемых контактов (0 = без ограничений)")
    parser.add_argument("--delay", type=float, default=6.0, help="Задержка между сообщениями в секундах")
    args = parser.parse_args()

    logger.info("=== Запуск движка реактивации клиентов ===")
    logger.info(f"Активный WhatsApp провайдер: {get_whatsapp_provider()}")
    
    status_info = get_whatsapp_bridge_status()
    logger.info(f"Статус подключения: {status_info.get('status')} ({status_info.get('message', '')})")

    clients = load_salon_clients()
    logger.info(f"Загружено {len(clients)} клиентов из базы.")

    if args.limit > 0:
        clients = clients[:args.limit]
        logger.info(f"Применен лимит: первые {args.limit} контактов.")

    sent_count = 0
    failed_count = 0

    for idx, client in enumerate(clients, start=1):
        phone = client.get("phone", "").strip()
        name = client.get("name", "Клиент")
        balance = client.get("balance", "")

        if not phone:
            continue

        message = generate_personal_message(name, balance)
        chat_id = f"{phone}@c.us" if not phone.endswith("@c.us") else phone

        logger.info(f"--- Текст сообщения для {name} (первые 150 символов) ---\n%s\n---------------------------------", message[:150])

        if args.dry_run:
            logger.info(f"[DRY-RUN] Симуляция успешной отправки на +{phone}")
            sent_count += 1
        else:
            try:
                send_whatsapp_message(chat_id, message)
                logger.info(f"[SUCCESS] Отправлено на +{phone}")
                sent_count += 1
            except Exception as e:
                logger.error(f"[ERROR] Не удалось отправить на +{phone}: {e}")
                failed_count += 1
            import time
            time.sleep(args.delay)

    logger.info("=== Итоги рассылки ===")
    logger.info(f"Успешно: {sent_count}, Ошибок: {failed_count}")

if __name__ == "__main__":
    main()

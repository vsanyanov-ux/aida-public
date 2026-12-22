import os
import sys
import json
import urllib.request
import urllib.parse
import logging
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("register_webhooks")

def main():
    if len(sys.argv) < 2:
        print("Использование: python register_webhooks.py <ВАШ_HTTPS_URL>")
        print("Пример: python register_webhooks.py https://rnno...a.free.pinggy.link")
        sys.exit(1)
        
    tunnel_url = sys.argv[1].rstrip('/')
    if not tunnel_url.startswith('https://'):
        print("Ошибка: URL должен начинаться с https://")
        sys.exit(1)

    load_dotenv()

    businesses = ["new_generation", "forma", "gladkaya", "cyberschool", "salon", "test"]
    tokens = {}
    maxbot_tokens = {}

    from core.config import get_telegram_token, get_maxbot_token

    for b in businesses:
        t = get_telegram_token(b)
        if t and "your_telegram" not in t: tokens[b] = t
            
        mt = get_maxbot_token(b)
        if mt and "your_maxbot" not in mt: maxbot_tokens[b] = mt

    tg_primary = os.getenv("TELEGRAM_BOT_BUSINESS_TYPE", "gladkaya")
    max_primary = os.getenv("MAXBOT_BUSINESS_TYPE", "gladkaya")

    print(f"Регистрация вебхуков на базовый URL: {tunnel_url}\n")

    # Регистрация в Telegram
    seen_tg_tokens = set()
    ordered_tg_businesses = [tg_primary] + [b for b in businesses if b != tg_primary]
    for b_type in ordered_tg_businesses:
        t_token = tokens.get(b_type)
        if not t_token:
            continue
        if t_token in seen_tg_tokens:
            print(f"Telegram ({b_type}): Пропуск (токен уже зарегистрирован).")
            continue
        seen_tg_tokens.add(t_token)
        webhook_url = f"{tunnel_url}/api/telegram/{b_type}/webhook"
        api_url = f"https://api.telegram.org/bot{t_token}/setWebhook?url={webhook_url}"
        print(f"Telegram ({b_type}): Регистрация {webhook_url}")
        try:
            req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10.0) as response:
                res_data = json.loads(response.read().decode('utf-8'))
                if res_data.get('ok'):
                    print(f"✅ Telegram ({b_type}) успешно!")
                else:
                    print(f"❌ Telegram ({b_type}) ошибка: {res_data}")
        except Exception as e:
            print(f"❌ Ошибка Telegram ({b_type}): {e}")

    print("-" * 30)

    # Регистрация в MaxBot (MAX)
    seen_max_tokens = set()
    ordered_max_businesses = [max_primary] + [b for b in businesses if b != max_primary]
    for b_type in ordered_max_businesses:
        m_token = maxbot_tokens.get(b_type)
        if not m_token:
            continue
        if m_token in seen_max_tokens:
            print(f"MAX Bot ({b_type}): Пропуск (токен уже зарегистрирован под {max_primary}).")
            continue
        seen_max_tokens.add(m_token)
        webhook_url = f"{tunnel_url}/api/maxbot/{b_type}/webhook"
        api_url = "https://platform-api.max.ru/subscriptions"
        # Сначала очищаем все старые подписки для этого токена
        try:
            get_req = urllib.request.Request(api_url, headers={
                "Authorization": m_token,
                "Content-Type": "application/json; charset=utf-8"
            })
            with urllib.request.urlopen(get_req, timeout=10.0) as get_resp:
                curr_subs = json.loads(get_resp.read().decode('utf-8')).get("subscriptions", [])
                for s in curr_subs:
                    s_url = s.get("url")
                    if s_url != webhook_url:
                        del_url = f"https://platform-api.max.ru/subscriptions?url={urllib.parse.quote(s_url, safe='')}"
                        del_req = urllib.request.Request(del_url, headers={"Authorization": m_token}, method="DELETE")
                        try:
                            urllib.request.urlopen(del_req, timeout=10.0)
                        except Exception as del_err:
                            print(f"Не удалось удалить подписку {s_url}: {del_err}")
        except Exception as e_clean:
            print(f"Не удалось получить старые подписки MAX: {e_clean}")

        print(f"MAX Bot ({b_type}): Регистрация {webhook_url}")
        try:
            payload = json.dumps({
                "url": webhook_url,
                "update_types": ["message_created"]
            }).encode('utf-8')
            req = urllib.request.Request(api_url, data=payload, headers={
                "Authorization": m_token,
                "Content-Type": "application/json; charset=utf-8"
            }, method="POST")
            with urllib.request.urlopen(req, timeout=10.0) as response:
                res_data = json.loads(response.read().decode('utf-8'))
                print(f"✅ MAX Bot ({b_type}) успешно! Ответ: {res_data}")
        except Exception as e:
            if hasattr(e, 'read'):
                print(f"❌ Ошибка MAX Bot ({b_type}): {e.read().decode('utf-8')}")
            else:
                print(f"❌ Ошибка MAX Bot ({b_type}): {e}")

    print("-" * 30)
    print("WhatsApp: Используется локальный WhatsApp Web Bridge (whatsapp-web).")


if __name__ == "__main__":
    main()
import os
import sys
import json
import urllib.request
import urllib.parse
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.config import get_maxbot_token

token = get_maxbot_token("gladkaya")
headers = {
    "Authorization": token,
    "Content-Type": "application/json; charset=utf-8"
}

# 1. Get list of subscriptions
url = "https://platform-api.max.ru/subscriptions"
req = urllib.request.Request(url, headers=headers)
try:
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        data = json.loads(resp.read().decode('utf-8'))
        subscriptions = data.get("subscriptions", [])
        print(f"Найдено подписок: {len(subscriptions)}")
        for sub in subscriptions:
            sub_url = sub.get("url")
            print(f"Удаляем подписку: {sub_url}")
            delete_url = f"https://platform-api.max.ru/subscriptions?url={urllib.parse.quote(sub_url, safe='')}"
            del_req = urllib.request.Request(delete_url, headers=headers, method="DELETE")
            try:
                with urllib.request.urlopen(del_req, timeout=10.0) as del_resp:
                    del_data = json.loads(del_resp.read().decode('utf-8'))
                    print(f"  Результат удаления: {del_data}")
            except Exception as del_err:
                print(f"  Ошибка при удалении {sub_url}: {del_err}")

    # 2. Register ONLY gladkaya
    gladkaya_webhook = "https://156-67-63-13.nip.io/api/maxbot/gladkaya/webhook"
    print(f"\nРегистрируем единственную активную подписку: {gladkaya_webhook}")
    payload = json.dumps({
        "url": gladkaya_webhook,
        "update_types": ["message_created"]
    }).encode('utf-8')
    add_req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(add_req, timeout=10.0) as add_resp:
        add_data = json.loads(add_resp.read().decode('utf-8'))
        print(f"Результат регистрации: {add_data}")

    # 3. Final verification
    with urllib.request.urlopen(req, timeout=10.0) as final_resp:
        final_data = json.loads(final_resp.read().decode('utf-8'))
        print("\nИтоговые активные подписки MAX Bot:")
        print(json.dumps(final_data, indent=2, ensure_ascii=False))

except Exception as e:
    print(f"Ошибка: {e}")

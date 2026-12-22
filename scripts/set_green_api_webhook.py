import os
import sys
import json
import urllib.request
from dotenv import load_dotenv

load_dotenv()

id_instance = os.getenv("GREEN_API_ID_INSTANCE", "").strip()
token_instance = os.getenv("GREEN_API_TOKEN_INSTANCE", "").strip()

print("ℹ️ Green API деактивирован. В проекте используется локальный WhatsApp Web Bridge (whatsapp-web).")
exit(0)

url = sys.argv[1] if len(sys.argv) > 1 else "https://156-67-63-13.nip.io/api/whatsapp/webhook"

if not url.endswith("/api/whatsapp/webhook"):
    if url.rstrip("/").endswith("api/whatsapp/webhook"):
        url = url.rstrip("/")
    else:
        url = url.rstrip("/") + "/api/whatsapp/webhook"

print(f"⚙️ Установка вебхука Green-API на URL: {url}...")

settings_url = f"https://api.green-api.com/waInstance{id_instance}/setSettings/{token_instance}"
payload = {
    "webhookUrl": url,
    "incomingWebhook": "yes",
    "outgoingWebhook": "yes",
    "outgoingMessageWebhook": "yes",
    "outgoingAPIMessageWebhook": "yes",
    "deviceWebhook": "yes"
}

try:
    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(settings_url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        res = json.loads(resp.read().decode('utf-8'))
        if res.get("save") is True:
            print("✅ Вебхук Green-API успешно установлен с включенными исходящими сообщениями!")
        else:
            print(f"⚠️ Ответ сервера: {res}")
except Exception as e:
    print(f"❌ Ошибка при установке настроек Green-API: {e}")

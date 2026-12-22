import os
import json
import urllib.request
from dotenv import load_dotenv

load_dotenv()

id_instance = os.getenv("GREEN_API_ID_INSTANCE", "").strip()
token_instance = os.getenv("GREEN_API_TOKEN_INSTANCE", "").strip()

print("ℹ️ Green API деактивирован. В проекте используется локальный WhatsApp Web Bridge (whatsapp-web).")
exit(0)

print(f"🔍 Диагностика Green-API (Instance ID: {id_instance})...\n")

# 1. Проверка состояния инстанса
state_url = f"https://api.green-api.com/waInstance{id_instance}/getStateInstance/{token_instance}"
try:
    with urllib.request.urlopen(state_url, timeout=10.0) as resp:
        state_data = json.loads(resp.read().decode('utf-8'))
        print(f"📱 Статус авторизации (getStateInstance): {state_data.get('stateInstance')}")
except Exception as e:
    print(f"❌ Ошибка проверки статуса инстанса: {e}")

# 2. Проверка настроек вебхука
settings_url = f"https://api.green-api.com/waInstance{id_instance}/getSettings/{token_instance}"
try:
    with urllib.request.urlopen(settings_url, timeout=10.0) as resp:
        settings = json.loads(resp.read().decode('utf-8'))
        print(f"\n⚙️ Текущие настройки (getSettings):")
        print(f"  • webhookUrl: {settings.get('webhookUrl')}")
        print(f"  • incomingWebhook: {settings.get('incomingWebhook')}")
        print(f"  • outgoingWebhook: {settings.get('outgoingWebhook')}")
        print(f"  • outgoingMessageWebhook: {settings.get('outgoingMessageWebhook')}")
        print(f"  • outgoingAPIMessageWebhook: {settings.get('outgoingAPIMessageWebhook')}")
except Exception as e:
    print(f"❌ Ошибка получения настроек: {e}")

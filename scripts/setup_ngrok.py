import os
import sys
import subprocess
import urllib.request
import json
import time
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Загрузка переменных окружения из .env
load_dotenv()

businesses = ["new_generation", "forma", "gladkaya", "cyberschool", "salon"]
tokens = {}
maxbot_tokens = {}

from core.config import get_telegram_token, get_maxbot_token

for b in businesses:
    t = get_telegram_token(b)
    if t and "your_telegram" not in t:
        tokens[b] = t
        
    mt = get_maxbot_token(b)
    if mt and "your_maxbot" not in mt:
        maxbot_tokens[b] = mt

if not tokens and not maxbot_tokens:
    print("Error: No valid bot tokens (Telegram or MaxBot) configured in .env file!")
    sys.exit(1)


# По умолчанию используем глобальный ngrok из PATH
ngrok_path = "ngrok"

# В качестве резервного варианта для локального запуска пользователя Vanya:
winget_path = r"C:\Users\vanya\AppData\Local\Microsoft\WinGet\Packages\Ngrok.Ngrok_Microsoft.Winget.Source_8wekyb3d8bbwe\ngrok.exe"
if os.path.exists(winget_path):
    ngrok_path = winget_path

def add_authtoken(token):
    print(f"Configuring ngrok authtoken...")
    cmd = [ngrok_path, "config", "add-authtoken", token]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode == 0:
        print("Authtoken configured successfully.")
    else:
        print("Error configuring authtoken:", res.stderr)

def run_tunnel():
    print("Starting ngrok tunnel on port 8000...")
    cmd = [ngrok_path, "http", "8000"]
    
    # Start ngrok process (без shell=True — защита от command injection)
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    
    # Give it a few seconds to initialize
    time.sleep(3)
    
    # Poll ngrok local API to retrieve the tunnel URL
    tunnel_url = None
    max_attempts = 10
    for attempt in range(max_attempts):
        try:
            req = urllib.request.Request("http://127.0.0.1:4040/api/tunnels", headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=5.0) as response:
                data = json.loads(response.read().decode('utf-8'))
                tunnels = data.get("tunnels", [])
                for t in tunnels:
                    # Look for the https tunnel
                    if t.get("proto") == "https" or t.get("public_url", "").startswith("https://"):
                        tunnel_url = t.get("public_url")
                        break
                if tunnel_url:
                    break
        except Exception as e:
            print(f"Attempt {attempt + 1}/{max_attempts}: Waiting for ngrok API to become available... ({e})")
            time.sleep(1)
        
    if not tunnel_url:
        print("Failed to get ngrok URL from local API.")
        if process.poll() is not None:
            print("Ngrok process exited. Output:")
            print(process.stdout.read())
        sys.exit(1)
        
    print(f"Found ngrok URL: {tunnel_url}")
    
    tg_primary = os.getenv("TELEGRAM_BOT_BUSINESS_TYPE", "gladkaya")
    max_primary = os.getenv("MAXBOT_BUSINESS_TYPE", "gladkaya")
    
    # Register the webhook with Telegram Bot API for each configured bot
    seen_tg_tokens = set()
    ordered_tg_businesses = [tg_primary] + [b for b in businesses if b != tg_primary]
    for b_type in ordered_tg_businesses:
        t_token = tokens.get(b_type)
        if not t_token:
            continue
        if t_token in seen_tg_tokens:
            print(f"Telegram ({b_type}): Skipped duplicate token.")
            continue
        seen_tg_tokens.add(t_token)
        webhook_url = f"{tunnel_url}/api/telegram/{b_type}/webhook"
        api_url = f"https://api.telegram.org/bot{t_token}/setWebhook?url={webhook_url}"
        print(f"Calling Telegram API for {b_type}: {api_url}")
        try:
            req = urllib.request.Request(api_url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=10.0) as response:
                res_data = json.loads(response.read().decode('utf-8'))
                print(f"Telegram API response ({b_type}):", res_data)
        except Exception as e:
            print(f"Error setting webhook for {b_type}:", e)
            
    # Register the webhook with MaxBot API for each configured bot
    seen_max_tokens = set()
    ordered_max_businesses = [max_primary] + [b for b in businesses if b != max_primary]
    for b_type in ordered_max_businesses:
        m_token = maxbot_tokens.get(b_type)
        if not m_token:
            continue
        if m_token in seen_max_tokens:
            print(f"MaxBot ({b_type}): Skipped duplicate token under {max_primary}.")
            continue
        seen_max_tokens.add(m_token)
        webhook_url = f"{tunnel_url}/api/maxbot/{b_type}/webhook"
        api_url = "https://platform-api.max.ru/subscriptions"
        print(f"Calling MaxBot API for {b_type}: {api_url}")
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
                print(f"MaxBot API response ({b_type}):", res_data)
        except Exception as e:
            if hasattr(e, 'read'):
                print(f"Error setting webhook for MaxBot {b_type}:", e, e.read().decode('utf-8'))
            else:
                print(f"Error setting webhook for MaxBot {b_type}:", e)
        
    # Keep the script running to maintain the process
    print("Tunnel is active. Press Ctrl+C to terminate.")
    try:
        while True:
            # Check if ngrok is still running
            if process.poll() is not None:
                print("Ngrok exited unexpectedly.")
                break
            time.sleep(1)
    except KeyboardInterrupt:
        print("Terminating ngrok tunnel...")
        process.terminate()

if __name__ == "__main__":
    if len(sys.argv) > 1:
        # If authtoken was passed, configure it first
        add_authtoken(sys.argv[1])
    run_tunnel()

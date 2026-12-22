import sys
import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Load .env first
from dotenv import load_dotenv
load_dotenv()

from services.telegram_service import send_telegram_message
from core.config import get_telegram_token

salon_token = os.getenv('TELEGRAM_BOT_TOKEN_SALON')
print("TELEGRAM_BOT_TOKEN_SALON:", (salon_token[:20] + "...") if salon_token else "NOT SET")
retrieved_token = get_telegram_token('salon')
print("get_telegram_token('salon'):", (retrieved_token[:20] + "...") if retrieved_token else "NOT SET")
print("TELEGRAM_ADMIN_CHAT_ID:", os.getenv('TELEGRAM_ADMIN_CHAT_ID'))

chat_id = 504826449
text = "Test notification check"
print("\nSending test message to", chat_id, "...")
send_telegram_message(chat_id=chat_id, text=text, business_type="salon")
print("Done!")

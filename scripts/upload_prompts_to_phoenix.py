"""
Upload all local prompts from /prompts/*.md to Arize Phoenix Prompt Hub.

Prompt names follow the convention already used by the app:
    crm-ai-admin-<business_type>

Run once:
    python upload_prompts_to_phoenix.py

Re-running safely creates a NEW VERSION for each prompt (versioning is automatic).
"""
import io
import os
import sys
from pathlib import Path

# Force UTF-8 output so Cyrillic prints don't crash on Windows cp1252
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# -- Load .env so the script works standalone ---------------------------------
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # dotenv optional; rely on exported env vars

PHOENIX_API_KEY  = os.getenv("PHOENIX_API_KEY", "")
PHOENIX_BASE_URL = os.getenv("PHOENIX_BASE_URL", "https://app.phoenix.arize.com")
PROMPTS_DIR      = Path(__file__).resolve().parent.parent / "prompts"

# -- Validate -----------------------------------------------------------------
if not PHOENIX_API_KEY:
    print("ERROR: PHOENIX_API_KEY not set. Check your .env file.")
    sys.exit(1)

# -- Import Phoenix client ----------------------------------------------------
try:
    from phoenix.client import Client
    from phoenix.client.types import PromptVersion
    from phoenix.client.__generated__.v1 import PromptMessage
except ImportError:
    print("ERROR: arize-phoenix-client not installed.")
    print("  Run:  pip install arize-phoenix-client")
    sys.exit(1)

# -- Build Phoenix client -----------------------------------------------------
client = Client(
    base_url=PHOENIX_BASE_URL,
    api_key=PHOENIX_API_KEY,
)

# -- Map filename -> human-readable description --------------------------------
DESCRIPTIONS = {
    "gladkaya":       "ИИ-консультант косметолога ИП Гладкая — уход за кожей, подбор косметики, запись и реактивация",
    "forma":          "ИИ-администратор Центра подологии и эстетики Forma — запись клиентов",
    "new_generation": "IT-школа Новое Поколение — консультации, запись на пробный урок",
}

# -- Upload each prompt -------------------------------------------------------
prompt_files = sorted(PROMPTS_DIR.glob("*.md"))
if not prompt_files:
    print(f"ERROR: No .md files found in {PROMPTS_DIR}")
    sys.exit(1)

print(f"\nUploading {len(prompt_files)} prompt(s) to Phoenix...\n")

success, errors = 0, 0
for md_file in prompt_files:
    business_type = md_file.stem                       # e.g. "cyberschool"
    prompt_name   = f"crm-ai-admin-{business_type}"   # e.g. "crm-ai-admin-cyberschool"
    description   = DESCRIPTIONS.get(business_type, f"System prompt for {business_type}")

    try:
        content = md_file.read_text(encoding="utf-8")
    except Exception as e:
        print(f"  [WARNING] Could not read {md_file.name}: {e}")
        errors += 1
        continue

    try:
        messages: list[PromptMessage] = [
            {"role": "system", "content": content}
        ]

        version = PromptVersion(
            messages,                       # positional: Sequence[PromptMessage]
            model_name="deepseek-v4-flash", # required kwarg
            model_provider="DEEPSEEK",
            template_format="NONE",         # already-rendered text, no template vars
            description=description,
        )

        result = client.prompts.create(
            name=prompt_name,
            version=version,
        )

        print(f"  [OK]  {prompt_name}")
        print(f"         Version ID: {result.id}")
        success += 1

    except Exception as e:
        print(f"  [ERROR]  {prompt_name}: {e}")
        errors += 1

# -- Summary ------------------------------------------------------------------
print(f"\n{'='*52}")
print(f"  Uploaded OK : {success}")
if errors:
    print(f"  Errors      : {errors}")
print(f"{'='*52}\n")

if success > 0:
    print("Done! Open your Phoenix dashboard to see the prompts:")
    print(f"  {PHOENIX_BASE_URL}/prompts\n")
    print("Tip: to enable live prompt fetching from Phoenix,")
    print("     set  USE_PHOENIX_PROMPT_REGISTRY=true  in your .env")

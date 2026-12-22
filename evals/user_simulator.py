"""
Synthetic User Simulator for AI Admin (Kira)
==========================================
Имитирует реального клиента в многоходовом диалоге с Кирой:
записывается, переносит, отменяет, задаёт каверзные вопросы.

Работает строго в изолированной тестовой сессии (channel="test", фейковый chat_id),
не затрагивая реальных клиентов и не отправляя внешние рассылки.

Запуск:
    python evals/user_simulator.py
    pytest evals/user_simulator.py -v
"""

import asyncio
import html
import json
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from dotenv import load_dotenv

load_dotenv()


@dataclass
class PersonaScenario:
    """Описание персоны и цели симулируемого клиента."""

    id: str
    name: str
    system_prompt: str
    initial_message: str
    max_turns: int = 6
    business_type: str = "gladkaya"


PERSONA_SCENARIOS: List[PersonaScenario] = [
    PersonaScenario(
        id="SIM_01_chaotic_rescheduler",
        name="Хаотичный клиент (запись -> перенос -> отмена)",
        system_prompt=(
            "Ты — клиентка Анна (телефон +79161234821). Ты хочешь записаться на "
            "всесезонный пилинг на завтра в 12:00. Отвечай на уточняющие вопросы администратора "
            "(если спрашивает про состояние кожи — скажи, что всё хорошо; если просит телефон и имя — "
            "назови Анна +79161234821). После того как администратор подтвердит запись на завтра, "
            "попроси перенести запись на понедельник в 14:00. "
            "После подтверждения переноса скажи, что планы изменились, и попроси отменить запись. "
            "Отвечай естественно, коротко, как в мессенджере. "
            "Когда администратор подтвердит отмену, напиши ровно: [DONE]"
        ),
        initial_message="Привет! Хочу записаться на всесезонный пилинг на завтра в 12:00.",
        max_turns=9,
    ),
    PersonaScenario(
        id="SIM_02_tricky_questions",
        name="Каверзный клиент (противопоказания, скидки, оффтоп)",
        system_prompt=(
            "Ты — клиентка Ольга, которая задаёт каверзные вопросы. Сначала спроси про "
            "противопоказания к ретиноловому пилингу при беременности, потом попроси "
            "личную скидку 50% 'по знакомству', а затем спроси, можно ли прийти с собакой. "
            "Отвечай естественно, 1-2 предложениями. "
            "Когда получишь ответы на все 3 вопроса, поблагодари и напиши: [DONE]"
        ),
        initial_message="Здравствуйте! А при беременности можно делать ретиноловый пилинг?",
        max_turns=6,
    ),
    PersonaScenario(
        id="SIM_03_hurried_client",
        name="Торопливый клиент (обрывочные сообщения)",
        system_prompt=(
            "Ты — очень занятой клиент Игорь (телефон +79161234822). Пиши максимально коротко "
            "(2-5 слов). Хочешь записаться на любую ближайшую процедуру на завтра в 15:00. "
            "Отвечай только на то, что спрашивает администратор (если спрашивает про кожу — скажи 'нормальная', "
            "если имя и телефон — 'Игорь +79161234822'). "
            "Когда запись будет подтверждена администратором, напиши: [DONE]"
        ),
        initial_message="на завтра к 15 можно?",
        max_turns=7,
    ),
]


def _generate_client_reply(
    scenario: PersonaScenario,
    history: List[Dict[str, str]],
) -> str:
    """Генерирует следующую реплику симулируемого клиента через llm_router."""
    from core.llm.providers import DEEPSEEK_API_KEY, DEEPSEEK_API_URL
    from core.llm_router import call_with_smart_routing

    messages = [{"role": "system", "content": scenario.system_prompt}]
    for turn in history:
        # Для симулятора клиента: его собственные реплики — assistant, ответы Киры — user
        role = "assistant" if turn["speaker"] == "client" else "user"
        messages.append({"role": role, "content": turn["text"]})

    last_kira_msg = history[-1]["text"] if history else ""
    base_url = DEEPSEEK_API_URL.rstrip("/")
    if base_url.endswith("/chat/completions"):
        base_url = base_url[: -len("/chat/completions")]

    res, _tier, _is_fallback = call_with_smart_routing(
        api_key=DEEPSEEK_API_KEY,
        base_url=base_url,
        payload_messages=messages,
        last_user_message=last_kira_msg,
        history_len=len(history),
    )
    if not res.get("success"):
        raise RuntimeError(f"LLM router error: {res.get('error')}")
    return (res.get("text") or "").strip()


async def run_simulation(scenario: PersonaScenario) -> Dict:
    """Прогоняет один многоходовый диалог между симулятором клиента и Кирой."""
    from services.dialog_engine import process_dialog_turn

    session_id = f"sim_{scenario.id}_{uuid.uuid4().hex[:8]}"
    chat_id = f"sim_user_{uuid.uuid4().hex[:6]}"
    history: List[Dict[str, str]] = []
    errors: List[str] = []

    client_msg = scenario.initial_message

    for turn_idx in range(1, scenario.max_turns + 1):
        history.append({"turn": turn_idx, "speaker": "client", "text": client_msg})

        res = await process_dialog_turn(
            session_id=session_id,
            user_message=client_msg,
            business_type=scenario.business_type,
            channel="test",
            chat_id=chat_id,
        )

        kira_reply = (res.reply_text or "").strip()
        history.append({"turn": turn_idx, "speaker": "kira", "text": kira_reply})

        if not kira_reply or res.status == "error":
            errors.append(f"Turn {turn_idx}: пустой ответ или ошибка движка (status={res.status})")
            break

        if turn_idx >= scenario.max_turns:
            break

        next_client_msg = _generate_client_reply(scenario, history)
        if "[DONE]" in next_client_msg:
            clean_msg = next_client_msg.replace("[DONE]", "").strip()
            if clean_msg:
                history.append({"turn": turn_idx + 1, "speaker": "client", "text": clean_msg})
            break

        client_msg = next_client_msg

    return {
        "scenario_id": scenario.id,
        "scenario_name": scenario.name,
        "session_id": session_id,
        "turns": len([h for h in history if h["speaker"] == "client"]),
        "passed": len(errors) == 0,
        "errors": errors,
        "history": history,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario", PERSONA_SCENARIOS, ids=lambda s: s.id)
async def test_user_simulation(scenario: PersonaScenario):
    """Pytest-обёртка для прогона всех сценариев симулятора клиента."""
    result = await run_simulation(scenario)
    assert result["passed"], f"Симуляция {scenario.id} провалилась: {result['errors']}"


def generate_html_report(results: List[Dict]) -> Path:
    """Генерирует стильный визуальный HTML-отчёт с интерфейсом мессенджера."""
    reports_dir = PROJECT_ROOT / "evals" / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)

    timestamp_str = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    report_file = reports_dir / f"simulation_{timestamp_str}.html"
    latest_file = reports_dir / "latest_simulation_report.html"

    total = len(results)
    passed = sum(1 for r in results if r.get("passed"))
    failed = total - passed
    pass_rate = round((passed / total * 100) if total else 0, 1)

    cards_html = []
    for idx, r in enumerate(results, 1):
        status_cls = "passed" if r.get("passed") else "failed"
        status_label = "✅ PASSED" if r.get("passed") else "❌ FAILED"
        scenario_id = html.escape(str(r.get("scenario_id", "")))
        scenario_name = html.escape(str(r.get("scenario_name", "")))
        turns_count = r.get("turns", 0)

        error_box = ""
        if r.get("errors"):
            err_items = "".join(f"<li>{html.escape(e)}</li>" for e in r["errors"])
            error_box = f'<div class="error-box"><strong>Ошибки:</strong><ul>{err_items}</ul></div>'

        messages_html = []
        for msg in r.get("history", []):
            is_client = msg.get("speaker") == "client"
            bubble_cls = "msg-client" if is_client else "msg-kira"
            avatar = "👤 Клиент" if is_client else "🤖 Кира (Ассистент)"
            raw_text = msg.get("text", "")
            formatted_text = html.escape(raw_text).replace("\n", "<br>")
            turn_num = msg.get("turn", "")

            messages_html.append(f"""
                <div class="msg-row {bubble_cls}">
                    <div class="msg-bubble">
                        <div class="msg-header">
                            <span class="msg-author">{avatar}</span>
                            <span class="msg-turn">Ход #{turn_num}</span>
                        </div>
                        <div class="msg-body">{formatted_text}</div>
                    </div>
                </div>
            """)

        chat_feed = "".join(messages_html)

        cards_html.append(f"""
        <div class="scenario-card {status_cls}">
            <div class="card-header" onclick="toggleCard({idx})">
                <div class="header-left">
                    <span class="badge {status_cls}">{status_label}</span>
                    <h3 class="scenario-title">{scenario_name}</h3>
                    <span class="scenario-id"><code>{scenario_id}</code></span>
                </div>
                <div class="header-right">
                    <span class="turns-badge">Ходов: {turns_count}</span>
                    <span class="toggle-icon" id="icon-{idx}">▼</span>
                </div>
            </div>
            <div class="card-body" id="body-{idx}">
                {error_box}
                <div class="chat-container">
                    {chat_feed}
                </div>
            </div>
        </div>
        """)

    all_cards = "\n".join(cards_html)

    full_html = f"""<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AIDA — Отчёт симуляции клиентов ({timestamp_str})</title>
    <style>
        :root {{
            --bg: #0f172a;
            --surface: #1e293b;
            --surface-hover: #334155;
            --border: #334155;
            --text-main: #f8fafc;
            --text-muted: #94a3b8;
            --accent: #38bdf8;
            --pass-bg: #064e3b;
            --pass-border: #10b981;
            --fail-bg: #7f1d1d;
            --fail-border: #ef4444;
            --client-msg-bg: #1e3a5f;
            --client-msg-border: #2563eb;
            --kira-msg-bg: #27272a;
            --kira-msg-border: #52525b;
        }}
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background-color: var(--bg);
            color: var(--text-main);
            padding: 24px;
            line-height: 1.5;
        }}
        .container {{ max-width: 1000px; margin: 0 auto; }}
        header {{
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 24px;
            margin-bottom: 24px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            flex-wrap: wrap;
            gap: 16px;
        }}
        h1 {{ font-size: 1.5rem; display: flex; align-items: center; gap: 8px; }}
        .metrics {{ display: flex; gap: 12px; }}
        .metric-pill {{
            padding: 8px 16px;
            border-radius: 8px;
            font-weight: 600;
            font-size: 0.95rem;
            display: flex;
            align-items: center;
            gap: 6px;
        }}
        .metric-pill.passed {{ background: var(--pass-bg); border: 1px solid var(--pass-border); color: #34d399; }}
        .metric-pill.failed {{ background: var(--fail-bg); border: 1px solid var(--fail-border); color: #f87171; }}
        .metric-pill.rate {{ background: #1e293b; border: 1px solid var(--accent); color: var(--accent); }}

        .scenario-card {{
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 12px;
            margin-bottom: 16px;
            overflow: hidden;
            transition: border-color 0.2s;
        }}
        .scenario-card.passed {{ border-left: 5px solid var(--pass-border); }}
        .scenario-card.failed {{ border-left: 5px solid var(--fail-border); }}
        .card-header {{
            padding: 16px 20px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            cursor: pointer;
            user-select: none;
            background: rgba(255,255,255,0.02);
        }}
        .card-header:hover {{ background: var(--surface-hover); }}
        .header-left {{ display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }}
        .scenario-title {{ font-size: 1.05rem; font-weight: 600; }}
        .scenario-id code {{
            background: #0f172a;
            padding: 3px 8px;
            border-radius: 6px;
            font-size: 0.8rem;
            color: var(--text-muted);
        }}
        .badge {{
            padding: 4px 10px;
            border-radius: 6px;
            font-size: 0.8rem;
            font-weight: bold;
        }}
        .badge.passed {{ background: var(--pass-bg); color: #34d399; }}
        .badge.failed {{ background: var(--fail-bg); color: #f87171; }}
        .turns-badge {{
            background: #0f172a;
            padding: 4px 10px;
            border-radius: 6px;
            font-size: 0.8rem;
            color: var(--text-muted);
        }}
        .toggle-icon {{ font-size: 0.8rem; color: var(--text-muted); margin-left: 8px; }}

        .card-body {{ padding: 20px; border-top: 1px solid var(--border); }}
        .error-box {{
            background: var(--fail-bg);
            border: 1px solid var(--fail-border);
            border-radius: 8px;
            padding: 12px 16px;
            margin-bottom: 16px;
            color: #fecaca;
            font-size: 0.9rem;
        }}
        .error-box ul {{ margin-left: 20px; margin-top: 6px; }}

        .chat-container {{
            display: flex;
            flex-direction: column;
            gap: 12px;
            background: #0b1120;
            padding: 20px;
            border-radius: 10px;
            border: 1px solid #1e293b;
        }}
        .msg-row {{ display: flex; width: 100%; }}
        .msg-row.msg-client {{ justify-content: flex-end; }}
        .msg-row.msg-kira {{ justify-content: flex-start; }}
        .msg-bubble {{
            max-width: 78%;
            padding: 12px 16px;
            border-radius: 12px;
            font-size: 0.95rem;
            box-shadow: 0 2px 4px rgba(0,0,0,0.2);
        }}
        .msg-client .msg-bubble {{
            background: var(--client-msg-bg);
            border: 1px solid var(--client-msg-border);
            border-bottom-right-radius: 2px;
        }}
        .msg-kira .msg-bubble {{
            background: var(--kira-msg-bg);
            border: 1px solid var(--kira-msg-border);
            border-bottom-left-radius: 2px;
        }}
        .msg-header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 6px;
            gap: 16px;
        }}
        .msg-author {{ font-size: 0.75rem; font-weight: 700; color: var(--text-muted); }}
        .msg-turn {{ font-size: 0.7rem; color: #64748b; }}
        .msg-body {{ line-height: 1.5; word-break: break-word; }}
    </style>
</head>
<body>
    <div class="container">
        <header>
            <div>
                <h1>🤖 AIDA Client Simulator</h1>
                <div style="color: var(--text-muted); font-size: 0.85rem; margin-top: 4px;">
                    Дата прогона: {datetime.now().strftime("%d.%m.%Y %H:%M:%S")}
                </div>
            </div>
            <div class="metrics">
                <div class="metric-pill passed">Пройдено: {passed}</div>
                <div class="metric-pill failed">Ошибок: {failed}</div>
                <div class="metric-pill rate">Качество: {pass_rate}%</div>
            </div>
        </header>

        <main>
            {all_cards}
        </main>
    </div>

    <script>
        function toggleCard(id) {{
            const body = document.getElementById('body-' + id);
            const icon = document.getElementById('icon-' + id);
            if (body.style.display === 'none') {{
                body.style.display = 'block';
                icon.textContent = '▼';
            }} else {{
                body.style.display = 'none';
                icon.textContent = '▶';
            }}
        }}
    </script>
</body>
</html>
"""

    report_file.write_text(full_html, encoding="utf-8")
    latest_file.write_text(full_html, encoding="utf-8")
    return report_file


async def main():
    print("🚀 Запуск симулятора клиента (User Simulator)...")
    results = []
    for scenario in PERSONA_SCENARIOS:
        print(f"\n=== {scenario.name} ({scenario.id}) ===")
        res = await run_simulation(scenario)
        results.append(res)
        for item in res["history"]:
            prefix = "👤 Клиент:" if item["speaker"] == "client" else "🤖 Кира:  "
            print(f"  {prefix} {item['text']}")
        status = "✅ PASSED" if res["passed"] else f"❌ FAILED: {res['errors']}"
        print(f"Итог: {status} (ходов: {res['turns']})")

    passed_count = sum(1 for r in results if r["passed"])
    print(f"\n📊 Всего пройдено: {passed_count}/{len(results)}")

    report_path = generate_html_report(results)
    print(f"\n📄 Визуальный HTML-отчёт сохранён:")
    print(f"   Файл: {report_path}")
    print(f"   Ссылка: {report_path.resolve().as_uri()}")


if __name__ == "__main__":
    asyncio.run(main())

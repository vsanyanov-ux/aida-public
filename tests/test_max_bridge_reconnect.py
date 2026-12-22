# -*- coding: utf-8 -*-
"""
Регрессионные тесты устойчивости MAX Bridge (max_bridge/server.py):
- Обнаружение «тихого» завершения client.start() (например, при service.unavailable в PyMax)
- Автоматическое переподключение при наличии сохранённой session.db
- Корректный статус DISCONNECTED в to_status_dict(), если runner_task завершился или client.is_connected == False
"""

import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_max_bridge_module():
    bridge_path = PROJECT_ROOT / "max_bridge" / "server.py"
    spec = importlib.util.spec_from_file_location("max_bridge_reconnect_testmod", str(bridge_path))
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_to_status_dict_reports_disconnected_when_runner_done_or_client_disconnected(tmp_path):
    bridge_mod = _load_max_bridge_module()
    sess = bridge_mod.TenantMaxSession("test", tmp_path)
    sess.status = "READY"
    sess.authenticated = True

    # 1. Клиент отключён (is_connected=False) -> статус не должен врать READY
    sess.client = SimpleNamespace(is_connected=False)
    st1 = sess.to_status_dict()
    assert st1["status"] == "DISCONNECTED"
    assert st1["authenticated"] is False

    # 2. Клиент формально connected, но runner_task уже завершился -> статус DISCONNECTED
    done_task = MagicMock()
    done_task.done.return_value = True
    sess.client = SimpleNamespace(is_connected=True)
    sess.runner_task = done_task
    st2 = sess.to_status_dict()
    assert st2["status"] == "DISCONNECTED"
    assert st2["authenticated"] is False


@pytest.mark.asyncio
async def test_run_client_loop_reconnects_on_silent_exit_with_existing_session(tmp_path):
    bridge_mod = _load_max_bridge_module()
    sess = bridge_mod.TenantMaxSession("test", tmp_path)
    (sess.session_dir / bridge_mod.SESSION_DB_NAME).write_text("dummy", encoding="utf-8")

    sess.status = "READY"
    sess.authenticated = True
    sess.emit_session_status = AsyncMock()

    first_client = MagicMock()
    first_client.start = AsyncMock(return_value=None)  # Молчаливый выход (как при service.unavailable)
    first_client.close = AsyncMock()

    second_client = MagicMock()

    async def second_start():
        sess.is_closing = True  # Останавливаем цикл после успешного реконнекта

    second_client.start = AsyncMock(side_effect=second_start)
    second_client.close = AsyncMock()

    sess._build_client = MagicMock(return_value=second_client)

    with patch.object(bridge_mod.asyncio, "sleep", new=AsyncMock()) as mock_sleep:
        await asyncio.wait_for(sess._run_client_loop(first_client, mode="qr"), timeout=3.0)

    assert sess.emit_session_status.await_count == 1
    assert sess.emit_session_status.await_args.args[0] == "DISCONNECTED"
    mock_sleep.assert_awaited_once()
    sess._build_client.assert_called_once_with(mode="qr", phone="")
    assert second_client.start.await_count == 1


def test_patch_pymax_models_allows_callback_button_without_intent():
    """Регрессия: LoginResponse не должен падать, если у CALLBACK-кнопки отсутствует intent."""
    pytest.importorskip("pymax")
    bridge_mod = _load_max_bridge_module()
    bridge_mod._patch_pymax_models()

    from pymax.types.domain.login import LoginResponse

    payload = {
        "chats": [
            {
                "id": 12345,
                "type": "DIALOG",
                "status": "ACTIVE",
                "owner": 12345,
                "lastMessage": {
                    "id": "999",
                    "type": "USER",
                    "sender": 12345,
                    "time": 1700000000,
                    "text": "Меню",
                    "attaches": [
                        {
                            "_type": "INLINE_KEYBOARD",
                            "callbackId": "cb-1",
                            "keyboard": {
                                "buttons": [
                                    [
                                        {
                                            "type": "CALLBACK",
                                            "text": "В меню",
                                            "payload": "main_menu",
                                        }
                                    ]
                                ]
                            },
                        }
                    ],
                },
            }
        ]
    }
    parsed = LoginResponse.model_validate(payload)
    btn = parsed.chats[0].last_message.attaches[0].keyboard.buttons[0][0]
    assert btn.text == "В меню"
    assert btn.payload == "main_menu"
    assert btn.intent is None


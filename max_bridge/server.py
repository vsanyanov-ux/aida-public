# -*- coding: utf-8 -*-
"""
max_bridge/server.py — Multi-tenant self-hosted микросервис-мост к личному мессенджеру MAX (PyMax).

Поддерживает неограниченное число изолированных личных кабинетов (`/tenants/{tenant}/...`):
- Для каждого тенанта своя папка сессии `max_sessions/<tenant>/` (`session.db`, `auth_meta.json`, `phone_chat_map.json`)
- Авторизация по QR-коду (WebClient / web.max.ru) и по телефону + SMS-коду (+ 2FA)
- Независимый перехват входящих/исходящих сообщений и форвардинг в FastAPI `/api/max-personal/{tenant}/webhook`
- Обратная совместимость со старыми маршрутами `/status`, `/auth/*`, `/send-message`, `/logout`, `/restart` для `MAX_TENANT`
"""

import asyncio
import base64
import collections
import hmac
import io
import json
import logging
import os
import re
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, Optional

import httpx
import qrcode
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger("max_bridge")

PORT = int(os.getenv("PORT", "3005") or "3005")
DEFAULT_TENANT = os.getenv("MAX_TENANT", "test").strip().lower() or "test"
FASTAPI_WEBHOOK_URL = os.getenv(
    "FASTAPI_WEBHOOK_URL",
    "http://localhost:8000/api/max-personal/test/webhook",
).strip()
FASTAPI_WEBHOOK_BASE_URL = os.getenv("FASTAPI_WEBHOOK_BASE_URL", "").strip()
MAX_SESSIONS_DIR = Path(os.getenv("MAX_SESSIONS_DIR", "./max_sessions")).resolve()
MAX_SESSIONS_DIR.mkdir(parents=True, exist_ok=True)

SESSION_DB_NAME = "session.db"
TENANT_SLUG_RE = re.compile(r"^[a-z0-9_]{1,48}$")


# ---------------------------------------------------------------------------
# Утилиты нормализации и генерации QR
# ---------------------------------------------------------------------------

def normalize_phone_digits(raw: str) -> str:
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 10 and digits.startswith("9"):
        return "7" + digits
    if len(digits) == 11 and digits.startswith("8"):
        return "7" + digits[1:]
    return digits


def format_plus_phone(raw: str) -> str:
    digits = normalize_phone_digits(raw)
    return f"+{digits}" if digits else str(raw or "").strip()


def looks_like_phone(val: str) -> bool:
    digits = re.sub(r"\D", "", str(val or ""))
    return len(digits) in (10, 11) and digits.startswith(("7", "8", "9"))


def make_qr_data_url(qr_url: str) -> str:
    qr = qrcode.QRCode(border=2, box_size=8)
    qr.add_data(qr_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _extract_user_display_name(user_obj: Any) -> str:
    if not user_obj:
        return "Клиент"
    names = getattr(user_obj, "names", None) or []
    for n in names:
        full = getattr(n, "name", None)
        if full:
            return str(full).strip()
        fn = getattr(n, "first_name", None) or ""
        ln = getattr(n, "last_name", None) or ""
        joined = f"{fn} {ln}".strip()
        if joined:
            return joined
    return "Клиент"


def resolve_webhook_url(tenant_id: str) -> str:
    if FASTAPI_WEBHOOK_BASE_URL:
        if "{tenant}" in FASTAPI_WEBHOOK_BASE_URL:
            return FASTAPI_WEBHOOK_BASE_URL.format(tenant=tenant_id)
        return f"{FASTAPI_WEBHOOK_BASE_URL.rstrip('/')}/{tenant_id}/webhook"
    if FASTAPI_WEBHOOK_URL:
        if "{tenant}" in FASTAPI_WEBHOOK_URL:
            return FASTAPI_WEBHOOK_URL.format(tenant=tenant_id)
        replaced = re.sub(
            r"/api/max-personal/[^/]+/webhook/?$",
            f"/api/max-personal/{tenant_id}/webhook",
            FASTAPI_WEBHOOK_URL,
        )
        return replaced
    return f"http://localhost:8000/api/max-personal/{tenant_id}/webhook"


# ---------------------------------------------------------------------------
# Провайдеры интерактивной авторизации PyMax для конкретного тенанта
# ---------------------------------------------------------------------------

class BridgeQrHandler:
    def __init__(self, session: "TenantMaxSession") -> None:
        self.session = session

    async def show_qr(self, qr_url: str) -> None:
        logger.info(f"[MAX Bridge:{self.session.tenant}] Получена QR-ссылка web.max.ru")
        self.session.qr_raw = qr_url
        self.session.qr_data_url = make_qr_data_url(qr_url)
        self.session.status = "QR_READY"
        self.session.authenticated = False
        self.session.message = "Отсканируйте QR-код в мобильном приложении MAX (Устройства -> Привязать устройство)"
        asyncio.create_task(self.session.emit_session_status("QR_READY", {"qr": self.session.qr_data_url}))


class BridgeSmsCodeProvider:
    def __init__(self, session: "TenantMaxSession") -> None:
        self.session = session

    async def get_code(self, phone: str) -> str:
        loop = asyncio.get_running_loop()
        self.session.sms_future = loop.create_future()
        self.session.status = "WAIT_CODE"
        self.session.authenticated = False
        self.session.message = f"Введите код из SMS / пуш-уведомления MAX, отправленный на {phone}"
        logger.info(f"[MAX Bridge:{self.session.tenant}] Ожидание SMS-кода для {phone}...")
        try:
            code = await asyncio.wait_for(self.session.sms_future, timeout=300.0)
            return str(code).strip()
        finally:
            self.session.sms_future = None


class BridgePasswordProvider:
    def __init__(self, session: "TenantMaxSession") -> None:
        self.session = session

    async def get_password(self, hint: Optional[str] = None) -> str:
        if self.session.pending_password:
            pwd = self.session.pending_password
            self.session.pending_password = None
            return pwd
        loop = asyncio.get_running_loop()
        self.session.password_future = loop.create_future()
        self.session.status = "WAIT_2FA"
        self.session.password_hint = hint
        self.session.authenticated = False
        self.session.message = f"Требуется облачный пароль 2FA MAX{f' (подсказка: {hint})' if hint else ''}"
        logger.info(f"[MAX Bridge:{self.session.tenant}] Ожидание облачного пароля 2FA...")
        try:
            pwd = await asyncio.wait_for(self.session.password_future, timeout=300.0)
            return str(pwd).strip()
        finally:
            self.session.password_future = None


# ---------------------------------------------------------------------------
# Изолированная сессия одного тенанта
# ---------------------------------------------------------------------------

_PYMAX_PATCHED = False


def _patch_pymax_models() -> None:
    """Делает опциональным поле ``intent`` в ``CallbackButton`` (PyMax 2.5.0).

    Веб-клиент MAX возвращает в истории чатов inline-кнопки ``CALLBACK`` без поля
    ``intent``, из-за чего ``LoginResponse`` падает с Pydantic ``ValidationError``.
    """
    global _PYMAX_PATCHED
    if _PYMAX_PATCHED:
        return

    try:
        import pymax.types.domain.attachments.keyboards.inline as kb_inline
        import pymax.types.domain.login  # noqa: F401
        import pymax.types.domain.message  # noqa: F401
        import pymax.types.domain.sync  # noqa: F401
        from pymax.types.domain.base import CamelModel
    except ImportError:
        return

    cb_cls = getattr(kb_inline, "CallbackButton", None)
    if cb_cls is not None and "intent" in cb_cls.model_fields:
        intent_field = cb_cls.model_fields["intent"]
        intent_field.annotation = Optional[str]
        intent_field.default = None
        cb_cls.model_rebuild(force=True)

        def _rebuild_subclasses(base_cls: type) -> None:
            for sub in base_cls.__subclasses__():
                try:
                    sub.model_rebuild(force=True)
                except Exception as exc:
                    logger.debug(f"[MAX Bridge] model_rebuild skip for {sub.__name__}: {exc}")
                _rebuild_subclasses(sub)

        _rebuild_subclasses(CamelModel)
        logger.info("[MAX Bridge] Applied PyMax CallbackButton.intent optionality patch")

    _PYMAX_PATCHED = True


class TenantMaxSession:
    def __init__(self, tenant: str, base_sessions_dir: Path) -> None:
        self.tenant = tenant
        self.session_dir = base_sessions_dir / tenant
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.auth_meta_file = self.session_dir / "auth_meta.json"
        self.phone_chat_map_file = self.session_dir / "phone_chat_map.json"
        self.webhook_url = resolve_webhook_url(tenant)

        self.status: str = "DISCONNECTED"
        self.authenticated: bool = False
        self.auth_mode: Optional[str] = None
        self.phone: Optional[str] = None
        self.user_id: Optional[int] = None
        self.name: Optional[str] = None
        self.qr_data_url: Optional[str] = None
        self.qr_raw: Optional[str] = None
        self.password_hint: Optional[str] = None
        self.message: str = "Личный MAX не подключен"

        self.client: Any = None
        self.runner_task: Optional[asyncio.Task] = None
        self.sms_future: Optional[asyncio.Future] = None
        self.password_future: Optional[asyncio.Future] = None
        self.pending_password: Optional[str] = None
        self.is_closing: bool = False
        self.auth_lock = asyncio.Lock()

        self.phone_to_chat: Dict[str, int] = {}
        self.chat_to_phone: Dict[str, str] = {}
        self.recent_api_sent_ids: collections.deque = collections.deque(maxlen=300)

        self._load_maps()

    def _load_maps(self) -> None:
        if self.phone_chat_map_file.exists():
            try:
                data = json.loads(self.phone_chat_map_file.read_text(encoding="utf-8"))
                p2c = data.get("phone_to_chat", {})
                c2p = data.get("chat_to_phone", {})
                self.phone_to_chat = {str(k): int(v) for k, v in p2c.items() if k and v is not None}
                self.chat_to_phone = {str(k): str(v) for k, v in c2p.items() if k and v}
            except Exception as e:
                logger.warning(f"[MAX Bridge:{self.tenant}] Failed to load phone_chat_map.json: {e}")

    def _persist_maps(self) -> None:
        try:
            self.phone_chat_map_file.write_text(
                json.dumps(
                    {"phone_to_chat": self.phone_to_chat, "chat_to_phone": self.chat_to_phone},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning(f"[MAX Bridge:{self.tenant}] Failed to persist phone_chat_map.json: {e}")

    def save_mapping(self, phone: str, chat_id: int, target_user_id: Optional[int] = None) -> None:
        """Сохраняет связку телефона и chat_id строго внутри изолированной сессии тенанта."""
        clean = normalize_phone_digits(phone)
        if not clean or chat_id is None:
            return
        self.phone_to_chat[clean] = int(chat_id)
        self.chat_to_phone[str(chat_id)] = clean
        if target_user_id is None and self.user_id is not None:
            try:
                cand_uid = int(chat_id) ^ int(self.user_id)
                if 1000 <= cand_uid < 2_000_000_000:
                    target_user_id = cand_uid
            except Exception:
                target_user_id = None
        if target_user_id and target_user_id > 0:
            self.chat_to_phone[str(target_user_id)] = clean
        self._persist_maps()

    def invalidate_mapping(self, chat_id: Optional[int] = None, phone: Optional[str] = None) -> None:
        """Удаляет устаревшую связку chat_id/phone из кэша сессии."""
        changed = False
        clean = normalize_phone_digits(phone or "")
        if chat_id is not None:
            chat_key = str(chat_id)
            mapped_phone = self.chat_to_phone.pop(chat_key, None)
            if mapped_phone is not None:
                changed = True
                if not clean:
                    clean = normalize_phone_digits(mapped_phone)
            if self.user_id is not None:
                try:
                    cand_uid = int(chat_id) ^ int(self.user_id)
                    if self.chat_to_phone.pop(str(cand_uid), None) is not None:
                        changed = True
                except Exception:
                    pass
        if clean:
            existing_chat = self.phone_to_chat.get(clean)
            if chat_id is None or existing_chat == int(chat_id):
                if self.phone_to_chat.pop(clean, None) is not None:
                    changed = True
            for k in [k for k, v in self.chat_to_phone.items() if v == clean]:
                if chat_id is None or k == str(chat_id):
                    self.chat_to_phone.pop(k, None)
                    changed = True
        if changed:
            self._persist_maps()

    def save_auth_meta(self, mode: str, phone: str = "") -> None:
        try:
            self.auth_meta_file.write_text(
                json.dumps({"mode": mode, "phone": phone}, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as e:
            logger.warning(f"[MAX Bridge:{self.tenant}] Failed to save auth_meta.json: {e}")

    def load_auth_meta(self) -> Dict[str, Any]:
        if self.auth_meta_file.exists():
            try:
                return json.loads(self.auth_meta_file.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def to_status_dict(self) -> Dict[str, Any]:
        effective_status = self.status
        effective_auth = self.authenticated
        effective_message = self.message
        if effective_status == "READY" and (
            (self.runner_task is not None and self.runner_task.done())
            or (self.client is not None and not getattr(self.client, "is_connected", True))
        ):
            effective_status = "DISCONNECTED"
            effective_auth = False
            effective_message = "Соединение с MAX потеряно, выполняется переподключение..."
        return {
            "status": effective_status,
            "authenticated": effective_auth,
            "auth_mode": self.auth_mode,
            "phone": self.phone,
            "user_id": self.user_id,
            "name": self.name,
            "qr": self.qr_data_url,
            "password_hint": self.password_hint,
            "tenant": self.tenant,
            "message": effective_message,
        }

    async def forward_webhook(self, payload: Dict[str, Any]) -> None:
        if not self.webhook_url:
            return
        headers: Dict[str, str] = {}
        bridge_secret = (os.getenv("BRIDGE_WEBHOOK_SECRET") or os.getenv("X_BRIDGE_TOKEN") or "").strip()
        if bridge_secret:
            headers["X-Bridge-Token"] = bridge_secret
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                await client.post(self.webhook_url, json=payload, headers=headers)
        except Exception as e:
            logger.warning(f"[MAX Bridge:{self.tenant}] Webhook forward error ({self.webhook_url}): {e}")

    async def emit_session_status(self, status_name: str, extra: Optional[Dict[str, Any]] = None) -> None:
        payload = {
            "typeWebhook": "sessionStatusChanged",
            "source": "max-personal",
            "tenant": self.tenant,
            "status": status_name,
            "phone": self.phone,
            "user_id": self.user_id,
            "name": self.name,
            "timestamp": int(time.time() * 1000),
        }
        if extra:
            payload.update(extra)
        await self.forward_webhook(payload)

    async def shutdown_client(self, wipe_session: bool = False) -> None:
        self.is_closing = True
        if self.sms_future and not self.sms_future.done():
            self.sms_future.cancel()
        if self.password_future and not self.password_future.done():
            self.password_future.cancel()
        self.sms_future = None
        self.password_future = None
        self.pending_password = None

        if self.runner_task and not self.runner_task.done():
            self.runner_task.cancel()
            try:
                await asyncio.wait_for(self.runner_task, timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError, Exception):
                pass
        self.runner_task = None

        if self.client is not None:
            try:
                await asyncio.wait_for(self.client.close(), timeout=4.0)
            except Exception as e:
                logger.debug(f"[MAX Bridge:{self.tenant}] Error closing client: {e}")
        self.client = None

        if wipe_session:
            for p in self.session_dir.glob("session.db*"):
                try:
                    p.unlink()
                except Exception:
                    pass
            if self.auth_meta_file.exists():
                try:
                    self.auth_meta_file.unlink()
                except Exception:
                    pass
            if self.phone_chat_map_file.exists():
                try:
                    self.phone_chat_map_file.unlink()
                except Exception:
                    pass
            self.phone_to_chat.clear()
            self.chat_to_phone.clear()
            self.phone = None
            self.user_id = None
            self.name = None
            self.auth_mode = None

        self.authenticated = False
        self.qr_data_url = None
        self.qr_raw = None
        self.password_hint = None
        self.is_closing = False

    @staticmethod
    async def is_personal_dialog_message(active_client: Any, message: Any, chat_id: Any) -> bool:
        """
        Разрешает пересылку только для личных диалогов 1-на-1.
        Игнорирует групповые чаты, каналы, комментарии к постам (post_id) и «Избранное» (chat_id <= 0).
        """
        if chat_id is None:
            return False
        if getattr(message, "post_id", None) is not None:
            return False

        try:
            chat_int = int(chat_id)
        except (TypeError, ValueError):
            return False

        if chat_int <= 0:
            return False

        chat_obj = None
        for c in getattr(active_client, "chats", None) or []:
            if getattr(c, "id", None) == chat_int:
                chat_obj = c
                break

        if chat_obj is None and hasattr(active_client, "get_chat"):
            try:
                chat_obj = await active_client.get_chat(chat_int)
            except Exception:
                chat_obj = None

        if chat_obj is not None:
            if getattr(chat_obj, "is_group", False) or getattr(chat_obj, "is_channel", False):
                return False
            if getattr(chat_obj, "is_dialog", None) is False:
                return False
            chat_type = str(getattr(chat_obj, "type", "") or "").upper()
            if chat_type and "DIALOG" not in chat_type:
                return False

        return True

    def _attach_handlers(self, client: Any, mode: str, phone: str = "") -> None:
        session = self

        @client.on_start()
        async def on_start(started_client: Any) -> None:
            me_contact = getattr(getattr(started_client, "me", None), "contact", None)
            my_id = getattr(me_contact, "id", None)
            my_phone_raw = getattr(me_contact, "phone", None)
            my_phone = normalize_phone_digits(str(my_phone_raw or phone or ""))
            my_name = _extract_user_display_name(me_contact) if me_contact else None

            session.user_id = my_id
            session.phone = my_phone or session.phone
            session.name = my_name
            session.auth_mode = mode
            session.status = "READY"
            session.authenticated = True
            session.qr_data_url = None
            session.qr_raw = None
            session.password_hint = None
            session.message = f"Подключен к личному MAX ({'+' + session.phone if session.phone else my_name or 'аккаунт активен'})"

            session.save_auth_meta(mode, session.phone or phone or "")
            logger.info(f"[MAX Bridge:{session.tenant}] Подключен (mode={mode}, user_id={my_id}, phone={session.phone})")
            asyncio.create_task(session.emit_session_status("READY", {"phone": session.phone, "name": session.name}))
            asyncio.create_task(session.sync_existing_chats(started_client))

        @client.on_message()
        async def on_message(message: Any, active_client: Any) -> None:
            try:
                msg_id = getattr(message, "id", None)
                if msg_id is not None and msg_id in session.recent_api_sent_ids:
                    return

                text = (getattr(message, "text", None) or "").strip()
                if not text:
                    return

                chat_id = getattr(message, "chat_id", None)
                cid_str = str(chat_id or "").strip()
                text_lower = text.lower()
                if cid_str in ("609960315", "14158716") or any(p in text_lower for p in ("новый вход", "new sign-in detected", "обнаружили вход в профиль")):
                    logger.info(f"[MAX Bridge:{session.tenant}] Ignoring system security notification from chat {chat_id}")
                    return

                if not await session.is_personal_dialog_message(active_client, message, chat_id):
                    logger.info(f"[MAX Bridge:{session.tenant}] Ignoring non-dialog/group/channel message from chat {chat_id}")
                    return

                sender_id = getattr(message, "sender", None)
                me_contact = getattr(getattr(active_client, "me", None), "contact", None)
                my_id = getattr(me_contact, "id", None)
                is_outgoing = (my_id is not None and sender_id == my_id)

                target_user_id = None
                sender_name = "Оператор" if is_outgoing else "Клиент"
                sender_phone = ""

                if not is_outgoing and sender_id is not None:
                    target_user_id = sender_id
                elif is_outgoing and chat_id is not None and my_id is not None:
                    target_user_id = int(chat_id) ^ int(my_id)

                if target_user_id is not None:
                    user_obj = active_client.get_cached_user(target_user_id)
                    if user_obj is None:
                        try:
                            user_obj = await active_client.get_user(target_user_id)
                        except Exception:
                            user_obj = None
                    if user_obj is not None:
                        if not is_outgoing:
                            sender_name = _extract_user_display_name(user_obj)
                        raw_u_phone = getattr(user_obj, "phone", None)
                        if raw_u_phone:
                            sender_phone = normalize_phone_digits(str(raw_u_phone))

                if not sender_phone and chat_id is not None:
                    sender_phone = session.chat_to_phone.get(str(chat_id), "")

                if sender_phone and chat_id is not None:
                    session.save_mapping(sender_phone, int(chat_id))

                type_webhook = "outgoingMessageReceived" if is_outgoing else "incomingMessageReceived"
                payload = {
                    "typeWebhook": type_webhook,
                    "source": "max-personal",
                    "tenant": session.tenant,
                    "idMessage": str(msg_id) if msg_id is not None else None,
                    "chatId": str(chat_id) if chat_id is not None else str(sender_id or ""),
                    "senderData": {
                        "chatId": str(chat_id) if chat_id is not None else str(sender_id or ""),
                        "sender": str(sender_id or ""),
                        "senderPhoneNumber": sender_phone,
                        "senderName": sender_name,
                        "senderContactName": sender_name,
                    },
                    "messageData": {
                        "typeMessage": "textMessage",
                        "textMessageData": {"textMessage": text},
                    },
                }
                logger.info(
                    f"[MAX Bridge:{session.tenant}] Forward {type_webhook} chatId={payload['chatId']} phone={sender_phone}: {text[:80]}"
                )
                await session.forward_webhook(payload)
            except Exception as e:
                logger.error(f"[MAX Bridge:{session.tenant}] Error handling MAX message: {e}", exc_info=True)

    def _build_client(self, mode: str, phone: str = "") -> Any:
        _patch_pymax_models()
        from pymax import Client, ExtraConfig, QrAuthFlow, SmsAuthFlow, WebClient

        if mode == "sms":
            auth_flow = SmsAuthFlow(
                code_provider=BridgeSmsCodeProvider(self),
                password_provider=BridgePasswordProvider(self),
            )
            client = Client(
                phone=phone,
                session_name=SESSION_DB_NAME,
                work_dir=str(self.session_dir),
                extra_config=ExtraConfig(reconnect=True, reconnect_delay=5.0),
                auth_flow=auth_flow,
            )
        else:
            auth_flow = QrAuthFlow(
                qr_provider=BridgeQrHandler(self),
                password_provider=BridgePasswordProvider(self),
            )
            client = WebClient(
                session_name=SESSION_DB_NAME,
                work_dir=str(self.session_dir),
                extra_config=ExtraConfig(reconnect=True, reconnect_delay=5.0),
                auth_flow=auth_flow,
            )
        self._attach_handlers(client, mode=mode, phone=phone)
        return client

    async def _run_client_loop(self, client: Any, mode: str, phone: str = "") -> None:
        active_client = client
        reconnect_delay = 10.0
        disconnect_notified = False

        while not self.is_closing:
            err_msg: Optional[str] = None
            try:
                await active_client.start()
                if self.is_closing:
                    return
                err_msg = "Соединение с MAX закрылось без ошибки (возможен service.unavailable)"
                logger.warning(f"[MAX Bridge:{self.tenant}] Client loop ({mode}) exited unexpectedly: {err_msg}")
            except asyncio.CancelledError:
                raise
            except Exception as e:
                if self.is_closing:
                    return
                err_msg = f"Ошибка MAX ({mode}): {e}"
                logger.error(f"[MAX Bridge:{self.tenant}] Client loop ({mode}) stopped with error: {e}")

            if self.is_closing:
                return

            try:
                await asyncio.wait_for(active_client.close(), timeout=4.0)
            except Exception:
                pass

            has_session = (self.session_dir / SESSION_DB_NAME).exists()
            was_ready = self.status == "READY" or self.authenticated
            if was_ready:
                reconnect_delay = 10.0
                disconnect_notified = False

            self.authenticated = False
            if not has_session:
                self.status = "AUTH_FAILURE"
                self.message = err_msg or f"Ошибка авторизации MAX ({mode})"
                await self.emit_session_status(self.status, {"message": self.message})
                return

            self.status = "DISCONNECTED"
            self.message = f"{err_msg}. Переподключение через {int(reconnect_delay)}с..."
            if was_ready or not disconnect_notified:
                await self.emit_session_status("DISCONNECTED", {"message": self.message})
                disconnect_notified = True

            await asyncio.sleep(reconnect_delay)
            if self.is_closing:
                return

            reconnect_delay = min(reconnect_delay * 2, 60.0)
            logger.info(f"[MAX Bridge:{self.tenant}] Попытка автопереподключения ({mode})...")
            active_client = self._build_client(mode=mode, phone=phone)
            self.client = active_client

    async def start_qr_flow(self, wipe_old: bool = False) -> None:
        async with self.auth_lock:
            await self.shutdown_client(wipe_session=wipe_old)
            self.auth_mode = "qr"
            self.status = "INITIALIZING"
            self.qr_data_url = None
            self.message = "Генерация QR-кода web.max.ru..."

            client = self._build_client(mode="qr")
            self.client = client
            self.runner_task = asyncio.create_task(self._run_client_loop(client, mode="qr"))

    async def start_sms_flow(self, phone: str, wipe_old: bool = False) -> None:
        formatted_phone = format_plus_phone(phone)
        async with self.auth_lock:
            await self.shutdown_client(wipe_session=wipe_old)
            self.auth_mode = "sms"
            self.phone = normalize_phone_digits(phone)
            self.status = "INITIALIZING"
            self.qr_data_url = None
            self.message = f"Запрос SMS-кода для {formatted_phone}..."

            client = self._build_client(mode="sms", phone=formatted_phone)
            self.client = client
            self.runner_task = asyncio.create_task(self._run_client_loop(client, mode="sms", phone=formatted_phone))

    async def sync_existing_chats(self, active_client: Any) -> None:
        """Синхронизирует телефонные номера из существующих личных диалогов в phone_to_chat."""
        try:
            me_contact = getattr(getattr(active_client, "me", None), "contact", None)
            my_id = getattr(me_contact, "id", None)
            if my_id is None:
                return
            chats = getattr(active_client, "chats", None) or []
            target_uids = []
            chat_map: Dict[int, int] = {}
            for c in chats:
                cid = getattr(c, "id", None)
                if cid is None:
                    continue
                try:
                    c_int = int(cid)
                    if c_int > 0 and getattr(c, "is_dialog", True):
                        uid = c_int ^ int(my_id)
                        target_uids.append(uid)
                        chat_map[uid] = c_int
                except Exception:
                    continue

            if target_uids:
                users = await active_client.get_users(target_uids)
                synced_count = 0
                for u in users:
                    u_phone = getattr(u, "phone", None)
                    uid = getattr(u, "id", None)
                    if u_phone and uid in chat_map:
                        clean_p = normalize_phone_digits(str(u_phone))
                        if clean_p:
                            self.save_mapping(clean_p, chat_map[uid])
                            synced_count += 1
                logger.info(f"[MAX Bridge:{self.tenant}] Синхронизировано {synced_count} контактов из открытых диалогов")
        except Exception as e:
            logger.debug(f"[MAX Bridge:{self.tenant}] sync_existing_chats: {e}")

    async def resolve_target_chat_id(
        self,
        chat_id_raw: str,
        phone_raw: str,
        force_phone_lookup: bool = False,
    ) -> tuple[int, str]:
        client = self.client
        if client is None or not client.is_connected:
            raise HTTPException(status_code=503, detail="Личный MAX не подключен")

        raw_id = (chat_id_raw or "").strip()
        raw_phone = (phone_raw or "").strip()

        if not force_phone_lookup:
            if raw_id and (raw_id in self.chat_to_phone or (raw_id.lstrip("-").isdigit() and not looks_like_phone(raw_id))):
                return int(raw_id), self.chat_to_phone.get(raw_id, normalize_phone_digits(raw_phone))

        phone_cand = normalize_phone_digits(raw_phone or raw_id)
        if not force_phone_lookup and phone_cand and phone_cand in self.phone_to_chat:
            return self.phone_to_chat[phone_cand], phone_cand

        if not phone_cand:
            if raw_id.lstrip("-").isdigit():
                return int(raw_id), ""
            raise HTTPException(status_code=400, detail="Не указан chatId или номер телефона получателя")

        user_obj = None
        last_err = None

        # 1. Попытка глобального поиска по номеру
        for cand in (f"+{phone_cand}", phone_cand):
            try:
                user_obj = await client.search_by_phone(cand)
                if user_obj is not None:
                    break
            except Exception as e:
                last_err = e

        # 2. Fallback: импорт контакта в телефонную книгу (Opcode.SYNC)
        if user_obj is None:
            try:
                from pymax.types.domain import ContactInfo
                imported = await client.import_contacts([
                    ContactInfo(phone=f"+{phone_cand}", first_name="Клиент")
                ])
                if imported:
                    user_obj = imported[0]
                    logger.info(f"[MAX Bridge:{self.tenant}] Получатель +{phone_cand} найден через import_contacts: user_id={getattr(user_obj, 'id', None)}")
            except Exception as e_imp:
                logger.debug(f"[MAX Bridge:{self.tenant}] import_contacts fallback: {e_imp}")

        # 3. Fallback: сканирование существующих диалогов
        if user_obj is None:
            try:
                await self.sync_existing_chats(client)
                if phone_cand in self.phone_to_chat:
                    return self.phone_to_chat[phone_cand], phone_cand
            except Exception as e_sync:
                logger.debug(f"[MAX Bridge:{self.tenant}] sync_existing_chats fallback: {e_sync}")

        if user_obj is None:
            raise HTTPException(
                status_code=404,
                detail=f"Пользователь с номером +{phone_cand} не найден в MAX ({last_err or 'not found'})",
            )

        me_contact = getattr(getattr(client, "me", None), "contact", None)
        my_id = getattr(me_contact, "id", None)

        resolved_chat_id: Optional[int] = None
        for c in client.chats or []:
            participants = getattr(c, "participants", {}) or {}
            if getattr(c, "is_dialog", False) and user_obj.id in participants:
                resolved_chat_id = int(c.id)
                break

        if resolved_chat_id is None and my_id is not None:
            resolved_chat_id = int(client.get_chat_id(user_obj.id, my_id))

        if resolved_chat_id is None:
            raise HTTPException(status_code=500, detail="Не удалось вычислить chat_id для пользователя MAX")

        self.save_mapping(phone_cand, resolved_chat_id, target_user_id=getattr(user_obj, "id", None))
        return resolved_chat_id, phone_cand


# ---------------------------------------------------------------------------
# Менеджер мультитенантных сессий
# ---------------------------------------------------------------------------

class TenantBridgeManager:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.sessions: Dict[str, TenantMaxSession] = {}

    @staticmethod
    def normalize_tenant(tenant: str) -> str:
        clean = (tenant or "").strip().lower()
        if not clean or not TENANT_SLUG_RE.match(clean):
            raise HTTPException(status_code=400, detail=f"Некорректный идентификатор тенанта: {tenant}")
        return clean

    def get(self, tenant: str) -> TenantMaxSession:
        slug = self.normalize_tenant(tenant)
        if slug not in self.sessions:
            self.sessions[slug] = TenantMaxSession(slug, self.base_dir)
        return self.sessions[slug]

    def migrate_legacy_root_session(self) -> None:
        """Переносит легаси-сессию из корня max_sessions/ в max_sessions/<DEFAULT_TENANT>/."""
        root_db = self.base_dir / SESSION_DB_NAME
        target_dir = self.base_dir / DEFAULT_TENANT
        target_db = target_dir / SESSION_DB_NAME
        if not root_db.exists() or target_db.exists():
            return
        target_dir.mkdir(parents=True, exist_ok=True)
        for pattern in ("session.db*", "auth_meta.json", "phone_chat_map.json"):
            for item in self.base_dir.glob(pattern):
                if item.is_file():
                    try:
                        shutil.move(str(item), str(target_dir / item.name))
                    except Exception as e:
                        logger.warning(f"[MAX Bridge] Legacy migration skip {item.name}: {e}")

    async def startup_restore(self) -> None:
        self.migrate_legacy_root_session()
        if not self.base_dir.exists():
            return
        for entry in sorted(self.base_dir.iterdir()):
            if not entry.is_dir():
                continue
            slug = entry.name.lower()
            if not TENANT_SLUG_RE.match(slug):
                continue
            session_file = entry / SESSION_DB_NAME
            meta_file = entry / "auth_meta.json"
            if session_file.exists() and meta_file.exists():
                sess = self.get(slug)
                meta = sess.load_auth_meta()
                mode = meta.get("mode")
                phone = meta.get("phone", "")
                if mode:
                    logger.info(f"[MAX Bridge:{slug}] Найдена сохранённая сессия (mode={mode}), автоподключение...")
                    try:
                        if mode == "sms" and phone:
                            await sess.start_sms_flow(phone, wipe_old=False)
                        else:
                            await sess.start_qr_flow(wipe_old=False)
                    except Exception as e:
                        logger.warning(f"[MAX Bridge:{slug}] Не удалось поднять сессию: {e}")

    async def shutdown_all(self) -> None:
        for sess in list(self.sessions.values()):
            await sess.shutdown_client(wipe_session=False)


manager = TenantBridgeManager(MAX_SESSIONS_DIR)


# ---------------------------------------------------------------------------
# FastAPI Lifecycle & HTTP API
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(_app: FastAPI):
    await manager.startup_restore()
    yield
    await manager.shutdown_all()


app = FastAPI(title="AIDA Personal MAX Bridge (Multi-Tenant)", lifespan=lifespan)


def _get_bridge_auth_secret() -> str:
    return (
        os.getenv("BRIDGE_WEBHOOK_SECRET", "").strip()
        or os.getenv("X_BRIDGE_TOKEN", "").strip()
        or os.getenv("BRIDGE_TOKEN", "").strip()
    )


@app.middleware("http")
async def verify_bridge_auth_middleware(request: Request, call_next):
    if request.url.path == "/health":
        return await call_next(request)
    expected = _get_bridge_auth_secret()
    if expected:
        provided = (request.headers.get("X-Bridge-Token") or "").strip()
        if not provided or not hmac.compare_digest(provided, expected):
            return JSONResponse(
                status_code=401,
                content={"status": "error", "detail": "Invalid or missing X-Bridge-Token"},
            )
    return await call_next(request)


class RequestCodeBody(BaseModel):
    phone: str


class SubmitCodeBody(BaseModel):
    code: str = ""
    password: str = ""


class SendMessageBody(BaseModel):
    chatId: str = ""
    phone: str = ""
    message: str


class CheckPhoneBody(BaseModel):
    phone: str = ""
    chatId: str = ""


async def _handle_start_qr(sess: TenantMaxSession) -> Dict[str, Any]:
    await sess.start_qr_flow(wipe_old=True)
    for _ in range(25):
        if sess.status in ("QR_READY", "READY", "AUTH_FAILURE"):
            break
        await asyncio.sleep(0.2)
    return sess.to_status_dict()


async def _handle_request_sms(sess: TenantMaxSession, body: RequestCodeBody) -> Dict[str, Any]:
    clean_phone = normalize_phone_digits(body.phone)
    if len(clean_phone) < 10:
        raise HTTPException(status_code=400, detail="Укажите корректный номер телефона")
    await sess.start_sms_flow(body.phone, wipe_old=True)
    for _ in range(30):
        if sess.status in ("WAIT_CODE", "READY", "AUTH_FAILURE"):
            break
        await asyncio.sleep(0.2)
    return sess.to_status_dict()


async def _handle_submit_code(sess: TenantMaxSession, body: SubmitCodeBody) -> Dict[str, Any]:
    code = (body.code or "").strip()
    password = (body.password or "").strip()

    if password:
        if sess.password_future and not sess.password_future.done():
            sess.password_future.set_result(password)
        else:
            sess.pending_password = password

    if code and sess.sms_future and not sess.sms_future.done():
        sess.sms_future.set_result(code)
    elif sess.status == "WAIT_CODE" and not code:
        raise HTTPException(status_code=400, detail="Введите SMS-код")
    elif sess.status == "WAIT_2FA" and not password:
        raise HTTPException(status_code=400, detail="Введите облачный пароль 2FA")
    elif not sess.sms_future and not sess.password_future:
        raise HTTPException(status_code=400, detail="Мост сейчас не ожидает ввод кода или пароля")

    for _ in range(30):
        if sess.status in ("READY", "WAIT_2FA", "AUTH_FAILURE"):
            break
        await asyncio.sleep(0.2)
    return sess.to_status_dict()


def _is_not_found_send_error(err: Exception) -> bool:
    low = str(err or "").lower()
    return any(marker in low for marker in ("not.found", "common.finder", "chat.not.found", "не найдено"))


def _build_sent_message_response(
    sess: TenantMaxSession,
    sent_msg: Any,
    chat_id: int,
    resolved_phone: str,
) -> Dict[str, Any]:
    msg_id = getattr(sent_msg, "id", None)
    if msg_id is not None:
        sess.recent_api_sent_ids.append(msg_id)
    return {
        "status": "ok",
        "idMessage": str(msg_id) if msg_id is not None else None,
        "chatId": str(chat_id),
        "phone": resolved_phone,
        "tenant": sess.tenant,
    }


async def _handle_check_phone(sess: TenantMaxSession, body: CheckPhoneBody) -> Dict[str, Any]:
    """Проверяет, зарегистрирован ли номер телефона в MAX, без отправки сообщения."""
    try:
        target_chat_id, resolved_phone = await sess.resolve_target_chat_id(body.chatId, body.phone)
        return {
            "status": "ok",
            "exists": True,
            "chatId": str(target_chat_id),
            "phone": resolved_phone or normalize_phone_digits(body.phone or body.chatId),
            "tenant": sess.tenant,
        }
    except HTTPException as exc:
        if exc.status_code == 404:
            return {
                "status": "ok",
                "exists": False,
                "chatId": None,
                "phone": normalize_phone_digits(body.phone or body.chatId),
                "tenant": sess.tenant,
                "detail": str(exc.detail),
            }
        raise
    except Exception as e:
        logger.error(f"[MAX Bridge:{sess.tenant}] Check phone failed: {e}")
        raise HTTPException(status_code=502, detail=f"Ошибка проверки номера в MAX: {e}")


async def _handle_send_message(sess: TenantMaxSession, body: SendMessageBody) -> Dict[str, Any]:
    if not body.message or not body.message.strip():
        raise HTTPException(status_code=400, detail="Текст сообщения пуст")

    target_chat_id, resolved_phone = await sess.resolve_target_chat_id(body.chatId, body.phone)
    try:
        sent_msg = await sess.client.send_message(chat_id=target_chat_id, text=body.message)
        return _build_sent_message_response(sess, sent_msg, target_chat_id, resolved_phone)
    except Exception as e:
        fallback_phone = normalize_phone_digits(
            body.phone or resolved_phone or sess.chat_to_phone.get(str(target_chat_id), "")
        )
        if _is_not_found_send_error(e) and fallback_phone:
            logger.warning(
                f"[MAX Bridge:{sess.tenant}] chat_id={target_chat_id} не найден ({e}); "
                f"пере-резолв по +{fallback_phone}"
            )
            sess.invalidate_mapping(chat_id=target_chat_id, phone=fallback_phone)
            new_chat_id, new_phone = await sess.resolve_target_chat_id(
                "", fallback_phone, force_phone_lookup=True
            )
            if new_chat_id != target_chat_id:
                try:
                    sent_msg = await sess.client.send_message(chat_id=new_chat_id, text=body.message)
                    return _build_sent_message_response(sess, sent_msg, new_chat_id, new_phone)
                except Exception as retry_err:
                    logger.error(
                        f"[MAX Bridge:{sess.tenant}] Send message failed after re-resolve "
                        f"(chat_id={new_chat_id}): {retry_err}"
                    )
                    raise HTTPException(status_code=502, detail=f"Ошибка отправки в MAX: {retry_err}")

        logger.error(f"[MAX Bridge:{sess.tenant}] Send message failed (chat_id={target_chat_id}): {e}")
        raise HTTPException(status_code=502, detail=f"Ошибка отправки в MAX: {e}")


async def _handle_logout(sess: TenantMaxSession) -> Dict[str, Any]:
    await sess.shutdown_client(wipe_session=True)
    sess.status = "DISCONNECTED"
    sess.phone = None
    sess.user_id = None
    sess.name = None
    sess.auth_mode = None
    sess.message = "Сессия MAX сброшена"
    await sess.emit_session_status("DISCONNECTED", {"message": sess.message})
    return {"status": "ok", "tenant": sess.tenant, "message": sess.message}


async def _handle_restart(sess: TenantMaxSession) -> Dict[str, Any]:
    meta = sess.load_auth_meta()
    mode = meta.get("mode") or sess.auth_mode or "qr"
    phone = meta.get("phone") or sess.phone or ""
    if mode == "sms" and phone:
        await sess.start_sms_flow(phone, wipe_old=False)
    else:
        await sess.start_qr_flow(wipe_old=False)
    return {"status": "ok", "tenant": sess.tenant, "message": "Перезапуск MAX-моста выполнен"}


@app.get("/health")
async def health():
    tenants_map = {
        slug: bool(sess.authenticated and sess.status == "READY")
        for slug, sess in manager.sessions.items()
    }
    default_sess = manager.sessions.get(DEFAULT_TENANT)
    return {
        "status": "ok",
        "bridge": "max-personal",
        "multi_tenant": True,
        "tenant": DEFAULT_TENANT,
        "connected": bool(default_sess and default_sess.authenticated and default_sess.status == "READY"),
        "tenants": tenants_map,
    }


# ── Multi-tenant routes (`/tenants/{tenant}/...`) ────────────────────────────

@app.get("/tenants/{tenant}/status")
async def get_tenant_status(tenant: str):
    return manager.get(tenant).to_status_dict()


@app.post("/tenants/{tenant}/auth/qr")
async def start_tenant_qr_auth(tenant: str):
    return await _handle_start_qr(manager.get(tenant))


@app.post("/tenants/{tenant}/auth/request-code")
async def request_tenant_sms_code(tenant: str, body: RequestCodeBody):
    return await _handle_request_sms(manager.get(tenant), body)


@app.post("/tenants/{tenant}/auth/submit-code")
async def submit_tenant_sms_code(tenant: str, body: SubmitCodeBody):
    return await _handle_submit_code(manager.get(tenant), body)


@app.post("/tenants/{tenant}/check-phone")
async def check_tenant_phone(tenant: str, body: CheckPhoneBody):
    return await _handle_check_phone(manager.get(tenant), body)


@app.post("/tenants/{tenant}/send-message")
async def send_tenant_message(tenant: str, body: SendMessageBody):
    return await _handle_send_message(manager.get(tenant), body)


@app.post("/tenants/{tenant}/logout")
async def logout_tenant(tenant: str):
    return await _handle_logout(manager.get(tenant))


@app.post("/tenants/{tenant}/restart")
async def restart_tenant(tenant: str):
    return await _handle_restart(manager.get(tenant))


# ── Legacy single-tenant routes (delegated to DEFAULT_TENANT) ────────────────

@app.get("/status")
async def get_status():
    return manager.get(DEFAULT_TENANT).to_status_dict()


@app.post("/auth/qr")
async def start_qr_auth():
    return await _handle_start_qr(manager.get(DEFAULT_TENANT))


@app.post("/auth/request-code")
async def request_sms_code(body: RequestCodeBody):
    return await _handle_request_sms(manager.get(DEFAULT_TENANT), body)


@app.post("/auth/submit-code")
async def submit_sms_code(body: SubmitCodeBody):
    return await _handle_submit_code(manager.get(DEFAULT_TENANT), body)


@app.post("/check-phone")
async def check_phone(body: CheckPhoneBody):
    return await _handle_check_phone(manager.get(DEFAULT_TENANT), body)


@app.post("/send-message")
async def send_message(body: SendMessageBody):
    return await _handle_send_message(manager.get(DEFAULT_TENANT), body)


@app.post("/logout")
async def logout():
    return await _handle_logout(manager.get(DEFAULT_TENANT))


@app.post("/restart")
async def restart():
    return await _handle_restart(manager.get(DEFAULT_TENANT))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)

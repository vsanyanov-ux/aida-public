import json
import logging
from datetime import datetime
from typing import Optional, List, Dict, Any
from core.db.base import DatabaseConnection
from core.phone_utils import normalize_phone

logger = logging.getLogger(__name__)


class SessionsRepository:
    """Репозиторий для управления сессиями диалогов, состоянием (state) и журналом сообщений."""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def get_session_messages(self, session_id: str) -> List[Dict[str, Any]]:
        """Возвращает историю сообщений сессии."""
        try:
            with self.db.connect() as conn:
                row = conn.execute("SELECT messages_json FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
                if row and row["messages_json"]:
                    return json.loads(row["messages_json"])
                return []
        except Exception:
            return []

    def save_session_messages(self, session_id: str, messages: list):
        """Сохраняет историю сообщений сессии с сохранением существующего состояния."""
        with self.db.connect() as conn:
            row = conn.execute("SELECT session_state_json FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            state_val = row["session_state_json"] if row else None
            
            conn.execute(
                "INSERT OR REPLACE INTO sessions (session_id, messages_json, session_state_json, updated_at) VALUES (?, ?, ?, ?)",
                (session_id, json.dumps(messages, ensure_ascii=False), state_val, datetime.now().isoformat())
            )
            conn.commit()

    def get_session_state(self, session_id: str) -> dict:
        """Возвращает текущее состояние FSM/Journey сессии."""
        try:
            with self.db.connect() as conn:
                row = conn.execute("SELECT session_state_json FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
                if row and row["session_state_json"]:
                    return json.loads(row["session_state_json"])
                return {}
        except Exception:
            return {}

    def save_session_state(self, session_id: str, state: dict):
        """Сохраняет состояние FSM/Journey сессии."""
        with self.db.connect() as conn:
            row = conn.execute("SELECT messages_json FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
            messages_val = row["messages_json"] if row else json.dumps([])
            
            conn.execute(
                "INSERT OR REPLACE INTO sessions (session_id, messages_json, session_state_json, updated_at) VALUES (?, ?, ?, ?)",
                (session_id, messages_val, json.dumps(state, ensure_ascii=False), datetime.now().isoformat())
            )
            conn.commit()

    def log_dialog_message(
        self,
        session_id: str,
        role: str,
        text: str,
        client_phone: str = "",
        channel: str = "",
        business_type: str = ""
    ):
        """Сохраняет реплику диалога в несгораемый журнал dialog_logs."""
        if not text or not str(text).strip():
            return
        try:
            with self.db.connect() as conn:
                conn.execute(
                    """
                    INSERT INTO dialog_logs (session_id, client_phone, role, text, channel, business_type, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id,
                        client_phone or "",
                        role,
                        str(text).strip(),
                        channel or "",
                        business_type or "",
                        datetime.now().isoformat()
                    )
                )
                conn.commit()
        except Exception as e:
            logger.error(f"[SessionsRepository] Ошибка логирования в dialog_logs: {e}")

    def get_dialog_logs(
        self,
        session_id: Optional[str] = None,
        client_phone: Optional[str] = None,
        limit: int = 100
    ) -> List[Dict[str, Any]]:
        """Возвращает историю реплик из несгораемого архива."""
        try:
            with self.db.connect() as conn:
                if session_id:
                    rows = conn.execute("SELECT * FROM dialog_logs WHERE session_id = ? ORDER BY id ASC LIMIT ?", (session_id, limit)).fetchall()
                elif client_phone:
                    rows = conn.execute("SELECT * FROM dialog_logs WHERE client_phone = ? ORDER BY id ASC LIMIT ?", (client_phone, limit)).fetchall()
                else:
                    rows = conn.execute("SELECT * FROM dialog_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
                return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"[SessionsRepository] Ошибка чтения dialog_logs: {e}")
            return []

    def append_session_message(
        self,
        session_id: str,
        role: str,
        text: str,
        client_phone: str = "",
        channel: str = "",
        business_type: str = ""
    ):
        """Добавляет реплику в сессию и записывает в несгораемый лог."""
        self.log_dialog_message(session_id=session_id, role=role, text=text, client_phone=client_phone, channel=channel, business_type=business_type)
        messages = self.get_session_messages(session_id)
        messages.append({"role": role, "text": text})
        messages = messages[-15:]
        self.save_session_messages(session_id, messages)

    def clear_session(self, session_id: str):
        """Очищает сессию по ID."""
        with self.db.connect() as conn:
            conn.execute("DELETE FROM sessions WHERE session_id = ?", (session_id,))
            conn.commit()

    def clear_session_by_phone(self, phone: str):
        """Удаляет все связанные сессии по номеру телефона."""
        target = normalize_phone(phone)
        if not target:
            target = phone.strip()
        if not target:
            return
        core_digits = target[1:] if len(target) == 11 else target
        with self.db.connect() as conn:
            rows = conn.execute("SELECT session_id, session_state_json FROM sessions").fetchall()
            sids_to_del = []
            for row in rows:
                sid = row["session_id"]
                state_json = row["session_state_json"] or ""
                if (target in sid) or (core_digits and len(core_digits) >= 7 and core_digits in sid) or (target in state_json):
                    sids_to_del.append(sid)
            for sid in sids_to_del:
                conn.execute("DELETE FROM sessions WHERE session_id = ?", (sid,))
            conn.commit()

    def get_all_sessions(self, tenant_id: Optional[int] = None) -> Dict[str, list]:
        """Возвращает все активные сессии."""
        try:
            with self.db.connect() as conn:
                if tenant_id is not None:
                    rows = conn.execute("SELECT session_id, messages_json FROM sessions WHERE tenant_id = ?", (tenant_id,)).fetchall()
                else:
                    rows = conn.execute("SELECT session_id, messages_json FROM sessions").fetchall()
                return {row["session_id"]: json.loads(row["messages_json"]) if row["messages_json"] else [] for row in rows}
        except Exception:
            return {}

    def get_all_session_states(self, tenant_id: Optional[int] = None) -> Dict[str, dict]:
        """Возвращает состояния всех сессий одним запросом (для быстрого сопоставления)."""
        try:
            with self.db.connect() as conn:
                if tenant_id is not None:
                    rows = conn.execute("SELECT session_id, session_state_json, updated_at FROM sessions WHERE tenant_id = ?", (tenant_id,)).fetchall()
                else:
                    rows = conn.execute("SELECT session_id, session_state_json, updated_at FROM sessions").fetchall()
                result = {}
                for row in rows:
                    st = json.loads(row["session_state_json"]) if row["session_state_json"] else {}
                    if "updated_at" not in st and "updated_at" in row.keys() and row["updated_at"]:
                        st["updated_at"] = row["updated_at"]
                    result[row["session_id"]] = st
                return result
        except Exception:
            return {}

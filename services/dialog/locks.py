# -*- coding: utf-8 -*-
"""Потокобезопасные FIFO-мьютексы сессий, DialogResult и callback-ключи анпаузы."""

import collections
import threading
from dataclasses import dataclass, field


class _SessionMutex:
    """Кросс-поточный FIFO-мьютекс без привязки к потоку (совместим с asyncio и разными event loops)."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._busy = False
        self._queue: collections.deque[int] = collections.deque()
        self._seq = 0

    def try_lock_nowait(self) -> bool:
        with self._cond:
            if self._busy or self._queue:
                return False
            self._busy = True
            return True

    def reserve(self) -> int:
        with self._cond:
            self._seq += 1
            ticket = self._seq
            self._queue.append(ticket)
            return ticket

    def acquire_ticket(self, ticket: int, cancel_event: threading.Event) -> bool:
        with self._cond:
            acquired = False
            try:
                while self._busy or (self._queue and self._queue[0] != ticket):
                    if cancel_event.is_set():
                        return False
                    self._cond.wait(timeout=0.2)
                if cancel_event.is_set():
                    return False
                if self._queue and self._queue[0] == ticket:
                    self._queue.popleft()
                self._busy = True
                acquired = True
                return True
            finally:
                if not acquired:
                    try:
                        self._queue.remove(ticket)
                    except ValueError:
                        pass
                    self._cond.notify_all()

    def cancel_ticket(self, ticket: int) -> None:
        with self._cond:
            try:
                self._queue.remove(ticket)
            except ValueError:
                pass
            self._cond.notify_all()

    def release(self) -> None:
        with self._cond:
            self._busy = False
            self._cond.notify_all()


_SESSION_LOCKS: "collections.OrderedDict[str, _SessionMutex]" = collections.OrderedDict()
_SESSION_LOCKS_GUARD = threading.Lock()
_MAX_SESSION_LOCKS = 2048


def _get_session_lock(session_id: str) -> _SessionMutex:
    """Возвращает индивидуальную FIFO-блокировку для сессии (защита от гонок при серии сообщений)."""
    key = str(session_id or "default")
    with _SESSION_LOCKS_GUARD:
        lock = _SESSION_LOCKS.get(key)
        if lock is not None:
            _SESSION_LOCKS.move_to_end(key)
            return lock
        lock = _SessionMutex()
        _SESSION_LOCKS[key] = lock
        if len(_SESSION_LOCKS) > _MAX_SESSION_LOCKS:
            for old_key in list(_SESSION_LOCKS.keys()):
                if len(_SESSION_LOCKS) <= _MAX_SESSION_LOCKS:
                    break
                old_lock = _SESSION_LOCKS[old_key]
                if old_lock.try_lock_nowait():
                    try:
                        _SESSION_LOCKS.pop(old_key, None)
                    finally:
                        old_lock.release()
        return lock


@dataclass
class DialogResult:
    reply_text: str = ""
    order_created: bool = False
    order_data: dict = field(default_factory=dict)
    is_paused: bool = False
    is_handover: bool = False
    status: str = "ok"


def get_unpause_callback_data(channel: str, chat_id: str) -> str:
    """Возвращает корректный callback_data для кнопки снятия ИИ с паузы в Telegram."""
    ch = (channel or "").lower().strip()
    if ch.startswith("wa") or ch.startswith("wh"):
        return f"unpause_wa_{chat_id}"
    if ch.startswith("tg") or ch.startswith("te"):
        return f"unpause_tg_{chat_id}"
    if ch in ("max_personal", "maxp"):
        return f"unpause_maxp_{chat_id}"
    if ch.startswith("max") or ch.startswith("ma"):
        return f"unpause_max_{chat_id}"
    return f"unpause_{ch}_{chat_id}"

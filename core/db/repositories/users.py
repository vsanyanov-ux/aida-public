import logging
from typing import Optional, List, Dict, Any
from core.db.base import DatabaseConnection

logger = logging.getLogger(__name__)


class UsersRepository:
    """Репозиторий для управления пользователями CRM (мастера, администраторы)."""

    def __init__(self, db: DatabaseConnection):
        self.db = db

    def create_user(
        self,
        username: str,
        password_hash: str,
        full_name: str = "",
        phone: str = "",
        salon_address: str = "",
        role: str = "master"
    ) -> int:
        """Создает нового пользователя CRM."""
        with self.db.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO users (username, password_hash, full_name, phone, salon_address, role)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (username.strip(), password_hash, full_name.strip(), phone.strip(), salon_address.strip(), role)
            )
            conn.commit()
            return cursor.lastrowid

    def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        """Возвращает пользователя по уникальному логину."""
        try:
            with self.db.connect() as conn:
                row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"[UsersRepository] get_user_by_username failed for '{username}': {e}")
            return None

    def get_user_by_id(self, user_id: int) -> Optional[Dict[str, Any]]:
        """Возвращает пользователя по ID."""
        try:
            with self.db.connect() as conn:
                row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
                return dict(row) if row else None
        except Exception as e:
            logger.error(f"[UsersRepository] get_user_by_id failed for ID {user_id}: {e}")
            return None

    def get_all_users(self) -> List[Dict[str, Any]]:
        """Возвращает список всех пользователей."""
        try:
            with self.db.connect() as conn:
                rows = conn.execute(
                    "SELECT id, username, full_name, phone, salon_address, role, created_at FROM users ORDER BY id ASC"
                ).fetchall()
                return [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"[UsersRepository] get_all_users failed: {e}")
            return []

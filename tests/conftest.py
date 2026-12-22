# -*- coding: utf-8 -*-
"""
Глобальная песочница баз данных для автотестов (pytest).
Гарантирует, что ни один тест (даже при падении или прерывании) не создаёт фантомные записи
и не удаляет реальные брони в рабочих файлах gladkaya.db и test.db.
"""

import os
import shutil
import tempfile

_SANDBOX_TMP_DIR = None


def pytest_configure(config):
    global _SANDBOX_TMP_DIR
    if not os.environ.get("AI_ADMIN_TEST_DB_DIR"):
        _SANDBOX_TMP_DIR = tempfile.mkdtemp(prefix="ai_admin_pytest_dbs_")
        os.environ["AI_ADMIN_TEST_DB_DIR"] = _SANDBOX_TMP_DIR


def pytest_unconfigure(config):
    global _SANDBOX_TMP_DIR
    if _SANDBOX_TMP_DIR and os.path.exists(_SANDBOX_TMP_DIR):
        try:
            from core.db.store import _STORES_CACHE
            _STORES_CACHE.clear()
        except Exception:
            pass
        shutil.rmtree(_SANDBOX_TMP_DIR, ignore_errors=True)
        _SANDBOX_TMP_DIR = None

# -*- coding: utf-8 -*-
"""
Regression test for:
В тестовом кабинете нет каталога и чужих записей из Гладкой.
Ensures:
1. CSS: body.tenant-test does NOT hide #nav-catalog or #section-catalog.
2. JS: allowedTabs for test includes 'catalog'.
3. API: /api/services for test tenant returns Alexandra's catalog and 0 Gladkaya procedures.
4. DB: test.db is strictly isolated and does not contain foreign Gladkaya bookings (Денисова, Колдомасова)
   or Gladkaya services/cosmetics.
"""

import os
import sys
import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from main import app
from core.db.store import get_store, ensure_test_tenant_user
from scripts.init_test_tenant import init_test_tenant


@pytest.fixture(autouse=True)
def ensure_clean_test_tenant():
    init_test_tenant()
    yield


def test_test_tenant_css_and_js_catalog_visibility():
    """Проверяет, что вкладка Каталог не скрыта через CSS или JS для тестового кабинета."""
    css_path = os.path.join(PROJECT_ROOT, "static", "css", "crm_base.css")
    with open(css_path, "r", encoding="utf-8") as f:
        css = f.read()

    # Не должно быть сокрытия каталога для tenant-test
    assert "body.tenant-test #nav-catalog" not in css
    assert "body.tenant-test #section-catalog" not in css

    js_path = os.path.join(PROJECT_ROOT, "static", "js", "crm", "core.js")
    with open(js_path, "r", encoding="utf-8") as f:
        js = f.read()

    # В JS fallback allowedTabs для test обязан содержать catalog
    assert "'catalog'" in js


def test_test_tenant_catalog_api_returns_alexandra_procedures():
    """Проверяет, что в каталоге тестового кабинета отдаются процедуры Александры, а не Гладки."""
    client = TestClient(app)
    login_res = client.post("/api/auth/login", json={"username": "test", "password": "test2026"})
    assert login_res.status_code == 200

    services_res = client.get("/api/services")
    assert services_res.status_code == 200
    services = services_res.json()

    assert len(services) >= 23
    assert all(s.get("business_type") == "test" for s in services)
    names = [s.get("name") for s in services]
    assert "Комбинированная чистка лица на космецевтике Gigi" in names
    assert "Желтый (ретиноловый) пилинг срединный" in names
    assert "Увеличение губ (препарат Корея)" in names
    assert "Ботулотоксин (ботокс, за 1 единицу)" in names
    assert "Филлеры (контурная пластика)" in names
    assert "Мадеротерапия" in names
    assert "Антицеллюлитный массаж" in names
    assert "Массаж спины" in names

    # Процедуры Гладки не должны подмешиваться в каталог Александры
    assert "Подбор ухода за кожей лица" not in names


def test_test_tenant_no_foreign_gladkaya_bookings_or_items():
    """Проверяет, что в test.db отсутствуют чужие заявки из клиники Гладки."""
    client = TestClient(app)
    login_res = client.post("/api/auth/login", json={"username": "test", "password": "test2026"})
    assert login_res.status_code == 200

    bookings_res = client.get("/api/bookings")
    assert bookings_res.status_code == 200
    bookings = bookings_res.json()

    # Строгий запрет наличия чужих клиентов Гладки в тестовом кабинете
    forbidden_names = {"Любовь Денисова", "Яна Колдомасова", "Татьяна Папкова"}
    forbidden_phones = {"79518288197", "89508402038", "79889523035"}

    for b in bookings:
        assert b.get("client_name") not in forbidden_names
        assert b.get("client_phone") not in forbidden_phones

    # Прямая проверка БД test.db
    t_store = get_store("test")
    with t_store.db.connect() as conn:
        gladkaya_svcs = conn.execute("SELECT count(*) FROM services WHERE business_type = 'gladkaya'").fetchone()[0]
        gladkaya_cosm = conn.execute("SELECT count(*) FROM cosmetics_catalog WHERE business_type = 'gladkaya'").fetchone()[0]
        assert gladkaya_svcs == 0, f"Найдено {gladkaya_svcs} чужих услуг gladkaya в test.db"
        assert gladkaya_cosm == 0, f"Найдено {gladkaya_cosm} чужих товаров gladkaya в test.db"

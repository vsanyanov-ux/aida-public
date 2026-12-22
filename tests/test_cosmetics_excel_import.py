import pytest
from pathlib import Path
from fastapi.testclient import TestClient
from main import app
from core.security import create_session_token
from database import get_store

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXCEL_PATH = PROJECT_ROOT / "artifacts" / "cosmetics_september_7.xlsx"
if not EXCEL_PATH.exists():
    EXCEL_PATH = PROJECT_ROOT / "media_29036565" / "2026-09-07" / "cosmetics_september_7.xlsx"

def test_excel_file_exists_and_has_37_products():
    import openpyxl
    assert EXCEL_PATH.exists(), "Excel file must exist"
    wb = openpyxl.load_workbook(str(EXCEL_PATH), data_only=True)
    ws = wb.active
    rows = [r for r in ws.iter_rows(values_only=True) if r and r[0] is not None]
    # 1 header row + 37 product rows = 38 rows
    assert len(rows) == 38, f"Expected 38 rows (1 header + 37 items), got {len(rows)}"
    
    header = rows[0]
    assert "Бренд" in header
    assert "Стоимость (₽)" in header
    assert "Файл фотографии" in header

def test_upload_excel_endpoint_api():
    client = TestClient(app)
    token = create_session_token(1, "gladkaya", role="admin", business_type="gladkaya")
    csrf_token = "test_csrf_token_12345"
    cookies = {"crm_session": token, "csrf_token": csrf_token}
    
    with open(str(EXCEL_PATH), "rb") as f:
        files = {"file": ("cosmetics_september_7.xlsx", f, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
        resp = client.post(
            "/api/cosmetics/upload-excel",
            files=files,
            cookies=cookies,
            headers={"X-CSRF-Token": csrf_token},
        )
        
    assert resp.status_code == 200, f"Upload failed: {resp.text}"
    data = resp.json()
    assert data["status"] == "success"
    assert data["total"] == 37

def test_cosmetics_catalog_contains_all_brands_with_photos():
    store = get_store("gladkaya")
    catalog = store.cosmetics.get_catalog(business_type="gladkaya", brand="ANGIOPHARM")
    assert len(catalog) >= 22
    
    # Check that each item has a valid image_url and price > 0
    for item in catalog:
        assert item["price"] > 0
        assert "photo_" in item["image_url"] or item["image_url"].startswith("/media")

    factology_items = store.cosmetics.get_catalog(business_type="gladkaya", brand="Factology")
    assert len(factology_items) >= 1
    cream = next((i for i in factology_items if "FC014" in i["name"] or "FC 014" in i.get("code", "") or "Базовый крем" in i["name"]), None)
    assert cream is not None
    assert cream["price"] == 2550.0
    assert "photo_24" in cream["image_url"]

    vh_items = store.cosmetics.get_catalog(business_type="gladkaya", brand="Virgin Hair")
    assert len(vh_items) >= 14
    vh_shampoo = next((i for i in vh_items if "Легкость жизни" in i["name"]), None)
    assert vh_shampoo is not None
    assert vh_shampoo["price"] == 1759.0
    assert "photo_23" in vh_shampoo["image_url"]
        
def test_static_media_serving():
    client = TestClient(app)
    anon_resp = client.get("/media_29036565/2026-09-07/photo_01.webp")
    assert anon_resp.status_code == 401

    token = create_session_token(1, "gladkaya", role="admin", business_type="gladkaya")
    resp = client.get(
        "/media_29036565/2026-09-07/photo_01.webp",
        cookies={"crm_session": token},
    )
    assert resp.status_code == 200
    assert len(resp.content) > 1000

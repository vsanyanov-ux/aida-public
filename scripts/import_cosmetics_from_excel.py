import os
import sys
import sqlite3
from pathlib import Path
import openpyxl

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
EXCEL_PATH = PROJECT_ROOT / "artifacts" / "cosmetics_september_7.xlsx"
if not EXCEL_PATH.exists():
    EXCEL_PATH = PROJECT_ROOT / "media_29036565" / "2026-09-07" / "cosmetics_september_7.xlsx"
DB_PATH = PROJECT_ROOT / "gladkaya.db"

def import_cosmetics(excel_file: Path, db_file: Path, business_type: str = "gladkaya", tenant_id: int = 1):
    print(f"Opening {excel_file}...")
    wb = openpyxl.load_workbook(str(excel_file), data_only=True)
    ws = wb.active
    
    rows = list(ws.iter_rows(values_only=True))
    if not rows:
        print("Excel file is empty!")
        return 0
        
    headers = [str(h).strip() if h else "" for h in rows[0]]
    print(f"Headers: {headers}")
    
    conn = sqlite3.connect(str(db_file))
    cur = conn.cursor()
    
    # Ensure image_url column exists
    cols = [c[1] for c in cur.execute("PRAGMA table_info(cosmetics_catalog)").fetchall()]
    if "image_url" not in cols:
        cur.execute("ALTER TABLE cosmetics_catalog ADD COLUMN image_url TEXT DEFAULT ''")
        conn.commit()
        
    imported_count = 0
    updated_count = 0
    
    for r in rows[1:]:
        if not r or r[0] is None:
            continue
            
        num = r[0]
        # Col 2 is thumbnail
        brand = str(r[2]).strip() if r[2] else "ANGIOPHARM"
        code = str(r[3]).strip() if r[3] else ""
        name = str(r[4]).strip() if r[4] else ""
        name_ru = str(r[5]).strip() if r[5] else ""
        product_type = str(r[6]).strip().lower() if r[6] else "cream"
        volume = str(r[7]).strip() if r[7] else ""
        try:
            price = float(r[8]) if r[8] is not None else 0.0
        except (ValueError, TypeError):
            price = 0.0
        try:
            lifecycle_days = int(r[9]) if r[9] is not None else 45
        except (ValueError, TypeError):
            lifecycle_days = 45
            
        active_ingredients = str(r[10]).strip() if r[10] else ""
        skin_types = str(r[11]).strip() if r[11] else ""
        description = str(r[12]).strip() if r[12] else ""
        usage_protocol = str(r[13]).strip() if r[13] else ""
        image_url = str(r[14]).strip() if len(r) > 14 and r[14] else ""
        
        # Check if item already exists by name & business_type
        existing = cur.execute(
            "SELECT id FROM cosmetics_catalog WHERE business_type = ? AND name = ?",
            (business_type, name)
        ).fetchone()
        
        if existing:
            item_id = existing[0]
            cur.execute("""
                UPDATE cosmetics_catalog SET
                    brand = ?,
                    product_type = ?,
                    volume = ?,
                    price = ?,
                    skin_types = ?,
                    active_ingredients = ?,
                    description = ?,
                    usage_protocol = ?,
                    lifecycle_days = ?,
                    image_url = ?,
                    in_stock = 1,
                    tenant_id = ?
                WHERE id = ?
            """, (brand, product_type, volume, price, skin_types, active_ingredients, description, usage_protocol, lifecycle_days, image_url, tenant_id, item_id))
            updated_count += 1
            print(f"Updated: [{item_id}] {name} ({price} ₽)")
        else:
            cur.execute("""
                INSERT INTO cosmetics_catalog (
                    business_type, brand, name, product_type, volume, price,
                    skin_types, active_ingredients, description, usage_protocol,
                    lifecycle_days, image_url, in_stock, tenant_id
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """, (business_type, brand, name, product_type, volume, price, skin_types, active_ingredients, description, usage_protocol, lifecycle_days, image_url, tenant_id))
            imported_count += 1
            print(f"Inserted: {name} ({price} ₽) | Image: {image_url}")
            
    conn.commit()
    conn.close()
    
    print(f"\nImport finished! Inserted: {imported_count}, Updated: {updated_count}, Total processed: {imported_count + updated_count}")
    return imported_count + updated_count

if __name__ == "__main__":
    import_cosmetics(EXCEL_PATH, DB_PATH)

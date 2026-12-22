import os
import sys
import re
import json
import sqlite3
from pathlib import Path
from collections import defaultdict

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(r"c:\Users\vanya\Antigravity Projects\Corporate\AI Admin")
GLADKAYA_DB = PROJECT_ROOT / "gladkaya.db"
CRM_DB = PROJECT_ROOT / "crm.db"
MEDIA_ROOT = PROJECT_ROOT / "media_29036565"
KB_FILE = PROJECT_ROOT / "knowledge_base" / "gladkaya" / "05_client_cards.txt"
REPORT_MD = PROJECT_ROOT / "CLIENT_VERIFICATION_REPORT.md"

def normalize_phone(phone_raw):
    if not phone_raw:
        return ""
    digits = re.sub(r'\D', '', str(phone_raw))
    if len(digits) == 11 and digits.startswith('8'):
        digits = '7' + digits[1:]
    elif len(digits) == 10 and digits.startswith('9'):
        digits = '7' + digits
    return digits

def validate_russian_phone(phone_digits):
    if not phone_digits:
        return False, "Телефон отсутствует"
    if len(phone_digits) != 11:
        return False, f"Неверная длина ({len(phone_digits)} цифр вместо 11)"
    if not phone_digits.startswith("7"):
        return False, f"Неверный код страны (+{phone_digits[0]} вместо +7)"
    if phone_digits[1] != "9":
        return False, f"Нетипичный префикс ({phone_digits[1:4]} вместо мобильного 9xx)"
    return True, "OK"

def analyze_name(name_raw):
    if not name_raw:
        return "empty", [], "Имя отсутствует"
    name_clean = name_raw.strip()
    parts = name_clean.split()
    
    if len(parts) == 1:
        return "single_word", parts, "Только имя или только фамилия (нет полного ФИО)"
    elif len(parts) == 2:
        return "two_words", parts, "Имя и Фамилия"
    elif len(parts) == 3:
        return "three_words", parts, "Полное ФИО"
    else:
        return "complex", parts, f"Составное имя ({len(parts)} слов)"

def main():
    print("🔍 Запуск глубокого аудита карточек клиентов...")
    
    # 1. Read Gladkaya DB
    gladkaya_clients = []
    if GLADKAYA_DB.exists():
        conn = sqlite3.connect(GLADKAYA_DB)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        for r in cur.execute("SELECT id, name, phone, notes, created_at FROM clients ORDER BY id ASC"):
            gladkaya_clients.append(dict(r))
        conn.close()
    
    # 2. Read CRM DB
    crm_clients = []
    if CRM_DB.exists():
        conn = sqlite3.connect(CRM_DB)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        for r in cur.execute("SELECT id, name, phone, notes, created_at FROM clients ORDER BY id ASC"):
            crm_clients.append(dict(r))
        conn.close()

    # 3. Read Media Files
    media_files = []
    if MEDIA_ROOT.exists():
        for f in MEDIA_ROOT.glob("*.*"):
            if f.suffix.lower() in [".webp", ".png", ".jpg", ".jpeg"]:
                media_files.append(f.name)

    total_clients = len(gladkaya_clients)
    phone_counts = defaultdict(list)
    
    audit_results = []
    
    stats = {
        "total": total_clients,
        "green": 0,
        "yellow": 0,
        "red": 0,
        "no_phone": 0,
        "single_word_name": 0,
        "linked_photos": 0,
        "duplicate_phones": 0
    }
    
    for cl in gladkaya_clients:
        cid = cl["id"]
        name = cl["name"] or ""
        raw_phone = cl["phone"] or ""
        notes = cl["notes"] or ""
        norm_phone = normalize_phone(raw_phone)
        
        if norm_phone:
            phone_counts[norm_phone].append(cid)
            
        is_phone_valid, phone_msg = validate_russian_phone(norm_phone)
        name_type, name_parts, name_msg = analyze_name(name)
        
        # Check linked media
        linked_media = []
        for mf in media_files:
            if norm_phone and norm_phone in mf:
                linked_media.append(mf)
        
        photo_mentions = re.findall(r'(\d+_[a-zA-Z0-9_]+\.(?:webp|png|jpg))', notes)
        all_photos = list(set(linked_media + photo_mentions))
        if all_photos:
            stats["linked_photos"] += 1
            
        issues = []
        status = "green"
        
        if not norm_phone:
            stats["no_phone"] += 1
            issues.append("❌ Нет номера телефона (только имя/чат)")
            status = "yellow" if name_type in ["two_words", "three_words"] else "red"
        elif not is_phone_valid:
            issues.append(f"❌ Ошибка номера: {phone_msg} ({raw_phone})")
            status = "red"
            
        if name_type == "single_word":
            stats["single_word_name"] += 1
            issues.append(f"⚠️ {name_msg} («{name}»)")
            if status != "red":
                status = "yellow"
        elif name_type == "empty":
            issues.append("❌ Имя клиента не указано")
            status = "red"
            
        audit_results.append({
            "id": cid,
            "name": name,
            "raw_phone": raw_phone,
            "norm_phone": norm_phone,
            "phone_valid": is_phone_valid,
            "name_type": name_type,
            "status": status,
            "issues": issues,
            "photos": all_photos,
            "notes": notes
        })

    # Check for duplicate phones
    for norm_p, cids in phone_counts.items():
        if len(cids) > 1:
            stats["duplicate_phones"] += 1
            for res in audit_results:
                if res["norm_phone"] == norm_p:
                    res["issues"].append(f"⚠️ Дубликат телефона: используется у клиентов ID {cids}")
                    if res["status"] == "green":
                        res["status"] = "yellow"

    # Final counts
    for res in audit_results:
        if res["status"] == "green":
            stats["green"] += 1
        elif res["status"] == "yellow":
            stats["yellow"] += 1
        elif res["status"] == "red":
            stats["red"] += 1

    # Format Markdown Report
    lines = []
    lines.append("# 📋 Отчет аудита и верификации карточек клиентов (Клиника «Гладкая»)")
    lines.append("")
    lines.append(f"> **Дата аудита**: 2026-08-24 | **Всего клиентов в БД**: {stats['total']}")
    lines.append("")
    lines.append("## 📊 Сводная статистика качества данных")
    lines.append("")
    lines.append("| Категория | Количество | Доля | Описание |")
    lines.append("|---|---|---|---|")
    lines.append(f"| 🟢 **Высокая надежность (Green)** | **{stats['green']}** | {stats['green']/stats['total']*100:.1f}% | Корректный номер РФ, полное имя, без критических ошибок |")
    lines.append(f"| 🟡 **Требуют внимания (Yellow)** | **{stats['yellow']}** | {stats['yellow']/stats['total']*100:.1f}% | Отсутствует телефон / только имя / дубликат |")
    lines.append(f"| 🔴 **Критические (Red)** | **{stats['red']}** | {stats['red']/stats['total']*100:.1f}% | Невалидный номер или пустое имя |")
    lines.append(f"| 📸 **С привязанными фото анкет** | **{stats['linked_photos']}** | {stats['linked_photos']/stats['total']*100:.1f}% | Есть оригинал фото рукописной анкеты/памятки |")
    lines.append(f"| 📞 **Без номеров телефонов** | **{stats['no_phone']}** | {stats['no_phone']/stats['total']*100:.1f}% | Карточки из чатов или старых записей |")
    lines.append(f"| 👤 **Без полной фамилии (1 слово)** | **{stats['single_word_name']}** | {stats['single_word_name']/stats['total']*100:.1f}% | Например, только «Лейла», «Патимат» |")
    lines.append("")
    lines.append("---")
    lines.append("")
    
    # Section: Action Required
    lines.append("## ⚠️ Карточки, требующие проверки или уточнения")
    lines.append("")
    lines.append("| ID | Клиент | Телефон | Статус | Замечания / Расхождения | Фото анкеты |")
    lines.append("|---|---|---|---|---|---|")
    
    for r in audit_results:
        if r["status"] in ["red", "yellow"]:
            icon = "🔴" if r["status"] == "red" else "🟡"
            phone_disp = f"`{r['norm_phone']}`" if r["norm_phone"] else "*нет*"
            issues_disp = "<br>".join(r["issues"])
            photos_disp = ", ".join([f"[`{p}`](file:///media_29036565/{p})" for p in r["photos"]]) if r["photos"] else "*нет фото*"
            lines.append(f"| {r['id']} | **{r['name']}** | {phone_disp} | {icon} | {issues_disp} | {photos_disp} |")
            
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 🟢 Полностью верифицированные карточки (Образец)")
    lines.append("")
    lines.append("| ID | Клиент | Телефон | Фото анкеты / Документы | Краткий профиль |")
    lines.append("|---|---|---|---|---|")
    
    green_count = 0
    for r in audit_results:
        if r["status"] == "green":
            green_count += 1
            if green_count <= 20:
                photos_disp = ", ".join([f"[`{p}`](file:///media_29036565/{p})" for p in r["photos"]]) if r["photos"] else "—"
                note_preview = (r["notes"][:60] + "...") if len(r["notes"]) > 60 else (r["notes"] or "—")
                lines.append(f"| {r['id']} | **{r['name']}** | `+{r['norm_phone']}` | {photos_disp} | {note_preview} |")
    
    if stats['green'] > 20:
        lines.append(f"| ... | *и еще {stats['green'] - 20} клиентов* | ... | ... | ... |")
        
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append("## 🛠️ Практические рекомендации")
    lines.append("")
    lines.append("1. **Клиенты без телефона**: проверить фото анкеты в каталоге `media_29036565` или историю чатов.")
    lines.append("2. **Однословные имена**: если в рукописной анкете есть фамилия (например, в подписи или шапке), обновить запись в БД.")
    lines.append("3. **WhatsApp Верификация**: использовать WhatsApp Bridge для проверки наличия активного чата.")
    lines.append("")
    
    report_content = "\n".join(lines)
    with open(REPORT_MD, "w", encoding="utf-8") as f:
        f.write(report_content)
        
    print(f"✅ Отчет сохранен в {REPORT_MD}")
    print(f"📊 Итог: Всего={stats['total']}, 🟢 Зеленых={stats['green']}, 🟡 Желтых={stats['yellow']}, 🔴 Красных={stats['red']}")

if __name__ == "__main__":
    main()

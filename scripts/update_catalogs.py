import json
from pathlib import Path

MEDIA_ROOT = Path(r"c:\Users\vanya\Antigravity Projects\Corporate\AI Admin\media_29036565")
CATALOG_MD = MEDIA_ROOT / "CLIENT_CARDS_CATALOG.md"
CATALOG_JSON = MEDIA_ROOT / "clients_catalog.json"

new_entries = [
    {
        "index": 104,
        "filename": "104_isaeva_mariya_79282708877.webp",
        "client_name": "Исаева Мария",
        "phone": "+79282708877",
        "comment": "Д/Р 15.05.1985 | Аллергия на мёд | Джес плюс 5 лет (на 2018) | Токсин сент. 2023 лоб/межбровье",
    },
    {
        "index": 105,
        "filename": "105_kirilikhina_anna_79888946661_anketa.webp",
        "client_name": "Кирилихина Анна",
        "phone": "+79888946661",
        "comment": "Д/Р 23.04.1989 | Кожа тонкая, не загорает | Диспорт (март, 2г назад)",
    },
    {
        "index": 106,
        "filename": "106_kirilikhina_anna_79888946661_pamyatka.webp",
        "client_name": "Кирилихина Анна (памятка)",
        "phone": "+79888946661",
        "comment": "Азелаиновые пилинги янв. 2023 | Плазмолифтинг Иалрипаир | РФ-лифтинг май-июль 2026 (кожа плотнее)",
    },
    {
        "index": 107,
        "filename": "107_kondomasova_yuliya_79508402038_anketa.webp",
        "client_name": "Кондомасова Юлия",
        "phone": "+79508402038",
        "comment": "Подготовка к лазерной шлифовке",
    },
    {
        "index": 108,
        "filename": "108_kondomasova_yuliya_79508402038_pamyatka.webp",
        "client_name": "Кондомасова Юлия (памятка)",
        "phone": "+79508402038",
        "comment": "2 азелаин. пилинга | Hyaluform/Иалрипаер | NCTF 135 HA | Мезо головы Apriline | Уход: C-Vit, Secretions, Hidraven, Retises",
    },
    {
        "index": 109,
        "filename": "109_krutova_nadezhda_79185657618_anketa.webp",
        "client_name": "Крутова Надежда",
        "phone": "+79185657618",
        "comment": "Д/Р 23.10 (36 лет)",
    },
    {
        "index": 110,
        "filename": "110_krutova_nadezhda_79185657618_pamyatka.webp",
        "client_name": "Крутова Надежда (памятка)",
        "phone": "+79185657618",
        "comment": "Иалрипаер 1.0 (2022) | Гиалуформ 1% (май 2024) | NCTF 135 HA (июнь 2024) | PLINEST 2ml (окт. 2024)",
    },
    {
        "index": 111,
        "filename": "111_kurbatova_tatyana_79897125605_anketa.webp",
        "client_name": "Курбатова Татьяна",
        "phone": "+79897125605",
        "comment": "Д/Р 12.09.1990 | Чат: Курбатова",
    },
    {
        "index": 112,
        "filename": "112_kurbatova_tatyana_79897125605_pamyatka.webp",
        "client_name": "Курбатова Татьяна (памятка)",
        "phone": "+79897125605",
        "comment": "Чувствит. кожа, сосудистый рисунок, реакция на La Roche-Posay | Курс Азелак М + оранж | Стойкая краснота ушла, лифтинг | Уход: церамиды, антикупероз",
    },
    {
        "index": 113,
        "filename": "113_morozova_irina_79044412173_anketa.webp",
        "client_name": "Морозова Ирина",
        "phone": "+79044412173",
        "comment": "Анкета о здоровье",
    },
    {
        "index": 114,
        "filename": "114_morozova_irina_79044412173_pamyatka.webp",
        "client_name": "Морозова Ирина (памятка)",
        "phone": "+79044412173",
        "comment": "Комбинированная чистка (Липацид, хол. гидрирование, миндал. пилинг, Акнон) | Mandelac M | Азелак М | Уход: Hidraven, Биоматрикс, Розокс, Азелик",
    },
    {
        "index": 115,
        "filename": "115_novikova_yuliya_79381686203_anketa.webp",
        "client_name": "Новикова Юлия",
        "phone": "+79381686203",
        "comment": "Д/Р 29.06.2007 (16 лет)",
    },
    {
        "index": 116,
        "filename": "116_novikova_yuliya_79381686203_pamyatka.webp",
        "client_name": "Новикова Юлия (памятка)",
        "phone": "+79381686203",
        "comment": "Салициловый пилинг + Розокс (февр. 2025) | Уход: Bioderma Sensibio, Real Barrier, Bielenda, тоник с сал. к-й Акио, Skinthropy 15% вит C",
    },
    {
        "index": 117,
        "filename": "117_nikiforova_yuliya_79614138662_anketa.webp",
        "client_name": "Никифорова Юлия",
        "phone": "+79614138662",
        "comment": "Д/Р 02.10.1980 | Отек на местную анестезию 20 лет назад (цефтриаксон)",
    },
    {
        "index": 118,
        "filename": "118_nikiforova_yuliya_79614138662_pamyatka.webp",
        "client_name": "Никифорова Юлия (памятка)",
        "phone": "+79614138662",
        "comment": "Биорепарация Hyalrepair 04 | Пилинг C-Peel | Ламеллярный крем | РФ-лифтинг лица и шеи (авг. 2026)",
    },
    {
        "index": 119,
        "filename": "119_varenye_yagody.webp",
        "client_name": "Татьяна (фото конвейера)",
        "phone": "-",
        "comment": "Фото переработки ягод и банок с заготовками (07:59 AM)",
    }
]

# Update Markdown
with open(CATALOG_MD, "r", encoding="utf-8") as f:
    md_lines = f.readlines()

# Truncate at line 110 (up to 103_fokina_elena)
new_md_lines = md_lines[:110]
for ne in new_entries:
    f_path = f"file:///c:/Users/vanya/Antigravity%20Projects/Corporate/AI%20Admin/media_29036565/{ne['filename']}"
    line = f"| {ne['index']} | [{ne['filename']}]({f_path}) | **{ne['client_name']}** | {ne['phone']} | {ne['comment']} |\n"
    new_md_lines.append(line)

with open(CATALOG_MD, "w", encoding="utf-8") as f:
    f.writelines(new_md_lines)
print(f"Updated {CATALOG_MD.name}")

# Update JSON
with open(CATALOG_JSON, "r", encoding="utf-8") as f:
    cat_json = json.load(f)

# Keep first 103 items
cat_json = cat_json[:103]
for ne in new_entries:
    cat_json.append({
        "index": ne["index"],
        "filename": ne["filename"],
        "client_name": ne["client_name"],
        "phone": ne["phone"].replace("+", ""),
        "comment": ne["comment"],
        "raw_text": ne["comment"],
        "source_url": ""
    })

with open(CATALOG_JSON, "w", encoding="utf-8") as f:
    json.dump(cat_json, f, ensure_ascii=False, indent=2)
print(f"Updated {CATALOG_JSON.name}")

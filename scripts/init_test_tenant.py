# -*- coding: utf-8 -*-
"""
Идемпотентная инициализация изолированной БД test.db для тестового ЛК
(логин/пароль: test / test2026, личный MAX + отдельный Telegram-бот).
"""

import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from core.db.store import ensure_test_tenant_user, get_store
from core.db.repositories.regulations import DEFAULT_REGULATIONS_SEEDS

DEFAULT_TEST_ALEXANDRA_SERVICES = [
    {
        "category": "Чистки и уходы",
        "name": "Комбинированная чистка лица на космецевтике Gigi",
        "price": 3500.0,
        "duration_min": 90,
        "description": "Глубокое атравматичное очищение пор, себорегуляция и маска на израильской космецевтике Gigi.",
    },
    {
        "category": "Чистки и уходы",
        "name": "Комбинированная чистка лица с пилингом",
        "price": 4500.0,
        "duration_min": 90,
        "description": "Комплекс: глубокая комбинированная чистка + мягкий отшелушивающий пилинг для максимальной гладкости.",
    },
    {
        "category": "Пилинги",
        "name": "Желтый (ретиноловый) пилинг срединный",
        "price": 4500.0,
        "duration_min": 60,
        "description": "Золотой стандарт омоложения! Стимулирует выработку коллагена, осветляет пигментацию и разглаживает морщины.",
    },
    {
        "category": "Пилинги",
        "name": "Пилинг PRX-T33",
        "price": 3500.0,
        "duration_min": 45,
        "description": "Итальянский всесезонный пилинг-биоревитализант без шелушения и периода реабилитации. Сияние и лифтинг сразу.",
    },
    {
        "category": "Пилинги",
        "name": "Пилинг BioRePeel",
        "price": 3000.0,
        "duration_min": 45,
        "description": "Двухфазный инновационный пилинг с биостимулирующим и ревитализирующим действием. Без шелушения.",
    },
    {
        "category": "Пилинги",
        "name": "Пилинг тыквенный",
        "price": 3000.0,
        "duration_min": 45,
        "description": "Энзимный питательный пилинг с экстрактом мякоти тыквы. Бережное обновление для гладкости и бархатистости кожи.",
    },
    {
        "category": "Пилинги",
        "name": "Пилинг персиковый",
        "price": 3000.0,
        "duration_min": 45,
        "description": "Мягкий гидролипидный пилинг на основе фруктовых кислот персика. Увлажняет, освежает и придает здоровое свечение.",
    },
    {
        "category": "Пилинги",
        "name": "Пилинг Джесснера срединный",
        "price": 2500.0,
        "price_max": 3500.0,
        "duration_min": 45,
        "description": "Классический срединный пилинг для выраженного обновления эпидермиса.",
    },
    {
        "category": "Чистки и уходы",
        "name": "Карбокситерапия Gigi",
        "price": 3500.0,
        "duration_min": 60,
        "description": "Неинвазивное насыщение клеток кожи углекислым газом (CO2) и кислородом. Мощный детокс, снятие отечности и лифтинг.",
    },
    {
        "category": "Чистки и уходы",
        "name": "Биоплазма Gigi (Bioplasma)",
        "price": 3500.0,
        "duration_min": 60,
        "description": "Энергетический уход на основе водорослей и азелаиновой кислоты. Мгновенно оживляет уставшую кожу, улучшает клеточное дыхание.",
    },
    {
        "category": "Инъекционная косметология",
        "name": "Увеличение губ (препарат Корея)",
        "price": 8000.0,
        "duration_min": 60,
        "description": "Контурная пластика губ филлером на основе гиалуроновой кислоты (Корея). Натуральный объем, увлажнение, четкий контур.",
    },
    {
        "category": "Инъекционная косметология",
        "name": "Увеличение губ (препарат Франция)",
        "price": 14000.0,
        "duration_min": 60,
        "description": "Премиальный французский филлер гиалуроновой кислоты с мягкой интеграцией в ткани и длительным эффектом до 12-18 месяцев.",
    },
    {
        "category": "Инъекционная косметология",
        "name": "Контурная пластика: скулы, подбородок (1 мл)",
        "price": 15000.0,
        "duration_min": 60,
        "description": "Гармонизация пропорций лица, формирование четкого овала («профиль Джоли») плотным волюметрическим филлером.",
    },
    {
        "category": "Инъекционная косметология",
        "name": "Биоревитализация",
        "price": 4000.0,
        "price_max": 17000.0,
        "duration_min": 60,
        "description": "Глубокое внутрикожное увлажнение препаратами гиалуроновой кислоты, пептидами и аминокислотами в зависимости от препарата.",
    },
    {
        "category": "Инъекционная косметология",
        "name": "Ботулотоксин (ботокс, за 1 единицу)",
        "price": 200.0,
        "duration_min": 45,
        "description": "Ботулинотерапия (ботокс) для коррекции мимических морщин (лоб, межбровье, область вокруг глаз). Стоимость указана за 1 единицу препарата.",
    },
    {
        "category": "Инъекционная косметология",
        "name": "Филлеры (контурная пластика)",
        "price": 8000.0,
        "price_max": 14000.0,
        "duration_min": 60,
        "description": "Контурная пластика и коррекция объемов филлерами на основе гиалуроновой кислоты. Итоговая стоимость зависит от выбранного препарата и зоны.",
    },
    {
        "category": "Инъекционная косметология",
        "name": "Коллагенотерапия (Коллаген)",
        "price": 17000.0,
        "duration_min": 60,
        "description": "Инъекционное введение нативного коллагена для плотности кожи, упругости и борьбы с дряблостью.",
    },
    {
        "category": "Аппаратная косметология",
        "name": "Микроигольчатый RF-лифтинг (лицо, шея, декольте)",
        "price": 12000.0,
        "duration_min": 90,
        "description": "Фракционный радиоволновой лифтинг на стерильных микроиглах. Мощнейшее сокращение кожного лоскута, омоложение и шлифовка рубцов/пор.",
    },
    {
        "category": "Аппаратная косметология",
        "name": "Вакуумный RF-лифтинг лица",
        "price": 1600.0,
        "duration_min": 40,
        "description": "Аппаратный лимфодренаж и радиоволновой прогрев для снятия отечности, подтяжки контура и свежего вида.",
    },
    {
        "category": "Массаж и уходы",
        "name": "Миофасциальный массаж лица",
        "price": 3500.0,
        "duration_min": 60,
        "description": "Глубокая проработка мышц и фасций лица, шеи и зоны декольте. Снимает спазмы, возвращает мышечный баланс и подтягивает овал.",
    },
    {
        "category": "Массаж и уходы",
        "name": "Мадеротерапия",
        "price": 3500.0,
        "duration_min": 60,
        "description": "Интенсивный скульптурирующий и антицеллюлитный массаж тела специальными деревянными роллерами для лимфодренажа и коррекции силуэта.",
    },
    {
        "category": "Массаж и уходы",
        "name": "Антицеллюлитный массаж",
        "price": 2500.0,
        "duration_min": 60,
        "description": "Ручной прорабатывающий массаж проблемных зон для улучшения микроциркуляции, лимфодренажа и выравнивания рельефа кожи.",
    },
    {
        "category": "Массаж и уходы",
        "name": "Массаж спины",
        "price": 1800.0,
        "duration_min": 45,
        "description": "Лечебно-расслабляющий массаж спины и шейно-воротниковой зоны для снятия мышечных зажимов, напряжения и усталости.",
    },
]


def init_test_tenant() -> dict:
    user_id = ensure_test_tenant_user()
    test_store = get_store("test")

    # 1. Регламенты
    for seed in DEFAULT_REGULATIONS_SEEDS:
        if seed.get("business_type") == "test":
            found = False
            for reg in test_store.regulations.list_regulations("test"):
                if reg.get("title") == seed["title"]:
                    found = True
                    if reg.get("rule_text") != seed["rule_text"]:
                        test_store.regulations.update_regulation(reg["id"], rule_text=seed["rule_text"])
                    break
            if not found:
                test_store.regulations.create_regulation(
                    business_type="test",
                    category=seed.get("category", "critical"),
                    title=seed["title"],
                    rule_text=seed["rule_text"],
                    severity=seed.get("severity", "warning"),
                    is_active=int(seed.get("is_active", 1)),
                )
    existing_regs = test_store.regulations.list_regulations("test")

    # 2. Услуги Александры в каталоге
    with test_store.db.connect() as conn:
        for s in DEFAULT_TEST_ALEXANDRA_SERVICES:
            p_max = float(s["price_max"]) if "price_max" in s and s["price_max"] else None
            existing = conn.execute("SELECT id FROM services WHERE business_type = 'test' AND name = ?", (s["name"],)).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE services
                    SET price = ?, price_max = ?, category = ?, duration_min = ?, description = ?
                    WHERE id = ?
                    """,
                    (float(s["price"]), p_max, s["category"], int(s.get("duration_min", 60)), s.get("description", ""), existing[0])
                )
            else:
                conn.execute(
                    """
                    INSERT INTO services (business_type, category, name, price, price_max, duration_min, description, is_active, tenant_id)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 1, 1)
                    """,
                    (
                        "test",
                        s["category"],
                        s["name"],
                        float(s["price"]),
                        p_max,
                        int(s.get("duration_min", 60)),
                        s.get("description", ""),
                    ),
                )
        conn.commit()
    existing_services = test_store.services.get_services(business_type="test")

    # 3. Чистка чужих данных из Гладкой (записи, услуги, товары)
    with test_store.db.connect() as conn:
        conn.execute(
            "DELETE FROM bookings WHERE service_name IN (SELECT name FROM services WHERE business_type = 'gladkaya')"
        )
        conn.execute("DELETE FROM services WHERE business_type = 'gladkaya'")
        conn.execute("DELETE FROM cosmetics_catalog WHERE business_type = 'gladkaya'")
        conn.commit()

    current_chat_ids = (test_store.get_setting("telegram_admin_chat_ids", "") or "").strip()
    if not current_chat_ids:
        test_store.set_setting("telegram_admin_chat_ids", "504826449")

    current_max_chat_ids = (test_store.get_setting("max_admin_chat_ids", "") or "").strip()
    if not current_max_chat_ids:
        default_max_admin = (os.getenv("MAX_ADMIN_USER_IDS_TEST") or "13649703").strip()
        test_store.set_setting("max_admin_chat_ids", default_max_admin)

    current_reactivation_only = (test_store.get_setting("reactivation_only_mode", "") or "").strip()
    if not current_reactivation_only:
        test_store.set_setting("reactivation_only_mode", "1")

    with test_store.db.connect() as conn:
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]

    clients = test_store.get_all_clients()
    bookings = test_store.get_all_bookings()
    db_path = getattr(getattr(test_store, "db", None), "db_path", "test.db")

    summary = {
        "db_path": os.path.abspath(str(db_path)),
        "journal_mode": str(journal_mode),
        "user_id": int(user_id),
        "regulations_count": len(existing_regs),
        "services_count": len(existing_services),
        "bookings_count": len(bookings),
        "clients_count": len(clients),
    }
    return summary


if __name__ == "__main__":
    info = init_test_tenant()
    print(
        f"[init_test_tenant] db={info['db_path']} journal={info['journal_mode']} "
        f"user_id={info['user_id']} regulations={info['regulations_count']} "
        f"clients={info['clients_count']}"
    )

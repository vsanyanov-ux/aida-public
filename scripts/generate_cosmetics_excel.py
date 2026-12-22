import os
import sys
from pathlib import Path
from PIL import Image
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MEDIA_DIR = PROJECT_ROOT / "media_29036565" / "2026-09-07"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
THUMB_DIR = MEDIA_DIR / "excel_thumbs"
THUMB_DIR.mkdir(parents=True, exist_ok=True)
ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)

EXCEL_FILES = [
    ARTIFACTS_DIR / "cosmetics_september_7.xlsx",
    MEDIA_DIR / "cosmetics_september_7.xlsx"
]

# 22 products data
PRODUCTS = [
    {
        "id": 1,
        "brand": "ANGIOPHARM",
        "code": "AG 13",
        "name": "ANGIOPHARM Eye Light Cream (AG 13)",
        "name_ru": "Лёгкий крем для кожи вокруг глаз",
        "product_type": "cream",
        "volume": "30 мл",
        "price": 1990.0,
        "lifecycle_days": 45,
        "active_ingredients": "Ангиогенин, Витамины A, E, F, Аминокислоты, Растительные протеины и масла, Комплекс экстрактов",
        "skin_types": "Все типы кожи, Первые возрастные изменения, Отечность, Темные круги вокруг глаз",
        "description": "Легкий уходовый крем для деликатной зоны вокруг глаз. Снижает отечность, осветляет темные круги, питает и защищает тонкую кожу век.",
        "usage_protocol": "Наносить утром и вечером на предварительно очищенную кожу орбитальной зоны по костному краю легкими похлопывающими движениями безымянных пальцев.",
        "photo_file": "photo_01.webp"
    },
    {
        "id": 2,
        "brand": "ANGIOPHARM",
        "code": "AG 12",
        "name": "ANGIOPHARM Eye Multipeptide Anti Aging Cream (AG 12)",
        "name_ru": "Мультипептидный омолаживающий крем для кожи вокруг глаз",
        "product_type": "cream",
        "volume": "30 мл",
        "price": 3490.0,
        "lifecycle_days": 45,
        "active_ingredients": "Ангиогенин, Мультипептидный комплекс, Экстракт шелкового дерева, Стволовые клетки альпийского эдельвейса, Растительные масла",
        "skin_types": "Зрелая кожа век, Глубокие морщины («гусиные лапки»), Снижение тургора и эластичности, Птоз верхнего века",
        "description": "Интенсивный антивозрастной крем для век. Стимулирует синтез коллагена I и III типа, разглаживает мимические и статические морщины, подтягивает контур.",
        "usage_protocol": "Наносить 2 раза в день микродозами на периорбитальную зону. Идеален под макияж.",
        "photo_file": "photo_02.webp"
    },
    {
        "id": 3,
        "brand": "ANGIOPHARM",
        "code": "MV 15",
        "name": "ANGIOPHARM Eye Multipeptide Anti Aging Cream Travel (MV 15)",
        "name_ru": "Мультипептидный омолаживающий крем для век (дорожный формат)",
        "product_type": "cream",
        "volume": "5 мл",
        "price": 700.0,
        "lifecycle_days": 15,
        "active_ingredients": "Ангиогенин, Мультипептидный комплекс, Экстракт шелкового дерева, Стволовые клетки эдельвейса",
        "skin_types": "Зрелая кожа век, Дорожный формат, Знакомство с линейкой",
        "description": "Компактная мини-версия мультипептидного крема для век. Удобно брать в поездки, командировки или для тестирования переносимости.",
        "usage_protocol": "Наносить утром и вечером микрокаплями на кожу вокруг глаз.",
        "photo_file": "photo_03.webp"
    },
    {
        "id": 4,
        "brand": "ANGIOPHARM",
        "code": "MV 18",
        "name": "ANGIOPHARM Lymphatic Drainage Lotion Travel (MV 18)",
        "name_ru": "Лосьон лимфодренаж для лица (дорожный формат)",
        "product_type": "toner",
        "volume": "50 мл",
        "price": 720.0,
        "lifecycle_days": 20,
        "active_ingredients": "Спирулина, Алоэ вера, Растительные масла и экстракты, Ангиогенин",
        "skin_types": "Отечная кожа, Пастозность, Деформационный морфотип, Тусклый цвет",
        "description": "Лимфодренажный активирующий лосьон в мини-формате. Устраняет застой жидкости, тонизирует микроциркуляторное русло и освежает цвет лица.",
        "usage_protocol": "Протирать лицо и шею смоченным ватным диском после умывания перед сывороткой и кремом.",
        "photo_file": "photo_04.webp"
    },
    {
        "id": 5,
        "brand": "ANGIOPHARM",
        "code": "DR 05",
        "name": "ANGIOPHARM Drainage Mask (DR 05)",
        "name_ru": "Дренажная маска для лица",
        "product_type": "mask",
        "volume": "75 мл",
        "price": 2520.0,
        "lifecycle_days": 40,
        "active_ingredients": "Троксерутин, Экстракт ламинарии, Экстракт имбиря, Бетаин, Экстракт гуараны, Ангиогенин",
        "skin_types": "Отечная, Склонная к пастозности, Уставшая кожа, Гравитационный птоз",
        "description": "Кремовая маска с мощным противоотечным и дренирующим эффектом. Быстро снимает утреннюю отечность, формирует четкий овал лица, дарит сияние.",
        "usage_protocol": "Наносить плотным слоем на очищенную кожу на 15-20 минут 2-3 раза в неделю или экспресс-курсом утром перед важными событиями. Смыть водой.",
        "photo_file": "photo_05.webp"
    },
    {
        "id": 6,
        "brand": "ANGIOPHARM",
        "code": "DR 03",
        "name": "ANGIOPHARM Drainage Serum (DR 03)",
        "name_ru": "Дренажная сыворотка для лица",
        "product_type": "serum",
        "volume": "30 мл",
        "price": 3870.0,
        "lifecycle_days": 45,
        "active_ingredients": "Ангиогенин, Ацетил тетрапептид-5, Ниацинамид, Троксерутин, L-аргинин, Кофеин, Водорослевый комплекс",
        "skin_types": "Отечная кожа, Снижение тонуса, Сосудистый застой, Мешки под глазами",
        "description": "Высококонцентрированная сыворотка для стимуляции лимфотока и венозного оттока. Укрепляет стенки капилляров, препятствует выходу жидкости в интерстиций.",
        "usage_protocol": "Наносить по 3-4 капли на чистую кожу лица, шеи и зоны вокруг глаз утром под крем.",
        "photo_file": "photo_06.webp"
    },
    {
        "id": 7,
        "brand": "ANGIOPHARM",
        "code": "CT 02",
        "name": "ANGIOPHARM Cream-Comfort Omega 3-6-9 (CT 02)",
        "name_ru": "Крем-комфорт с комплексом Омега 3-6-9",
        "product_type": "cream",
        "volume": "50 мл",
        "price": 2100.0,
        "lifecycle_days": 45,
        "active_ingredients": "Масло инка инчи, Масло семян черной смородины, Масло рисовых отрубей, Масло авокадо, Аминокислоты, Растительные протеины, Витамин E",
        "skin_types": "Сухая, Обезвоженная, Поврежденная, Шелушащаяся кожа, Нарушенный барьер",
        "description": "Корнеотерапевтический крем-комфорт. Насыщает липидный барьер незаменимыми ПНЖК Омега-3, 6, 9, мгновенно устраняет стянутость и раздражение.",
        "usage_protocol": "Наносить утром и/или вечером после очищения и тонизирования. Идеален в холодное время года и при сухости воздуха.",
        "photo_file": "photo_07.webp"
    },
    {
        "id": 8,
        "brand": "ANGIOPHARM",
        "code": "AA 05",
        "name": "ANGIOPHARM Active Anti Acne Emulsion (AA 05)",
        "name_ru": "Активная эмульсия для проблемной кожи",
        "product_type": "serum",
        "volume": "30 мл",
        "price": 3060.0,
        "lifecycle_days": 40,
        "active_ingredients": "Ангиогенин, Ацетил тетрапептид-40, Ниацинамид, Цинк PCA, Аминокислоты, Фитоактивные экстракты",
        "skin_types": "Проблемная кожа, Акне, Папуло-пустулезные элементы, Жирный блеск, Постакне",
        "description": "Легкая противовоспалительная эмульсия. Нормализует себопродукцию, подавляет бактерии C.acnes, купирует воспаления без пересушивания.",
        "usage_protocol": "Наносить на очищенную кожу проблемных зон или всего лица 1-2 раза в день. Закрывать базовым некомедогенным кремом.",
        "photo_file": "photo_08.webp"
    },
    {
        "id": 9,
        "brand": "ANGIOPHARM",
        "code": "AA 09",
        "name": "ANGIOPHARM Azelaine Cream 20% (AA 09)",
        "name_ru": "Крем с азелаиновой кислотой 20%",
        "product_type": "cream",
        "volume": "50 мл",
        "price": 3690.0,
        "lifecycle_days": 50,
        "active_ingredients": "Азелаиновая кислота 20%, Алоэ вера, Эритритол",
        "skin_types": "Жирная кожа, Акне, Розацеа, Гиперпигментация, Неровный рельеф",
        "description": "Мощный терапевтический крем с 20% микронизированной азелаиновой кислотой. Осветляет постакне и пигментацию, устраняет воспалительные элементы и гиперкератоз.",
        "usage_protocol": "Наносить тонким слоем на сухую чистую кожу вечером. Вводить постепенно (через день), днем обязательно наносить SPF.",
        "photo_file": "photo_09.webp"
    },
    {
        "id": 10,
        "brand": "ANGIOPHARM",
        "code": "AA 18",
        "name": "ANGIOPHARM Cleansing Mask (AA 18)",
        "name_ru": "Очищающая маска для проблемной кожи",
        "product_type": "mask",
        "volume": "75 мл",
        "price": 1490.0,
        "lifecycle_days": 40,
        "active_ingredients": "Сера (Sulfur), Биотический комплекс, Каолин, Оксид цинка, Масло чайного дерева, Комплекс экстрактов",
        "skin_types": "Жирная, Комбинированная, Пористая, Проблемная кожа, Черные точки",
        "description": "Глиняная себорегулирующая маска на основе биосеры и каолина. Абсорбирует излишки себума, глубоко очищает поры, успокаивает высыпания.",
        "usage_protocol": "Наносить средним слоем на Т-зону или все лицо на 10-15 минут 1-2 раза в неделю, смыть теплой водой. Не давать маске полностью пересыхать.",
        "photo_file": "photo_10.webp"
    },
    {
        "id": 11,
        "brand": "ANGIOPHARM",
        "code": "AO 04",
        "name": "ANGIOPHARM Vitamin C Serum 10% (AO 04)",
        "name_ru": "Сыворотка с витамином С (10%)",
        "product_type": "serum",
        "volume": "30 мл",
        "price": 5200.0,
        "lifecycle_days": 40,
        "active_ingredients": "Ангиогенин, Витамин C 10% (стабильная липосомальная форма), Ацетил тетрапептид-2, Гиалуроновая кислота, Алоэ вера",
        "skin_types": "Тусклая, Уставшая кожа, Фотостарение, Неровный тон, Пигментация, Стресс курильщика",
        "description": "Мощный антиоксидантный бустер. Стимулирует коллагеногенез, осветляет пигментные пятна, придает коже дорогое холеное сияние и упругость.",
        "usage_protocol": "Наносить 3-4 капли утром на чистую сухую кожу перед нанесением увлажняющего крема и SPF.",
        "photo_file": "photo_11.webp"
    },
    {
        "id": 12,
        "brand": "ANGIOPHARM",
        "code": "MS 04",
        "name": "ANGIOPHARM Light Moisturizing Fluid (MS 04)",
        "name_ru": "Лёгкий увлажняющий флюид",
        "product_type": "cream",
        "volume": "50 мл",
        "price": 2770.0,
        "lifecycle_days": 45,
        "active_ingredients": "Ангиогенин, Натуральный увлажняющий фактор (NMF), Пептиды, Полисахариды, Алоэ вера, Мочевина (Urea)",
        "skin_types": "Комбинированная, Нормальная, Обезвоженная кожа, Жаркий сезон",
        "description": "Невесомый гидрофлюид. Обеспечивает пролонгированную гидратацию до 24 часов без ощущения пленки, липкости и перегрузки пор.",
        "usage_protocol": "Наносить утром и/или вечером после этапа тонизирования.",
        "photo_file": "photo_12.webp"
    },
    {
        "id": 13,
        "brand": "ANGIOPHARM",
        "code": "MS 03",
        "name": "ANGIOPHARM Moisturizing Serum (MS 03)",
        "name_ru": "Увлажняющая сыворотка",
        "product_type": "serum",
        "volume": "30 мл",
        "price": 2480.0,
        "lifecycle_days": 45,
        "active_ingredients": "Ангиогенин, Пептидный комплекс, Аминокислотный комплекс, Ксилитилглюкозид, Мочевина",
        "skin_types": "Все типы кожи, Глубокое обезвоживание, Стянутость, Мелкая сетка морщин",
        "description": "Увлажняющая сыворотка глубокого действия. Восполняет водный депо кожи, активизирует синтез гиалуроновой кислоты и разглаживает линии сухости.",
        "usage_protocol": "Наносить 3-4 капли на влажную после тоника кожу перед базовым кремом.",
        "photo_file": "photo_13.webp"
    },
    {
        "id": 14,
        "brand": "ANGIOPHARM",
        "code": "MV 29",
        "name": "ANGIOPHARM Anti Couperose Tonic Travel (MV 29)",
        "name_ru": "Антикуперозный тоник (дорожный формат)",
        "product_type": "toner",
        "volume": "50 мл",
        "price": 990.0,
        "lifecycle_days": 20,
        "active_ingredients": "Ацетил тетрапептид-40, Биотический комплекс, Растительные экстракты, Аллантоин, D-пантенол",
        "skin_types": "Чувствительная кожа, Купероз, Розацеа, Эритема, Дорожный формат",
        "description": "Мини-версия сосудоукрепляющего тоника. Успокаивает реактивную кожу в поездках, после перепадов температур и климатического стресса.",
        "usage_protocol": "Орошать лицо с помощью ватного диска или ладонями после каждого контакта с водой.",
        "photo_file": "photo_14.webp"
    },
    {
        "id": 15,
        "brand": "ANGIOPHARM",
        "code": "AC 07",
        "name": "ANGIOPHARM Anti Couperose Tonic Prof (AC 07)",
        "name_ru": "Антикуперозный тоник (профессиональный объем)",
        "product_type": "toner",
        "volume": "400 мл",
        "price": 4480.0,
        "lifecycle_days": 120,
        "active_ingredients": "Ацетил тетрапептид-40, Биотический комплекс, Растительные экстракты, Аллантоин, D-пантенол",
        "skin_types": "Купероз, Розацеа, Высокая реактивность, Экономичный большой формат",
        "description": "Выгодный профессиональный флакон 400 мл антикуперозного тоника. Максимальная выгода по объему для постоянного домашнего протокола.",
        "usage_protocol": "Использовать ежедневно утро/вечер для восстановления pH и успокоения сосудистой сетки.",
        "photo_file": "photo_15.webp"
    },
    {
        "id": 16,
        "brand": "ANGIOPHARM",
        "code": "AC 01",
        "name": "ANGIOPHARM Anti Couperose Tonic (AC 01)",
        "name_ru": "Антикуперозный тоник",
        "product_type": "toner",
        "volume": "150 мл",
        "price": 2370.0,
        "lifecycle_days": 60,
        "active_ingredients": "Ацетил тетрапептид-40, Биотический комплекс, Растительные экстракты, Аллантоин, D-пантенол",
        "skin_types": "Чувствительная кожа, Купероз, Розацеа, Сосудистая сетка, Гиперемия",
        "description": "Базовый флакон бестселлера Angiopharm. Снижает проницаемость капилляров, уменьшает выраженность телеангиэктазий, восстанавливает микробиом.",
        "usage_protocol": "Протирать кожу лица ватным диском 2 раза в день после умывания.",
        "photo_file": "photo_16.webp"
    },
    {
        "id": 17,
        "brand": "ANGIOPHARM",
        "code": "SE 04",
        "name": "ANGIOPHARM Azelaine Soft Cream (SE 04)",
        "name_ru": "Азелаиновый крем для чувствительной кожи",
        "product_type": "cream",
        "volume": "50 мл",
        "price": 3490.0,
        "lifecycle_days": 45,
        "active_ingredients": "Ангиогенин, Азелаиновая кислота 10%, DMS-комплекс (Derma Membrane Structure), Бетаин, Аллантоин, Растительные протеины и масла",
        "skin_types": "Чувствительная кожа с куперозом/розацеа, Воспалительные элементы при тонкой коже, Папулы",
        "description": "Деликатный крем с 10% азелаиновой кислотой на физиологической ламеллярной DMS-основе. Мягко лечит воспаления и розацеа без жжения и сухости.",
        "usage_protocol": "Наносить утром и/или вечером на чистую кожу лица легкими массирующими движениями.",
        "photo_file": "photo_17.webp"
    },
    {
        "id": 18,
        "brand": "ANGIOPHARM",
        "code": "CL 17",
        "name": "ANGIOPHARM Exfoliating Enzyme Gel (CL 17)",
        "name_ru": "Энзимный гель-эксфолиант",
        "product_type": "cleanser",
        "volume": "75 мл",
        "price": 1580.0,
        "lifecycle_days": 50,
        "active_ingredients": "Папаин, Протеины, Полисахариды, Аминокислоты, Мочевина, Алоэ вера",
        "skin_types": "Все типы кожи, Чувствительная, Купероз, Гиперкератоз, Тусклый цвет лица",
        "description": "Мягкий атравматичный ферментативный эксфолиант. Растворяет ороговевшие клетки рогового слоя, разглаживает микрорельеф, улучшает проницаемость ухода.",
        "usage_protocol": "Нанести тонким слоем на очищенную кожу на 7-10 минут, затем смыть прохладной водой. Использовать 1-2 раза в неделю.",
        "photo_file": "photo_18.webp"
    },
    {
        "id": 19,
        "brand": "ANGIOPHARM",
        "code": "CL 15",
        "name": "ANGIOPHARM Enzyme Powder Wash (CL 15)",
        "name_ru": "Энзимная очищающая пудра",
        "product_type": "cleanser",
        "volume": "40 гр",
        "price": 1870.0,
        "lifecycle_days": 60,
        "active_ingredients": "Папаин, Экстракт ананаса, Бетаин, Рисовый и тапиоковый крахмал",
        "skin_types": "Комбинированная, Жирная, Пористая кожа, Черные точки, Неровный тон",
        "description": "Энзимная пудра для глубокого очищения пор. При контакте с водой превращается в нежнейшую пенку, полирующую кожу до идеальной гладкости.",
        "usage_protocol": "Насыпать небольшое количество пудры во влажные ладони, вспенить, нанести массажными круговыми движениями на лицо, избегая век, смыть водой. 2-3 раза в неделю.",
        "photo_file": "photo_19.webp"
    },
    {
        "id": 20,
        "brand": "ANGIOPHARM",
        "code": "CL 11",
        "name": "ANGIOPHARM Cleansing Milk (CL 11)",
        "name_ru": "Очищающее молочко для демакияжа",
        "product_type": "cleanser",
        "volume": "200 мл",
        "price": 1650.0,
        "lifecycle_days": 50,
        "active_ingredients": "Полисахариды, Алоэ вера, Комплекс экстрактов",
        "skin_types": "Сухая, Чувствительная, Обезвоженная кожа, Склонность к аллергиям, Демакияж",
        "description": "Нежнейшее гидрофильное молочко для бережного демакияжа и очищения лица и век. Сохраняет естественную гидролипидную мантию без ощущения стянутости.",
        "usage_protocol": "Нанести на сухую кожу лица и век, помассировать 1 минуту, растворяя макияж, затем смыть водой или удалить влажным спонжем.",
        "photo_file": "photo_20.webp"
    },
    {
        "id": 21,
        "brand": "ANGIOPHARM",
        "code": "CL 09",
        "name": "ANGIOPHARM Lactic Acid Cleansing Gel (CL 09)",
        "name_ru": "Гель для умывания с молочной кислотой",
        "product_type": "cleanser",
        "volume": "200 мл",
        "price": 1890.0,
        "lifecycle_days": 50,
        "active_ingredients": "Молочная кислота, Растительные протеины, Пантенол, Аллантоин, Бетаин, Алоэ вера",
        "skin_types": "Нормальная, Комбинированная, Тусклая кожа, Склонность к комедонам",
        "description": "Физиологический гель для ежедневного умывания с молочной кислотой. Мягко отшелушивает, увлажняет и поддерживает слабокислый баланс эпидермиса.",
        "usage_protocol": "Вспенить небольшое количество геля во влажных ладонях, нанести на лицо, помассировать и смыть водой. Использовать утром и вечером.",
        "photo_file": "photo_21.webp"
    },
    {
        "id": 22,
        "brand": "ANGIOPHARM",
        "code": "CL 23",
        "name": "ANGIOPHARM Silk Amino Acids Cleansing Gel (CL 23)",
        "name_ru": "Гель для умывания с аминокислотами шелка",
        "product_type": "cleanser",
        "volume": "200 мл",
        "price": 1800.0,
        "lifecycle_days": 50,
        "active_ingredients": "Аминокислоты шелка, Аллантоин, Бетаин, Полисахариды",
        "skin_types": "Чувствительная, Тонкая, Раздраженная, Сухая кожа, Поврежденный барьер",
        "description": "Ультрамягкий гель для гиперчувствительной кожи. Аминокислоты шелка образуют защитную увлажняющую вуаль, устраняя дискомфорт и красноту.",
        "usage_protocol": "1-2 нажатия вспенить с водой, мягко умыть лицо утром и вечером, смыть теплой водой.",
        "photo_file": "photo_22.webp"
    },
    {
        "id": 23,
        "brand": "Virgin Hair",
        "code": "VH 01",
        "name": "Virgin Hair Шампунь для волос «Легкость жизни»",
        "name_ru": "Шампунь для волос Легкость жизни (флакон с дозатором)",
        "product_type": "shampoo",
        "volume": "250 гр",
        "price": 1759.0,
        "lifecycle_days": 60,
        "active_ingredients": "Комплекс аминокислот, Растительные экстракты, Мягкие ПАВ, Увлажняющие компоненты",
        "skin_types": "Все типы волос, Тонкие волосы, Кожа головы любой чувствительности, Требующие легкости и объема без утяжеления",
        "description": "Мягкий физиологический шампунь для всех типов волос «Легкость жизни». Деликатно промывает кожу головы, не утяжеляет тонкие волосы, сохраняет прикорневой объем, свежесть и подвижность прядей.",
        "usage_protocol": "Нанести небольшое количество шампуня на влажные корни волос, вспенить массирующими движениями, промыть теплой водой. При необходимости повторить (двойное промывание).",
        "photo_file": "photo_23.webp"
    },
    {
        "id": 24,
        "brand": "Factology",
        "code": "FC 014",
        "name": "Factology Базовый крем для жирной и комбинированной кожи (Basic Oily & Combo Skin Cream)",
        "name_ru": "Базовый матирующий крем для жирной и комбинированной кожи (FC014)",
        "product_type": "cream",
        "volume": "50 мл",
        "price": 2550.0,
        "lifecycle_days": 60,
        "active_ingredients": "Инулин (пребиотик), Zn PCA (цинк), Бета-глюкан, 4 типа церамидов, Дикалий глицирризинат, Растительные экстракты",
        "skin_types": "Жирная, комбинированная, проблемная кожа, склонность к воспалениям и блеску в Т-зоне, нарушение защитного барьера",
        "description": "Базовый матирующий и восстанавливающий крем для ежедневного ухода за жирной и комбинированной кожей. Нормализует выработку кожного сала, укрепляет липидный барьер благодаря 4 типам церамидов, успокаивает раздражения и обеспечивает матовый финиш без пересушивания.",
        "usage_protocol": "Наносить утром и/или вечером на очищенную кожу лица после тонизирования и применения сыворотки легкими массажными движениями.",
        "photo_file": "photo_24.webp"
    },
    {
        "id": 25,
        "brand": "Virgin Hair",
        "code": "VH 02",
        "name": "Virgin Hair Экспресс-маска «7 в ОДНОМ» для волос (450 гр)",
        "name_ru": "Экспресс-маска для волос 7 в ОДНОМ (большой объем 450 гр)",
        "product_type": "hair_mask",
        "volume": "450 гр",
        "price": 3570.0,
        "lifecycle_days": 90,
        "active_ingredients": "18-МЭА (верхний липид волоса), Плекс-комплекс (укрепляет дисульфидные связи), 2 типа кератина (из перьев гусей и лебедей)",
        "skin_types": "Поврежденные, ломкие, пористые волосы, волосы после химических и термических процедур",
        "description": "Интенсивная экспресс-маска комплексного действия «7 в одном». Восстанавливает дисульфидные связи с помощью плекс-технологии, запечатывает кутикулу натуральным липидом 18-МЭА и заполняет пустоты уникальным гидролизованным кератином.",
        "usage_protocol": "Нанести на вымытые влажные волосы, отжатые полотенцем, отступая от корней. Оставить на 5-15 минут, затем тщательно смыть водой. Для глубокого восстановления использовать под термошапку.",
        "photo_file": "photo_25.webp"
    },
    {
        "id": 26,
        "brand": "Virgin Hair",
        "code": "VH 03",
        "name": "Virgin Hair Экспресс-маска 9 «Шелковая роскошь» (240 гр)",
        "name_ru": "Экспресс-маска 9 Шелковая роскошь для сияния и гладкости (240 гр)",
        "product_type": "hair_mask",
        "volume": "240 гр",
        "price": 2471.0,
        "lifecycle_days": 60,
        "active_ingredients": "18-МЭА (липидный барьер кутикулы), Плекс-комплекс, 2 вида протеинов натурального шелка",
        "skin_types": "Сухие, тусклые, пушащиеся волосы, окрашенные пряди, требующие интенсивного зеркального блеска и мягкости",
        "description": "Экспресс-маска для придания волосам безупречной шелковистости, гладкости и струящегося блеска. Протеины шелка проникают в кортекс, разглаживают неровности чешуек и предотвращают ломкость кончиков.",
        "usage_protocol": "Равномерно распределить по длине чистых влажных волос, выдержать 5-10 минут, обильно смыть водой. Рекомендуется использовать 1-2 раза в неделю.",
        "photo_file": "photo_26.webp"
    },
    {
        "id": 27,
        "brand": "Virgin Hair",
        "code": "VH 04",
        "name": "Virgin Hair Экспресс-маска 9 «Шелковая роскошь» (450 гр)",
        "name_ru": "Экспресс-маска 9 Шелковая роскошь для волос (большой объем 450 гр)",
        "product_type": "hair_mask",
        "volume": "450 гр",
        "price": 3570.0,
        "lifecycle_days": 90,
        "active_ingredients": "18-МЭА липидный комплекс, Плекс-система защиты связей, 2 протеина натурального шелка",
        "skin_types": "Окрашенные, сухие, длинные волосы, требующие регулярного интенсивного кондиционирования и питания",
        "description": "Профессиональный формат маски «Шелковая роскошь» объемом 450 гр. Обеспечивает салонную плотность, эластичность и глянцевый блеск прядей при экономичном расходе.",
        "usage_protocol": "Нанести по всей длине полотна волос после мытья шампунем, выдержать 7-15 минут, смыть теплой водой.",
        "photo_file": "photo_27.webp"
    },
    {
        "id": 28,
        "brand": "Virgin Hair",
        "code": "VH 05",
        "name": "Virgin Hair Спрей для волос «Глянец» (110 гр)",
        "name_ru": "Термозащитный увлажняющий спрей для волос Глянец (110 гр)",
        "product_type": "hair_spray",
        "volume": "110 гр",
        "price": 2409.0,
        "lifecycle_days": 45,
        "active_ingredients": "Термозащитные полимеры, Аминокислотный комплекс, Увлажняющие агенты, Кондиционирующие липиды",
        "skin_types": "Все типы волос при укладке феном или утюжком, пористые, пушащиеся волосы",
        "description": "Легкий несмываемый спрей-вуаль с эффектом ламинирования волос. Обеспечивает надежную термозащиту до 180°C, разглаживает, увлажняет и придает ультра-сияние без липкости.",
        "usage_protocol": "Встряхнуть флакон, равномерно распылить на чистые влажные или сухие волосы перед сушкой феном или горячей укладкой.",
        "photo_file": "photo_28.webp"
    },
    {
        "id": 29,
        "brand": "Virgin Hair",
        "code": "VH 06",
        "name": "Virgin Hair Спрей для волос «Глянец» (250 гр)",
        "name_ru": "Термозащитный спрей с эффектом ламинирования Глянец (250 гр)",
        "product_type": "hair_spray",
        "volume": "250 гр",
        "price": 3050.0,
        "lifecycle_days": 75,
        "active_ingredients": "Термозащита до 180°C, Увлажняющий комплекс, Пленкообразователи для плотности, Гладкости и сияния",
        "skin_types": "Все типы волос, регулярная термическая укладка, тусклые, лишенные плотности и гладкости пряди",
        "description": "Полноразмерный флакон культового спрея «Глянец» WOW-эффект ламинирования (250 гр). Дарит зеркальное светоотражение, предотвращает сечение и ломкость при температурах до 180°C.",
        "usage_protocol": "Распылить на влажные волосы перед сушкой брашингом или утюжком с расстояния 15-20 см.",
        "photo_file": "photo_29.webp"
    },
    {
        "id": 30,
        "brand": "Virgin Hair",
        "code": "VH 07",
        "name": "Virgin Hair Бальзам универсальный «Уни» (450 гр)",
        "name_ru": "Универсальный кондиционирующий бальзам Уни (450 гр)",
        "product_type": "hair_balm",
        "volume": "450 гр",
        "price": 3063.0,
        "lifecycle_days": 75,
        "active_ingredients": "1 липид 18-МЭА, 1 плекс, Аминокислотный кондиционирующий комплекс",
        "skin_types": "Любая длина и тип волос, ежедневный или регулярный уход («Длина не имеет значения»)",
        "description": "Универсальный базовый бальзам-кондиционер для волос в большом объеме дой-пак (450 гр). Быстро закрывает чешуйки кутикулы, распутывает пряди, предупреждает ломкость.",
        "usage_protocol": "Нанести на чистые влажные волосы после мытья шампунем, распределить пальцами или расческой, смыть через 1-3 минуты.",
        "photo_file": "photo_30.webp"
    },
    {
        "id": 31,
        "brand": "Virgin Hair",
        "code": "VH 08",
        "name": "Virgin Hair Маска «Привет, Русалка» (100 гр)",
        "name_ru": "Глубокая маска для длинных натуральных волос Привет, Русалка (100 гр)",
        "product_type": "hair_mask",
        "volume": "100 гр",
        "price": 2024.0,
        "lifecycle_days": 30,
        "active_ingredients": "4 протеина, 3 увлажнителя, 13 аминокислот, 2 липида (в т.ч. 18-МЭА), 1 плекс, 2 экстракта, 3 сахарида",
        "skin_types": "Длинные натуральные, неокрашенные или тонкие волосы, сухие кончики, потребность в эластичности",
        "description": "Специализированная питательно-восстанавливающая маска для длинных натуральных волос. Возвращает длину и упругость уже с первого применения. Достаточно использовать 2 раза в месяц под термошапку.",
        "usage_protocol": "Нанести по всей длине волос на 15-20 минут, желательно под термошапку или теплое полотенце. Тщательно смыть водой. Применять 2 раза в месяц.",
        "photo_file": "photo_31.webp"
    },
    {
        "id": 32,
        "brand": "Virgin Hair",
        "code": "VH 09",
        "name": "Virgin Hair Маска «Привет, Красотка» (100 гр)",
        "name_ru": "Глубокая маска для окрашенных, сухих и ломких волос Привет, Красотка (100 гр)",
        "product_type": "hair_mask",
        "volume": "100 гр",
        "price": 2024.0,
        "lifecycle_days": 30,
        "active_ingredients": "14 аминокислот, 7 протеинов, 6 липидов (в т.ч. 18-МЭА), 3 увлажнителя, 1 плекс",
        "skin_types": "Окрашенные, осветленные, сухие, пористые и ломкие волосы после термо-воздействий",
        "description": "Мощная маска глубокого ухода для поврежденных и химически обработанных волос. Возвращает плотность и «живую» эластичность с первого раза, реконструирует кортекс.",
        "usage_protocol": "Нанести на отжатые влажные волосы, выдержать 15-20 минут (рекомендуется прогреть термошапкой), затем смыть прохладной водой. Курс — 2 раза в месяц.",
        "photo_file": "photo_32.webp"
    },
    {
        "id": 33,
        "brand": "Virgin Hair",
        "code": "VH 10",
        "name": "Virgin Hair Несмываемый крем «СУФЛЕ» для волос (50 гр)",
        "name_ru": "Несмываемый защитный и ухаживающий крем Суфле (50 гр)",
        "product_type": "hair_cream",
        "volume": "50 гр",
        "price": 1841.0,
        "lifecycle_days": 45,
        "active_ingredients": "18-МЭА липид, 3 увлажнителя, 3 протеина, 3 липида",
        "skin_types": "Все типы волос, пушащиеся кончики, волосы требующие несмываемой защиты и дисциплины",
        "description": "Невесомый несмываемый крем-суфле универсального действия. Обеспечивает надежную защиту, глубокое увлажнение, предотвращает сечение кончиков и облегчает расчесывание без склеивания.",
        "usage_protocol": "Небольшую порцию растереть в ладонях и равномерно нанести на влажные или сухие кончики волос и длину перед укладкой.",
        "photo_file": "photo_33.webp"
    },
    {
        "id": 34,
        "brand": "Virgin Hair",
        "code": "VH 11",
        "name": "Virgin Hair Несмываемый крем «СУФЛЕ» для волос (150 гр)",
        "name_ru": "Несмываемый универсальный крем Суфле (150 гр)",
        "product_type": "hair_cream",
        "volume": "150 гр",
        "price": 3299.0,
        "lifecycle_days": 90,
        "active_ingredients": "18-МЭА комплекс, 3 увлажнителя, 3 протеина, 3 липида",
        "skin_types": "Все типы волос, регулярная укладка, склонность к сухости полотна и ломкости кончиков",
        "description": "Выгодный объем 150 гр несмываемого крема «Суфле». Защищает волосяные волокна от механических повреждений, солнечных лучей и сухости, сохраняя легкость и шелковистость.",
        "usage_protocol": "Наносить горошину средства на вымытые влажные волосы перед сушкой, уделяя внимание нижней трети длины.",
        "photo_file": "photo_34.webp"
    },
    {
        "id": 35,
        "brand": "Virgin Hair",
        "code": "VH 12",
        "name": "Virgin Hair Экспресс-маска №1 «Сила Плексов» (50 гр)",
        "name_ru": "Экспресс-маска для восстановления связей волос Сила Плексов (50 гр)",
        "product_type": "hair_mask",
        "volume": "50 гр",
        "price": 1085.0,
        "lifecycle_days": 20,
        "active_ingredients": "2 плекса, 2 увлажнителя, 1 липид 18-МЭА",
        "skin_types": "Ослабленные, обесцвеченные, истонченные волосы с разрушенными внутренними связями",
        "description": "Концентрированная маска моментального действия с удвоенной дозой плекс-комплекса. Экстренно реконструирует внутреннюю структуру кератиновых цепочек волоса.",
        "usage_protocol": "Нанести на чистые влажные волосы после мытья, оставить для воздействия на 3-7 минут, смыть теплой водой.",
        "photo_file": "photo_35.webp"
    },
    {
        "id": 36,
        "brand": "Virgin Hair",
        "code": "VH 13",
        "name": "Virgin Hair Спрей для кудрей «Ангел» (250 гр)",
        "name_ru": "Спрей для формирования и ухода за завитком Ангел (250 гр)",
        "product_type": "hair_spray",
        "volume": "250 гр",
        "price": 2005.0,
        "lifecycle_days": 60,
        "active_ingredients": "4 аминокислоты, 3 увлажнителя, 0 силиконов, 3 протеина, 1 липид",
        "skin_types": "Вьющиеся, кудрявые, волнистые и пористые волосы, кудрявый метод (Curly Girl Method)",
        "description": "Специализированный уходовый спрей для создания упругого, очерченного завитка без утяжеления и без силиконов. Устраняет пушистость («фриз»), увлажняет и фиксирует форму локонов.",
        "usage_protocol": "Обильно распылить на чистые влажные волосы, формируя завитки сжимающими движениями снизу вверх («скранч»), высушить естественным путем или на диффузоре.",
        "photo_file": "photo_36.webp"
    },
    {
        "id": 37,
        "brand": "Virgin Hair",
        "code": "VH 14",
        "name": "Virgin Hair Бальзам универсальный «Уни» (240 гр)",
        "name_ru": "Универсальный кондиционирующий бальзам Уни (240 гр)",
        "product_type": "hair_balm",
        "volume": "240 гр",
        "price": 1899.0,
        "lifecycle_days": 45,
        "active_ingredients": "18-МЭА (верхний липид волоса), Компонент Олаплекса (дисульфидный плекс), pH 4.5, Кондиционирующие агенты",
        "skin_types": "Все типы волос любой длины, тонкие, спутывающиеся, требующие легкого расчесывания и рассыпчатости",
        "description": "Универсальный бальзам с формулой «Рассыпчатость и легкость» и оптимальным кислым pH 4.5. Разглаживает кутикулу, не перегружает тонкие волосы, дарит живую подвижность полотну.",
        "usage_protocol": "Нанести на чистые влажные пряди после шампуня, подержать 1-2 минуты, тщательно промыть прохладной водой.",
        "photo_file": "photo_37.webp"
    }
]

print(f"Creating Excel file for {len(PRODUCTS)} products...")

# Convert webp to small png thumbnails for openpyxl
for p in PRODUCTS:
    webp_path = MEDIA_DIR / p["photo_file"]
    png_thumb_path = THUMB_DIR / f"{p['photo_file'].replace('.webp', '.png')}"
    if webp_path.exists() and not png_thumb_path.exists():
        try:
            im = Image.open(webp_path)
            # Create a nice thumbnail around 80x170 px
            im.thumbnail((90, 160))
            im.save(png_thumb_path, "PNG")
        except Exception as e:
            print(f"Error creating thumbnail for {webp_path}: {e}")

# Build Excel workbook
wb = openpyxl.Workbook()
ws = wb.active
ws.title = "Косметика 7 сентября"

# Ensure grid lines are visible
ws.views.sheetView[0].showGridLines = True

# Headers
headers = [
    "№",
    "Миниатюра",
    "Бренд",
    "Артикул",
    "Полное коммерческое название",
    "Русское название",
    "Тип средства",
    "Объем",
    "Стоимость (₽)",
    "Ресурс (дней)",
    "Активные компоненты",
    "Показания и типы кожи",
    "Описание препарата",
    "Протокол применения",
    "Файл фотографии"
]

header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid") # Dark Slate / Navy
header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

thin_border = Border(
    left=Side(style="thin", color="D1D5DB"),
    right=Side(style="thin", color="D1D5DB"),
    top=Side(style="thin", color="D1D5DB"),
    bottom=Side(style="thin", color="D1D5DB")
)

ws.row_dimensions[1].height = 36

for col_num, h_text in enumerate(headers, 1):
    cell = ws.cell(row=1, column=col_num, value=h_text)
    cell.font = header_font
    cell.fill = header_fill
    cell.alignment = header_alignment
    cell.border = thin_border

zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")

data_font = Font(name="Calibri", size=10)
bold_font = Font(name="Calibri", size=10, bold=True)
price_font = Font(name="Calibri", size=11, bold=True, color="047857") # Emerald green

for row_idx, p in enumerate(PRODUCTS, 2):
    ws.row_dimensions[row_idx].height = 100 # ample height for thumbnail
    row_fill = zebra_fill if row_idx % 2 == 0 else white_fill
    
    # 1. №
    c = ws.cell(row=row_idx, column=1, value=p["id"])
    c.alignment = Alignment(horizontal="center", vertical="center")
    c.font = bold_font
    c.fill = row_fill
    c.border = thin_border
    
    # 2. Миниатюра (photo image placed)
    c_img = ws.cell(row=row_idx, column=2, value="")
    c_img.alignment = Alignment(horizontal="center", vertical="center")
    c_img.fill = row_fill
    c_img.border = thin_border
    
    png_thumb_path = THUMB_DIR / f"{p['photo_file'].replace('.webp', '.png')}"
    if png_thumb_path.exists():
        try:
            img = openpyxl.drawing.image.Image(str(png_thumb_path))
            # Set size
            img.width = 50
            img.height = 108
            ws.add_image(img, f"B{row_idx}")
        except Exception as e:
            print(f"Error adding image to cell B{row_idx}: {e}")
            
    # 3. Бренд
    c = ws.cell(row=row_idx, column=3, value=p["brand"])
    c.alignment = Alignment(horizontal="center", vertical="center")
    c.font = bold_font
    c.fill = row_fill
    c.border = thin_border

    # 4. Артикул
    c = ws.cell(row=row_idx, column=4, value=p["code"])
    c.alignment = Alignment(horizontal="center", vertical="center")
    c.font = bold_font
    c.fill = row_fill
    c.border = thin_border

    # 5. Название
    c = ws.cell(row=row_idx, column=5, value=p["name"])
    c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    c.font = bold_font
    c.fill = row_fill
    c.border = thin_border

    # 6. Русское название
    c = ws.cell(row=row_idx, column=6, value=p["name_ru"])
    c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    c.font = data_font
    c.fill = row_fill
    c.border = thin_border

    # 7. Тип средства
    c = ws.cell(row=row_idx, column=7, value=p["product_type"])
    c.alignment = Alignment(horizontal="center", vertical="center")
    c.font = data_font
    c.fill = row_fill
    c.border = thin_border

    # 8. Объем
    c = ws.cell(row=row_idx, column=8, value=p["volume"])
    c.alignment = Alignment(horizontal="center", vertical="center")
    c.font = bold_font
    c.fill = row_fill
    c.border = thin_border

    # 9. Стоимость
    c = ws.cell(row=row_idx, column=9, value=p["price"])
    c.alignment = Alignment(horizontal="right", vertical="center")
    c.number_format = "#,##0 ₽"
    c.font = price_font
    c.fill = row_fill
    c.border = thin_border

    # 10. Ресурс (дней)
    c = ws.cell(row=row_idx, column=10, value=p["lifecycle_days"])
    c.alignment = Alignment(horizontal="center", vertical="center")
    c.font = data_font
    c.fill = row_fill
    c.border = thin_border

    # 11. Активные компоненты
    c = ws.cell(row=row_idx, column=11, value=p["active_ingredients"])
    c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    c.font = data_font
    c.fill = row_fill
    c.border = thin_border

    # 12. Показания и типы кожи
    c = ws.cell(row=row_idx, column=12, value=p["skin_types"])
    c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    c.font = data_font
    c.fill = row_fill
    c.border = thin_border

    # 13. Описание препарата
    c = ws.cell(row=row_idx, column=13, value=p["description"])
    c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    c.font = data_font
    c.fill = row_fill
    c.border = thin_border

    # 14. Протокол применения
    c = ws.cell(row=row_idx, column=14, value=p["usage_protocol"])
    c.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    c.font = data_font
    c.fill = row_fill
    c.border = thin_border

    # 15. Фото файл
    c = ws.cell(row=row_idx, column=15, value=f"/media_29036565/2026-09-07/{p['photo_file']}")
    c.alignment = Alignment(horizontal="center", vertical="center")
    c.font = data_font
    c.fill = row_fill
    c.border = thin_border

# Set exact column widths
col_widths = {
    "A": 6,   # №
    "B": 12,  # Миниатюра
    "C": 15,  # Бренд
    "D": 10,  # Артикул
    "E": 34,  # Коммерческое название
    "F": 32,  # Русское название
    "G": 14,  # Тип
    "H": 12,  # Объем
    "I": 16,  # Стоимость
    "J": 14,  # Ресурс (дней)
    "K": 38,  # Активы
    "L": 35,  # Показания
    "M": 40,  # Описание
    "N": 40,  # Протокол
    "O": 35   # Фото файл
}

for col_letter, width in col_widths.items():
    ws.column_dimensions[col_letter].width = width

# Freeze top row
ws.freeze_panes = "A2"

for target_path in EXCEL_FILES:
    wb.save(str(target_path))
    print(f"Successfully saved Excel file to: {target_path} ({target_path.stat().st_size} bytes)")

print("\nExcel generation finished perfectly!")

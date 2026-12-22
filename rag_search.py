import os
from metrics import get_tracer
import re
import logging
from rank_bm25 import BM25Okapi

logger = logging.getLogger(__name__)

KB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge_base")

# Хранилище проиндексированных документов в памяти
CHUNKS = []
BM25_INDEX = None
BM25_INDEXES = {}
CHUNKS_BY_BUSINESS = {}

def clean_text(text):
    """Очищает текст от лишних пробелов и переносов строк."""
    if not text:
        return ""
    text = re.sub(r'\s+', ' ', text)
    return text.strip()

# Список стоп-слов для фильтрации незначимых слов в поиске
STOP_WORDS = {
    # Русские стоп-слова
    "и", "в", "во", "не", "что", "он", "на", "я", "с", "со", "как", "а", "то", "все", "она", 
    "так", "его", "но", "да", "ты", "к", "у", "же", "вы", "за", "бы", "по", "только", "ее", 
    "мне", "было", "вот", "от", "меня", "еще", "нет", "о", "из", "ему", "теперь", "когда", 
    "даже", "вдруг", "ли", "если", "уже", "или", "ни", "быть", "был", "него", "до", "вас", 
    "нибудь", "опять", "уж", "вам", "ведь", "там", "потом", "себя", "ничего", "ей", "может", 
    "они", "тут", "где", "есть", "надо", "ней", "для", "мы", "тебя", "их", "чем", "была", 
    "сам", "чтоб", "без", "будто", "чего", "раз", "тоже", "себе", "под", "будет", "ж", "тогда", 
    "кто", "этот", "того", "потому", "этого", "какой", "совсем", "ним", "здесь", "этом", 
    "один", "почти", "мой", "тем", "чтобы", "нее", "сейчас", "были", "куда", "зачем", "всех", 
    "никогда", "можно", "при", "наконец", "два", "об", "другой", "хоть", "после", "над", 
    "больше", "тот", "через", "эти", "нас", "про", "всего", "них", "какая", "какие", "какой", 
    "какую", "каком", "каких", "или", "что", "это", "дела", "как", "дела?", "привет", "привет,",
    "дела", "день", "добрый", "здравствуйте", "пожалуйста", "скажите", "подскажите", "как", "дела",
    # Английские стоп-слова
    "the", "a", "an", "and", "or", "but", "if", "then", "else", "to", "for", "in", "on", "at", 
    "by", "with", "about", "against", "between", "into", "through", "during", "before", 
    "after", "above", "below", "from", "up", "down", "of", "off", "over", "under", "again", 
    "further", "once", "here", "there", "when", "where", "why", "how", "all", "any", "both", 
    "each", "few", "more", "most", "other", "some", "such", "no", "nor", "not", "only", "own", 
    "same", "so", "than", "too", "very", "s", "t", "can", "will", "just", "don", "should", "now"
}

try:
    from nltk.stem.snowball import RussianStemmer
    stemmer = RussianStemmer()
    logger.info("Successfully initialized NLTK RussianStemmer.")
except ImportError:
    logger.warning("nltk not installed. Falling back to simple truncation stemmer.")
    stemmer = None

def tokenize(text):
    """
    Токенизатор со Snowball стеммингом для русского языка
    и фильтрацией стоп-слов.
    """
    if not text:
        return []
    words = re.findall(r'[a-zA-Zа-яА-Я0-9]+', text.lower())
    stemmed = []
    for w in words:
        if w in STOP_WORDS:
            continue
        # Стемминг для русских слов
        if any(ord(c) >= 1040 and ord(c) <= 1103 for c in w):
            if stemmer:
                w_stem = stemmer.stem(w)
            else:
                w_stem = w[:4] if len(w) > 4 else w
        else:
            w_stem = w
            
        if w_stem not in STOP_WORDS:
            stemmed.append(w_stem)
    return stemmed


def normalize_business_type(b_type: str | None) -> str:
    """Приводит алиасы и имена типов бизнеса к каноническим именам папок."""
    if not b_type:
        return "forma"
    b = str(b_type).lower().strip()
    if b in ("test", "test_max", "alexandra_rehearsal"):
        return "test"
    if b in ("salon", "forma"):
        return "forma"
    if b in ("cyberschool", "new_generation", "it_school", "school"):
        return "new_generation"
    if b in ("gladkaya", "myata", "cosmetology"):
        return "gladkaya"
    try:
        from core.tenant import get_all_tenants
        tenants = get_all_tenants()
        for slug, cfg in tenants.items():
            if b == slug or b in cfg.get("aliases", []):
                return "new_generation" if slug == "it_school" else slug
    except Exception:
        pass
    return b

def process_kb_content(filename: str, content: str, business_type: str = None):
    """Разбивает содержимое файла базы знаний на чанки и добавляет их в CHUNKS с сохранением контекста секций."""
    pages = content.split("--- PAGE BREAK ---")
    for page_num, page_content in enumerate(pages):
        paragraphs = page_content.split("\n\n")
        current_section = ""
        for para in paragraphs:
            cleaned = clean_text(para)
            if not cleaned:
                continue
            if cleaned.startswith(("# ", "## ")):
                current_section = cleaned
            # Игнорируем слишком короткие строки
            if len(cleaned) > 40:
                text_to_save = cleaned
                if current_section and not cleaned.startswith(("# ", "## ")) and current_section not in cleaned:
                    text_to_save = f"{current_section} | {cleaned}"
                CHUNKS.append({
                    "source": filename,
                    "page": page_num + 1,
                    "text": text_to_save,
                    "business_type": business_type
                })


def load_local_kb():
    """Загружает базу знаний из локальной папки (с поддержкой подпапок по клиентам)."""
    if not os.path.exists(KB_DIR):
        logger.warning(f"Knowledge base directory {KB_DIR} does not exist.")
        return
        
    logger.info(f"Indexing knowledge base from local path: {KB_DIR}")
    for root, _, files in os.walk(KB_DIR):
        rel_dir = os.path.relpath(root, KB_DIR)
        # Индексируем только файлы из подпапок тенантов (пропускаем корень KB_DIR и conversations)
        if rel_dir == "." or rel_dir.startswith("conversations"):
            continue

        folder_name = rel_dir.split(os.sep)[0]
        b_type = normalize_business_type(folder_name)

        for filename in files:
            if filename.lower().endswith((".txt", ".md")):
                file_path = os.path.join(root, filename)
                display_name = os.path.join(rel_dir, filename)
                
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        content = f.read()
                    process_kb_content(display_name, content, business_type=b_type)
                except Exception as e:
                    logger.error(f"Error indexing local file {display_name}: {e}")


def get_business_type_from_filename(filename: str) -> str:
    fn = filename.lower()
    if "myata" in fn or "gladkaya" in fn:
        return "gladkaya"
    elif "salon" in fn or "forma" in fn:
        return "forma"
    else:
        return "new_generation"


def load_and_index_kb():
    """Загружает файлы базы знаний (из S3 бакета или локально) и строит BM25 индексы для каждого бизнеса."""
    global CHUNKS, BM25_INDEX, BM25_INDEXES, CHUNKS_BY_BUSINESS
    CHUNKS = []
    BM25_INDEXES = {}
    CHUNKS_BY_BUSINESS = {}
    
    bucket_name = os.getenv("S3_BUCKET_NAME")
    aws_key = os.getenv("AWS_ACCESS_KEY_ID")
    aws_secret = os.getenv("AWS_SECRET_ACCESS_KEY")
    
    if bucket_name and aws_key and aws_secret:
        logger.info(f"Attempting to load knowledge base from Yandex Object Storage bucket: {bucket_name}")
        try:
            import boto3
            s3 = boto3.client(
                's3',
                endpoint_url=os.getenv("S3_ENDPOINT_URL", "https://storage.yandexcloud.net"),
                aws_access_key_id=aws_key,
                aws_secret_access_key=aws_secret
            )
            
            response = s3.list_objects_v2(Bucket=bucket_name)
            if 'Contents' in response:
                for obj in response['Contents']:
                    key = obj['Key']
                    if key.lower().endswith(('.txt', '.md')):
                        logger.info(f"Loading and indexing S3 object: {key}")
                        file_obj = s3.get_object(Bucket=bucket_name, Key=key)
                        content = file_obj['Body'].read().decode('utf-8', errors='ignore')
                        b_type = normalize_business_type(key.split('/')[0] if '/' in key else get_business_type_from_filename(key))
                        process_kb_content(key, content, business_type=b_type)
            else:
                logger.warning(f"S3 Bucket {bucket_name} contains no files or is empty.")
        except Exception as e:
            logger.error(f"Error loading database from S3 ({e}). Falling back to local files.")
            load_local_kb()
    if not CHUNKS:
        logger.info("Using local knowledge base files.")
        load_local_kb()
        
    if CHUNKS:
        # Построение глобального индекса (для обратной совместимости)
        tokenized_corpus = [tokenize(chunk["text"]) for chunk in CHUNKS]
        BM25_INDEX = BM25Okapi(tokenized_corpus)
        
        # Построение индексов раздельно для каждого бизнеса
        for chunk in CHUNKS:
            b_type = chunk.get("business_type") or get_business_type_from_filename(chunk["source"])
            b_type = normalize_business_type(b_type)
            if b_type not in CHUNKS_BY_BUSINESS:
                CHUNKS_BY_BUSINESS[b_type] = []
            CHUNKS_BY_BUSINESS[b_type].append(chunk)
            
        for b_type, b_chunks in list(CHUNKS_BY_BUSINESS.items()):
            b_tokenized = [tokenize(c["text"]) for c in b_chunks]
            BM25_INDEXES[b_type] = BM25Okapi(b_tokenized)
            logger.info(f"Indexed {len(b_chunks)} chunks for business type '{b_type}'.")
            
        # Добавляем алиасы для поиска
        if "forma" in BM25_INDEXES:
            BM25_INDEXES["salon"] = BM25_INDEXES["forma"]
            CHUNKS_BY_BUSINESS["salon"] = CHUNKS_BY_BUSINESS["forma"]
        if "new_generation" in BM25_INDEXES:
            BM25_INDEXES["cyberschool"] = BM25_INDEXES["new_generation"]
            CHUNKS_BY_BUSINESS["cyberschool"] = CHUNKS_BY_BUSINESS["new_generation"]
            
        logger.info(f"Successfully indexed {len(CHUNKS)} knowledge base chunks globally.")
    else:
        logger.warning("No chunks indexed. Knowledge base is empty.")


# Индексация выполняется лениво при первом вызове get_kb_context


def search_kb(query: str, business_type: str = None, top_n: int = 6, min_score: float = 0.5) -> list:
    """
    Ищет релевантные куски в базе знаний по запросу и возвращает список словарей с метаданными и скорами.
    """
    global BM25_INDEX, CHUNKS, BM25_INDEXES, CHUNKS_BY_BUSINESS
    if (BM25_INDEX is None or not CHUNKS) and query:
        logger.info("Lazy loading and indexing knowledge base...")
        load_and_index_kb()

    norm_biz = normalize_business_type(business_type)
    
    # Пытаемся получить индекс конкретного бизнеса
    b_index = BM25_INDEXES.get(norm_biz) or BM25_INDEXES.get(business_type)
    b_chunks = CHUNKS_BY_BUSINESS.get(norm_biz) or CHUNKS_BY_BUSINESS.get(business_type)
    
    # Строгая изоляция для isolated-тенантов: не подмешиваем чанки других бизнесов
    try:
        from core.tenant import is_strictly_isolated_tenant
        if is_strictly_isolated_tenant(norm_biz) and (not b_index or not b_chunks):
            return []
    except Exception:
        if norm_biz == "test" and (not b_index or not b_chunks):
            return []

    # Фолбек на глобальный индекс, если для этого бизнеса ничего не проиндексировано
    if not b_index or not b_chunks:
        b_index = BM25_INDEX
        b_chunks = CHUNKS
        
    if not b_index or not b_chunks or not query:
        return []
        
    tokenized_query = tokenize(query)
    # Если в запросе нет значимых слов (например, просто приветствие)
    if not tokenized_query:
        return []
        
    scores = b_index.get_scores(tokenized_query)
    
    # Сортируем чанки по релевантности
    scored_chunks = []
    for idx, score in enumerate(scores):
        if score >= min_score:
            chunk_data = b_chunks[idx].copy()
            chunk_data["score"] = float(score)
            scored_chunks.append(chunk_data)
            
    scored_chunks.sort(key=lambda x: x["score"], reverse=True)
    return scored_chunks[:top_n]


def _get_kb_header(norm_biz: str) -> str:
    try:
        from core.tenant import get_tenant_config
        cfg = get_tenant_config(norm_biz)
        if cfg and cfg.get("display_name"):
            name_upper = str(cfg["display_name"]).upper()
            return f"### [СПРАВОЧНАЯ ИНФОРМАЦИЯ ИЗ БАЗЫ ЗНАНИЙ: {name_upper}]"
    except Exception:
        pass
    if norm_biz == "forma":
        return "### [СПРАВОЧНАЯ ИНФОРМАЦИЯ ИЗ БАЗЫ ЗНАНИЙ САЛОНА ФОРМА]"
    elif norm_biz == "gladkaya":
        return "### [СПРАВОЧНАЯ ИНФОРМАЦИЯ ИЗ БАЗЫ ЗНАНИЙ КОСМЕТОЛОГИИ ИП ГЛАДКАЯ]"
    elif norm_biz == "test":
        return "### [СПРАВОЧНАЯ ИНФОРМАЦИЯ ИЗ БАЗЫ ЗНАНИЙ ТЕСТОВОГО КАБИНЕТА (КОСМЕТОЛОГИЯ)]"
    elif norm_biz in ("new_generation", "it_school"):
        return "### [СПРАВОЧНАЯ ИНФОРМАЦИЯ ИЗ БАЗЫ ЗНАНИЙ IT-ШКОЛЫ НОВОЕ ПОКОЛЕНИЕ]"
    return "### [СПРАВОЧНАЯ ИНФОРМАЦИЯ ИЗ БАЗЫ ЗНАНИЙ]"


def get_kb_context(query: str, business_type: str = None, top_n: int = 6, min_score: float = 0.5) -> str | None:
    """
    Ищет релевантные куски в базе знаний по запросу и форматирует их в строку контекста.
    Если совпадений нет (балл ниже min_score), возвращает None.
    """
    norm_biz = normalize_business_type(business_type)
    header = _get_kb_header(norm_biz)
    tracer = get_tracer()
    if tracer:
        try:
            from opentelemetry.trace import SpanKind, StatusCode
            from openinference.semconv.trace import SpanAttributes, OpenInferenceMimeTypeValues
            with tracer.start_as_current_span("RAG-Retrieval", kind=SpanKind.INTERNAL) as span:
                span.set_attribute(SpanAttributes.OPENINFERENCE_SPAN_KIND, "RETRIEVER")
                span.set_attribute(SpanAttributes.INPUT_VALUE, query or "")
                chunks = search_kb(query, business_type, top_n, min_score)
                if not chunks:
                    span.set_attribute(SpanAttributes.OUTPUT_VALUE, "No results")
                    span.set_status(StatusCode.OK)
                    return None
                lines = [f"- {chunk['text']}" for chunk in chunks]
                context_str = (
                    f"{header}\n"
                    "Отвечай на вопросы клиента, строго используя эти факты:\n"
                    + "\n".join(lines)
                    + "\n(Если информации нет в этих фактах, вежливо ответь, что не владеешь этой информацией.)"
                )
                span.set_attribute(SpanAttributes.OUTPUT_VALUE, context_str)
                span.set_status(StatusCode.OK)
                return context_str
        except Exception as e:
            logger.error(f"Ошибка Phoenix tracer в get_kb_context: {e}")

    # Fallback without tracing
    chunks = search_kb(query, business_type, top_n, min_score)
    if not chunks:
        return None
    lines = [f"- {chunk['text']}" for chunk in chunks]
    return (
        f"{header}\n"
        "Отвечай на вопросы клиента, строго используя эти факты:\n"
        + "\n".join(lines)
        + "\n(Если информации нет в этих фактах, вежливо ответь, что не владеешь этой информацией.)"
    )

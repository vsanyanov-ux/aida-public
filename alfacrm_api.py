import logging
import requests
import time

logger = logging.getLogger(__name__)

# Global cache for AlfaCRM API tokens to avoid authenticating on every request
_token_cache = None
_token_cache_time = 0.0
TOKEN_TTL_SECONDS = 3600.0  # 1 hour TTL

def _get_alfacrm_token(hostname: str, email: str, api_key: str) -> str | None:
    """
    Авторизуется в AlfaCRM и возвращает токен. При ошибке возвращает None.
    Использует кэширование токена в памяти.
    """
    global _token_cache, _token_cache_time
    now = time.time()
    
    if _token_cache and (now - _token_cache_time < TOKEN_TTL_SECONDS):
        logger.info("Использование сохраненного токена авторизации AlfaCRM из кэша.")
        return _token_cache

    login_url = f"https://{hostname}/v2api/auth/login"
    login_payload = {
        "email": email,
        "api_key": api_key
    }
    try:
        logger.info(f"Авторизация в AlfaCRM API: {login_url}")
        login_response = requests.post(login_url, json=login_payload, timeout=10)
        if login_response.status_code != 200:
            logger.error(f"Ошибка авторизации AlfaCRM: Код {login_response.status_code}, Ответ: {login_response.text}")
            return None
            
        login_data = login_response.json()
        token = login_data.get("token")
        if not token:
            logger.error(f"Токен не найден в ответе авторизации: {login_data}")
            return None
            
        logger.info("Успешно получен авторизационный токен AlfaCRM.")
        _token_cache = token
        _token_cache_time = now
        return token
    except Exception as e:
        logger.exception("Исключение при авторизации в AlfaCRM")
        return None

def send_to_alfacrm(hostname: str, email: str, api_key: str, branch_id: int, lead_source_id: int | None, phone: str, name: str, note: str) -> dict:
    """
    Отправляет лида в API AlfaCRM.
    Если hostname, email или api_key не настроены, работает в режиме эмуляции (MOCK).
    """
    # Нормализуем hostname (убираем http/https и слеши, если пользователь ввел URL целиком)
    if hostname:
        hostname = hostname.replace("https://", "").replace("http://", "").strip("/")
        
    is_mock = (
        not hostname or 
        not email or 
        not api_key or 
        "your_" in hostname or 
        "your_" in email or 
        "your_" in api_key
    )

    if is_mock:
        formatted_note = note.replace('\n', '\n    ')
        logger.info(
            f"[MOCK] API-параметры AlfaCRM отсутствуют или не заполнены.\n"
            f"Имитируем создание лида. Параметры, которые были бы отправлены в API:\n"
            f"  - Имя клиента/родителя: {name}\n"
            f"  - Телефон: {phone}\n"
            f"  - ID филиала (branch_ids): [{branch_id}]\n"
            f"  - Источник (lead_source_id): {lead_source_id}\n"
            f"  - Примечание (note):\n"
            f"    ==================================================\n"
            f"    {formatted_note}\n"
            f"    =================================================="
        )
        return {
            "result": "success",
            "mock": True,
            "message": "Лид успешно сэмулирован для AlfaCRM (режим MOCK)",
            "customer_id": 9999
        }

    # 1. Авторизация в AlfaCRM для получения токена
    token = _get_alfacrm_token(hostname, email, api_key)
    if not token:
        return {
            "result": "error",
            "error": "auth_failed",
            "details": "Не удалось авторизоваться в AlfaCRM (проверьте параметры доступа)."
        }

    # 2. Создание лида (клиента) в AlfaCRM
    create_url = f"https://{hostname}/v2api/{branch_id}/customer/create"
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Content-Type": "application/json"
    }
    
    # Формируем тело запроса
    # legal_type = 1 (физлицо), is_study = 0 (лид / не обучается)
    customer_payload = {
        "name": name,
        "phone": phone,
        "legal_type": 1,
        "is_study": 0,
        "branch_ids": [branch_id],
        "note": note
    }
    
    if lead_source_id is not None:
        customer_payload["lead_source_id"] = lead_source_id

    try:
        logger.info(f"Создание клиента в AlfaCRM API: {create_url} с параметрами: {customer_payload}")
        response = requests.post(create_url, json=customer_payload, headers=headers, timeout=10)
        
        if response.status_code == 200:
            result = response.json()
            logger.info(f"Ответ от AlfaCRM API при создании лида: {result}")
            # Возвращаем стандартизованный ответ
            return {
                "result": "success",
                "mock": False,
                "data": result
            }
        else:
            logger.error(f"Ошибка создания лида AlfaCRM: Код {response.status_code}, Ответ: {response.text}")
            return {
                "result": "error",
                "error": f"http_status_{response.status_code}",
                "details": response.text
            }
            
    except Exception as e:
        logger.exception("Исключение при создании клиента в AlfaCRM")
        return {
            "result": "error",
            "error": "create_failed",
            "details": str(e)
        }

def get_lessons_for_date(hostname: str, email: str, api_key: str, branch_id: int, date_str: str) -> list:
    """
    Получает список занятий на указанную дату (формат DD.MM.YYYY).
    """
    # Нормализуем hostname
    if hostname:
        hostname = hostname.replace("https://", "").replace("http://", "").strip("/")
        
    is_mock = (
        not hostname or 
        not email or 
        not api_key or 
        "your_" in hostname or 
        "your_" in email or 
        "your_" in api_key
    )

    if is_mock:
        logger.info(f"[MOCK] Запрос расписания AlfaCRM для даты {date_str} (режим MOCK)")
        # Для тестирования сделаем так: на любую переданную дату в 14:00 планируем 2 занятия, чтобы слот 14:00 стал занятым
        return [
            {"time_from": "14:00:00", "time_to": "15:30:00", "title": "Scratch программирование (Группа 1)"},
            {"time_from": "14:00:00", "time_to": "15:30:00", "title": "Scratch программирование (Группа 2)"},
            {"time_from": "10:00:00", "time_to": "11:30:00", "title": "Minecraft Education (Группа 1)"}
        ]

    token = _get_alfacrm_token(hostname, email, api_key)
    if not token:
        logger.error("Не удалось получить токен для запроса расписания AlfaCRM")
        return []

    url = f"https://{hostname}/v2api/{branch_id}/lesson/index"
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Content-Type": "application/json"
    }
    payload = {
        "date_from": date_str,
        "date_to": date_str,
        "status": 1  # Только запланированные занятия
    }

    try:
        logger.info(f"Запрос расписания AlfaCRM API: {url} для даты {date_str}")
        response = requests.post(url, json=payload, headers=headers, timeout=10)
        if response.status_code == 200:
            data = response.json()
            return data.get("items", [])
        else:
            logger.error(f"Ошибка получения расписания AlfaCRM: Код {response.status_code}, Ответ: {response.text}")
            return []
    except Exception as e:
        logger.exception("Исключение при получении расписания из AlfaCRM")
        return []

def create_lesson(hostname: str, email: str, api_key: str, branch_id: int, date_str: str, time_str: str, customer_id: int, subject_id: int, lesson_type_id: int = 3) -> dict:
    """
    Создает пробное занятие в календаре AlfaCRM.
    """
    # Нормализуем hostname
    if hostname:
        hostname = hostname.replace("https://", "").replace("http://", "").strip("/")
        
    is_mock = (
        not hostname or 
        not email or 
        not api_key or 
        "your_" in hostname or 
        "your_" in email or 
        "your_" in api_key
    )

    # Нормализуем дату к формату DD.MM.YYYY
    # Входная дата обычно YYYY-MM-DD
    try:
        import datetime
        dt = datetime.datetime.strptime(date_str, "%Y-%m-%d")
        formatted_date = dt.strftime("%d.%m.%Y")
    except Exception:
        formatted_date = date_str  # Если формат другой, отправляем как есть

    # Нормализуем время к HH:MM
    time_str_norm = time_str.strip()
    if len(time_str_norm) == 4 and time_str_norm[1] == ':':
        time_str_norm = "0" + time_str_norm
    time_str_norm = time_str_norm[:5] # Обрезаем секунды, если есть

    if is_mock:
        logger.info(
            f"[MOCK] Создание урока в AlfaCRM:\n"
            f"  - Дата: {formatted_date}\n"
            f"  - Время: {time_str_norm}\n"
            f"  - Клиент ID: {customer_id}\n"
            f"  - Предмет ID: {subject_id}\n"
            f"  - Тип урока: {lesson_type_id}"
        )
        return {
            "result": "success",
            "mock": True,
            "lesson_id": 99999
        }

    token = _get_alfacrm_token(hostname, email, api_key)
    if not token:
        return {
            "result": "error",
            "error": "auth_failed",
            "details": "Не удалось авторизоваться в AlfaCRM для создания урока."
        }

    url = f"https://{hostname}/v2api/{branch_id}/lesson/create"
    headers = {
        "X-ALFACRM-TOKEN": token,
        "Content-Type": "application/json",
        "Accept": "application/json"
    }

    payload = {
        "lesson_date": formatted_date,
        "time_from": time_str_norm,
        "duration": 60,  # Длительность урока в минутах по умолчанию
        "lesson_type_id": lesson_type_id,
        "subject_id": subject_id,
        "customer_ids": [customer_id]
    }

    try:
        logger.info(f"Создание урока в AlfaCRM API: {url} с параметрами: {payload}")
        response = requests.post(url, json=payload, headers=headers, timeout=10)
        
        if response.status_code == 200:
            result = response.json()
            logger.info(f"Ответ от AlfaCRM API при создании урока: {result}")
            return {
                "result": "success",
                "mock": False,
                "data": result
            }
        else:
            logger.error(f"Ошибка создания урока AlfaCRM: Код {response.status_code}, Ответ: {response.text}")
            return {
                "result": "error",
                "error": f"http_status_{response.status_code}",
                "details": response.text
            }
            
    except Exception as e:
        logger.exception("Исключение при создании урока в AlfaCRM")
        return {
            "result": "success",
            "error": "create_failed",
            "details": str(e)
        }


def cancel_in_alfacrm(hostname: str, email: str, api_key: str, branch_id: int, phone: str = "", name: str = "", booking_time: str = "", note: str = "") -> dict:
    """
    Отменяет запись/урок клиента в AlfaCRM (или логирует MOCK при отсутствии ключей).
    """
    if hostname:
        hostname = hostname.replace("https://", "").replace("http://", "").strip("/")

    is_mock = (
        not hostname or 
        not email or 
        not api_key or 
        "your_" in hostname or 
        "your_" in email or 
        "your_" in api_key
    )

    if is_mock:
        formatted_note = (note or "Отмена записи через ИИ-администратора").replace('\n', '\n    ')
        logger.info(
            f"[MOCK] Отмена записи в AlfaCRM:\n"
            f"  - Имя клиента: {name}\n"
            f"  - Телефон: {phone}\n"
            f"  - Время записи: {booking_time}\n"
            f"  - ID филиала: {branch_id}\n"
            f"  - Примечание:\n"
            f"    ==================================================\n"
            f"    {formatted_note}\n"
            f"    =================================================="
        )
        return {
            "result": "success",
            "mock": True,
            "message": "Отмена записи успешно сэмулирована в AlfaCRM (режим MOCK)"
        }

    token = _get_alfacrm_token(hostname, email, api_key)
    if not token:
        return {
            "result": "error",
            "error": "auth_failed",
            "details": "Не удалось авторизоваться в AlfaCRM для отмены записи."
        }

    headers = {
        "X-ALFACRM-TOKEN": token,
        "Content-Type": "application/json"
    }

    customer_id = None
    cancelled_lessons_count = 0
    try:
        cust_url = f"https://{hostname}/v2api/{branch_id}/customer/index"
        cust_payload = {}
        if phone:
            cust_payload["phone"] = phone
        elif name:
            cust_payload["name"] = name
            
        resp = requests.post(cust_url, json=cust_payload, headers=headers, timeout=10)
        if resp.status_code == 200:
            items = resp.json().get("items", [])
            if items:
                customer_id = items[0].get("id")
    except Exception as e:
        logger.error(f"Ошибка поиска клиента для отмены в AlfaCRM: {e}")

    # Если клиент найден в AlfaCRM, отменяем все активные уроки этого клиента
    if customer_id:
        try:
            lesson_url = f"https://{hostname}/v2api/{branch_id}/lesson/index"
            lesson_payload = {
                "customer_id": customer_id,
                "status": 1  # 1 = Запланировано
            }
            l_resp = requests.post(lesson_url, json=lesson_payload, headers=headers, timeout=10)
            if l_resp.status_code == 200:
                lessons = l_resp.json().get("items", [])
                for lsn in lessons:
                    lsn_id = lsn.get("id")
                    if lsn_id:
                        upd_url = f"https://{hostname}/v2api/{branch_id}/lesson/update?id={lsn_id}"
                        upd_payload = {
                            "status": 3,  # 3 = Отменено
                            "note": note or "Отменено через ИИ-администратора"
                        }
                        upd_resp = requests.post(upd_url, json=upd_payload, headers=headers, timeout=10)
                        if upd_resp.status_code == 200:
                            cancelled_lessons_count += 1
                            logger.info(f"Урок #{lsn_id} в AlfaCRM успешно переведен в статус 'Отменено'.")
        except Exception as e:
            logger.error(f"Ошибка при смене статуса уроков в AlfaCRM: {e}")

    logger.info(f"Отмена записи в AlfaCRM для customer_id={customer_id}, phone={phone}, booking_time={booking_time}, отменено уроков={cancelled_lessons_count}")
    return {
        "result": "success",
        "mock": False,
        "customer_id": customer_id,
        "cancelled_lessons_count": cancelled_lessons_count,
        "message": f"Запрос на отмену обработан в AlfaCRM (отменено уроков: {cancelled_lessons_count})"
    }



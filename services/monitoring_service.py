import os
import shutil
import time
import logging
import requests
from database import store
from core.config import get_telegram_token

logger = logging.getLogger("ai_admin")

def _collect_disk_metrics() -> dict:
    try:
        db_path = "/app/crm.db" if os.path.exists("/app/crm.db") else os.getcwd()
        total, used, free = shutil.disk_usage(db_path)
        disk_percent = (used / total) * 100 if total > 0 else 0
        return {
            "total_gb": round(total / (1024**3), 2),
            "used_gb": round(used / (1024**3), 2),
            "free_gb": round(free / (1024**3), 2),
            "percent": round(disk_percent, 1)
        }
    except Exception as e:
        logger.error(f"[Monitoring] Error checking disk usage: {e}")
        return {"error": str(e), "percent": 0.0}


def _collect_ram_metrics() -> dict:
    ram_stats = {"total_mb": 0.0, "used_mb": 0.0, "free_mb": 0.0, "percent": 0.0}
    try:
        if os.path.exists("/proc/meminfo"):
            meminfo = {}
            with open("/proc/meminfo", "r") as f:
                for line in f:
                    parts = line.split(":")
                    if len(parts) == 2:
                        meminfo[parts[0].strip()] = int(parts[1].strip().split()[0])
            total_kb = meminfo.get("MemTotal", 0)
            avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
            used_kb = total_kb - avail_kb
            if total_kb > 0:
                ram_stats["total_mb"] = round(total_kb / 1024, 1)
                ram_stats["used_mb"] = round(used_kb / 1024, 1)
                ram_stats["free_mb"] = round(avail_kb / 1024, 1)
                ram_stats["percent"] = round((used_kb / total_kb) * 100, 1)
        else:
            try:
                import ctypes
                class MEMORYSTATUSEX(ctypes.Structure):
                    _fields_ = [
                        ("dwLength", ctypes.c_uint), ("dwMemoryLoad", ctypes.c_uint),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                    ]
                stat = MEMORYSTATUSEX()
                stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
                ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
                total_mb = stat.ullTotalPhys / (1024 * 1024)
                avail_mb = stat.ullAvailPhys / (1024 * 1024)
                used_mb = total_mb - avail_mb
                ram_stats["total_mb"] = round(total_mb, 1)
                ram_stats["used_mb"] = round(used_mb, 1)
                ram_stats["free_mb"] = round(avail_mb, 1)
                ram_stats["percent"] = round(stat.dwMemoryLoad, 1)
            except Exception as e:
                logger.debug(f"[Monitoring] Сбой получения RAM через ctypes GlobalMemoryStatusEx: {e}")
    except Exception as e:
        logger.error(f"[Monitoring] Error checking RAM usage: {e}")
        ram_stats["error"] = str(e)
    return ram_stats


def _collect_cpu_metrics() -> dict:
    cpu_stats = {"percent": 0.0}
    try:
        if os.path.exists("/proc/stat"):
            def get_cpu_times():
                with open("/proc/stat", "r") as f:
                    line = f.readline()
                parts = [float(x) for x in line.split()[1:]]
                return parts[3] + parts[4], sum(parts)

            idle1, total1 = get_cpu_times()
            time.sleep(0.1)
            idle2, total2 = get_cpu_times()
            idle_delta = idle2 - idle1
            total_delta = total2 - total1
            if total_delta > 0:
                cpu_percent = (1.0 - (idle_delta / total_delta)) * 100.0
                cpu_stats["percent"] = round(max(0.0, min(100.0, cpu_percent)), 1)
        else:
            try:
                import ctypes
                class FILETIME(ctypes.Structure):
                    _fields_ = [("dwLowDateTime", ctypes.c_uint), ("dwHighDateTime", ctypes.c_uint)]
                def ft_to_uint(ft):
                    return (ft.dwHighDateTime << 32) + ft.dwLowDateTime

                idle1, kern1, user1 = FILETIME(), FILETIME(), FILETIME()
                ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle1), ctypes.byref(kern1), ctypes.byref(user1))
                time.sleep(0.1)
                idle2, kern2, user2 = FILETIME(), FILETIME(), FILETIME()
                ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle2), ctypes.byref(kern2), ctypes.byref(user2))

                idle = ft_to_uint(idle2) - ft_to_uint(idle1)
                kernel = ft_to_uint(kern2) - ft_to_uint(kern1)
                user = ft_to_uint(user2) - ft_to_uint(user1)
                total = kernel + user
                if total > 0:
                    cpu_percent = ((total - idle) / total) * 100.0
                    cpu_stats["percent"] = round(max(0.0, min(100.0, cpu_percent)), 1)
            except Exception as e:
                logger.debug(f"[Monitoring] Сбой получения CPU через ctypes GetSystemTimes: {e}")
    except Exception as e:
        logger.error(f"[Monitoring] Error checking CPU usage: {e}")
        cpu_stats["error"] = str(e)
    return cpu_stats


def get_system_health_stats(
    disk_threshold: float = 90.0,
    ram_threshold: float = 95.0,
    cpu_threshold: float = 95.0
) -> tuple[int, dict]:
    """
    Собирает системные метрики VPS (диск, RAM, CPU) для Uptime Kuma и дашборда.
    Возвращает (http_status_code, response_dict).
    """
    disk_stats = _collect_disk_metrics()
    ram_stats = _collect_ram_metrics()
    cpu_stats = _collect_cpu_metrics()

    alerts = []
    if disk_stats.get("percent", 0.0) >= disk_threshold:
        alerts.append(f"Disk usage {disk_stats.get('percent')}% exceeded threshold {disk_threshold}%")
    if ram_stats.get("percent", 0.0) >= ram_threshold:
        alerts.append(f"RAM usage {ram_stats.get('percent')}% exceeded threshold {ram_threshold}%")
    if cpu_stats.get("percent", 0.0) >= cpu_threshold:
        alerts.append(f"CPU usage {cpu_stats.get('percent')}% exceeded threshold {cpu_threshold}%")

    status_code = 500 if alerts else 200
    status_str = "unhealthy" if alerts else "healthy"

    response_payload = {
        "status": status_str,
        "timestamp": time.time(),
        "alerts": alerts,
        "metrics": {
            "disk": disk_stats,
            "ram": ram_stats,
            "cpu": cpu_stats
        },
        "thresholds": {
            "disk_percent": disk_threshold,
            "ram_percent": ram_threshold,
            "cpu_percent": cpu_threshold
        }
    }
    
    return status_code, response_payload


def test_telegram_connectivity(business_type: str = "gladkaya") -> dict:
    """
    Тестирует доступность внешних ресурсов (Google, Telegram Webhook, локальная БД сессий).
    """
    results = {}
    try:
        res = requests.get("https://google.com", timeout=2)
        results["google"] = {"status": "ok", "code": res.status_code}
    except Exception as e:
        results["google"] = {"status": "error", "error": str(e)}
        
    try:
        token = get_telegram_token(business_type)
        res = requests.get(f"https://api.telegram.org/bot{token}/getWebhookInfo", timeout=5)
        results["webhook_info"] = res.json()
    except Exception as e:
        results["webhook_info"] = {"status": "error", "error": str(e)}
        
    try:
        t0 = time.time()
        msgs = store.get_session_messages("tg_869947280")
        results["db_sessions"] = {"status": "ok", "msg_count": len(msgs), "latency_sec": round(time.time() - t0, 3)}
    except Exception as e:
        results["db_sessions"] = {"status": "error", "error": str(e)}
        
    return results

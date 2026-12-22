"""
Test Zanshin Resilience (tests/test_zanshin_resilience.py)
---------------------------------------------------------
Юнит-тесты и регрессионный контроль для 4-го канона Дзансин (残心):
1. Корректность переходов автомата защиты CircuitBreaker (CLOSED -> OPEN -> HALF_OPEN -> CLOSED).
2. Грациозная деградация (graceful fallback) при отказе внешних сервисов.
3. Асинхронные вызовы и изоляция аварий.
4. 100% чистота кодовой базы по статическому дзен-аудиту Дзансин (0 замечаний).
"""

import time
import pytest
import asyncio
from pathlib import Path
from core.circuit_breaker import (
    CircuitBreaker,
    CircuitState,
    CircuitBreakerOpenException,
    get_circuit_breaker
)
from scripts.zen_audit import audit_file, PROJECT_ROOT


def test_circuit_breaker_normal_flow():
    """Проверка штатного режима работы (CLOSED) и успешных вызовов."""
    cb = CircuitBreaker(name="test_service", failure_threshold=2, recovery_timeout=0.2)
    assert cb.state == CircuitState.CLOSED

    call_count = 0
    def success_fn(x, y):
        nonlocal call_count
        call_count += 1
        return x + y

    res = cb.call(success_fn, 3, 4)
    assert res == 7
    assert call_count == 1
    assert cb.state == CircuitState.CLOSED


def test_circuit_breaker_trips_to_open_and_uses_fallback():
    """Проверка перехода в OPEN при серии ошибок и мгновенный возврат fallback."""
    def fallback_fn(*args, **kwargs):
        return "graceful_fallback_value"

    cb = CircuitBreaker(
        name="flaky_service",
        failure_threshold=2,
        recovery_timeout=0.15,
        fallback=fallback_fn
    )

    failing_invocations = 0
    def failing_fn():
        nonlocal failing_invocations
        failing_invocations += 1
        raise ConnectionError("Внешний сервер недоступен")

    # 1-й сбой: перехватывается, возвращает fallback, счетчик = 1
    res1 = cb.call(failing_fn)
    assert res1 == "graceful_fallback_value"
    assert cb.state == CircuitState.CLOSED

    # 2-й сбой: достигнут порог 2, цепь размыкается (OPEN)
    res2 = cb.call(failing_fn)
    assert res2 == "graceful_fallback_value"
    assert cb.state == CircuitState.OPEN
    assert failing_invocations == 2

    # 3-й вызов в состоянии OPEN: падающая функция ДАЖЕ НЕ ВЫЗЫВАЕТСЯ!
    res3 = cb.call(failing_fn)
    assert res3 == "graceful_fallback_value"
    assert failing_invocations == 2  # Вызов не дошел до сервиса, цепь изолирована

    # Ждем период остывания recovery_timeout
    time.sleep(0.2)
    assert cb.state == CircuitState.HALF_OPEN

    # В режиме HALF_OPEN пробный успешный запрос восстанавливает цепь
    def healed_fn():
        return "service_healed"

    res4 = cb.call(healed_fn)
    assert res4 == "service_healed"
    assert cb.state == CircuitState.CLOSED


def test_circuit_breaker_raises_when_no_fallback():
    """Без fallback при разомкнутой цепи выбрасывается понятное исключение CircuitBreakerOpenException."""
    cb = CircuitBreaker(name="no_fallback_api", failure_threshold=1, recovery_timeout=0.3)

    def crash_fn():
        raise RuntimeError("Crash")

    with pytest.raises(RuntimeError):
        cb.call(crash_fn)

    assert cb.state == CircuitState.OPEN

    # Следующий вызов немедленно выбрасывает CircuitBreakerOpenException
    with pytest.raises(CircuitBreakerOpenException) as exc_info:
        cb.call(crash_fn)

    assert "no_fallback_api" in str(exc_info.value)
    assert "РАЗОМКНУТ" in str(exc_info.value)


@pytest.mark.asyncio
async def test_async_circuit_breaker():
    """Проверка асинхронного вызова и декоратора."""
    async def async_fallback(val: int):
        return f"async_fallback_{val}"

    cb = CircuitBreaker(name="async_api", failure_threshold=1, recovery_timeout=0.1, fallback=async_fallback)

    @cb
    async def async_task(val: int):
        if val < 0:
            raise ValueError("Negative value")
        return f"ok_{val}"

    res_ok = await async_task(42)
    assert res_ok == "ok_42"

    res_fail = await async_task(-1)
    assert res_fail == "async_fallback_-1"
    assert cb.state == CircuitState.OPEN


def test_codebase_zanshin_purity():
    """Проверяет, что ключевые сервисы и ядро системы имеют 0 замечаний по канону Дзансин."""
    key_files = [
        PROJECT_ROOT / "llm.py",
        PROJECT_ROOT / "core" / "llm_router.py",
        PROJECT_ROOT / "core" / "circuit_breaker.py",
        PROJECT_ROOT / "services" / "telegram_service.py",
        PROJECT_ROOT / "services" / "whatsapp_service.py",
        PROJECT_ROOT / "services" / "reminder_service.py",
        PROJECT_ROOT / "services" / "reactivation_service.py",
        PROJECT_ROOT / "services" / "eval_service.py",
    ]

    for f in key_files:
        assert f.exists(), f"Файл {f} не найден"
        issues = audit_file(f)
        z_issues = issues.get("zanshin", [])
        assert z_issues == [], f"Обнаружены нарушения канона Дзансин в {f.name}: {z_issues}"

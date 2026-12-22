"""
Core Circuit Breaker (core/circuit_breaker.py)
---------------------------------------------
Реализация предохранителя сети и внешних сервисов по 4-му канону Дзансин (残心).
Защищает систему от каскадных сбоев, зависаний и перегрузок при сбоях LLM-провайдеров,
CRM API, мессенджеров и внешних шлюзов.

Состояния:
- CLOSED: цепь замкнута, штатная работа.
- OPEN: цепь разомкнута после N сбоев, вызовы мгновенно отдают fallback без задержек.
- HALF_OPEN: пробный запрос после recovery_timeout для проверки восстановления сервиса.
"""

import time
import enum
import logging
import asyncio
import functools
import threading
from typing import Callable, Any, Optional, Dict, Type, Tuple

logger = logging.getLogger("circuit_breaker")


class CircuitState(str, enum.Enum):
    CLOSED = "CLOSED"
    OPEN = "OPEN"
    HALF_OPEN = "HALF_OPEN"


class CircuitBreakerOpenException(Exception):
    """Исключение, выбрасываемое при попытке вызова через разомкнутую цепь, если нет fallback."""
    def __init__(self, breaker_name: str, cooldown_remaining: float):
        self.breaker_name = breaker_name
        self.cooldown_remaining = cooldown_remaining
        super().__init__(
            f"Автомат защиты [{breaker_name}] РАЗОМКНУТ (Circuit OPEN). "
            f"Осталось остывания: {cooldown_remaining:.1f}с."
        )


class CircuitBreaker:
    def __init__(
        self,
        name: str,
        failure_threshold: int = 3,
        recovery_timeout: float = 30.0,
        expected_exceptions: Tuple[Type[Exception], ...] = (Exception,),
        fallback: Optional[Callable[..., Any]] = None
    ):
        self.name = name
        self.failure_threshold = max(1, failure_threshold)
        self.recovery_timeout = max(0.1, recovery_timeout)
        self.expected_exceptions = expected_exceptions
        self.fallback = fallback

        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._last_failure_time = 0.0
        self._last_state_change = time.time()
        self._lock = threading.RLock()

    @property
    def state(self) -> CircuitState:
        with self._lock:
            if self._state == CircuitState.OPEN:
                now = time.time()
                if now - self._last_failure_time >= self.recovery_timeout:
                    self._state = CircuitState.HALF_OPEN
                    self._last_state_change = now
                    logger.info(f"🥋 [Дзансин: {self.name}] Переход в пробный режим HALF_OPEN.")
            return self._state

    def record_success(self):
        with self._lock:
            if self._state in (CircuitState.HALF_OPEN, CircuitState.OPEN):
                logger.info(f"✨ [Дзансин: {self.name}] Сервис восстановился! Цепь ЗАМКНУТА (CLOSED).")
            self._state = CircuitState.CLOSED
            self._failure_count = 0

    def record_failure(self, error: Exception):
        with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.time()
            logger.warning(
                f"⚠️ [Дзансин: {self.name}] Зафиксирован сбой ({self._failure_count}/{self.failure_threshold}): {error}"
            )
            if self._failure_count >= self.failure_threshold or self._state == CircuitState.HALF_OPEN:
                self._state = CircuitState.OPEN
                self._last_state_change = self._last_failure_time
                logger.error(
                    f"🚨 [Дзансин: {self.name}] ПРЕДОХРАНИТЕЛЬ РАЗОМКНУТ (Circuit OPEN)! "
                    f"Внешний сервис изолирован на {self.recovery_timeout}с."
                )

    def call(self, func: Callable[..., Any], *args, **kwargs) -> Any:
        state = self.state
        if state == CircuitState.OPEN:
            cooldown = max(0.0, self.recovery_timeout - (time.time() - self._last_failure_time))
            if self.fallback:
                return self.fallback(*args, **kwargs)
            raise CircuitBreakerOpenException(self.name, cooldown)

        try:
            result = func(*args, **kwargs)
            self.record_success()
            return result
        except self.expected_exceptions as e:
            self.record_failure(e)
            if self.fallback:
                return self.fallback(*args, **kwargs)
            raise

    async def async_call(self, async_func: Callable[..., Any], *args, **kwargs) -> Any:
        state = self.state
        if state == CircuitState.OPEN:
            cooldown = max(0.0, self.recovery_timeout - (time.time() - self._last_failure_time))
            if self.fallback:
                if asyncio.iscoroutinefunction(self.fallback):
                    return await self.fallback(*args, **kwargs)
                return self.fallback(*args, **kwargs)
            raise CircuitBreakerOpenException(self.name, cooldown)

        try:
            result = await async_func(*args, **kwargs)
            self.record_success()
            return result
        except self.expected_exceptions as e:
            self.record_failure(e)
            if self.fallback:
                if asyncio.iscoroutinefunction(self.fallback):
                    return await self.fallback(*args, **kwargs)
                return self.fallback(*args, **kwargs)
            raise

    def __call__(self, func: Callable[..., Any]) -> Callable[..., Any]:
        if asyncio.iscoroutinefunction(func):
            @functools.wraps(func)
            async def async_wrapper(*args, **kwargs):
                return await self.async_call(func, *args, **kwargs)
            return async_wrapper
        else:
            @functools.wraps(func)
            def sync_wrapper(*args, **kwargs):
                return self.call(func, *args, **kwargs)
            return sync_wrapper


# Глобальный реестр автоматов защиты
_breakers: Dict[str, CircuitBreaker] = {}
_registry_lock = threading.Lock()


def get_circuit_breaker(
    name: str,
    failure_threshold: int = 3,
    recovery_timeout: float = 30.0,
    fallback: Optional[Callable] = None
) -> CircuitBreaker:
    with _registry_lock:
        if name not in _breakers:
            _breakers[name] = CircuitBreaker(
                name=name,
                failure_threshold=failure_threshold,
                recovery_timeout=recovery_timeout,
                fallback=fallback
            )
        return _breakers[name]

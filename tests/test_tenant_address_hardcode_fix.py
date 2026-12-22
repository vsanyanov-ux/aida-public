# -*- coding: utf-8 -*-
import pytest
from core.db.repositories.orders import OrdersRepository
from services.dialog_engine import _normalize_and_enrich_order
from services.crm_service import LocalCRMConnector
from services.reminder_service import get_booking_address
from core.tenant import get_tenant_cabinet_address, resolve_business_type
from core.tools import AppointmentBookingInput, tool_book_appointment


def test_format_address_candidate_does_not_inject_stroiteli():
    """Проверяет, что при форматировании процедур (чистка, пилинг) чужой адрес Гладкой не навязывается."""
    res_test = OrdersRepository._format_address_candidate(
        address="",
        descr="Запись на пилинг лица",
        service_name="Пилинг BioRePeel",
        default_cabinet_address="🏢 Кабинет: ул. Тестовая, 1"
    )
    assert "Строителей" not in res_test
    assert res_test == "🏢 Кабинет: ул. Тестовая, 1"

    # Без дефолтного адреса — должен быть нейтральный '🏢 Кабинет', а НЕ пр. Строителей, 8
    res_no_default = OrdersRepository._format_address_candidate(
        address="",
        descr="Запись на чистку",
        service_name="Комбинированная чистка лица",
        default_cabinet_address=""
    )
    assert "Строителей" not in res_no_default
    assert res_no_default == "🏢 Кабинет"


def test_dialog_engine_enrich_order_for_test_tenant():
    """Проверяет, что _normalize_and_enrich_order не подставляет Строителей, 8 для тенанта test."""
    order_data = {
        "service": "Пилинг Джесснера",
        "client_name": "Александра Тест",
        "phone": "+79991112233"
    }
    enriched = _normalize_and_enrich_order(
        order_data=order_data,
        session_messages=[],
        business_type="test",
        session_id="test_session_addr"
    )
    assert "Строителей" not in str(enriched.get("address"))
    assert "Мята" not in str(enriched.get("address"))


def test_reminder_service_does_not_fallback_to_myata_for_test_tenant():
    """Проверяет, что сервис напоминаний для тестового кабинета не шлет салон Мята."""
    class MockTestStore:
        db_path = "test.db"
        def get_user_by_id(self, uid):
            return None
        def get_all_users(self):
            return []

    addr = get_booking_address({"tenant_id": 1}, target_store=MockTestStore())
    assert "Строителей, 8" not in addr
    assert "Мята" not in addr
    assert addr in ("Кабинет", "Кабинет косметолога (Александра)")


def test_tools_booking_resolves_tenant_correctly():
    """Проверяет, что Pydantic-схема тула не заставляет business_type быть gladkaya."""
    booking_input = AppointmentBookingInput(
        client_name="Ольга",
        phone="+79998887766",
        service="Карбокситерапия"
    )
    assert booking_input.business_type is None

    # При явной передаче тенанта test он сохраняется
    booking_test = AppointmentBookingInput(
        client_name="Ольга",
        phone="+79998887766",
        service="Карбокситерапия",
        business_type="test"
    )
    assert booking_test.business_type == "test"

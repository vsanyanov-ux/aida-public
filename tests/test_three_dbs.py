"""
Test suite to verify complete isolation and active databases:
- gladkaya.db (active)
- test.db (active)
- forma.db (decommissioned/deleted)
- it_school.db (decommissioned/deleted)
"""

import os
import sys
import io

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database import get_store, gladkaya_store, test_store


def test_databases_exist_and_populated():
    assert os.path.exists("gladkaya.db"), "gladkaya.db must exist"
    assert not os.path.exists("forma.db"), "forma.db must NOT exist (decommissioned)"
    assert not os.path.exists("it_school.db"), "it_school.db must NOT exist (decommissioned)"

    g_clients = gladkaya_store.get_all_clients()
    print(f"Gladkaya clients count: {len(g_clients)}")
    assert len(g_clients) > 0, "Gladkaya must have clients"


def test_cross_tenant_isolation():
    test_phone = "79998887700"
    
    # 1. Ensure phone does not exist in Gladkaya
    c = gladkaya_store.get_client_by_phone(test_phone)
    if c:
        gladkaya_store.delete_client(c["id"])

    # 2. Add client ONLY to Test tenant
    t_client_id = test_store.add_client(
        name="Изолированный Тестовый Клиент",
        phone=test_phone,
        source="unit_test"
    )
    assert t_client_id is not None

    # 3. Verify it is ONLY found in test.db
    assert test_store.get_client_by_phone(test_phone) is not None, "Must be in Test"
    assert gladkaya_store.get_client_by_phone(test_phone) is None, "Must NOT be in Gladkaya"

    # 4. Clean up
    test_store.delete_client(t_client_id)
    assert test_store.get_client_by_phone(test_phone) is None
    print("Cross-tenant isolation test passed!")


if __name__ == "__main__":
    test_databases_exist_and_populated()
    test_cross_tenant_isolation()

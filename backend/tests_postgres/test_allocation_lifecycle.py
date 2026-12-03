"""Isolated real-PostgreSQL allocation lifecycle tests; never touch resqnet_db."""

import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

import main
from models import Allocation, Inventory, User, UserSession, Warehouse


@pytest.fixture
def lifecycle_setup(monkeypatch, session_test_headers):
    raw_url = os.getenv("RESQNET_PG_TEST_URL")
    if not raw_url:
        pytest.fail("RESQNET_PG_TEST_URL is required; no database changes made")

    url = make_url(raw_url)
    if not (
        url.drivername == "postgresql+psycopg"
        and url.host == "127.0.0.1"
        and url.port == 5432
        and url.database == "resqnet_test_concurrency"
        and not url.query
    ):
        pytest.fail("Unsafe test database URL; no database changes made")

    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5})
    warehouse_id = None
    user_ids = []
    incident_id = "TEST-LIFECYCLE-" + uuid4().hex

    try:
        with engine.connect() as connection:
            name, port, revision = connection.execute(
                text(
                    "SELECT current_database(), inet_server_port(), "
                    "(SELECT version_num FROM alembic_version)"
                )
            ).one()

        if (
            (name, port) != ("resqnet_test_concurrency", 5432)
            or revision not in ("b7a1c9e2064d", "c21f07e9a4bd")
        ):
            pytest.fail("Unexpected test database identity or migration")

        TestSession = sessionmaker(bind=engine, autoflush=False)
        monkeypatch.setattr(main, "SessionLocal", TestSession)
        monkeypatch.setattr(
            main,
            "fetch_gdacs",
            lambda: [{
                "id": incident_id,
                "location": "Synthetic test location",
                "severity": "Orange",
                "source": "TEST ONLY",
            }],
        )

        with TestSession.begin() as session:
            warehouse = Warehouse(
                name="Disposable Lifecycle Warehouse",
                state="Haryana",
                district="Faridabad",
                verified_by="Automated Test",
            )
            session.add(warehouse)
            session.flush()
            warehouse_id = warehouse.id
            session.add(Inventory(
                warehouse_id=warehouse_id,
                food=100,
                water=200,
                medicine=50,
            ))

        operator_headers, operator_id = session_test_headers(TestSession, "operator")
        user_ids.append(operator_id)
        admin_headers, admin_id = session_test_headers(TestSession, "admin")
        user_ids.append(admin_id)

        yield TestSession, warehouse_id, incident_id, {
            "operator": operator_headers,
            "admin": admin_headers,
        }, operator_id, admin_id
    finally:
        # Remove exactly the disposable test records, even after assertions fail.
        try:
            with sessionmaker(bind=engine).begin() as session:
                if warehouse_id is not None:
                    session.query(Allocation).filter(
                        Allocation.warehouse_id == warehouse_id,
                        Allocation.incident_id == incident_id,
                    ).delete(synchronize_session=False)
                    session.query(Inventory).filter(
                        Inventory.warehouse_id == warehouse_id
                    ).delete(synchronize_session=False)
                    session.query(Warehouse).filter(
                        Warehouse.id == warehouse_id
                    ).delete(synchronize_session=False)

                if user_ids:
                    session.query(UserSession).filter(
                        UserSession.user_id.in_(user_ids)
                    ).delete(synchronize_session=False)
                    session.query(User).filter(
                        User.id.in_(user_ids)
                    ).delete(synchronize_session=False)
        finally:
            engine.dispose()


def _payload(incident_id, warehouse_id):
    return {
        "incident_id": incident_id,
        "warehouse_id": warehouse_id,
        "food": 30,
        "water": 45,
        "medicine": 5,
        "client_request_id": str(uuid4()),
    }


def test_operator_preview_admin_approval_and_audit(lifecycle_setup):
    TestSession, warehouse_id, incident_id, headers, operator_id, admin_id = lifecycle_setup
    payload = _payload(incident_id, warehouse_id)

    with TestClient(main.app, headers=headers["operator"]) as operator:
        first = operator.post("/allocation/preview", json=payload)
        assert first.status_code == 200, first.text
        allocation_id = first.json()["allocation_id"]
        assert first.json()["replayed"] is False

        retry = operator.post("/allocation/preview", json=payload)
        assert retry.status_code == 200, retry.text
        assert retry.json()["allocation_id"] == allocation_id
        assert retry.json()["replayed"] is True

        assert operator.get("/allocations/pending").status_code == 403
        assert operator.post(f"/allocation/{allocation_id}/approve").status_code == 403

    with TestSession() as session:
        inventory = session.get(Inventory, warehouse_id)
        assert (inventory.food, inventory.water, inventory.medicine) == (100, 200, 50)
        record = session.get(Allocation, allocation_id)
        assert record.status == "PENDING"
        assert record.submitted_by == operator_id
        assert session.query(Allocation).filter(
            Allocation.incident_id == incident_id
        ).count() == 1

    with TestClient(main.app, headers=headers["admin"]) as admin:
        pending = admin.get("/allocations/pending")
        assert pending.status_code == 200, pending.text
        assert any(
            item["allocation_id"] == allocation_id
            for item in pending.json()["allocations"]
        )

        approve = admin.post(f"/allocation/{allocation_id}/approve")
        assert approve.status_code == 200, approve.text
        assert approve.json()["deducted_stock"] == {
            "food": 30, "water": 45, "medicine": 5,
        }

        duplicate = admin.post(f"/allocation/{allocation_id}/approve")
        assert duplicate.status_code == 409

        history = admin.get("/allocations/history")
        assert history.status_code == 200, history.text
        row = next(
            item for item in history.json()["allocations"]
            if item["allocation_id"] == allocation_id
        )
        assert row["status"] == "APPROVED"
        assert row["submitted_by"] == operator_id
        assert row["decided_by"] == admin_id
        assert row["decided_at"] is not None

    with TestSession() as session:
        inventory = session.get(Inventory, warehouse_id)
        assert (inventory.food, inventory.water, inventory.medicine) == (70, 155, 45)
        record = session.get(Allocation, allocation_id)
        assert record.status == "APPROVED"
        assert record.decided_by == admin_id


def test_admin_rejection_keeps_inventory_unchanged(lifecycle_setup):
    TestSession, warehouse_id, incident_id, headers, operator_id, admin_id = lifecycle_setup

    with TestClient(main.app, headers=headers["operator"]) as operator:
        preview = operator.post(
            "/allocation/preview", json=_payload(incident_id, warehouse_id)
        )
        assert preview.status_code == 200, preview.text
        allocation_id = preview.json()["allocation_id"]

    with TestClient(main.app, headers=headers["admin"]) as admin:
        rejected = admin.post(
            f"/allocation/{allocation_id}/reject",
            json={"reason": "Synthetic test request; no real dispatch"},
        )
        assert rejected.status_code == 200, rejected.text
        assert rejected.json()["status"] == "REJECTED"
        assert admin.post(f"/allocation/{allocation_id}/approve").status_code == 409

    with TestSession() as session:
        inventory = session.get(Inventory, warehouse_id)
        assert (inventory.food, inventory.water, inventory.medicine) == (100, 200, 50)
        record = session.get(Allocation, allocation_id)
        assert record.status == "REJECTED"
        assert record.decided_by == admin_id
        assert record.rejection_reason == "Synthetic test request; no real dispatch"

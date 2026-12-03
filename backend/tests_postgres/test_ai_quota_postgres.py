"""Isolated PostgreSQL tests for persistent, concurrent AI request quotas."""

import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from sqlalchemy import create_engine, delete, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from ai_quota_service import AI_LIMIT, AI_WINDOW, acquire_ai_slot
from models import AiAnalysisQuota, User


@pytest.fixture
def quota_account():
    raw_url = os.getenv("RESQNET_PG_TEST_URL")
    if not raw_url:
        pytest.fail("Isolated PostgreSQL test URL not configured")
    url = make_url(raw_url)
    if not (
        url.drivername == "postgresql+psycopg"
        and url.host == "127.0.0.1"
        and url.port == 5432
        and url.database == "resqnet_test_concurrency"
        and not url.query
    ):
        pytest.fail("Unsafe test database URL")
    engine = create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5})
    TestSession = sessionmaker(bind=engine)
    user_id = None
    try:
        with engine.connect() as conn:
            # The client connects through 127.0.0.1, but a Docker-hosted
            # PostgreSQL server can report a bridge-network interface address.
            # Validate the configured URL above and the actual database identity.
            identity = conn.execute(text(
                "SELECT current_database(), inet_server_port()"
            )).one()
            revision = conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
            table_exists = conn.execute(text(
                "SELECT to_regclass('public.ai_analysis_quotas')"
            )).scalar_one()
            if (
                tuple(identity) != ("resqnet_test_concurrency", 5432)
                or revision not in ("b7a1c9e2064d", "c21f07e9a4bd")
                or table_exists is None
            ):
                pytest.fail("Unexpected isolated database state")
        with TestSession.begin() as db:
            user = User(
                username="aiquota_" + uuid.uuid4().hex[:22],
                password_hash="not-used-in-test", role="operator", is_active=True,
            )
            db.add(user)
            db.flush()
            user_id = user.id
        yield TestSession, user_id
    finally:
        if user_id is not None:
            with TestSession.begin() as db:
                # Removes the quota row automatically through ON DELETE CASCADE.
                db.execute(delete(User).where(User.id == user_id))
        engine.dispose()


def test_five_allowed_then_rejected_and_resets(quota_account):
    TestSession, user_id = quota_account
    with TestSession.begin() as db:
        for _ in range(AI_LIMIT):
            assert acquire_ai_slot(db, user_id) == 0
        remaining = acquire_ai_slot(db, user_id)
    assert 1 <= remaining <= int(AI_WINDOW.total_seconds())

    with TestSession.begin() as db:
        quota = db.get(AiAnalysisQuota, user_id)
        assert quota.request_count == AI_LIMIT
        quota.window_started_at -= AI_WINDOW + timedelta(seconds=1)

    with TestSession.begin() as db:
        assert acquire_ai_slot(db, user_id) == 0
    with TestSession() as db:
        assert db.get(AiAnalysisQuota, user_id).request_count == 1


def test_concurrent_requests_cannot_exceed_quota(quota_account):
    TestSession, user_id = quota_account

    def hit_quota(_):
        with TestSession.begin() as db:
            return acquire_ai_slot(db, user_id)

    with ThreadPoolExecutor(max_workers=12) as executor:
        results = list(executor.map(hit_quota, range(20)))

    assert results.count(0) == AI_LIMIT
    assert sum(result > 0 for result in results) == 20 - AI_LIMIT
    with TestSession() as db:
        assert db.get(AiAnalysisQuota, user_id).request_count == AI_LIMIT

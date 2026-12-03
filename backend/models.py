from datetime import datetime

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship

from database import Base


class Warehouse(Base):
    __tablename__ = "warehouses"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(Text, nullable=False)
    state = Column(Text, nullable=False)
    district = Column(Text, nullable=False)
    latitude = Column(Float)
    longitude = Column(Float)
    verified_by = Column(Text, nullable=False)

    inventory = relationship(
        "Inventory",
        back_populates="warehouse",
        uselist=False,
    )


class Inventory(Base):
    __tablename__ = "inventory"

    warehouse_id = Column(
        Integer,
        ForeignKey("warehouses.id"),
        primary_key=True,
    )
    food = Column(Integer, nullable=False, default=0)
    water = Column(Integer, nullable=False, default=0)
    medicine = Column(Integer, nullable=False, default=0)

    warehouse = relationship(
        "Warehouse",
        back_populates="inventory",
    )


class Allocation(Base):
    __tablename__ = "allocations"

    id = Column(Text, primary_key=True)
    incident_id = Column(Text, nullable=False)
    warehouse_id = Column(Integer, nullable=False)
    requirements = Column(Text, nullable=False)
    status = Column(Text, nullable=False)
    created_at = Column(
        DateTime,
        server_default=func.current_timestamp(),
    )

    # Nullable for allocations created before audit tracking.
    submitted_by = Column(
        Integer,
        ForeignKey(
            "users.id",
            name="fk_allocations_submitted_by_users",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    decided_by = Column(
        Integer,
        ForeignKey(
            "users.id",
            name="fk_allocations_decided_by_users",
            ondelete="RESTRICT",
        ),
        nullable=True,
    )

    decided_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

    rejection_reason = Column(
        String(500),
        nullable=True,
    )


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(80), unique=True, nullable=False, index=True)
    password_hash = Column(Text, nullable=False)
    role = Column(String(16), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )

    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    token_hash = Column(
        String(64),
        unique=True,
        nullable=False,
        index=True,
    )

    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    expires_at = Column(
        DateTime(timezone=True),
        nullable=False,
        index=True,
    )

    revoked_at = Column(
        DateTime(timezone=True),
        nullable=True,
    )

class LoginRateLimit(Base):
    __tablename__ = "login_rate_limits"

    # SHA-256 HMAC fingerprint of the rate-limit identity.
    # No plaintext username or IP address is stored here.
    key_hash = Column(
        String(64),
        primary_key=True,
    )

    failed_attempts = Column(
        Integer,
        nullable=False,
        default=0,
    )

    window_started_at = Column(
        DateTime(timezone=True),
        nullable=False,
    )

    blocked_until = Column(
        DateTime(timezone=True),
        nullable=True,
    )


class AiAnalysisQuota(Base):
    """Per-account, fixed-window quota for paid AI analysis requests."""

    __tablename__ = "ai_analysis_quotas"

    user_id = Column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    request_count = Column(Integer, nullable=False)
    window_started_at = Column(DateTime(timezone=True), nullable=False)


class GdacsVerifiedSnapshot(Base):
    """Single latest India GDACS snapshot; never an operational live feed."""

    __tablename__ = "gdacs_verified_snapshots"

    snapshot_key = Column(String(16), primary_key=True)
    verified_at = Column(DateTime(timezone=True), nullable=False)
    incidents = Column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
    )

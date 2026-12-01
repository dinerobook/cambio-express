"""Staff — Models.

Platform staff are people who work for the superadmin. A staff login
is a ``tenancy_user`` row with ``role = "staff"`` and no store; what it
may do comes from its ``StaffRole`` (``tenancy_user.staff_role_id``).

``StaffRole`` is a name the superadmin (or a staff user allowed to)
makes, and ``StaffRoleGrant`` is one ``(area, action)`` it allows.
Only grants are stored: an area with no row is refused. The areas
are ``STAFF_AREAS`` in ``Services/areas.py``.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from api.Core.Clock import utc_now
from api.Core.Database import Base


class StaffRole(Base):
    __tablename__ = "platform_staff_role"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60), nullable=False, unique=True)
    # Who made it (a user id, the superadmin's or a staff user's).
    # Not a foreign key: ``tenancy_user`` already points here, and a
    # key back would close a cycle SQLite cannot order. NULL = made
    # before anyone was recorded, which counts as the superadmin's.
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now)

    grants: Mapped[list["StaffRoleGrant"]] = relationship(
        back_populates="role", cascade="all, delete-orphan",
    )


class StaffRoleGrant(Base):
    __tablename__ = "platform_staff_role_grant"
    __table_args__ = (UniqueConstraint("role_id", "area", "action"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    role_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("platform_staff_role.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    area: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(10), nullable=False)

    role: Mapped[StaffRole] = relationship(back_populates="grants")


__all__ = ["StaffRole", "StaffRoleGrant"]

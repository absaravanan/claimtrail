"""
Legacy RBAC compatibility types.

Workspace-scoped RBAC has been removed from the product, but a small shim keeps
older modules importable while the remaining call sites are migrated to the
simple `users.is_admin` model.
"""
import enum

from sqlalchemy import Column, String, TIMESTAMP, PrimaryKeyConstraint
from sqlalchemy.dialects.postgresql import ENUM

from cruds.db import Base


class WorkspaceMemberRole(str, enum.Enum):
    owner = "owner"
    org_admin = "org_admin"
    workspace_admin = "workspace_admin"
    developer = "developer"
    operator = "operator"
    end_user = "end_user"


workspace_member_role_pg = ENUM(
    WorkspaceMemberRole,
    name="workspace_member_role",
    create_type=False,
)


class RolePermission(Base):
    __tablename__ = "role_permissions"

    role = Column(workspace_member_role_pg, nullable=False)
    resource = Column(String, nullable=False)
    action = Column(String, nullable=False)
    created_at = Column(TIMESTAMP, nullable=True)
    updated_at = Column(TIMESTAMP, nullable=True)

    __table_args__ = (
        PrimaryKeyConstraint("role", "resource", "action"),
    )


def all_permission_keys() -> list[str]:
    return []

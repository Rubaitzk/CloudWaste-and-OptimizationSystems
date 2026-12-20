"""Role capability checks shared by the dashboard and tests."""
from __future__ import annotations

ROLES = ("viewer", "analyst", "admin", "billing")
PERMISSIONS = {
    "viewer": {"view", "alerts"},
    "analyst": {"view", "alerts", "whatif", "export"},
    "admin": {"view", "alerts", "whatif", "export", "billing", "manage"},   # manage = users, keys, plan, delete
    "billing": {"view", "alerts", "billing"},
}


def can(role: str | None, action: str) -> bool:
    return bool(role and action in PERMISSIONS.get(role, set()))

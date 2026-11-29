"""Regression tests for role and MFA boundaries of phases 12–14."""
import pytest
from fastapi import HTTPException
from app.permissions import require_permission

@pytest.mark.parametrize("permission", [
    "security:read", "security:write", "security:admin",
    "ops:read", "ops:write", "commerce:read", "commerce:write",
    "commerce:admin",
])
@pytest.mark.parametrize("role", ["artist", "agent", "unknown"])
def test_unprivileged_roles_denied(permission, role):
    with pytest.raises(HTTPException) as exc:
        require_permission(permission)({"role": role, "mfa_enabled": True})
    assert exc.value.status_code == 403

@pytest.mark.parametrize("permission", [
    "security:read", "security:admin", "ops:write", "commerce:admin",
])
def test_admin_without_mfa_denied(permission):
    with pytest.raises(HTTPException) as exc:
        require_permission(permission)({"role": "admin", "mfa_enabled": False})
    assert exc.value.status_code == 403

@pytest.mark.parametrize("permission", [
    "security:write", "security:admin", "ops:write",
    "commerce:write", "commerce:admin",
])
def test_auditor_cannot_mutate(permission):
    with pytest.raises(HTTPException) as exc:
        require_permission(permission)({"role": "auditor", "mfa_enabled": True})
    assert exc.value.status_code == 403

@pytest.mark.parametrize("permission", ["security:admin", "commerce:admin"])
def test_manager_cannot_administer(permission):
    with pytest.raises(HTTPException) as exc:
        require_permission(permission)({"role": "manager", "mfa_enabled": True})
    assert exc.value.status_code == 403

@pytest.mark.parametrize("role", ["admin", "manager", "auditor"])
@pytest.mark.parametrize("permission", ["security:read", "ops:read", "commerce:read"])
def test_authorized_read(role, permission):
    identity = {"role": role, "mfa_enabled": True}
    assert require_permission(permission)(identity) is identity

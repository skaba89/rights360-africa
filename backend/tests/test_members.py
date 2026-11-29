"""Unit tests for app.members — MemberUpdate model.

MemberUpdate gates the PATCH member endpoint: role is constrained to the
three tenant roles, and active uses StrictBool to reject truthy/coercible
values ('true', 1, None) that a lenient bool would silently accept.
"""
import pytest
from pydantic import ValidationError

from app.members import MemberUpdate


class TestMemberUpdateRole:
    @pytest.mark.parametrize("role", ["manager", "auditor", "artist"])
    def test_accepts_valid_roles(self, role):
        m = MemberUpdate(role=role, active=True)
        assert m.role == role

    @pytest.mark.parametrize("bad", ["admin", "owner", "operator", "user", "", "MANAGER", "superuser"])
    def test_rejects_invalid_role(self, bad):
        with pytest.raises(ValidationError):
            MemberUpdate(role=bad, active=True)

    def test_role_is_required(self):
        with pytest.raises(ValidationError):
            MemberUpdate(active=True)


class TestMemberUpdateActive:
    def test_accepts_real_booleans(self):
        assert MemberUpdate(role="manager", active=True).active is True
        assert MemberUpdate(role="manager", active=False).active is False

    @pytest.mark.parametrize("bad", ["true", "false", 1, 0, None, "yes", "1"])
    def test_strict_bool_rejects_coercible(self, bad):
        # StrictBool forbids str/int/None even though Python bool() would accept them
        with pytest.raises(ValidationError):
            MemberUpdate(role="manager", active=bad)

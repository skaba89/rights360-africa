"""Unit tests for app.member_invitations — MemberInvitationCreate model.

MemberInvitationCreate extends InvitationCreate and adds the member role
(Literal["manager","auditor","artist"]). Verifies inheritance of the email
validation + the role constraint that gates the members:write invite endpoint.
"""
import pytest
from pydantic import ValidationError

from app.member_invitations import MemberInvitationCreate


class TestMemberInvitationCreate:
    @pytest.mark.parametrize("role", ["manager", "auditor", "artist"])
    def test_accepts_valid_roles(self, role):
        m = MemberInvitationCreate(email="member@example.org", role=role)
        assert m.role == role

    @pytest.mark.parametrize("bad", ["admin", "owner", "user", "MANAGER", "", "superuser"])
    def test_rejects_invalid_role(self, bad):
        with pytest.raises(ValidationError):
            MemberInvitationCreate(email="member@example.org", role=bad)

    def test_role_is_required(self):
        with pytest.raises(ValidationError):
            MemberInvitationCreate(email="member@example.org")

    def test_inherits_email_validation(self):
        # the parent InvitationCreate email regex still applies
        with pytest.raises(ValidationError):
            MemberInvitationCreate(email="not-an-email", role="manager")

    def test_inherits_email_max_length(self):
        with pytest.raises(ValidationError):
            MemberInvitationCreate(email="a" * 255 + "@x.co", role="manager")

    def test_valid_email_and_role(self):
        m = MemberInvitationCreate(email="x@y.org", role="auditor")
        assert m.email == "x@y.org"
        assert m.role == "auditor"

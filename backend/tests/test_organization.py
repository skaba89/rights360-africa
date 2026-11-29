"""Unit tests for the organization module (MODULES catalog + ModuleUpdate model).

No database required. Runs in the api job.
"""
import pytest
from pydantic import ValidationError
from app.organization import MODULES, ModuleUpdate


def test_modules_catalog_is_complete_and_frozen():
    expected = {"artists", "works", "licenses", "royalties", "finance",
                "field_control", "media", "analytics", "legal", "documents"}
    assert MODULES == expected
    # frozenset is immutable — a security invariant for the catalog.
    assert isinstance(MODULES, frozenset)
    with pytest.raises(AttributeError):
        MODULES.add("rogue_module")


def test_module_update_accepts_strict_bool():
    assert ModuleUpdate(enabled=True).enabled is True
    assert ModuleUpdate(enabled=False).enabled is False


def test_module_update_rejects_non_bool():
    # StrictBool rejects strings/ints that look boolean.
    with pytest.raises(ValidationError):
        ModuleUpdate(enabled="true")
    with pytest.raises(ValidationError):
        ModuleUpdate(enabled=1)
    with pytest.raises(ValidationError):
        ModuleUpdate(enabled=None)

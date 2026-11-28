"""Unit tests for the PHASE 14 commerce module (no database required).

Run by the ``api`` CI job. Covers Pydantic validation (plan, subscription,
contract payloads) and auth-gating. The behavioral flow (plans, subscription,
quotas, demo, contracts, export) is exercised against a real database by
``commerce_integration.py``.
"""
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.commerce import PlanData, SubscriptionData, ContractData


def test_plan_validation():
    p = PlanData(name="Pro", tier="pro", price_minor=50000, currency="XOF",
                 billing_cycle="monthly", module_set={"field": True, "media": True},
                 max_users=25, max_works=10000, storage_gb=20)
    assert p.tier == "pro"
    with pytest.raises(ValueError):
        PlanData(name="", tier="pro", module_set={})
    with pytest.raises(ValueError):
        PlanData(name="x", tier="unknown", module_set={})


def test_subscription_validation():
    s = SubscriptionData(plan_id=uuid4(), status="trialing")
    assert s.status == "trialing"
    with pytest.raises(ValueError):
        SubscriptionData(plan_id=uuid4(), status="expired")


def test_contract_validation():
    c = ContractData(contract_type="cgu", version="2026.1")
    assert c.contract_type == "cgu"
    with pytest.raises(ValueError):
        ContractData(contract_type="nda", version="1.0")
    with pytest.raises(ValueError):
        ContractData(contract_type="cgu", version="")


def test_commerce_routes_require_auth():
    for path in ("/api/v1/commerce/plans", "/api/v1/commerce/subscriptions",
                 "/api/v1/commerce/quotas", "/api/v1/commerce/contracts", "/api/v1/commerce/export"):
        assert TestClient(app).get(path).status_code == 401, path
    assert TestClient(app).post("/api/v1/commerce/demo").status_code == 401

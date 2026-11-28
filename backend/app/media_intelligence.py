"""PHASE 8 — Media intelligence et IA router (`/api/v1/media/intelligence`).

Intelligence layer on top of the existing media flow (0024 media_observations +
media_reviews + 0025 acoustic_references): authorized radio/TV/streaming
sources, human validation queue, anomalies/doublons ledger, revenue forecasts
(never auto-billed), legal test corpus + precision/recall metrics, and an
institutional AI assistant stub. The confidence-score + identification-status
hooks live in media.py (candidates endpoint); this router exposes the
configuration + analytics surfaces.

RBAC: media:read / media:write / media:review (existing) + media:sources /
media:forecast / media:corpus (new: admin + manager). **"Jamais de facturation
automatique sur reconnaissance non vérifiée"** — the ``media_auto_billing_enabled``
platform flag is seeded false; forecasts are informational only until a human
review confirms the identification.
"""
import json as _json
from typing import Literal
from uuid import UUID, uuid4
from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from app.billing import serialize
from app.exploitation import audit, conflict
from app.permissions import require_permission
from app.tenant import tenant_transaction

router = APIRouter(prefix="/api/v1/media/intelligence", tags=["media-intelligence"])


# ── Pydantic payloads ────────────────────────────────────────────────────────
class SourceData(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str
    kind: Literal["radio", "tv", "streaming"]
    access_type: Literal["official", "scraped", "partner"] = "official"
    jurisdiction: str | None = None
    active: bool = True

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        if not v or len(v) > 120:
            raise ValueError("name must be 1-120 chars")
        return v


class AnomalyData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    observation_id: UUID | None = None
    kind: Literal["duplicate", "anomaly", "missing", "mismatch"]
    detail: str = ""

    @field_validator("detail")
    @classmethod
    def _detail(cls, v):
        if len(v) > 500:
            raise ValueError("detail too long")
        return v


class ForecastData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    work_id: UUID | None = None
    source_id: UUID | None = None
    period: date
    forecast_amount: float
    confidence: float
    model_version: str

    @field_validator("forecast_amount", "confidence")
    @classmethod
    def _vals(cls, v, info):
        if info.field_name == "confidence" and not (0.0 <= v <= 1.0):
            raise ValueError("confidence must be 0.0-1.0")
        if info.field_name == "forecast_amount" and v < 0:
            raise ValueError("forecast_amount must be >= 0")
        return v

    @field_validator("model_version")
    @classmethod
    def _mv(cls, v):
        if not v or len(v) > 40:
            raise ValueError("model_version must be 1-40 chars")
        return v


class CorpusData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: str
    observation_payload: dict
    expected_work_id: UUID | None = None

    @field_validator("label")
    @classmethod
    def _label(cls, v):
        if not v or len(v) > 120:
            raise ValueError("label must be 1-120 chars")
        return v


class MetricsData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model_version: str
    precision: float
    recall: float
    false_positives: int = 0
    latency_ms: int
    cost: float = 0.0

    @field_validator("precision", "recall")
    @classmethod
    def _pr(cls, v):
        if not (0.0 <= v <= 1.0):
            raise ValueError("must be 0.0-1.0")
        return v

    @field_validator("latency_ms")
    @classmethod
    def _lat(cls, v):
        if v < 0:
            raise ValueError("latency_ms must be >= 0")
        return v


class AssistantQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str

    @field_validator("question")
    @classmethod
    def _q(cls, v):
        if not v or len(v) > 500:
            raise ValueError("question must be 1-500 chars")
        return v


# ── Sources (radio/tv/streaming autorisées) ─────────────────────────────────
@router.get("/sources")
def list_sources(response: Response, active: bool | None = Query(None),
                 identity=Depends(require_permission("media:sources"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, name, kind, access_type, jurisdiction, active, created_at
            FROM media_sources WHERE organization_id=:org
            AND (:a IS NULL OR active=:a) ORDER BY created_at DESC"""),
            {"org": identity["organization_id"], "a": active}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/sources", status_code=201)
def add_source(payload: SourceData, response: Response,
               identity=Depends(require_permission("media:sources"))):
    sid = uuid4()
    try:
        with tenant_transaction(identity["organization_id"]) as conn:
            row = conn.execute(text("""INSERT INTO media_sources(id,organization_id,name,kind,access_type,jurisdiction,active,created_by)
                VALUES(:id,:org,:name,:kind,:access,:jur,:active,:actor)
                ON CONFLICT (organization_id, name) DO UPDATE SET
                  kind=EXCLUDED.kind, access_type=EXCLUDED.access_type, jurisdiction=EXCLUDED.jurisdiction, active=EXCLUDED.active
                RETURNING id,name,kind,access_type,active"""),
                {"id": sid, "org": identity["organization_id"], "name": payload.name, "kind": payload.kind,
                 "access": payload.access_type, "jur": payload.jurisdiction, "active": payload.active,
                 "actor": identity["account_id"]}).mappings().one()
            audit(conn, identity, "media.source.added", sid)
    except IntegrityError as exc:
        conflict(exc)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Validation queue (pending observations, prioritized) ────────────────────
@router.get("/queue")
def validation_queue(response: Response, limit: int = Query(50, ge=1, le=200),
                     identity=Depends(require_permission("media:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT o.id, o.external_reference, o.reported_title, o.reported_artist,
            o.aired_at, o.identification_status, o.confidence_score,
            (SELECT max(r.reviewed_at) FROM media_reviews r WHERE r.observation_id=o.id) AS last_reviewed_at
            FROM media_observations o
            WHERE o.identification_status IN ('pending','identified','ambiguous')
            AND NOT EXISTS (SELECT 1 FROM media_reviews r WHERE r.observation_id=o.id AND r.organization_id=o.organization_id)
            ORDER BY o.confidence_score ASC NULLS FIRST, o.aired_at DESC LIMIT :limit"""),
            {"limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


# ── Anomalies / doublons ────────────────────────────────────────────────────
@router.get("/anomalies")
def list_anomalies(response: Response, resolved: bool | None = Query(None),
                   limit: int = Query(50, ge=1, le=200),
                   identity=Depends(require_permission("media:read"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, observation_id, kind, detail, detected_at, resolved, resolved_at
            FROM media_anomalies WHERE organization_id=:org
            AND (:r IS NULL OR resolved=:r) ORDER BY detected_at DESC LIMIT :limit"""),
            {"org": identity["organization_id"], "r": resolved, "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/anomalies", status_code=201)
def report_anomaly(payload: AnomalyData, response: Response,
                   identity=Depends(require_permission("media:write"))):
    aid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO media_anomalies(id,organization_id,observation_id,kind,detail)
            VALUES(:id,:org,:obs,:kind,:detail) RETURNING id,kind,detected_at"""),
            {"id": aid, "org": identity["organization_id"], "obs": payload.observation_id,
             "kind": payload.kind, "detail": payload.detail}).mappings().one()
        audit(conn, identity, "media.anomaly.reported", aid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.post("/anomalies/{aid}/resolve", status_code=201)
def resolve_anomaly(aid: UUID, response: Response, identity=Depends(require_permission("media:review"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""UPDATE media_anomalies SET resolved=true, resolved_by=:actor, resolved_at=now()
            WHERE id=:aid AND organization_id=:org AND resolved=false RETURNING id,resolved_at"""),
            {"aid": aid, "org": identity["organization_id"], "actor": identity["account_id"]}).mappings().one_or_none()
        if row is None:
            raise HTTPException(404, "Anomaly not found or already resolved")
        audit(conn, identity, "media.anomaly.resolved", aid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Revenue forecasts (informational only — never auto-billed) ──────────────
@router.get("/forecasts")
def list_forecasts(response: Response, work_id: UUID | None = Query(None),
                   limit: int = Query(50, ge=1, le=200),
                   identity=Depends(require_permission("media:forecast"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, work_id, source_id, period, forecast_amount, confidence, model_version, generated_at
            FROM media_revenue_forecasts WHERE organization_id=:org
            AND (:w IS NULL OR work_id=:w) ORDER BY period DESC LIMIT :limit"""),
            {"org": identity["organization_id"], "w": work_id, "limit": limit}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/forecasts", status_code=201)
def add_forecast(payload: ForecastData, response: Response,
                 identity=Depends(require_permission("media:forecast"))):
    fid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        auto = conn.execute(text("SELECT public.platform_setting_bool('media_auto_billing_enabled')")).scalar_one()
        if auto:
            raise HTTPException(409, "Auto-billing is enabled — forecasts cannot be recorded without review")
        row = conn.execute(text("""INSERT INTO media_revenue_forecasts(id,organization_id,work_id,source_id,period,forecast_amount,confidence,model_version,generated_by)
            VALUES(:id,:org,:work,:src,:period,:amount,:conf,:mv,:actor) RETURNING id,period,forecast_amount,confidence,model_version"""),
            {"id": fid, "org": identity["organization_id"], "work": payload.work_id, "src": payload.source_id,
             "period": payload.period, "amount": payload.forecast_amount, "conf": payload.confidence,
             "mv": payload.model_version, "actor": identity["account_id"]}).mappings().one()
        audit(conn, identity, "media.forecast.recorded", fid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Legal test corpus + model metrics ───────────────────────────────────────
@router.get("/corpus")
def list_corpus(response: Response, identity=Depends(require_permission("media:corpus"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, label, observation_payload, expected_work_id, created_at
            FROM media_corpus WHERE organization_id=:org ORDER BY created_at DESC"""),
            {"org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/corpus", status_code=201)
def add_corpus(payload: CorpusData, response: Response,
               identity=Depends(require_permission("media:corpus"))):
    cid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO media_corpus(id,organization_id,label,observation_payload,expected_work_id,created_by)
            VALUES(:id,:org,:label,CAST(:payload AS json),:expected,:actor) RETURNING id,label,created_at"""),
            {"id": cid, "org": identity["organization_id"], "label": payload.label,
             "payload": _json.dumps(payload.observation_payload), "expected": payload.expected_work_id,
             "actor": identity["account_id"]}).mappings().one()
        audit(conn, identity, "media.corpus.added", cid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


@router.get("/metrics")
def list_metrics(response: Response, identity=Depends(require_permission("media:corpus"))):
    with tenant_transaction(identity["organization_id"]) as conn:
        rows = conn.execute(text("""SELECT id, model_version, precision, recall, false_positives, latency_ms, cost, measured_at
            FROM media_metrics WHERE organization_id=:org ORDER BY measured_at DESC LIMIT 50"""),
            {"org": identity["organization_id"]}).mappings().all()
    response.headers["Cache-Control"] = "no-store"
    return [serialize(r) for r in rows]


@router.post("/metrics", status_code=201)
def add_metrics(payload: MetricsData, response: Response,
                identity=Depends(require_permission("media:corpus"))):
    mid = uuid4()
    with tenant_transaction(identity["organization_id"]) as conn:
        row = conn.execute(text("""INSERT INTO media_metrics(id,organization_id,model_version,precision,recall,false_positives,latency_ms,cost)
            VALUES(:id,:org,:mv,:p,:r,:fp,:lat,:cost) RETURNING id,model_version,precision,recall,measured_at"""),
            {"id": mid, "org": identity["organization_id"], "mv": payload.model_version,
             "p": payload.precision, "r": payload.recall, "fp": payload.false_positives,
             "lat": payload.latency_ms, "cost": payload.cost}).mappings().one()
        audit(conn, identity, "media.metrics.recorded", mid)
    response.headers["Cache-Control"] = "no-store"
    return dict(row)


# ── Institutional AI assistant (stub — guidance, no autonomous action) ──────
@router.post("/assistant")
def assistant(payload: AssistantQuery, response: Response,
              identity=Depends(require_permission("media:read"))):
    q = payload.question.lower()
    if any(k in q for k in ("facture", "bill", "paiement", "payment")):
        guidance = ("Aucune facturation n'est déclenchée automatiquement sur reconnaissance. "
                    "Une observation doit passer par la file de validation humaine (review) "
                    "avant toute imputation. Le flag media_auto_billing_enabled est à false.")
    elif any(k in q for k in ("source", "radio", "tv")):
        guidance = ("Enregistrez les sources radio/TV/streaming via POST /media/intelligence/sources "
                    "avec access_type='official' ou 'partner'. Les sources 'scraped' sont à valider juridiquement.")
    elif any(k in q for k in ("précision", "precision", "rappel", "recall", "corpus")):
        guidance = ("Le corpus de test légal (POST /corpus) permet de mesurer précision/rappel/latence/coût "
                    "via POST /metrics. Visez precision>=0.90 avant d'élargir le déploiement.")
    elif any(k in q for k in ("anomalie", "doublon", "duplicate")):
        guidance = ("Signalez les doublons/anomalies via POST /anomalies. La file /queue priorise les "
                    "observations 'pending'/'ambiguous' à faible confidence.")
    else:
        guidance = ("Assistant institutionnel (stub) : posez une question sur la facturation, les sources, "
                    "le corpus/métriques ou les anomalies. Aucune action autonome n'est prise.")
    response.headers["Cache-Control"] = "no-store"
    return {"question": payload.question, "guidance": guidance, "autonomous_action": False}

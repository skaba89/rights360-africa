"""Unit tests for the documents module (DocumentData validation + subject_allowed).

No database required. Covers the GED upload gate: one subject maximum per
document, category validation, + the subject_allowed access-control helper.
Runs in the api job.
"""
from uuid import uuid4
import pytest
from pydantic import ValidationError
from app.documents import DocumentData, SUBJECTS, subject_allowed, MAX_BYTES


def test_document_data_accepts_no_subject():
    d = DocumentData(title="Contrat cadre", category="contract")
    assert d.title == "Contrat cadre"
    assert d.artist_id is None and d.license_id is None


def test_document_data_accepts_single_subject():
    aid = uuid4()
    d = DocumentData(title="Justificatif artiste", category="supporting", artist_id=aid)
    assert d.artist_id == aid


def test_document_data_rejects_multiple_subjects():
    aid, wid = uuid4(), uuid4()
    with pytest.raises(ValidationError):
        DocumentData(title="Multi", category="other", artist_id=aid, work_id=wid)


def test_document_data_rejects_invalid_category():
    with pytest.raises(ValidationError):
        DocumentData(title="X", category="unknown_category")


def test_document_data_rejects_empty_title():
    with pytest.raises(ValidationError):
        DocumentData(title="", category="contract")


def test_subject_allowed_when_no_subject_set():
    # No subject columns set -> always allowed regardless of modules.
    row = {"artist_id": None, "work_id": None, "operator_id": None, "license_id": None}
    assert subject_allowed(row, set()) is True
    assert subject_allowed(row, {"artists", "works"}) is True


def test_subject_allowed_when_module_granted():
    aid = uuid4()
    row = {"artist_id": aid, "work_id": None, "operator_id": None, "license_id": None}
    assert subject_allowed(row, {"artists"}) is True


def test_subject_allowed_blocks_when_module_not_granted():
    aid = uuid4()
    row = {"artist_id": aid, "work_id": None, "operator_id": None, "license_id": None}
    # The artist subject requires the "artists" module; an empty module set blocks it.
    assert subject_allowed(row, set()) is False
    assert subject_allowed(row, {"works"}) is False  # wrong module


def test_subject_allowed_operator_requires_licenses_module():
    oid = uuid4()
    row = {"artist_id": None, "work_id": None, "operator_id": oid, "license_id": None}
    assert subject_allowed(row, {"licenses"}) is True
    assert subject_allowed(row, {"artists"}) is False


def test_subjects_mapping_covers_four_subjects():
    assert set(SUBJECTS.keys()) == {"artist_id", "work_id", "operator_id", "license_id"}


def test_max_bytes_is_2mb():
    assert MAX_BYTES == 2097152

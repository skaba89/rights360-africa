"""Unit tests for app.notifications — Pydantic model validation (no DB).

Covers NotificationCreate (kind enum + title length + extra-forbid +
whitespace strip) and PreferencesData (language/theme enums + extra-forbid)
that gate the notification list/create + preferences endpoints.
"""
from uuid import uuid4
import pytest
from pydantic import ValidationError

from app.notifications import NotificationCreate, PreferencesData


class TestNotificationCreate:
    def test_accepts_minimal_valid(self):
        uid = uuid4()
        m = NotificationCreate(account_id=uid, title="Licence expirée")
        assert m.account_id == uid
        assert m.kind == "info"  # default
        assert m.body == ""      # default

    @pytest.mark.parametrize("kind", ["info", "warning", "success", "error"])
    def test_accepts_valid_kinds(self, kind):
        NotificationCreate(account_id=uuid4(), title="x", kind=kind)

    @pytest.mark.parametrize("bad", ["critical", "INFO", "debug", "", "warn"])
    def test_rejects_invalid_kind(self, bad):
        with pytest.raises(ValidationError):
            NotificationCreate(account_id=uuid4(), title="x", kind=bad)

    def test_title_required(self):
        with pytest.raises(ValidationError):
            NotificationCreate(account_id=uuid4())

    def test_title_rejects_empty(self):
        with pytest.raises(ValidationError):
            NotificationCreate(account_id=uuid4(), title="")

    def test_title_rejects_over_200_chars(self):
        with pytest.raises(ValidationError):
            NotificationCreate(account_id=uuid4(), title="a" * 201)

    def test_title_accepts_exactly_200(self):
        m = NotificationCreate(account_id=uuid4(), title="a" * 200)
        assert len(m.title) == 200

    def test_extra_fields_forbidden(self):
        with pytest.raises(ValidationError):
            NotificationCreate(account_id=uuid4(), title="x", unexpected="field")

    def test_title_whitespace_stripped(self):
        m = NotificationCreate(account_id=uuid4(), title="  hello  ")
        assert m.title == "hello"


class TestPreferencesData:
    def test_defaults(self):
        m = PreferencesData()
        assert m.language == "fr"
        assert m.theme == "light"

    @pytest.mark.parametrize("lang", ["fr", "en"])
    def test_accepts_valid_language(self, lang):
        PreferencesData(language=lang)

    @pytest.mark.parametrize("theme", ["light", "dark"])
    def test_accepts_valid_theme(self, theme):
        PreferencesData(theme=theme)

    @pytest.mark.parametrize("bad", ["es", "de", "FR", "english", ""])
    def test_rejects_invalid_language(self, bad):
        with pytest.raises(ValidationError):
            PreferencesData(language=bad)

    @pytest.mark.parametrize("bad", ["blue", "LIGHT", "auto", ""])
    def test_rejects_invalid_theme(self, bad):
        with pytest.raises(ValidationError):
            PreferencesData(theme=bad)

    def test_extra_fields_forbidden(self):
        with pytest.raises(ValidationError):
            PreferencesData(font_size=14)

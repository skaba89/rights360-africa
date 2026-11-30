"""Unit tests for app.acoustic_api — read_audio validation + constants (no DB).

Covers the async ``read_audio`` request validator (content-type 415, size 413)
and the module constants. The DB-dependent ``enroll``/``match`` paths are left
to the integration suite; here we verify the input-gate logic with a lightweight
mock request. Pure (no DB) — runs in the api job. Uses asyncio.run() so no
pytest-asyncio plugin is required.
"""
import asyncio
import pytest
from fastapi import HTTPException

from app.acoustic import MAX_BYTES
from app.acoustic_api import read_audio, METHOD


class MockStream:
    """Async iterator yielding byte chunks, mimicking starlette request.stream()."""
    def __init__(self, chunks):
        self._chunks = list(chunks)

    def __aiter__(self):
        return self

    async def __anext__(self):
        if not self._chunks:
            raise StopAsyncIteration
        return self._chunks.pop(0)


class MockRequest:
    def __init__(self, content_type, chunks):
        self._ct = content_type
        self._stream = MockStream(chunks)

    @property
    def headers(self):
        return {"content-type": self._ct} if self._ct is not None else {}

    def stream(self):
        return self._stream


class TestConstants:
    def test_method(self):
        assert METHOD == "spectral-goertzel-v1"

    def test_max_bytes_reasonable(self):
        # 480 KB upper bound — large enough for a short WAV sample, bounded to
        # protect the server. Exact value is 480044.
        assert 100_000 < MAX_BYTES < 1_000_000


class TestReadAudioContentType:
    def test_rejects_missing_content_type(self):
        with pytest.raises(HTTPException) as exc:
            asyncio.new_event_loop().run_until_complete(
                read_audio(MockRequest(None, [b"RIFF"])))
        assert exc.value.status_code == 415

    def test_rejects_wrong_content_type(self):
        with pytest.raises(HTTPException) as exc:
            asyncio.new_event_loop().run_until_complete(
                read_audio(MockRequest("audio/mpeg", [b"RIFF"])))
        assert exc.value.status_code == 415

    def test_rejects_json_content_type(self):
        with pytest.raises(HTTPException) as exc:
            asyncio.new_event_loop().run_until_complete(
                read_audio(MockRequest("application/json", [b"{}"])))
        assert exc.value.status_code == 415

    def test_accepts_audio_wav_exact(self):
        data = asyncio.new_event_loop().run_until_complete(
            read_audio(MockRequest("audio/wav", [b"RIFF", b"chunk"])))
        assert data == b"RIFFchunk"

    def test_accepts_audio_wav_with_params(self):
        # content-type may include parameters; split on ';' first
        data = asyncio.new_event_loop().run_until_complete(
            read_audio(MockRequest("audio/wav; charset=binary", [b"x"])))
        assert data == b"x"


class TestReadAudioSize:
    def test_rejects_payload_over_max_bytes(self):
        too_big = b"\x00" * (MAX_BYTES + 1)
        with pytest.raises(HTTPException) as exc:
            asyncio.new_event_loop().run_until_complete(
                read_audio(MockRequest("audio/wav", [too_big])))
        assert exc.value.status_code == 413

    def test_rejects_chunked_overflow(self):
        # two chunks whose combined size exceeds MAX_BYTES
        half = (MAX_BYTES // 2) + 1
        with pytest.raises(HTTPException) as exc:
            asyncio.new_event_loop().run_until_complete(
                read_audio(MockRequest("audio/wav", [b"\x00" * half, b"\x00" * half])))
        assert exc.value.status_code == 413

    def test_accepts_exactly_max_bytes(self):
        ok = b"\x00" * MAX_BYTES
        data = asyncio.new_event_loop().run_until_complete(
            read_audio(MockRequest("audio/wav", [ok])))
        assert len(data) == MAX_BYTES

    def test_accepts_empty_stream(self):
        data = asyncio.new_event_loop().run_until_complete(
            read_audio(MockRequest("audio/wav", [])))
        assert data == b""

    def test_concatenates_chunks(self):
        data = asyncio.new_event_loop().run_until_complete(
            read_audio(MockRequest("audio/wav", [b"abc", b"def", b"ghi"])))
        assert data == b"abcdefghi"

"""Tests for the voice assistant components: STT, NLU, and character widget."""

from __future__ import annotations

from voice_auth.nlu_engine import NLUEngine, NLUResult
from voice_auth.stt_engine import STTEngine, STTResult


def test_stt_result_bool():
    success = STTResult("hello", 0.8, "pocketsphinx", True)
    assert bool(success) is True

    failure = STTResult("", 0.0, "none", False, "error")
    assert bool(failure) is False

    empty = STTResult("", 0.0, "pocketsphinx", True)
    assert bool(empty) is False


def test_stt_engine_creation():
    engine = STTEngine()
    assert engine.is_available is True  # online fallback is available
    # Offline may be unavailable if SAC blocks the pocketsphinx native DLL;
    # that's handled gracefully by falling back to online.


def test_nlu_open_app_complete():
    nlu = NLUEngine()
    result = nlu.understand("open notepad")
    assert result.intent == "open_app"
    assert result.is_complete is True
    assert result.entities.get("app_name") == "notepad"
    assert "notepad" in result.suggested_response.lower()


def test_nlu_incomplete_open_the():
    nlu = NLUEngine()
    result = nlu.understand("open the")
    assert result.intent == "open_app"
    assert result.is_complete is False
    assert "application_name" in result.missing_info
    assert "application" in result.suggested_response.lower()


def test_nlu_incomplete_i_want_to():
    nlu = NLUEngine()
    result = nlu.understand("i want to")
    assert result.is_complete is False
    assert len(result.missing_info) > 0


def test_nlu_lock():
    nlu = NLUEngine()
    result = nlu.understand("lock the computer")
    assert result.intent == "lock"
    assert result.is_complete is True


def test_nlu_help():
    nlu = NLUEngine()
    result = nlu.understand("help")
    assert result.intent == "help"
    assert result.is_complete is True


def test_nlu_authenticate():
    nlu = NLUEngine()
    result = nlu.understand("authenticate")
    assert result.intent == "authenticate"
    assert result.is_complete is True


def test_nlu_context_reset():
    nlu = NLUEngine()
    nlu.understand("open notepad")
    assert nlu.context.last_intent == "open_app"
    nlu.reset_context()
    assert nlu.context.last_intent is None
    assert nlu.context.turn_count == 0


def test_stt_engine_offline_first():
    engine = STTEngine(prefer_offline=True, online_fallback=False)
    assert engine.prefer_offline is True
    assert engine.online_fallback is False

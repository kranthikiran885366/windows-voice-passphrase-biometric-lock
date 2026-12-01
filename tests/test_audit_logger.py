"""Encrypted audit trail behaviour."""

from __future__ import annotations

import base64

from security.audit_logger import AuditLogger


def _logger(workdir) -> AuditLogger:
    return AuditLogger(log_file=str(workdir / "security" / "logs" / "audit.log"))


def test_authentication_entries_are_encrypted_and_readable(workdir):
    audit = _logger(workdir)
    audit.log_authentication_attempt(
        "alice",
        {
            "authenticated": True,
            "confidence": 0.9,
            "similarity_score": 0.87,
            "liveness_score": 0.8,
            "threshold": 0.75,
            "reason": "Authenticated",
            "details": {"status": "AUTHENTICATED"},
        },
        {"source": "test"},
    )

    raw = (workdir / "security" / "logs" / "audit.log").read_text(encoding="utf-8")
    assert "alice" not in raw
    assert "AUTHENTICATED" not in raw

    entries = audit.read_logs()
    assert len(entries) == 1
    assert entries[0]["username"] == "alice"
    assert entries[0]["authenticated"] is True
    assert entries[0]["source"] == "test"


def test_statistics(workdir):
    audit = _logger(workdir)
    for authenticated in (True, False, True):
        audit.log_authentication_attempt(
            "alice",
            {
                "authenticated": authenticated,
                "similarity_score": 0.8 if authenticated else 0.3,
            },
        )

    stats = audit.get_statistics("alice")
    assert stats["total_attempts"] == 3
    assert stats["successful"] == 2
    assert stats["failed"] == 1


def test_tampered_line_is_skipped(workdir):
    audit = _logger(workdir)
    audit.log_authentication_attempt("alice", {"authenticated": True})

    path = workdir / "security" / "logs" / "audit.log"
    token = path.read_text(encoding="utf-8").strip()
    data = bytearray(base64.b64decode(token))
    data[-1] ^= 0x01
    path.write_text(base64.b64encode(bytes(data)).decode("ascii") + "\n", encoding="utf-8")

    assert audit.read_logs() == []


def test_critical_event_writes_plaintext_security_log(workdir):
    audit = _logger(workdir)
    audit.log_security_event("MASTER_KEY_TAMPER_DETECTED", "test")

    security_log = workdir / "security" / "logs" / "security_events.log"
    assert security_log.exists()
    assert "MASTER_KEY_TAMPER_DETECTED" in security_log.read_text(encoding="utf-8")

    entries = audit.read_logs()
    assert entries[0]["severity"] == "CRITICAL"

"""
Append-only encrypted audit log.

Each line is a base64-encoded Fernet token containing a JSON event. Logs hold
authentication metadata (scores, decisions, timestamps, usernames) and never
contain raw audio or embeddings.
"""

from __future__ import annotations

import base64
import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from security.encryption import EncryptionManager

logger = logging.getLogger(__name__)


class AuditLogger:
    CRITICAL_EVENTS = {
        "MASTER_KEY_TAMPER_DETECTED",
        "DECRYPTION_FAILED_TAMPERING",
        "UNAUTHORIZED_ACCESS_ATTEMPT",
        "SYSTEM_COMPROMISE_DETECTED",
        "KIOSK_TAMPER_DETECTED",
    }

    def __init__(self, log_file: str = "security/logs/audit.log") -> None:
        self.log_file = Path(log_file)
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        self.security_log_file = self.log_file.parent / "security_events.log"
        self._lock = threading.Lock()
        try:
            self.encryption = EncryptionManager(audit_logger=self)
        except Exception as exc:
            logger.error("Audit encryption unavailable: %s", exc)
            self.encryption = None

    # ------------------------------------------------------------------
    # Writing
    # ------------------------------------------------------------------
    def _append(self, entry: Dict) -> None:
        if self.encryption is None:
            logger.error("Cannot write audit entry: encryption unavailable")
            return
        try:
            payload = json.dumps(entry, default=str, separators=(",", ":"))
            token = base64.b64encode(self.encryption.encrypt_data(payload)).decode("ascii")
            with self._lock:
                with open(self.log_file, "a", encoding="utf-8", newline="\n") as f:
                    f.write(token + "\n")
        except Exception as exc:
            logger.error("Failed to write audit entry: %s", exc)

    def log_authentication_attempt(
        self, username: str, result: Dict, metadata: Optional[Dict] = None
    ) -> None:
        entry = {
            "event_type": "AUTHENTICATION_ATTEMPT",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "username": username,
            "authenticated": bool(result.get("authenticated", False)),
            "confidence": float(result.get("confidence", 0.0)),
            "similarity_score": float(result.get("similarity_score", 0.0)),
            "liveness_score": float(result.get("liveness_score", 0.0)),
            "threshold": result.get("threshold"),
            "reason": result.get("reason", ""),
            "status": (result.get("details") or {}).get("status"),
        }
        if metadata:
            entry.update(metadata)
        self._append(entry)

    def log_security_event(self, event_type: str, details) -> None:
        critical = event_type in self.CRITICAL_EVENTS
        entry = {
            "event_type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "details": details if isinstance(details, str) else str(details),
            "severity": "CRITICAL" if critical else "INFO",
        }
        self._append(entry)
        if critical:
            try:
                with self._lock:
                    with open(self.security_log_file, "a", encoding="utf-8") as f:
                        f.write(json.dumps(entry, default=str) + "\n")
            except Exception as exc:
                logger.error("Failed to write security event log: %s", exc)
            logger.critical("SECURITY ALERT: %s - %s", event_type, details)

    # ------------------------------------------------------------------
    # Reading
    # ------------------------------------------------------------------
    def read_logs(self, num_entries: int = 200, username: Optional[str] = None) -> List[Dict]:
        if not self.log_file.exists() or self.encryption is None:
            return []
        try:
            lines = self.log_file.read_text(encoding="utf-8", errors="ignore").splitlines()
        except Exception:
            return []

        entries: List[Dict] = []
        for line in lines[-max(1, num_entries) :]:
            line = line.strip()
            if not line:
                continue
            try:
                token = base64.b64decode(line)
                entry = json.loads(self.encryption.decrypt_data(token))
                if username is None or entry.get("username") == username:
                    entries.append(entry)
            except Exception:
                continue
        return entries

    def get_statistics(self, username: Optional[str] = None) -> Dict:
        logs = [
            e
            for e in self.read_logs(num_entries=5000, username=username)
            if e.get("event_type") == "AUTHENTICATION_ATTEMPT"
        ]
        if not logs:
            return {"total_attempts": 0, "successful": 0, "failed": 0, "success_rate": 0.0}

        successful = sum(1 for e in logs if e.get("authenticated"))
        return {
            "total_attempts": len(logs),
            "successful": successful,
            "failed": len(logs) - successful,
            "success_rate": round(successful / len(logs) * 100, 1),
            "avg_similarity": round(
                sum(float(e.get("similarity_score") or 0) for e in logs) / len(logs), 3
            ),
            "last_attempt": logs[-1].get("timestamp"),
        }

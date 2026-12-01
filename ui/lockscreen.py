"""
Production lock screen.

Responsibilities:
* Show whether a voice profile is available.
* Record real microphone audio and verify it against the enrolled profile.
* Offer the PIN fallback.
* Apply lockout policy and, when configured, lock the Windows session after
  repeated failures.
* Enforce the kiosk (optional) and never accept a window close as a successful
  authentication.
"""

from __future__ import annotations

import random
import sys
import threading
from datetime import datetime
from typing import Optional

from PyQt5.QtCore import QObject, QRegularExpression, Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QRegularExpressionValidator
from PyQt5.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from config.branding import APP_NAME, PUBLISHER, SCOPE, VERSION
from config.system_config import SystemConfig
from security.audit_logger import AuditLogger
from security.lockout_manager import LockoutManager
from security.pin_auth import PINAuthenticationSystem
from ui.icons import apply_app_identity, apply_window_icon
from ui.styles import STYLESHEET
from voice_auth.verification_pipeline import VerificationPipeline
from windows.kiosk import KioskController
from windows.windows_integration import WindowsIntegration

AUTH_SENTENCES = [
    "The quick brown fox jumps over the lazy dog near the river bank.",
    "Please unlock this computer with my voice and my identity.",
    "Security starts with a clear and natural speaking voice.",
    "I am the authorized user of this Windows device.",
    "My voice is my password and my identity is verified.",
    "The system should grant access only to the enrolled speaker.",
]


class VerificationWorker(QObject):
    level = pyqtSignal(float)
    finished = pyqtSignal(dict)

    def __init__(self, verifier: VerificationPipeline) -> None:
        super().__init__()
        self.verifier = verifier
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        try:
            result = self.verifier.verify_from_mic(
                level_callback=self._on_level, stop_event=self._stop
            )
        except Exception as exc:
            result = {
                "authenticated": False,
                "confidence": 0.0,
                "similarity_score": 0.0,
                "liveness_score": 0.0,
                "threshold": 0.0,
                "reason": f"Verification failed: {exc}",
                "details": {"status": "ERROR"},
            }
        self.finished.emit(result)

    def _on_level(self, rms: float, peak: float) -> None:
        # Map a typical speech RMS into a 0..1 meter.
        self.level.emit(max(0.0, min(1.0, rms * 7.0)))


class ModelWarmupWorker(QObject):
    finished = pyqtSignal(bool, str)

    def __init__(self, verifier: VerificationPipeline) -> None:
        super().__init__()
        self.verifier = verifier

    def run(self) -> None:
        try:
            self.verifier.embedder.load()
            self.finished.emit(True, "")
        except Exception as exc:
            self.finished.emit(False, str(exc))


class MainLockscreen(QMainWindow):
    """Full-screen voice lock with PIN fallback."""

    def __init__(
        self,
        username: str = "authorized_user",
        config: Optional[SystemConfig] = None,
        kiosk: bool = True,
        device: Optional[int] = None,
    ) -> None:
        super().__init__()
        self.username = username
        self.config = config or SystemConfig.defaults()
        self.device = device
        self.kiosk_enabled = bool(kiosk and self.config.ui.kiosk)

        self.verifier = VerificationPipeline(
            username=username, config=self.config, device=device
        )
        self.audit = AuditLogger()
        self.lockout = LockoutManager(
            max_attempts=self.config.security.max_failed_attempts,
            lockout_duration_minutes=self.config.security.lockout_duration_minutes,
        )
        self.pins = PINAuthenticationSystem(audit_logger=self.audit)
        self.windows = WindowsIntegration()
        self.kiosk_controller = KioskController(
            hide_taskbar=self.config.ui.hide_taskbar
        )

        self.exit_code = 2
        self.authenticated = False
        self._closing = False
        self._recording = False
        self._thread: Optional[QThread] = None
        self._worker: Optional[VerificationWorker] = None
        self._warmup_thread: Optional[QThread] = None
        self._warmup_worker: Optional[ModelWarmupWorker] = None
        self._attempts = 0
        self._model_ready = False
        self._pin_mode = False

        self.setWindowTitle(self.config.ui.brand_name)
        self.setStyleSheet(STYLESHEET)
        self._build_ui()

        screen = QApplication.primaryScreen().size()
        self.setGeometry(0, 0, screen.width(), screen.height())
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.setObjectName("root")

        self._topmost_timer = QTimer(self)
        self._topmost_timer.timeout.connect(self._keep_on_top)
        self._topmost_timer.start(2000)

        self._refresh_initial_state()
        if self.voice_button.isEnabled():
            self.voice_button.setFocus()
        elif self.pin_input.isEnabled():
            self.pin_input.setFocus()
        if self.kiosk_enabled:
            QTimer.singleShot(0, self._start_kiosk)
        QTimer.singleShot(200, self._start_warmup)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)

        outer = QVBoxLayout(root)
        outer.setContentsMargins(48, 36, 48, 36)
        outer.addStretch(1)

        card = QFrame()
        card.setObjectName("card")
        card.setMaximumWidth(560)
        card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(36, 32, 36, 32)
        card_layout.setSpacing(14)

        brand_row = QHBoxLayout()
        brand = QLabel(self.config.ui.brand_name)
        brand.setObjectName("brand")
        subtitle = QLabel("VOICE SECURITY")
        subtitle.setObjectName("subtitle")
        brand_row.addWidget(brand)
        brand_row.addStretch(1)
        brand_row.addWidget(subtitle)
        card_layout.addLayout(brand_row)

        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFrameShape(QFrame.HLine)
        card_layout.addWidget(divider)

        self.status_label = QLabel("Locked")
        self.status_label.setObjectName("status")
        self.status_label.setAlignment(Qt.AlignLeft)
        self.status_label.setAccessibleName("Status")
        card_layout.addWidget(self.status_label)

        self.hint_label = QLabel("Authenticate to access this Windows session.")
        self.hint_label.setObjectName("hint")
        self.hint_label.setWordWrap(True)
        card_layout.addWidget(self.hint_label)

        self.prompt_label = QLabel()
        self.prompt_label.setObjectName("prompt")
        self.prompt_label.setWordWrap(True)
        self.prompt_label.setTextInteractionFlags(Qt.NoTextInteraction)
        self.prompt_label.setAccessibleName("Phrase to read")
        card_layout.addWidget(self.prompt_label)

        self.level_bar = QProgressBar()
        self.level_bar.setObjectName("micLevel")
        self.level_bar.setRange(0, 100)
        self.level_bar.setValue(0)
        self.level_bar.setTextVisible(False)
        self.level_bar.setFixedHeight(10)
        self.level_bar.setAccessibleName("Microphone level")
        card_layout.addWidget(self.level_bar)

        self.voice_button = QPushButton("Unlock with voice")
        self.voice_button.setMinimumHeight(44)
        self.voice_button.setAccessibleName("Unlock with voice")
        self.voice_button.setAccessibleDescription(
            "Records a short phrase and compares it with the enrolled voice profile"
        )
        self.voice_button.clicked.connect(self.start_voice)
        card_layout.addWidget(self.voice_button)

        pin_row = QHBoxLayout()
        self.pin_input = QLineEdit()
        self.pin_input.setEchoMode(QLineEdit.Password)
        self.pin_input.setPlaceholderText("PIN")
        self.pin_input.setMaxLength(12)
        self.pin_input.setAccessibleName("PIN")
        self.pin_input.setAccessibleDescription("6 to 12 digit fallback PIN")
        self.pin_input.setValidator(
            QRegularExpressionValidator(QRegularExpression(r"\d{0,12}"))
        )
        self.pin_input.returnPressed.connect(self.submit_pin)
        self.pin_button = QPushButton("Use PIN")
        self.pin_button.setObjectName("secondary")
        self.pin_button.setAccessibleName("Use PIN fallback")
        self.pin_button.clicked.connect(self.toggle_pin)
        pin_row.addWidget(self.pin_input, 2)
        pin_row.addWidget(self.pin_button, 1)
        card_layout.addLayout(pin_row)
        self.pin_input.hide()

        self.attempts_label = QLabel()
        self.attempts_label.setObjectName("attempts")
        self.attempts_label.setWordWrap(True)
        card_layout.addWidget(self.attempts_label)

        footer = QLabel(
            f"Signed in as {self.username} · {datetime.now().strftime('%A, %d %B %Y')}"
        )
        footer.setObjectName("hint")
        card_layout.addWidget(footer)

        product_footer = QLabel(f"{APP_NAME} {VERSION} · {PUBLISHER}")
        product_footer.setObjectName("hint")
        product_footer.setAlignment(Qt.AlignRight)
        product_footer.setAccessibleName(f"Publisher: {PUBLISHER}")
        product_footer.setToolTip(SCOPE)
        card_layout.addWidget(product_footer)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(2)

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------
    def _start_kiosk(self) -> None:
        if not self.kiosk_controller.start():
            self.attempts_label.setText(
                "Kiosk shortcuts are unavailable. Ctrl+Alt+Del always works."
            )

    def _start_warmup(self) -> None:
        if not self.verifier.has_profile():
            self._set_no_profile_state()
            return

        self.voice_button.setEnabled(False)
        self.voice_button.setText("Loading voice model…")
        self._warmup_thread = QThread()
        worker = ModelWarmupWorker(self.verifier)
        self._warmup_worker = worker
        worker.moveToThread(self._warmup_thread)
        self._warmup_thread.started.connect(worker.run)
        worker.finished.connect(self._on_warmup_done)
        worker.finished.connect(self._warmup_thread.quit)
        self._warmup_thread.finished.connect(worker.deleteLater)
        self._warmup_thread.start()

    def _on_warmup_done(self, ok: bool, error: str) -> None:
        self._model_ready = ok
        if ok:
            self.voice_button.setEnabled(True)
            self.voice_button.setText("Unlock with voice")
            if not self._recording and not self._pin_mode:
                self._show_ready_state()
        else:
            self.voice_button.setText("Voice model unavailable")
            self.voice_button.setEnabled(False)
            self.hint_label.setText(
                "The speaker model is not installed. Run "
                "`python main.py download-models` in the project folder."
            )
            self.attempts_label.setText(error)

    def _refresh_initial_state(self) -> None:
        if self.lockout.is_locked(self.username):
            remaining = self.lockout.get_lockout_time_remaining(self.username)
            minutes = max(1, remaining // 60)
            self.status_label.setText("Temporarily locked")
            self.status_label.setObjectName("statusWarning")
            self.hint_label.setText(
                f"Too many failed attempts. Try again in {minutes} minute(s), "
                "or use your Windows password."
            )
            self.voice_button.setEnabled(False)
            self.pin_button.setEnabled(False)
        elif not self.verifier.has_profile():
            self._set_no_profile_state()

    def _set_no_profile_state(self) -> None:
        self.status_label.setText("Setup required")
        self.status_label.setObjectName("statusWarning")
        self.hint_label.setText(
            "No voice profile is enrolled for this Windows user. Open a terminal "
            "in the project folder and run: python main.py setup"
        )
        self.prompt_label.hide()
        self.level_bar.hide()
        self.voice_button.setEnabled(False)
        self.pin_input.setEnabled(False)
        self.pin_button.setEnabled(False)
        self.attempts_label.setText(
            "Ctrl+Alt+Del remains available for Windows sign-in options."
        )

    # ------------------------------------------------------------------
    # Voice flow
    # ------------------------------------------------------------------
    def _show_ready_state(self) -> None:
        self.status_label.setText("Locked")
        self.status_label.setObjectName("status")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self.hint_label.setText(
            "Speak the sentence below in a normal voice. Your voice is compared "
            "with the encrypted profile on this PC."
        )
        self.prompt_label.show()
        self.prompt_label.setText(f'“{random.choice(AUTH_SENTENCES)}”')
        self.level_bar.show()
        self.level_bar.setValue(0)
        self.voice_button.show()
        self.voice_button.setEnabled(True)
        self.pin_button.show()
        self._update_attempts()

    def _update_attempts(self) -> None:
        if self.lockout.is_locked(self.username):
            remaining = self.lockout.get_lockout_time_remaining(self.username)
            self.attempts_label.setText(
                f"Locked. Try again in {max(1, remaining // 60)} minute(s)."
            )
            return
        used = self.lockout.get_failed_attempts(self.username)
        left = max(0, self.config.security.max_failed_attempts - used)
        self.attempts_label.setText(
            f"Voice attempts remaining before lockout: {left}"
        )

    def start_voice(self) -> None:
        if self._recording or not self._model_ready:
            return
        if self.lockout.is_locked(self.username):
            self._refresh_initial_state()
            return

        self._pin_mode = False
        self.pin_input.hide()
        self.pin_button.setText("Use PIN")
        self._recording = True
        self.voice_button.setEnabled(False)
        self.voice_button.setText("Listening…")
        self.pin_button.setEnabled(False)
        self.status_label.setText("Listening…")
        self.status_label.setObjectName("statusWarning")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)
        self.hint_label.setText("Speak now, then pause when you are finished.")
        self.level_bar.setValue(0)

        self._thread = QThread()
        self._worker = VerificationWorker(self.verifier)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.level.connect(self._on_level)
        self._worker.finished.connect(self._on_voice_result)
        self._worker.finished.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.start()

    def _on_level(self, value: float) -> None:
        self.level_bar.setValue(int(value * 100))

    def _on_voice_result(self, result: dict) -> None:
        self._recording = False
        self.level_bar.setValue(0)
        self.audit.log_authentication_attempt(
            self.username, result, {"source": "lockscreen_voice"}
        )

        if result.get("authenticated"):
            self.lockout.record_successful_attempt(self.username)
            self.status_label.setText("Access granted")
            self.status_label.setObjectName("statusSuccess")
            self.status_label.style().unpolish(self.status_label)
            self.status_label.style().polish(self.status_label)
            self.hint_label.setText("Welcome back. Unlocking this session…")
            self.prompt_label.hide()
            self.voice_button.hide()
            self.pin_button.hide()
            self.pin_input.hide()
            self.attempts_label.setText(
                f"Similarity {result.get('similarity_score', 0):.2f} · "
                f"liveness {result.get('liveness_score', 0):.2f}"
            )
            self._finish(True)
            return

        self.lockout.record_failed_attempt(self.username)
        self._attempts += 1
        self.status_label.setText("Access denied")
        self.status_label.setObjectName("statusDanger")
        self.status_label.style().unpolish(self.status_label)
        self.status_label.style().polish(self.status_label)

        details = (result.get("details") or {}).get("status", "")
        reason = result.get("reason", "Voice verification failed")
        if result.get("similarity_score"):
            reason += f" (score {result['similarity_score']:.2f})"
        self.hint_label.setText(reason)
        self.prompt_label.setText("Try again, or use your PIN.")
        self.voice_button.setText("Try voice again")
        self.voice_button.setEnabled(self._model_ready)
        self.pin_button.setEnabled(True)

        if self.lockout.is_locked(self.username):
            self._on_lockout()
            return
        self._update_attempts()

    def _on_lockout(self) -> None:
        self.voice_button.setEnabled(False)
        self.pin_button.setEnabled(False)
        self.pin_input.setEnabled(False)
        self.status_label.setText("Session locked")
        self.status_label.setObjectName("statusWarning")
        self.attempts_label.setText(
            "Maximum attempts reached. The Windows session will lock now. "
            "Use your Windows password to sign in."
        )
        self.audit.log_security_event(
            "LOCKOUT_APPLIED",
            f"user={self.username} attempts={self.config.security.max_failed_attempts}",
        )
        if self.config.security.lock_on_max_attempts:
            QTimer.singleShot(1500, self._lock_and_exit)
        else:
            QTimer.singleShot(1500, lambda: self._finish(False))

    def _lock_and_exit(self) -> None:
        self.windows.lock_workstation()
        self._finish(False)

    # ------------------------------------------------------------------
    # PIN flow
    # ------------------------------------------------------------------
    def toggle_pin(self) -> None:
        if self._recording:
            return
        self._pin_mode = not self._pin_mode
        if self._pin_mode:
            if not self.pins.has_pin(self.username):
                self.hint_label.setText(
                    "No PIN is configured for this user. Run "
                    "`python main.py setup-pin`."
                )
                self._pin_mode = False
                return
            self.pin_input.show()
            self.pin_input.setEnabled(True)
            self.pin_input.setFocus()
            self.pin_button.setText("Cancel")
            self.voice_button.setEnabled(False)
            self.status_label.setText("PIN required")
            self.status_label.setObjectName("statusWarning")
            self.hint_label.setText("Enter your 6–12 digit PIN.")
        else:
            self.pin_input.clear()
            self.pin_input.hide()
            self.pin_button.setText("Use PIN")
            self.voice_button.setEnabled(self._model_ready)
            self._show_ready_state()

    def submit_pin(self) -> None:
        pin = self.pin_input.text().strip()
        if not pin:
            return
        result = self.pins.verify_pin(self.username, pin)
        self.pin_input.clear()
        self.audit.log_authentication_attempt(
            self.username,
            {
                "authenticated": result.get("authenticated", False),
                "confidence": 1.0 if result.get("authenticated") else 0.0,
                "reason": result.get("reason", ""),
            },
            {"source": "lockscreen_pin"},
        )
        if result.get("authenticated"):
            self.lockout.record_successful_attempt(self.username)
            self.status_label.setText("Access granted")
            self.status_label.setObjectName("statusSuccess")
            self.hint_label.setText("PIN verified. Unlocking this session…")
            self.prompt_label.hide()
            self.pin_input.hide()
            self.voice_button.hide()
            self.pin_button.hide()
            self._finish(True)
            return

        self.status_label.setText("Access denied")
        self.status_label.setObjectName("statusDanger")
        self.hint_label.setText(result.get("reason", "PIN verification failed"))
        if result.get("locked_out"):
            self._on_lockout()
        else:
            self.pin_input.setFocus()

    # ------------------------------------------------------------------
    # Completion
    # ------------------------------------------------------------------
    def _finish(self, success: bool) -> None:
        if self._closing:
            return
        self._closing = True
        self.authenticated = bool(success)
        self.exit_code = 0 if success else 2
        self.kiosk_controller.stop()
        self._topmost_timer.stop()
        if self._thread and self._thread.isRunning():
            if self._worker:
                self._worker.stop()
            self._thread.quit()
            self._thread.wait(2000)
        QTimer.singleShot(350 if success else 0, self.close)

    def _keep_on_top(self) -> None:
        if self._closing:
            return
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:
        if self._closing:
            self.kiosk_controller.stop()
            event.accept()
            return
        event.ignore()

    def keyPressEvent(self, event) -> None:
        # Escape must not dismiss the lock screen. All other keys are handled by
        # the focused widget, which is required for PIN entry.
        if event.key() == Qt.Key_Escape:
            event.ignore()
            return
        super().keyPressEvent(event)


def run_lockscreen(
    username: str = "authorized_user",
    config: Optional[SystemConfig] = None,
    kiosk: bool = True,
    device: Optional[int] = None,
) -> int:
    # Pass only the program name so Qt does not try to interpret our CLI flags.
    app = QApplication.instance() or QApplication([sys.argv[0]])
    apply_app_identity(app)
    window = MainLockscreen(username=username, config=config, kiosk=kiosk, device=device)
    apply_window_icon(window)
    window.show()
    app.exec_()
    return window.exit_code

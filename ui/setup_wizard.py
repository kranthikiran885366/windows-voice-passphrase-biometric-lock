"""First-run setup wizard for VoxLock.

The wizard is the consumer-facing onboarding path:

1. choose the Windows profile name and microphone,
2. record five short samples from the live microphone,
3. build and store the encrypted voice profile,
4. optionally set a PIN fallback and enable sign-in autostart.

All audio stays in memory. Only the encrypted embedding profile is written to
disk, exactly like the CLI enrollment path.
"""

from __future__ import annotations

import os
import sys
from typing import List, Optional

import numpy as np
from PyQt5.QtCore import QObject, QRegularExpression, Qt, QThread, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QRegularExpressionValidator
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config.branding import APP_NAME, PUBLISHER, VERSION
from config.system_config import SystemConfig
from security.pin_auth import PINAuthenticationSystem
from security.profile_store import validate_username
from ui.icons import apply_app_identity, apply_window_icon
from ui.styles import STYLESHEET
from voice_auth.audio_capture import (
    AudioCapture,
    MicrophoneError,
    list_input_devices,
)
from voice_auth.embedding_engine import analyse_quality
from voice_auth.enrollment_pipeline import ENROLLMENT_SENTENCES, EnrollmentPipeline
from voice_auth.liveness_detector import LivenessDetector
from windows.windows_integration import WindowsIntegration

MIN_LIVENESS = 0.35


class _WarmupWorker(QObject):
    finished = pyqtSignal(bool, str)

    def __init__(self, pipeline: EnrollmentPipeline) -> None:
        super().__init__()
        self.pipeline = pipeline

    @pyqtSlot()
    def run(self) -> None:
        try:
            self.pipeline.prepare()
            self.finished.emit(True, "")
        except Exception as exc:  # noqa: BLE001 - reported to the user
            self.finished.emit(False, str(exc))


class _RecordWorker(QObject):
    level = pyqtSignal(float)
    accepted = pyqtSignal(object)
    rejected = pyqtSignal(str)

    def __init__(self, config: SystemConfig, device: Optional[int]) -> None:
        super().__init__()
        self.config = config
        self.device = device

    @pyqtSlot()
    def run(self) -> None:
        try:
            capture = AudioCapture(
                sample_rate=self.config.audio.sample_rate,
                device=self.device,
                blocksize=self.config.audio.blocksize,
                min_rms=self.config.audio.min_rms,
            )
            audio = capture.record(
                max_seconds=self.config.enrollment.seconds_per_sample,
                silence_timeout=self.config.audio.silence_timeout_seconds,
                min_seconds=0.8,
                level_callback=lambda rms, _peak: self.level.emit(float(rms)),
            )
        except MicrophoneError as exc:
            self.rejected.emit(str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self.rejected.emit(f"Recording failed: {exc}")
            return

        try:
            quality = analyse_quality(audio, sr=self.config.audio.sample_rate)
            if quality.duration_seconds < self.config.security.min_audio_seconds:
                self.rejected.emit(
                    f"Too short ({quality.duration_seconds:.1f}s). "
                    "Read the whole sentence."
                )
                return

            liveness = float(
                LivenessDetector(
                    sample_rate=self.config.audio.sample_rate
                ).compute_liveness_score(audio, sr=self.config.audio.sample_rate)
            )
            if liveness < MIN_LIVENESS:
                self.rejected.emit(
                    f"Liveness check failed ({liveness:.2f}). "
                    "Speak naturally in a quiet room."
                )
                return

            self.accepted.emit(audio)
        except Exception as exc:  # noqa: BLE001
            self.rejected.emit(f"Could not use that sample: {exc}")


class _EnrollWorker(QObject):
    finished = pyqtSignal(object)

    def __init__(self, pipeline: EnrollmentPipeline, samples: List[np.ndarray]) -> None:
        super().__init__()
        self.pipeline = pipeline
        self.samples = list(samples)

    @pyqtSlot()
    def run(self) -> None:
        try:
            self.finished.emit(self.pipeline.enroll_samples(self.samples))
        except Exception as exc:  # noqa: BLE001
            self.finished.emit(exc)


class SetupWizard(QWidget):
    """Small, keyboard-friendly first-run wizard."""

    def __init__(
        self,
        config: Optional[SystemConfig] = None,
        username: str = "",
        device: Optional[int] = None,
    ) -> None:
        super().__init__()
        self.config = config or SystemConfig.defaults()
        default_user = self._default_username(username)
        self.pipeline = EnrollmentPipeline(
            username=default_user,
            config=self.config,
            device=device,
        )
        self.samples: List[np.ndarray] = []
        self.result = None
        self.exit_code = 1
        self.required_samples = max(1, int(self.config.enrollment.samples))
        self._warm_ready = False
        self._warmup_thread: Optional[QThread] = None
        self._warmup_worker: Optional[_WarmupWorker] = None
        self._record_thread: Optional[QThread] = None
        self._record_worker: Optional[_RecordWorker] = None
        self._enroll_thread: Optional[QThread] = None
        self._enroll_worker: Optional[_EnrollWorker] = None

        self.setWindowTitle("VoxLock - Setup")
        self.setObjectName("root")
        self.setStyleSheet(STYLESHEET)
        self.setMinimumSize(720, 620)
        self.resize(780, 660)
        self._build_ui()
        self._center()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    @staticmethod
    def _default_username(preferred: str) -> str:
        for candidate in (preferred, os.environ.get("USERNAME", ""), "authorized_user"):
            if not candidate:
                continue
            try:
                return validate_username(candidate)
            except Exception:
                continue
        return "authorized_user"

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)

        card = QFrame()
        card.setObjectName("card")
        root.addWidget(card, 1)

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(30, 26, 30, 24)
        card_layout.setSpacing(14)

        brand = QLabel(APP_NAME)
        brand.setObjectName("brand")
        subtitle = QLabel("FIRST-RUN SETUP")
        subtitle.setObjectName("subtitle")
        publisher = QLabel(f"{PUBLISHER} · v{VERSION}")
        publisher.setObjectName("hint")
        publisher.setAccessibleName(f"Publisher: {PUBLISHER}, version {VERSION}")
        card_layout.addWidget(brand)
        card_layout.addWidget(subtitle)
        card_layout.addWidget(publisher)
        card_layout.addWidget(self._divider())

        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_welcome_page())
        self.stack.addWidget(self._build_enroll_page())
        self.stack.addWidget(self._build_security_page())
        self.stack.addWidget(self._build_done_page())
        card_layout.addWidget(self.stack, 1)

        footer = QHBoxLayout()
        self.status_label = QLabel("")
        self.status_label.setObjectName("hint")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)

        self.back_button = QPushButton("Back")
        self.back_button.setObjectName("secondary")
        self.back_button.clicked.connect(self._go_back)
        footer.addWidget(self.back_button)

        self.next_button = QPushButton("Continue")
        self.next_button.setDefault(True)
        self.next_button.clicked.connect(self._on_next)
        footer.addWidget(self.next_button)
        card_layout.addLayout(footer)

        self._update_navigation()

    @staticmethod
    def _divider() -> QFrame:
        line = QFrame()
        line.setObjectName("divider")
        line.setFrameShape(QFrame.HLine)
        return line

    def _build_welcome_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Set up your voice lock")
        title.setObjectName("status")
        layout.addWidget(title)

        body = QLabel(
            "This PC will ask for your voice after you sign in to Windows. "
            "Audio is processed in memory and never saved; only an encrypted "
            "voice profile is stored on this computer.\n\n"
            "It is a convenience lock, not a replacement for your Windows "
            "password. Ctrl+Alt+Del always remains available."
        )
        body.setObjectName("hint")
        body.setWordWrap(True)
        layout.addWidget(body)

        layout.addSpacing(8)
        label = QLabel("Profile name")
        label.setObjectName("hint")
        layout.addWidget(label)
        self.username_edit = QLineEdit(self.pipeline.username)
        self.username_edit.setObjectName("textInput")
        self.username_edit.setPlaceholderText("Windows user name")
        self.username_edit.setAccessibleName("Profile name")
        layout.addWidget(self.username_edit)

        label = QLabel("Microphone")
        label.setObjectName("hint")
        layout.addWidget(label)
        self.device_combo = QComboBox()
        self.device_combo.setAccessibleName("Microphone")
        self._populate_devices()
        layout.addWidget(self.device_combo)

        note = QLabel(
            "Use the microphone you will use every day. A quiet room and a "
            "normal speaking voice give the best results."
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        return page

    def _populate_devices(self) -> None:
        self.device_combo.addItem("System default microphone", None)
        try:
            for device in list_input_devices():
                label = f"{device.name}"
                if device.is_default:
                    label += "  (default)"
                self.device_combo.addItem(label, device.index)
        except MicrophoneError as exc:
            self.device_combo.addItem(f"Microphone unavailable: {exc}", None)
            self.device_combo.setEnabled(False)

    def _build_enroll_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Record five short samples")
        title.setObjectName("status")
        layout.addWidget(title)

        self.enroll_progress = QLabel(f"0 of {self.required_samples} samples captured")
        self.enroll_progress.setObjectName("hint")
        layout.addWidget(self.enroll_progress)

        self.sentence_label = QLabel(f'"{ENROLLMENT_SENTENCES[0]}"')
        self.sentence_label.setObjectName("prompt")
        self.sentence_label.setWordWrap(True)
        layout.addWidget(self.sentence_label)

        self.level_bar = QProgressBar()
        self.level_bar.setObjectName("micLevel")
        self.level_bar.setRange(0, 100)
        self.level_bar.setValue(0)
        self.level_bar.setTextVisible(False)
        self.level_bar.setAccessibleName("Microphone level")
        layout.addWidget(self.level_bar)

        self.record_button = QPushButton("Record sample")
        self.record_button.setAccessibleName("Record a voice sample")
        self.record_button.clicked.connect(self._start_recording)
        layout.addWidget(self.record_button)

        self.sample_list = QLabel("No samples yet.")
        self.sample_list.setObjectName("hint")
        self.sample_list.setWordWrap(True)
        layout.addWidget(self.sample_list)

        hint = QLabel(
            "Read the sentence exactly as shown. Keep the same distance from "
            "the microphone for all five samples. You can re-record everything "
            "if the profile is rejected as inconsistent."
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        layout.addStretch(1)
        return page

    def _build_security_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)

        title = QLabel("Fallback and startup")
        title.setObjectName("status")
        layout.addWidget(title)

        body = QLabel(
            "A PIN lets you unlock if your voice is rejected. It is stored as "
            "a salted PBKDF2 verifier, never as plaintext."
        )
        body.setObjectName("hint")
        body.setWordWrap(True)
        layout.addWidget(body)

        self.pin_check = QCheckBox("Set a PIN fallback")
        self.pin_check.setChecked(True)
        self.pin_check.toggled.connect(self._toggle_pin_fields)
        layout.addWidget(self.pin_check)

        self.pin_edit = QLineEdit()
        self.pin_edit.setEchoMode(QLineEdit.Password)
        self.pin_edit.setPlaceholderText("6-12 digits")
        self.pin_edit.setValidator(
            QRegularExpressionValidator(QRegularExpression(r"\d{0,12}"), self)
        )
        self.pin_edit.setAccessibleName("PIN")
        layout.addWidget(self.pin_edit)

        self.pin_confirm = QLineEdit()
        self.pin_confirm.setEchoMode(QLineEdit.Password)
        self.pin_confirm.setPlaceholderText("Confirm PIN")
        self.pin_confirm.setValidator(
            QRegularExpressionValidator(QRegularExpression(r"\d{0,12}"), self)
        )
        self.pin_confirm.setAccessibleName("Confirm PIN")
        layout.addWidget(self.pin_confirm)

        self.autostart_check = QCheckBox("Start VoxLock when I sign in to Windows")
        self.autostart_check.setChecked(True)
        layout.addWidget(self.autostart_check)

        note = QLabel(
            "Autostart uses a per-user registry entry and does not require "
            "administrator rights. You can remove it later with "
            "`main.py uninstall-autostart`."
        )
        note.setObjectName("hint")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        return page

    def _build_done_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(12)

        title = QLabel("You're ready")
        title.setObjectName("statusSuccess")
        layout.addWidget(title)

        self.summary_label = QLabel("")
        self.summary_label.setObjectName("hint")
        self.summary_label.setWordWrap(True)
        layout.addWidget(self.summary_label)

        next_steps = QLabel(
            "Keep your Windows password and Ctrl+Alt+Del as the recovery path. "
            "If you change microphone or room, re-run setup and enroll again."
        )
        next_steps.setObjectName("hint")
        next_steps.setWordWrap(True)
        layout.addWidget(next_steps)
        layout.addStretch(1)
        return page

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------
    def _center(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        geometry = screen.availableGeometry()
        frame = self.frameGeometry()
        frame.moveCenter(geometry.center())
        self.move(frame.topLeft())

    def _go_back(self) -> None:
        index = self.stack.currentIndex()
        if index == 0:
            return
        if index == 1:
            self._reset_enrollment()
        if index == 2:
            self.stack.setCurrentIndex(1)
        else:
            self.stack.setCurrentIndex(index - 1)
        self._update_navigation()

    def _update_navigation(self) -> None:
        index = self.stack.currentIndex()
        self.back_button.setVisible(index in (1, 2))
        self.back_button.setEnabled(index in (1, 2))
        self.next_button.setVisible(index != 1)
        if index == 0:
            self.next_button.setText("Continue")
            self.next_button.setEnabled(True)
        elif index == 1:
            self.next_button.setText("Record sample")
            self.next_button.setEnabled(self._warm_ready)
        elif index == 2:
            self.next_button.setText("Finish setup")
            self.next_button.setEnabled(True)
        else:
            self.next_button.setText("Close")
            self.next_button.setEnabled(True)
        self.record_button.setVisible(index == 1)

    def _on_next(self) -> None:
        index = self.stack.currentIndex()
        if index == 0:
            self._start_enrollment_page()
        elif index == 1:
            self._start_recording()
        elif index == 2:
            self._finish_setup()
        else:
            self.exit_code = 0
            self.close()

    # ------------------------------------------------------------------
    # Enrollment
    # ------------------------------------------------------------------
    def _start_enrollment_page(self) -> None:
        try:
            username = validate_username(self.username_edit.text().strip())
        except Exception as exc:
            self._set_status(str(exc), error=True)
            return
        self.pipeline.username = username
        self.pipeline.device = self.device_combo.currentData()
        self.stack.setCurrentIndex(1)
        self._update_navigation()
        self._set_status("Loading the speaker model...")
        self._start_warmup()

    def _start_warmup(self) -> None:
        if self._warm_ready or self._warmup_thread is not None:
            return
        self.record_button.setEnabled(False)
        self.next_button.setEnabled(False)
        thread = QThread(self)
        worker = _WarmupWorker(self.pipeline)
        self._warmup_thread = thread
        self._warmup_worker = worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_warmup_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_warmup)
        thread.start()

    def _clear_warmup(self) -> None:
        self._warmup_thread = None
        self._warmup_worker = None

    def _on_warmup_finished(self, ok: bool, message: str) -> None:
        self._warm_ready = ok
        self.record_button.setEnabled(ok)
        self.next_button.setEnabled(ok)
        if ok:
            self._set_status("Ready. Press Record and read the sentence.")
        else:
            self._set_status(f"Speaker model unavailable: {message}", error=True)

    def _start_recording(self) -> None:
        if not self._warm_ready:
            self._set_status("The speaker model is still loading.", error=True)
            return
        if self._record_thread is not None:
            return
        self.record_button.setEnabled(False)
        self.next_button.setEnabled(False)
        self.level_bar.setValue(0)
        self._set_status("Recording... speak now.")
        thread = QThread(self)
        worker = _RecordWorker(self.config, self.device_combo.currentData())
        self._record_thread = thread
        self._record_worker = worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.level.connect(self._on_level)
        worker.accepted.connect(self._on_sample_accepted)
        worker.rejected.connect(self._on_sample_rejected)
        worker.accepted.connect(thread.quit)
        worker.rejected.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_record)
        thread.start()

    def _clear_record(self) -> None:
        self._record_thread = None
        self._record_worker = None

    def _on_level(self, rms: float) -> None:
        self.level_bar.setValue(int(min(100.0, rms * 900)))

    def _on_sample_accepted(self, audio: object) -> None:
        self.samples.append(audio)  # type: ignore[arg-type]
        count = len(self.samples)
        self.enroll_progress.setText(f"{count} of {self.required_samples} samples captured")
        self.sample_list.setText(
            "\n".join(
                f"Sample {index + 1}: captured" for index in range(len(self.samples))
            )
        )
        if count >= self.required_samples:
            self._start_enroll()
            return
        self.sentence_label.setText(
            f'"{ENROLLMENT_SENTENCES[count % len(ENROLLMENT_SENTENCES)]}"'
        )
        self._set_status("Captured. Press Record for the next sample.")
        self.record_button.setEnabled(True)
        self.next_button.setEnabled(True)

    def _on_sample_rejected(self, reason: str) -> None:
        self._set_status(reason, error=True)
        self.record_button.setEnabled(True)
        self.next_button.setEnabled(True)

    def _start_enroll(self) -> None:
        if self._enroll_thread is not None:
            return
        self.record_button.setEnabled(False)
        self.next_button.setEnabled(False)
        self._set_status("Building your encrypted voice profile... this can take 30 seconds.")
        thread = QThread(self)
        worker = _EnrollWorker(self.pipeline, self.samples)
        self._enroll_thread = thread
        self._enroll_worker = worker
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_enroll_finished)
        worker.finished.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_enroll)
        thread.start()

    def _clear_enroll(self) -> None:
        self._enroll_thread = None
        self._enroll_worker = None

    def _on_enroll_finished(self, result: object) -> None:
        from voice_auth.enrollment_pipeline import EnrollmentResult

        if not isinstance(result, EnrollmentResult):
            self._set_status(f"Enrollment failed: {result}", error=True)
            self._reset_enrollment()
            return
        if not result.success:
            self._set_status(result.message, error=True)
            self._reset_enrollment()
            return
        self.result = result
        self._set_status("Profile created. Now choose the fallback options.")
        self.stack.setCurrentIndex(2)
        self._update_navigation()

    def _reset_enrollment(self) -> None:
        self.samples.clear()
        self.enroll_progress.setText(f"0 of {self.required_samples} samples captured")
        self.sample_list.setText("No samples yet.")
        self.sentence_label.setText(f'"{ENROLLMENT_SENTENCES[0]}"')
        self.level_bar.setValue(0)
        self.record_button.setEnabled(self._warm_ready)
        self.next_button.setEnabled(self._warm_ready)

    # ------------------------------------------------------------------
    # Finish
    # ------------------------------------------------------------------
    def _toggle_pin_fields(self, enabled: bool) -> None:
        self.pin_edit.setEnabled(enabled)
        self.pin_confirm.setEnabled(enabled)

    def _finish_setup(self) -> None:
        if self.result is None:
            self._set_status("No voice profile has been created yet.", error=True)
            return

        pin_enabled = self.pin_check.isChecked()
        pin = self.pin_edit.text().strip()
        if pin_enabled:
            if not (pin.isdigit() and 6 <= len(pin) <= 12):
                self._set_status("PIN must be 6-12 digits.", error=True)
                return
            if pin != self.pin_confirm.text().strip():
                self._set_status("PINs do not match.", error=True)
                return
            try:
                if not PINAuthenticationSystem().set_user_pin(
                    self.pipeline.username, pin
                ):
                    self._set_status("PIN must be 6-12 digits.", error=True)
                    return
            except Exception as exc:  # noqa: BLE001
                self._set_status(f"Could not save the PIN: {exc}", error=True)
                return

        autostart_note = "not enabled"
        if self.autostart_check.isChecked():
            ok, message = WindowsIntegration().install_autostart(
                mode="guard", user=self.pipeline.username
            )
            if ok:
                autostart_note = "enabled"
            else:
                autostart_note = f"could not be enabled ({message})"

        self.summary_label.setText(
            f"Profile: {self.pipeline.username}\n"
            f"Samples: {self.result.samples_used}\n"
            f"Threshold: {self.result.threshold:.2f}\n"
            f"Consistency: {self.result.intra_similarity:.2f}\n"
            f"PIN fallback: {'set' if pin_enabled else 'not set'}\n"
            f"Start at sign-in: {autostart_note}\n\n"
            "The profile is encrypted and stored on this PC only."
        )
        self.exit_code = 0
        self.stack.setCurrentIndex(3)
        self._update_navigation()
        self._set_status("Setup complete.")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _set_status(self, message: str, error: bool = False) -> None:
        self.status_label.setText(message)
        self.status_label.setStyleSheet(
            "color: #ff5c72;" if error else "color: #93a1bd;"
        )

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        busy = (
            self._warmup_thread is not None
            or self._record_thread is not None
            or self._enroll_thread is not None
        )
        if busy:
            event.ignore()
            self._set_status("Please wait for the current step to finish.", error=True)
            return
        if self.exit_code != 0:
            self.exit_code = 1
        super().closeEvent(event)


def run_setup_wizard(
    config: Optional[SystemConfig] = None,
    username: str = "",
    device: Optional[int] = None,
) -> int:
    """Show the first-run wizard and return an exit code."""
    app = QApplication.instance() or QApplication([sys.argv[0]])
    apply_app_identity(app)
    wizard = SetupWizard(config=config, username=username, device=device)
    apply_window_icon(wizard)
    wizard.show()
    app.exec_()
    return wizard.exit_code

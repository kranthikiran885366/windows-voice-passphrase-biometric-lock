"""
Voice assistant panel for VoxLock.

Integrates the animated 3D character, live speech transcript, microphone
controls, and conversation history into a single PySide6 panel. Designed to
be embedded in the lock screen or shown as a standalone voice-assistant
window.

All voice interaction is opt-in: the microphone is off by default and the
user must explicitly enable it. No audio is recorded or transmitted without
user action.
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QTimer, Qt, Signal, Slot
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from config.branding import APP_NAME, PUBLISHER, VERSION
from ui.styles import COLORS, STYLESHEET
from ui.voice_character import (
    STATE_FAILURE,
    STATE_IDLE,
    STATE_LISTENING,
    STATE_SPEAKING,
    STATE_SUCCESS,
    STATE_THINKING,
    VoiceCharacterWidget,
)
from voice_auth.nlu_engine import NLUEngine, NLUResult
from voice_auth.stt_engine import STTEngine, STTResult


class TranscriptBubble(QFrame):
    """A single transcript message bubble."""

    def __init__(self, text: str, speaker: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("transcriptBubble")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(4)

        speaker_label = QLabel(speaker.upper())
        speaker_label.setObjectName("transcriptSpeaker")
        speaker_label.setStyleSheet(
            f"color: {COLORS['muted']}; font-size: 10px; font-weight: 700;"
        )
        layout.addWidget(speaker_label)

        text_label = QLabel(text)
        text_label.setObjectName("transcriptText")
        text_label.setWordWrap(True)
        text_label.setStyleSheet(
            f"color: {COLORS['text']}; font-size: 13px; background: transparent;"
        )
        layout.addWidget(text_label)

        # Colored left border based on speaker
        if speaker == "user":
            self.setStyleSheet(
                f"QFrame#transcriptBubble {{ background-color: {COLORS['surface_alt']}; "
                f"border-left: 3px solid {COLORS['accent']}; border-radius: 8px; }}"
            )
        else:
            self.setStyleSheet(
                f"QFrame#transcriptBubble {{ background-color: {COLORS['surface']}; "
                f"border-left: 3px solid {COLORS['success']}; border-radius: 8px; }}"
            )


class VoiceAssistantPanel(QWidget):
    """Voice assistant panel: character, transcript, microphone controls."""

    # Emitted when the user requests voice authentication
    voice_auth_requested = Signal()
    # Emitted when the user asks to open an app
    open_app_requested = Signal(str)
    # Emitted when the user asks to lock the workstation
    lock_requested = Signal()
    # Emitted when the character state changes
    character_state_changed = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("voiceAssistantPanel")
        self.setStyleSheet(STYLESHEET)

        self._stt = STTEngine()
        self._nlu = NLUEngine()
        self._listening = False
        self._voice_enabled = True
        self._muted = False

        self._build_ui()

        # Transcript auto-clear timer (optional)
        self._clear_timer = QTimer(self)
        self._clear_timer.setSingleShot(True)
        self._clear_timer.timeout.connect(self._maybe_clear_transcript)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 16, 20, 16)
        root.setSpacing(14)

        # Header
        header = QHBoxLayout()
        brand = QLabel(f"{APP_NAME} Voice")
        brand.setObjectName("brand")
        brand.setStyleSheet(f"font-size: 18px; font-weight: 700; color: {COLORS['text']};")
        header.addWidget(brand)
        header.addStretch(1)

        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("hint")
        self.status_label.setStyleSheet(f"color: {COLORS['muted']};")
        header.addWidget(self.status_label)
        root.addLayout(header)

        # Main content: character + transcript
        content = QHBoxLayout()
        content.setSpacing(16)

        # Character panel
        char_panel = QFrame()
        char_panel.setObjectName("card")
        char_panel.setFixedWidth(320)
        char_layout = QVBoxLayout(char_panel)
        char_layout.setContentsMargins(16, 16, 16, 16)
        char_layout.setSpacing(12)

        char_title = QLabel("VoxLock Companion")
        char_title.setObjectName("subtitle")
        char_title.setStyleSheet(f"color: {COLORS['muted']}; font-size: 12px;")
        char_layout.addWidget(char_title)

        self.character = VoiceCharacterWidget()
        self.character.set_state(STATE_IDLE)
        self.character.state_changed.connect(self._on_character_state_changed)
        char_layout.addWidget(self.character, 1)

        # Microphone control
        mic_row = QHBoxLayout()
        self.mic_button = QPushButton("Enable Microphone")
        self.mic_button.setObjectName("secondary")
        self.mic_button.setCheckable(True)
        self.mic_button.setChecked(False)
        self.mic_button.clicked.connect(self._toggle_microphone)
        mic_row.addWidget(self.mic_button)
        char_layout.addLayout(mic_row)

        # Voice enable toggle
        self.voice_check = QCheckBox("Voice responses enabled")
        self.voice_check.setChecked(True)
        self.voice_check.toggled.connect(self._toggle_voice)
        char_layout.addWidget(self.voice_check)

        # Mute toggle
        self.mute_check = QCheckBox("Mute character")
        self.mute_check.setChecked(False)
        self.mute_check.toggled.connect(self._toggle_mute)
        char_layout.addWidget(self.mute_check)

        content.addWidget(char_panel)

        # Transcript panel
        trans_panel = QFrame()
        trans_panel.setObjectName("card")
        trans_layout = QVBoxLayout(trans_panel)
        trans_layout.setContentsMargins(16, 16, 16, 16)
        trans_layout.setSpacing(10)

        trans_title = QLabel("Conversation")
        trans_title.setObjectName("subtitle")
        trans_title.setStyleSheet(f"color: {COLORS['muted']}; font-size: 12px;")
        trans_layout.addWidget(trans_title)

        self.transcript_scroll = QScrollArea()
        self.transcript_scroll.setWidgetResizable(True)
        self.transcript_scroll.setFrameShape(QFrame.NoFrame)

        self.transcript_container = QWidget()
        self.transcript_layout = QVBoxLayout(self.transcript_container)
        self.transcript_layout.setContentsMargins(0, 0, 0, 0)
        self.transcript_layout.setSpacing(8)
        self.transcript_layout.addStretch(1)
        self.transcript_scroll.setWidget(self.transcript_container)

        trans_layout.addWidget(self.transcript_scroll, 1)

        # Quick actions
        actions_row = QHBoxLayout()
        self.auth_button = QPushButton("Voice Authenticate")
        self.auth_button.clicked.connect(self._request_voice_auth)
        actions_row.addWidget(self.auth_button)

        self.lock_button = QPushButton("Lock Workstation")
        self.lock_button.clicked.connect(self._request_lock)
        actions_row.addWidget(self.lock_button)
        trans_layout.addLayout(actions_row)

        content.addWidget(trans_panel, 1)

        root.addLayout(content, 1)

        # Footer
        footer = QLabel(
            f"{APP_NAME} {VERSION} · {PUBLISHER} · Voice interaction is local-first; "
            "online STT fallback only when network is available."
        )
        footer.setObjectName("hint")
        footer.setWordWrap(True)
        footer.setStyleSheet(f"color: {COLORS['muted']}; font-size: 11px;")
        root.addWidget(footer)

    # ------------------------------------------------------------------
    # Microphone / voice control
    # ------------------------------------------------------------------

    @Slot(bool)
    def _toggle_microphone(self, checked: bool) -> None:
        self._listening = checked
        if checked:
            self.mic_button.setText("Disable Microphone")
            self.mic_button.setObjectName("")
            self.mic_button.setStyleSheet("")
            self.status_label.setText("Listening…")
            self.status_label.setStyleSheet(f"color: {COLORS['warning']};")
            self.character.set_listening()
            self._start_listening_loop()
        else:
            self.mic_button.setText("Enable Microphone")
            self.status_label.setText("Ready")
            self.status_label.setStyleSheet(f"color: {COLORS['muted']};")
            self.character.set_idle()
            self._stop_listening_loop()

    def _start_listening_loop(self) -> None:
        """Continuously listen and transcribe while microphone is enabled."""
        self._listen_once()

    def _stop_listening_loop(self) -> None:
        pass  # The loop stops on its own when _listening is False

    def _listen_once(self) -> None:
        if not self._listening or self._muted:
            return
        if not self._stt.is_available:
            self._add_transcript("VoxLock", "Speech recognition is not available on this system.")
            self.mic_button.setChecked(False)
            self._toggle_microphone(False)
            return

        self.character.set_listening()
        self.status_label.setText("Listening…")

        try:
            result = self._stt.transcribe_from_microphone(
                timeout=8.0,
                phrase_time_limit=7.0,
            )
        except Exception as exc:  # noqa: BLE001
            self._add_transcript("VoxLock", f"Microphone error: {exc}")
            self.character.set_idle()
            self.status_label.setText("Ready")
            if self._listening:
                QTimer.singleShot(1000, self._listen_once)
            return

        self._handle_stt_result(result)

        if self._listening and not self._muted:
            QTimer.singleShot(800, self._listen_once)

    def _handle_stt_result(self, result: STTResult) -> None:
        if not result.success or not result.text:
            if result.error:
                self._add_transcript("VoxLock", result.error or "I didn't catch that.")
            self.character.set_idle()
            return

        self._add_transcript("You", result.text)

        # NLU understanding
        nlu_result = self._nlu.understand(result.text)
        self._handle_nlu_result(nlu_result)

    def _handle_nlu_result(self, result: NLUResult) -> None:
        if not result.success and not result.intent:
            self._add_transcript("VoxLock", result.suggested_response or "I'm not sure I understood.")
            self.character.set_thinking()
            QTimer.singleShot(1500, lambda: self.character.set_idle())
            return

        # Speak the response
        if self._voice_enabled and not self._muted:
            self._speak(result.suggested_response or "Understood.")

        # Character state
        if result.intent == "open_app":
            self.character.set_speaking()
            self.open_app_requested.emit(result.entities.get("app_name", ""))
        elif result.intent == "lock":
            self.character.set_success()
            self.lock_requested.emit()
        elif result.intent == "authenticate":
            self.character.set_listening()
            self.voice_auth_requested.emit()
        elif result.intent == "cancel":
            self.character.set_idle()
        elif result.intent == "repeat":
            self.character.set_speaking()
        elif result.intent == "status":
            self.character.set_idle()
        elif result.intent == "help":
            self.character.set_speaking()
        else:
            self.character.set_idle()

        self.character_state_changed.emit(result.intent)

    def _speak(self, text: str) -> None:
        """Speak text via TTS and update character state."""
        if not self._voice_enabled or self._muted or not text:
            return
        self.character.set_speaking()
        try:
            from voice_bot.tts_engine import VoxLockTTS
            tts = VoxLockTTS()
            tts.speak(text, async_mode=True)
        except Exception as exc:  # noqa: BLE001
            # TTS failure is non-fatal; transcript still shows the response
            print(f"TTS error: {exc}")
        QTimer.singleShot(2000, lambda: self.character.set_idle())

    def _add_transcript(self, speaker: str, text: str) -> None:
        bubble = TranscriptBubble(text, speaker)
        # Insert before the stretch
        self.transcript_layout.insertWidget(
            self.transcript_layout.count() - 1, bubble
        )
        # Auto-scroll to bottom
        QTimer.singleShot(50, self._scroll_transcript)

        # Keep transcript bounded
        while self.transcript_layout.count() > 21:  # 20 bubbles + stretch
            item = self.transcript_layout.takeAt(0)
            if item and item.widget():
                item.widget().deleteLater()

    def _scroll_transcript(self) -> None:
        self.transcript_scroll.verticalScrollBar().setValue(
            self.transcript_scroll.verticalScrollBar().maximum()
        )

    def _maybe_clear_transcript(self) -> None:
        pass  # Reserved for future auto-clear

    # ------------------------------------------------------------------
    # Action handlers
    # ------------------------------------------------------------------

    def _on_character_state_changed(self, state: str) -> None:
        self.character_state_changed.emit(state)

    def _toggle_voice(self, enabled: bool) -> None:
        self._voice_enabled = enabled
        self.status_label.setText("Voice responses on" if enabled else "Voice responses off")

    def _toggle_mute(self, muted: bool) -> None:
        self._muted = muted
        self.status_label.setText("Muted" if muted else "Ready")

    def _request_voice_auth(self) -> None:
        self.character.set_listening()
        self.voice_auth_requested.emit()

    def _request_lock(self) -> None:
        self.character.set_success()
        self.lock_requested.emit()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_character_state(self, state: str) -> None:
        self.character.set_state(state)

    def enable_voice(self, enabled: bool) -> None:
        self._voice_enabled = enabled
        self.voice_check.setChecked(enabled)

    def set_muted(self, muted: bool) -> None:
        self._muted = muted
        self.mute_check.setChecked(muted)

    def speak(self, text: str) -> None:
        """Public method to make the character speak."""
        self._speak(text)

    def add_transcript(self, speaker: str, text: str) -> None:
        """Public method to add a transcript entry."""
        self._add_transcript(speaker, text)

    def is_listening(self) -> bool:
        return self._listening

    def is_voice_enabled(self) -> bool:
        return self._voice_enabled

    def is_muted(self) -> bool:
        return self._muted

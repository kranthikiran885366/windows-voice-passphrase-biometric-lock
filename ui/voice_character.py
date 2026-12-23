"""
Animated 3D voice character widget for VoxLock.

Renders a stylized 3D companion character using OpenGL (PyOpenGL + PySide6
QOpenGLWidget). No external 3D models, no web stack, no Qt3D dependency.

Animation states:
  - idle:        Neutral, subtle breathing, occasional blink
  - listening:   Blue tint, attentive, slight head tilt
  - speaking:    Green tint, lip-synced mouth, head nods with speech
  - thinking:    Yellow tint, head tilted, processing
  - success:     Bright green, smile, nod
  - failure:     Red, frown, head shake

Lip sync is driven by the microphone audio level (0..1) mapped to mouth
opening. Eye blinking, head movement, and breathing are timer-driven.
"""

from __future__ import annotations

import math
from typing import Optional

from OpenGL.GL import *
from OpenGL.GLU import *
from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from config.branding import APP_NAME

#: Character animation states
STATE_IDLE = "idle"
STATE_LISTENING = "listening"
STATE_SPEAKING = "speaking"
STATE_THINKING = "thinking"
STATE_SUCCESS = "success"
STATE_FAILURE = "failure"

#: State -> (r, g, b) tint color
STATE_COLORS = {
    STATE_IDLE: (0.4, 0.6, 1.0),      # Light blue
    STATE_LISTENING: (0.2, 0.5, 1.0), # Deeper blue
    STATE_SPEAKING: (0.2, 0.8, 0.4),  # Green
    STATE_THINKING: (1.0, 0.8, 0.2),  # Yellow
    STATE_SUCCESS: (0.3, 1.0, 0.3),   # Bright green
    STATE_FAILURE: (1.0, 0.3, 0.3),   # Red
}


class VoiceCharacterWidget(QOpenGLWidget):
    """OpenGL-rendered animated 3D voice character.

    The character is a stylized head with animated facial features. All
    animation is procedural: breathing, blinking, head movement, mouth
    opening for lip sync, and expression color changes.
    """

    # Emitted when the animation state changes
    state_changed = Signal(str)

    def __init__(self, parent: Optional["QWidget"] = None) -> None:
        fmt = QSurfaceFormat()
        fmt.setVersion(2, 1)
        fmt.setDepthBufferSize(24)
        fmt.setSamples(4)
        QSurfaceFormat.setDefaultFormat(fmt)

        super().__init__(parent)

        # Animation state
        self._state = STATE_IDLE
        self._audio_level = 0.0          # 0..1 microphone level
        self._animation_time = 0.0       # seconds
        self._blink_phase = 0.0          # blink cycle position
        self._blinking = False           # currently mid-blink
        self._head_dx = 0.0              # head side-to-side offset
        self._head_dy = 0.0              # head up-down offset
        self._mouth_open = 0.0           # 0..1 mouth aperture
        self._mouth_target = 0.0         # target mouth opening
        self._breathing_phase = 0.0      # breathing cycle

        # Timers
        self._anim_timer = QTimer(self)
        self._anim_timer.timeout.connect(self._tick)
        self._anim_timer.start(16)  # ~60 FPS

        self.setMinimumSize(260, 260)
        self._last_time: Optional[float] = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_state(self, state: str) -> None:
        """Set the character animation state."""
        if state not in (
            STATE_IDLE, STATE_LISTENING, STATE_SPEAKING,
            STATE_THINKING, STATE_SUCCESS, STATE_FAILURE,
        ):
            return
        if self._state != state:
            self._state = state
            self.state_changed.emit(state)
        self.update()

    def get_state(self) -> str:
        return self._state

    def set_audio_level(self, level: float) -> None:
        """Set microphone audio level (0..1) for lip sync."""
        self._audio_level = max(0.0, min(1.0, float(level)))
        if self._state == STATE_SPEAKING:
            self._mouth_target = self._audio_level
        self.update()

    def set_listening(self) -> None:
        self.set_state(STATE_LISTENING)

    def set_speaking(self) -> None:
        self.set_state(STATE_SPEAKING)

    def set_idle(self) -> None:
        self.set_state(STATE_IDLE)

    def set_thinking(self) -> None:
        self.set_state(STATE_THINKING)

    def set_success(self) -> None:
        self.set_state(STATE_SUCCESS)

    def set_failure(self) -> None:
        self.set_state(STATE_FAILURE)

    # ------------------------------------------------------------------
    # QOpenGLWidget overrides
    # ------------------------------------------------------------------

    def initializeGL(self) -> None:
        glClearColor(0.04, 0.06, 0.12, 1.0)
        glClearDepth(1.0)
        glEnable(GL_DEPTH_TEST)
        glDepthFunc(GL_LEQUAL)
        glEnable(GL_LIGHTING)
        glEnable(GL_LIGHT0)
        glEnable(GL_COLOR_MATERIAL)
        glEnable(GL_NORMALIZE)
        glShadeModel(GL_SMOOTH)

        # Position a soft light source
        glLightfv(GL_LIGHT0, GL_POSITION, (2.0, 4.0, 3.0, 0.0))
        glLightfv(GL_LIGHT0, GL_DIFFUSE, (1.0, 1.0, 1.0, 1.0))
        glLightfv(GL_LIGHT0, GL_AMBIENT, (0.3, 0.3, 0.4, 1.0))

        glHint(GL_PERSPECTIVE_CORRECTION_HINT, GL_NICEST)

    def resizeGL(self, width: int, height: int) -> None:
        if height == 0:
            height = 1
        glViewport(0, 0, width, height)
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        gluPerspective(45.0, width / height, 0.1, 50.0)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()

    def paintGL(self) -> None:
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT)
        glLoadIdentity()
        glTranslatef(0.0, 0.0, -6.5)

        # Camera: slight elevation looking down at character
        glRotatef(-15.0, 1.0, 0.0, 0.0)

        # Head movement offset
        glTranslatef(self._head_dx, self._head_dy, 0.0)

        # Breathing scale (subtle scale pulse)
        breath = 1.0 + 0.02 * math.sin(self._breathing_phase)
        glPushMatrix()
        glScalef(breath, breath, breath)

        self._draw_neck()
        self._draw_head()
        self._draw_eyes()
        self._draw_eyebrows()
        self._draw_mouth()

        glPopMatrix()

    # ------------------------------------------------------------------
    # Animation tick
    # ------------------------------------------------------------------

    def _tick(self) -> None:
        import time

        now = time.monotonic()
        if self._last_time is None:
            self._last_time = now
            return
        dt = now - self._last_time
        self._last_time = now
        if dt > 0.25:
            dt = 0.25  # Clamp after window freeze

        self._animation_time += dt
        self._breathing_phase += dt * 2.5

        # Update state-based animation
        if self._state == STATE_IDLE:
            self._update_idle(dt)
        elif self._state == STATE_LISTENING:
            self._update_listening(dt)
        elif self._state == STATE_SPEAKING:
            self._update_speaking(dt)
        elif self._state == STATE_THINKING:
            self._update_thinking(dt)
        elif self._state == STATE_SUCCESS:
            self._update_success(dt)
        elif self._state == STATE_FAILURE:
            self._update_failure(dt)

        # Smooth mouth toward target
        self._mouth_open += (self._mouth_target - self._mouth_open) * 0.15

        self.update()

    # ---- state animations ------------------------------------------------

    def _update_idle(self, dt: float) -> None:
        # Subtle head drift
        self._head_dx = 0.05 * math.sin(self._animation_time * 0.7)
        self._head_dy = 0.02 * math.cos(self._animation_time * 0.5)
        # Blink cycle
        self._blink_phase += dt * 1.2
        if self._blink_phase > 6.28:
            self._blink_phase = 0.0
        self._blinking = (self._blink_phase % 6.28) < 0.15
        self._mouth_target = 0.0

    def _update_listening(self, dt: float) -> None:
        # More attentive, slight tilt
        self._head_dx = 0.08 * math.sin(self._animation_time * 1.0)
        self._head_dy = 0.03 * math.sin(self._animation_time * 0.7)
        self._blink_phase += dt * 1.5
        if self._blink_phase > 6.28:
            self._blink_phase = 0.0
        self._blinking = (self._blink_phase % 6.28) < 0.12
        self._mouth_target = 0.05 + 0.03 * math.sin(self._animation_time * 2.0)

    def _update_speaking(self, dt: float) -> None:
        # Nod with speech rhythm
        self._head_dx = 0.03 * math.sin(self._animation_time * 1.5)
        self._head_dy = -0.04 * abs(math.sin(self._animation_time * 3.0))
        self._blink_phase += dt * 1.0
        if self._blink_phase > 6.28:
            self._blink_phase = 0.0
        self._blinking = (self._blink_phase % 6.28) < 0.08
        # Mouth driven by audio level (set externally)

    def _update_thinking(self, dt: float) -> None:
        # Tilt head, slower
        self._head_dx = 0.12 * math.sin(self._animation_time * 0.5)
        self._head_dy = 0.05 * math.cos(self._animation_time * 0.4)
        self._blink_phase += dt * 0.8
        if self._blink_phase > 6.28:
            self._blink_phase = 0.0
        self._blinking = (self._blink_phase % 6.28) < 0.1
        self._mouth_target = 0.0

    def _update_success(self, dt: float) -> None:
        # Nod once, then hold
        self._head_dx = 0.0
        self._head_dy = -0.08 * max(0.0, math.sin(self._animation_time * 2.0))
        self._blinking = False
        self._mouth_target = 0.15  # Smile

    def _update_failure(self, dt: float) -> None:
        # Shake head side to side
        self._head_dx = 0.10 * math.sin(self._animation_time * 4.0)
        self._head_dy = 0.0
        self._blinking = False
        self._mouth_target = -0.05  # Frown

    # ---- drawing ---------------------------------------------------------

    def _set_state_color(self) -> None:
        r, g, b = STATE_COLORS.get(self._state, STATE_COLORS[STATE_IDLE])
        glColor3f(r, g, b)

    def _draw_neck(self) -> None:
        glPushMatrix()
        glTranslatef(0.0, -1.15, 0.0)
        glRotatef(-90.0, 1.0, 0.0, 0.0)
        quad = gluNewQuadric()
        gluQuadricNormals(quad, GLU_SMOOTH)
        self._set_state_color()
        gluCylinder(quad, 0.42, 0.42, 0.75, 16, 4)
        gluDeleteQuadric(quad)
        glPopMatrix()

    def _draw_head(self) -> None:
        glPushMatrix()
        glTranslatef(0.0, 0.0, 0.0)
        quad = gluNewQuadric()
        gluQuadricNormals(quad, GLU_SMOOTH)
        gluQuadricTexture(quad, GL_TRUE)
        self._set_state_color()
        gluSphere(quad, 1.0, 32, 32)
        gluDeleteQuadric(quad)
        glPopMatrix()

    def _draw_eyes(self) -> None:
        # Left and right eye whites
        glPushMatrix()
        glTranslatef(-0.32, 0.18, 0.88)
        glColor3f(1.0, 1.0, 1.0)
        quad = gluNewQuadric()
        gluSphere(quad, 0.14, 16, 16)
        gluDeleteQuadric(quad)

        glTranslatef(0.64, 0.0, 0.0)
        gluSphere(quad, 0.14, 16, 16)
        gluDeleteQuadric(quad)
        glPopMatrix()

        # Pupils (unless blinking)
        if not self._blinking:
            # Pupil follows head direction slightly
            px = 0.03 * self._head_dx
            py = 0.02 * self._head_dy

            glPushMatrix()
            glTranslatef(-0.32 + px, 0.18 + py, 0.92)
            glColor3f(0.05, 0.05, 0.15)
            quad = gluNewQuadric()
            gluSphere(quad, 0.055, 12, 12)
            gluDeleteQuadric(quad)

            glTranslatef(0.64, 0.0, 0.0)
            gluSphere(quad, 0.055, 12, 12)
            gluDeleteQuadric(quad)
            glPopMatrix()

        # Eyelids when blinking
        if self._blinking:
            glPushMatrix()
            glTranslatef(-0.32, 0.18, 0.885)
            glRotatef(90.0, 1.0, 0.0, 0.0)
            glColor3f(*STATE_COLORS.get(self._state, STATE_COLORS[STATE_IDLE]))
            quad = gluNewQuadric()
            gluDisk(quad, 0.0, 0.14, 16, 4)
            gluDeleteQuadric(quad)

            glTranslatef(0.64, 0.0, 0.0)
            gluDisk(quad, 0.0, 0.14, 16, 4)
            gluDeleteQuadric(quad)
            glPopMatrix()

    def _draw_eyebrows(self) -> None:
        # Expressions modify eyebrow position
        brow_y_offset = 0.0
        if self._state == STATE_FAILURE:
            brow_y_offset = -0.04  # Angry/sad
        elif self._state == STATE_SUCCESS:
            brow_y_offset = 0.03   # Happy
        elif self._state == STATE_THINKING:
            brow_y_offset = -0.02  # Concerned

        glPushMatrix()
        glLineWidth(2.5)
        glBegin(GL_LINES)
        glColor3f(0.15, 0.15, 0.25)
        # Left brow
        glVertex3f(-0.42, 0.34 + brow_y_offset, 0.90)
        glVertex3f(-0.22, 0.30 + brow_y_offset, 0.90)
        # Right brow
        glVertex3f(0.42, 0.34 + brow_y_offset, 0.90)
        glVertex3f(0.22, 0.30 + brow_y_offset, 0.90)
        glEnd()
        glPopMatrix()

    def _draw_mouth(self) -> None:
        glPushMatrix()
        glTranslatef(0.0, -0.28, 0.92)

        # Base mouth color (darker than skin)
        glColor3f(0.15, 0.15, 0.25)

        # Mouth opening driven by _mouth_open (0..1)
        open_amount = self._mouth_open
        lip_height = 0.06 + 0.10 * open_amount  # base + open

        # Mouth width varies slightly with expression
        width = 0.30
        if self._state == STATE_SUCCESS:
            width = 0.42
        elif self._state == STATE_FAILURE:
            width = 0.22

        # Upper lip
        glBegin(GL_LINE_STRIP)
        for i in range(9):
            t = i / 8.0
            x = -width + t * width * 2
            y = lip_height * 0.3 * math.sin(t * math.pi)
            glVertex3f(x, y, 0.0)
        glEnd()

        # Lower lip (moves down with open_amount)
        glBegin(GL_LINE_STRIP)
        for i in range(9):
            t = i / 8.0
            x = -width + t * width * 2
            y = -lip_height - 0.02 * math.sin(t * math.pi)
            glVertex3f(x, y, 0.0)
        glEnd()

        # Interior of mouth (visible when open)
        if open_amount > 0.15:
            glColor3f(0.05, 0.05, 0.10)
            glBegin(GL_QUADS)
            glVertex3f(-width * 0.7, 0.0, 0.01)
            glVertex3f(width * 0.7, 0.0, 0.01)
            glVertex3f(width * 0.7, -lip_height * 0.6, 0.01)
            glVertex3f(-width * 0.7, -lip_height * 0.6, 0.01)
            glEnd()

        glPopMatrix()

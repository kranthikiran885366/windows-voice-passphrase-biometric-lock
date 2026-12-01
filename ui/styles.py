"""Qt stylesheet for the VoxLock window."""

COLORS = {
    "background": "#0b1020",
    "surface": "#121a2f",
    "surface_alt": "#0f1628",
    "border": "#243252",
    "text": "#e8edf7",
    "muted": "#93a1bd",
    "accent": "#5b8cff",
    "accent_hover": "#7aa2ff",
    "success": "#3ddc97",
    "danger": "#ff5c72",
    "warning": "#ffc857",
}

STYLESHEET = f"""
QMainWindow, QWidget#root {{
    background-color: {COLORS['background']};
    color: {COLORS['text']};
}}

QFrame#card {{
    background-color: {COLORS['surface']};
    border: 1px solid {COLORS['border']};
    border-radius: 16px;
}}

QLabel {{
    color: {COLORS['text']};
    background: transparent;
}}

QLabel#brand {{
    color: {COLORS['text']};
    font-size: 22px;
    font-weight: 700;
    letter-spacing: 1px;
}}

QLabel#subtitle {{
    color: {COLORS['muted']};
    font-size: 12px;
    letter-spacing: 2px;
}}

QLabel#status {{
    color: {COLORS['text']};
    font-size: 24px;
    font-weight: 600;
}}

QLabel#statusSuccess {{ color: {COLORS['success']}; font-size: 24px; font-weight: 600; }}
QLabel#statusDanger {{ color: {COLORS['danger']}; font-size: 24px; font-weight: 600; }}
QLabel#statusWarning {{ color: {COLORS['warning']}; font-size: 22px; font-weight: 600; }}

QLabel#prompt {{
    color: {COLORS['text']};
    background-color: {COLORS['surface_alt']};
    border: 1px solid {COLORS['border']};
    border-radius: 10px;
    padding: 16px 18px;
    font-size: 16px;
    font-style: italic;
}}

QLabel#hint {{
    color: {COLORS['muted']};
    font-size: 13px;
}}

QLabel#attempts {{
    color: {COLORS['muted']};
    font-size: 12px;
}}

QProgressBar#micLevel {{
    background-color: {COLORS['surface_alt']};
    border: 1px solid {COLORS['border']};
    border-radius: 5px;
    height: 10px;
    text-align: center;
}}
QProgressBar#micLevel::chunk {{
    background-color: {COLORS['accent']};
    border-radius: 4px;
}}

QPushButton {{
    background-color: {COLORS['accent']};
    color: #ffffff;
    border: none;
    border-radius: 8px;
    padding: 12px 20px;
    font-size: 14px;
    font-weight: 600;
}}
QPushButton:hover {{ background-color: {COLORS['accent_hover']}; }}
QPushButton:pressed {{ background-color: #4672d6; }}
QPushButton:focus {{
    border: 2px solid {COLORS['text']};
    padding: 10px 18px;
}}
QPushButton:disabled {{
    background-color: #26304a;
    color: {COLORS['muted']};
}}

QPushButton#secondary {{
    background-color: transparent;
    color: {COLORS['text']};
    border: 1px solid {COLORS['border']};
}}
QPushButton#secondary:hover {{
    border-color: {COLORS['accent']};
    color: {COLORS['accent_hover']};
}}

QLineEdit {{
    background-color: {COLORS['surface_alt']};
    color: {COLORS['text']};
    border: 1px solid {COLORS['border']};
    border-radius: 8px;
    padding: 10px 12px;
    font-size: 16px;
    letter-spacing: 6px;
}}
QLineEdit:focus {{ border-color: {COLORS['accent']}; }}

QLineEdit#textInput {{
    letter-spacing: 0px;
    font-size: 15px;
}}

QComboBox {{
    background-color: {COLORS['surface_alt']};
    color: {COLORS['text']};
    border: 1px solid {COLORS['border']};
    border-radius: 8px;
    padding: 9px 12px;
    font-size: 14px;
}}
QComboBox:focus {{ border-color: {COLORS['accent']}; }}
QComboBox QAbstractItemView {{
    background-color: {COLORS['surface']};
    color: {COLORS['text']};
    selection-background-color: {COLORS['accent']};
    border: 1px solid {COLORS['border']};
}}

QCheckBox {{
    color: {COLORS['text']};
    font-size: 14px;
    spacing: 10px;
}}
QCheckBox::indicator {{
    width: 18px;
    height: 18px;
    border-radius: 4px;
    border: 1px solid {COLORS['border']};
    background-color: {COLORS['surface_alt']};
}}
QCheckBox::indicator:checked {{
    background-color: {COLORS['accent']};
    border-color: {COLORS['accent']};
}}
QCheckBox:focus {{
    color: {COLORS['accent_hover']};
}}
QCheckBox::indicator:focus {{
    border: 2px solid {COLORS['text']};
}}

QFrame#divider {{
    background-color: {COLORS['border']};
    max-height: 1px;
    border: none;
}}
"""

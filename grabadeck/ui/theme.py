"""Tema oscuro y utilidades para botones que "brillan"."""
from PySide6.QtWidgets import QWidget

ACCENT_A = "#2fb8ff"   # deck A
ACCENT_B = "#ff8a3d"   # deck B
REC_RED = "#ff3b4e"

STYLESHEET = f"""
* {{ font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 10pt; color: #e8eaf0; }}
QMainWindow, QWidget#root {{ background: #121419; }}
QTabWidget::pane {{ border: 1px solid #262a33; border-radius: 8px; background: #171a20; }}
QTabBar::tab {{ background: #1c2028; padding: 9px 22px; margin-right: 2px; border-top-left-radius: 8px;
               border-top-right-radius: 8px; color: #9aa3b5; font-weight: 600; }}
QTabBar::tab:selected {{ background: #262b36; color: #ffffff; }}
QGroupBox {{ border: 1px solid #2a2f3a; border-radius: 8px; margin-top: 14px; padding: 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: #9aa3b5; }}
QPushButton {{ background: #232833; border: 1px solid #343b48; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover {{ background: #2b3240; }}
QPushButton:pressed {{ background: #1a1e26; }}
QPushButton:disabled {{ color: #5b6372; }}
QPushButton[role="transport"] {{ font-weight: 700; min-height: 34px; }}
QPushButton[lit="true"] {{ background: #1f3d2a; border: 2px solid #3dff8a; color: #d9ffe8; }}
QPushButton[lit="true"][deck="0"] {{ background: #12364a; border: 2px solid {ACCENT_A}; color: #e6f7ff; }}
QPushButton[lit="true"][deck="1"] {{ background: #4a2a12; border: 2px solid {ACCENT_B}; color: #fff0e6; }}
QPushButton[pad="true"] {{ min-width: 46px; min-height: 38px; font-weight: 700; color: #7d8696; }}
QPushButton[pad="true"][lit="true"] {{ color: #ffffff; }}
QPushButton[flash="true"] {{ background: #ffffff; color: #111; }}
QPushButton#recButton {{ background: #3a1218; border: 2px solid #7a2430; color: #ffb3bd; font-size: 14pt;
                         font-weight: 800; min-height: 54px; border-radius: 27px; }}
QPushButton#recButton[lit="true"] {{ background: {REC_RED}; border: 2px solid #ffd0d6; color: white; }}
QPushButton#saveButton {{ font-size: 12pt; font-weight: 700; min-height: 54px; border-radius: 27px; }}
QPushButton#saveButton[lit="true"] {{ background: #1f3d2a; border: 2px solid #3dff8a; color: #d9ffe8; }}
QPushButton:checked {{ background: #1f3d2a; border: 2px solid #3dff8a; color: #d9ffe8; }}
QPushButton[deck="0"]:checked {{ background: #12364a; border: 2px solid {ACCENT_A}; color: #e6f7ff; }}
QPushButton[deck="1"]:checked {{ background: #4a2a12; border: 2px solid {ACCENT_B}; color: #fff0e6; }}
QPushButton#bigPlay {{ background: #1fd17a; color: #07130c; font-weight: 800; font-size: 11pt; border: none;
                      border-radius: 17px; padding: 7px 18px; }}
QPushButton#bigPlay:hover {{ background: #3dff8a; }}
QPushButton#stopButton {{ font-size: 12pt; font-weight: 700; min-height: 54px; border-radius: 27px; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{ background: #1c2028; border: 1px solid #343b48;
    border-radius: 5px; padding: 4px 6px; }}
QComboBox QAbstractItemView {{ background: #1c2028; selection-background-color: #2f3a4f; }}
QTreeView, QListWidget, QTableWidget, QTableView {{ background: #15181e; alternate-background-color: #191c23;
    border: 1px solid #2a2f3a; border-radius: 6px; selection-background-color: #2a4a6e; gridline-color: #232833; }}
QHeaderView::section {{ background: #1c2028; color: #9aa3b5; border: none; padding: 5px; }}
QWidget[browseFocus="true"] {{ border: 2px solid #3dff8a; }}
QSlider::groove:horizontal {{ height: 6px; background: #2a2f3a; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 18px; margin: -7px 0; background: #d0d5df; border-radius: 4px; }}
QSlider::groove:vertical {{ width: 6px; background: #2a2f3a; border-radius: 3px; }}
QSlider::handle:vertical {{ height: 14px; margin: 0 -8px; background: #d0d5df; border-radius: 4px; }}
QLabel[class="title"] {{ font-size: 13pt; font-weight: 700; }}
QLabel[class="muted"] {{ color: #8a93a5; }}
QLabel[class="big"] {{ font-size: 20pt; font-weight: 700; font-family: 'Consolas', monospace; }}
QStatusBar {{ background: #0e1014; color: #9aa3b5; }}
QCheckBox::indicator {{ width: 16px; height: 16px; }}
"""


def set_prop(widget: QWidget, name: str, value) -> None:
    """Cambia una propiedad dinámica y vuelve a aplicar el estilo (solo si cambió)."""
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    st = widget.style()
    st.unpolish(widget)
    st.polish(widget)
    widget.update()


def set_lit(widget: QWidget, on: bool) -> None:
    set_prop(widget, "lit", "true" if on else "false")

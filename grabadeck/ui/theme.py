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
QPushButton[pad="true"] {{ min-width: 26px; min-height: 30px; padding: 4px 2px; font-weight: 700; color: #7d8696; }}
QPushButton[padExtra="true"] {{ background: #1b1f27; border-style: dashed; }}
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
QWidget[dropTarget="true"] {{ border: 2px dashed #3dff8a; border-radius: 8px; }}
QSlider::groove:horizontal {{ height: 6px; background: #2a2f3a; border-radius: 3px; }}
QSlider::handle:horizontal {{ width: 18px; margin: -7px 0; background: #d0d5df; border-radius: 4px; }}
QSlider::groove:vertical {{ width: 6px; background: #2a2f3a; border-radius: 3px; }}
QSlider::handle:vertical {{ height: 14px; margin: 0 -8px; background: #d0d5df; border-radius: 4px; }}
QLabel[class="title"] {{ font-size: 13pt; font-weight: 700; }}
QLabel[class="muted"] {{ color: #8a93a5; }}
QLabel[class="big"] {{ font-size: 20pt; font-weight: 700; font-family: 'Consolas', monospace; }}
QMenu {{ background: #1c2028; border: 1px solid #3a4252; padding: 4px; color: #e8eaf0; }}
QMenu::item {{ padding: 6px 26px 6px 22px; border-radius: 4px; color: #e8eaf0; background: transparent; }}
QMenu::item:selected {{ background: #2a4a6e; color: #ffffff; }}
QMenu::item:disabled {{ color: #8a93a5; }}
QMenu::separator {{ height: 1px; background: #343b48; margin: 4px 8px; }}
QMenu::right-arrow {{ width: 10px; height: 10px; }}
QToolTip {{ background: #262b36; color: #f0f2f7; border: 1px solid #4a5366; padding: 5px; }}
QDialog, QMessageBox, QInputDialog {{ background: #171a20; }}
QMessageBox QLabel, QInputDialog QLabel, QDialog QLabel {{ color: #e8eaf0; }}
QPushButton#clipLed {{ background: #2a1418; border: 1px solid #5a2a32; color: #8a5a62; font-weight: 800;
                      min-width: 52px; padding: 3px 8px; }}
QPushButton#clipLed[lit="true"] {{ background: #ff3b4e; border: 2px solid #ffd0d6; color: #ffffff; }}
QScrollBar:vertical {{ background: #15181e; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #3a4252; min-height: 30px; border-radius: 5px; margin: 2px; }}
QScrollBar:horizontal {{ background: #15181e; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: #3a4252; min-width: 30px; border-radius: 5px; margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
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


def dark_palette():
    """Paleta oscura para TODO lo que Qt dibuja (menús, diálogos, tooltips, listas),
    así ningún elemento queda con fondo claro y texto claro."""
    from PySide6.QtGui import QColor, QPalette
    pal = QPalette()
    c = {
        QPalette.Window: "#171a20", QPalette.WindowText: "#e8eaf0", QPalette.Base: "#15181e",
        QPalette.AlternateBase: "#191c23", QPalette.ToolTipBase: "#262b36", QPalette.ToolTipText: "#f0f2f7",
        QPalette.Text: "#e8eaf0", QPalette.Button: "#232833", QPalette.ButtonText: "#e8eaf0",
        QPalette.BrightText: "#ffffff", QPalette.Highlight: "#2a4a6e", QPalette.HighlightedText: "#ffffff",
        QPalette.Link: "#2fb8ff", QPalette.PlaceholderText: "#7d8696",
    }
    for role, color in c.items():
        pal.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor("#6b7385"))
    return pal


def shrinkable(*labels) -> None:
    """Textos largos (títulos de canciones, rutas, avisos) se recortan en vez de
    obligar a la ventana a ser más ancha que la pantalla."""
    from PySide6.QtWidgets import QSizePolicy
    for lb in labels:
        if lb is None:
            continue
        lb.setMinimumWidth(1)          # 1, no 0: con 0 Qt vuelve a usar el ancho del texto
        sp = lb.sizePolicy()
        sp.setHorizontalPolicy(QSizePolicy.Ignored)
        lb.setSizePolicy(sp)
        lb.updateGeometry()            # que los layouts recalculen sin el ancho del texto

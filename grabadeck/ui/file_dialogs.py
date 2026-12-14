"""Ventanas para elegir archivos y carpetas.

* Recuerdan la última carpeta usada (por propósito: música, guardar grabaciones,
  listas…), así no hay que navegar desde C:\\ o D:\\ cada vez.
* Flechas de navegación blancas (atrás, adelante, carpeta superior) que contrastan
  con el fondo.
* «Importar playlist» solo acepta carpetas que contengan archivos de audio y ninguna
  subcarpeta (se puede navegar por cualquier carpeta para llegar a ellas).
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (QDialogButtonBox, QFileDialog, QLabel, QPushButton, QToolButton,
                               QWidget)

from ..player.decoder import is_audio
from .icons import icon

AUDIO_FILTER = "Audio (*.mp3 *.wav *.flac *.ogg *.opus *.aiff *.aif *.m4a *.aac *.wma)"
_settings = None

_TOOL_ICONS = {"backButton": ("back", "Atrás"), "forwardButton": ("forward", "Adelante"),
               "toParentButton": ("parent", "Carpeta superior"), "newFolderButton": ("newfolder", "Nueva carpeta"),
               "listModeButton": ("listmode", "Vista de lista"), "detailModeButton": ("detailmode", "Vista de detalles")}


def configure(settings) -> None:
    """La ventana principal pasa la configuración para recordar las carpetas."""
    global _settings
    _settings = settings


def _dirs() -> dict:
    if _settings is None:
        return {}
    return _settings.section("dialogs")


def last_dir(key: str, fallback: str = "") -> str:
    d = _dirs().get(key) or fallback or (_dirs().get("music") or "")
    if d and Path(d).is_dir():
        return d
    music = Path.home() / "Music"
    return str(music if music.is_dir() else Path.home())


def remember(key: str, folder: str) -> None:
    if not folder or _settings is None:
        return
    _dirs()[key] = str(folder)
    try:
        _settings.save()
    except OSError:
        pass


def _style(dlg: QFileDialog) -> None:
    for name, (icon_name, tip) in _TOOL_ICONS.items():
        btn = dlg.findChild(QToolButton, name)
        if btn is not None:
            btn.setIcon(icon(icon_name))
            btn.setIconSize(QSize(20, 20))
            btn.setToolTip(tip)
            btn.setStyleSheet("QToolButton { background:#2b3240; border:1px solid #4a5366; border-radius:5px;"
                              " padding:3px; } QToolButton:hover { background:#3a4458; }"
                              " QToolButton:disabled { background:#1c2028; border-color:#2a2f3a; }")


def _make(parent: QWidget, title: str, directory: str, name_filter: str = "") -> QFileDialog:
    dlg = QFileDialog(parent, title, directory, name_filter)
    dlg.setOption(QFileDialog.DontUseNativeDialog, True)
    dlg.resize(860, 560)
    _style(dlg)
    return dlg


# ---------------------------------------------------------------------- abrir
def open_files(parent: QWidget, title: str, key: str = "music", name_filter: str = AUDIO_FILTER) -> list[str]:
    dlg = _make(parent, title, last_dir(key), name_filter)
    dlg.setFileMode(QFileDialog.ExistingFiles)
    if not dlg.exec():
        return []
    files = dlg.selectedFiles()
    if files:
        remember(key, str(Path(files[0]).parent))
    return files


def open_file(parent: QWidget, title: str, key: str = "music", name_filter: str = AUDIO_FILTER) -> str:
    dlg = _make(parent, title, last_dir(key), name_filter)
    dlg.setFileMode(QFileDialog.ExistingFile)
    if not dlg.exec() or not dlg.selectedFiles():
        return ""
    path = dlg.selectedFiles()[0]
    remember(key, str(Path(path).parent))
    return path


def existing_dir(parent: QWidget, title: str, key: str = "music", start: str = "") -> str:
    dlg = _make(parent, title, start or last_dir(key))
    dlg.setFileMode(QFileDialog.Directory)
    dlg.setOption(QFileDialog.ShowDirsOnly, True)
    if not dlg.exec() or not dlg.selectedFiles():
        return ""
    folder = dlg.selectedFiles()[0]
    remember(key, folder)
    return folder


def save_file(parent: QWidget, title: str, key: str, filename: str, filters: list[str],
              selected: str = "") -> tuple[str, str]:
    dlg = _make(parent, title, last_dir(key), ";;".join(filters))
    dlg.setAcceptMode(QFileDialog.AcceptSave)
    dlg.setFileMode(QFileDialog.AnyFile)
    if selected:
        dlg.selectNameFilter(selected)
    dlg.selectFile(filename)
    if not dlg.exec() or not dlg.selectedFiles():
        return "", ""
    path = dlg.selectedFiles()[0]
    remember(key, str(Path(path).parent))
    return path, dlg.selectedNameFilter()


# ---------------------------------------------------------------------- importar playlist (carpeta)
def folder_status(folder: str) -> tuple[bool, str, int]:
    """¿Se puede importar esta carpeta como playlist? (ok, motivo, nº de canciones).
    Solo carpetas con archivos de audio y SIN subcarpetas."""
    p = Path(folder)
    if not p.is_dir():
        return False, "", 0
    try:
        entries = list(p.iterdir())
    except OSError:
        return False, "No se puede leer esta carpeta.", 0
    subdirs = [e for e in entries if e.is_dir() and not e.name.startswith(".")]
    audio = [e for e in entries if e.is_file() and is_audio(e)]
    if subdirs:
        return False, (f"«{p.name}» tiene subcarpetas: entra a la carpeta que contiene solo las canciones."), len(audio)
    if not audio:
        return False, f"«{p.name}» no contiene archivos de audio.", 0
    return True, f"\u2714 «{p.name}» se puede importar: {len(audio)} canción(es).", len(audio)


def pick_playlist_folder(parent: QWidget) -> str:
    """Navegar libremente y elegir una carpeta que solo contenga audios."""
    dlg = _make(parent, "Importar playlist desde una carpeta", last_dir("import"))
    dlg.setFileMode(QFileDialog.Directory)
    dlg.setOption(QFileDialog.ShowDirsOnly, False)   # ver también los audios ayuda a reconocer la carpeta
    dlg.setNameFilter(AUDIO_FILTER)
    dlg.setLabelText(QFileDialog.Accept, "Importar")
    info = QLabel("")
    info.setWordWrap(True)
    lay = dlg.layout()
    if lay is not None:
        lay.addWidget(info, lay.rowCount(), 0, 1, -1)
    box = dlg.findChild(QDialogButtonBox)
    accept: Optional[QPushButton] = box.button(QDialogButtonBox.Open) if box else None
    if accept is None and box is not None:
        accept = box.button(QDialogButtonBox.Save)

    def current_folder() -> str:
        sel = dlg.selectedFiles()
        cand = sel[0] if sel else dlg.directory().absolutePath()
        if not Path(cand).is_dir():
            cand = dlg.directory().absolutePath()
        return cand

    def validate(*_):
        ok, msg, _n = folder_status(current_folder())
        info.setText(msg or "Navega hasta la carpeta que contiene las canciones de la playlist.")
        info.setStyleSheet("color:#3dff8a;" if ok else "color:#ffd23d;")
        if accept is not None:
            accept.setEnabled(ok)

    dlg.directoryEntered.connect(validate)
    dlg.currentChanged.connect(validate)
    dlg.filterSelected.connect(validate)
    validate()
    while True:
        if not dlg.exec():
            return ""
        folder = current_folder()
        ok, msg, _n = folder_status(folder)
        if ok:
            remember("import", str(Path(folder).parent))   # la próxima vez se abre junto a sus "hermanas"
            remember("music", folder)
            return folder
        info.setText(msg)

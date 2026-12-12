"""Rutas de datos de la aplicación (configuración, biblioteca, sesiones temporales)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from . import APP_NAME


def _base_dir(env_var: str, fallback: Path) -> Path:
    value = os.environ.get(env_var)
    return Path(value) if value else fallback


def data_dir() -> Path:
    """Carpeta para configuración, biblioteca y mapeos del usuario (roaming)."""
    if sys.platform == "win32":
        base = _base_dir("APPDATA", Path.home() / "AppData" / "Roaming")
    else:
        base = _base_dir("XDG_CONFIG_HOME", Path.home() / ".config")
    path = base / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def cache_dir() -> Path:
    """Carpeta para archivos grandes temporales (sesiones de grabación)."""
    if sys.platform == "win32":
        base = _base_dir("LOCALAPPDATA", Path.home() / "AppData" / "Local")
    else:
        base = _base_dir("XDG_CACHE_HOME", Path.home() / ".cache")
    path = base / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def sessions_dir() -> Path:
    path = cache_dir() / "sessions"
    path.mkdir(parents=True, exist_ok=True)
    return path


def resource_path(*parts: str) -> Path:
    """Ruta a recursos empaquetados (funciona también dentro del .exe de PyInstaller)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base.joinpath("grabadeck", *parts) if (base / "grabadeck").exists() else base.joinpath(*parts)


def default_music_dir() -> Path:
    music = Path.home() / "Music"
    return music if music.exists() else Path.home()

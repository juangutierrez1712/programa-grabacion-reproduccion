"""Decodificación de archivos de audio a float32 estéreo en memoria."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np

AUDIO_EXTS = {".mp3", ".wav", ".flac", ".ogg", ".oga", ".opus", ".aiff", ".aif",
              ".m4a", ".aac", ".wma", ".alac"}


def is_audio(path: str | Path) -> bool:
    return Path(path).suffix.lower() in AUDIO_EXTS


def _ffmpeg_decode(path: str, sr: int) -> np.ndarray:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("Formato no soportado sin FFmpeg. Instala FFmpeg y agrégalo al PATH.")
    cmd = [exe, "-v", "error", "-i", path, "-f", "f32le", "-ac", "2", "-ar", str(sr), "-"]
    flags = 0x08000000 if hasattr(subprocess, "CREATE_NO_WINDOW") else 0  # sin ventana de consola
    out = subprocess.run(cmd, capture_output=True, check=True, creationflags=flags).stdout
    return np.frombuffer(out, dtype=np.float32).reshape(-1, 2).copy()


def decode(path: str | Path, target_sr: int) -> np.ndarray:
    """Devuelve audio (n, 2) float32 al ``target_sr`` del motor de reproducción."""
    path = str(path)
    try:
        import soundfile as sf
        data, sr = sf.read(path, dtype="float32", always_2d=True)
    except Exception:
        return _ffmpeg_decode(path, target_sr)
    if data.shape[1] == 1:
        data = np.repeat(data, 2, axis=1)
    elif data.shape[1] > 2:
        data = data[:, :2]
    if sr != target_sr:
        import soxr
        data = soxr.resample(data, sr, target_sr, quality="HQ").astype(np.float32)
    return np.ascontiguousarray(data, dtype=np.float32)


def overview_peaks(audio: np.ndarray, bins: int = 800) -> np.ndarray:
    """Picos para dibujar la forma de onda resumida."""
    if audio.size == 0:
        return np.zeros(bins, dtype=np.float32)
    mono = np.max(np.abs(audio), axis=1)
    n = len(mono) // bins
    if n == 0:
        return np.pad(mono, (0, bins - len(mono))).astype(np.float32)
    return mono[: n * bins].reshape(bins, n).max(axis=1).astype(np.float32)

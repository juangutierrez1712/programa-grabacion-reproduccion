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


WAVE_BINS_PER_S = 150


def analyze_waveform(audio: np.ndarray, sr: int, bins_per_s: int = WAVE_BINS_PER_S):
    """Datos para el waveform con zoom: amplitud y color por bloque (~6,7 ms).

    El color depende del balance graves/agudos, como en Serato:
    rojo = graves (bombo, bajo), amarillo/verde = medios, azul = agudos.
    """
    hop = max(1, sr // bins_per_s)
    n = len(audio) // hop
    if n == 0:
        return np.zeros(0, np.float32), np.zeros((0, 3), np.uint8)
    mono = audio[: n * hop].mean(axis=1).astype(np.float32)
    # graves: media móvil (filtro paso bajo de ~150 Hz) con suma acumulada
    w = max(2, sr // 300)
    cs = np.cumsum(np.concatenate([[0.0], mono.astype(np.float64)]))
    low = np.empty_like(mono)
    low[w:] = ((cs[w + 1:] - cs[1:-w]) / w)[: len(mono) - w]
    low[:w] = mono[:w]
    high = mono - low
    blocks = lambda x: x.reshape(n, hop)
    amp = np.abs(blocks(mono)).max(axis=1)
    e_low = np.sqrt((blocks(low) ** 2).mean(axis=1))
    e_high = np.sqrt((blocks(high) ** 2).mean(axis=1))
    r = e_low / (e_low + e_high + 1e-9)          # 1 = solo graves, 0 = solo agudos
    # paleta: azul (agudos) -> verde -> amarillo -> rojo (graves)
    stops = np.array([[40, 120, 255], [40, 220, 140], [250, 220, 50], [255, 60, 40]], np.float32)
    t = np.clip((r - 0.15) / 0.75, 0, 1) * (len(stops) - 1)
    i = np.minimum(t.astype(int), len(stops) - 2)
    f = (t - i)[:, None]
    rgb = (stops[i] * (1 - f) + stops[i + 1] * f).astype(np.uint8)
    peak = float(amp.max()) or 1.0
    return (amp / peak).astype(np.float32), rgb

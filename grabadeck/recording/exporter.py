"""Exportación de segmentos grabados a WAV (sin pérdida) o MP3 (320 kbps)."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np


def safe_filename(name: str, fallback: str = "grabacion") -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "").strip().rstrip(".")
    return name[:150] or fallback


def _to_stereo(x: np.ndarray) -> np.ndarray:
    if x.shape[1] == 2:
        return x
    if x.shape[1] == 1:
        return np.repeat(x, 2, axis=1)
    # Surround -> estéreo (FL, FR, C, LFE, ...): mezcla simple
    left = x[:, 0] + 0.707 * x[:, 2] if x.shape[1] > 2 else x[:, 0]
    right = x[:, 1] + 0.707 * x[:, 2] if x.shape[1] > 2 else x[:, 1]
    st = np.stack([left, right], axis=1)
    peak = np.max(np.abs(st)) if st.size else 0
    return st / peak if peak > 1.0 else st


def write_wav(path: str | Path, audio: np.ndarray, sample_rate: int, subtype: str = "FLOAT") -> None:
    import soundfile as sf
    sf.write(str(path), audio, sample_rate, subtype=subtype)


def write_mp3(path: str | Path, audio: np.ndarray, sample_rate: int, bitrate: int = 320) -> None:
    import lameenc

    audio = _to_stereo(audio)
    if sample_rate not in (32000, 44100, 48000):
        import soxr
        audio = soxr.resample(audio, sample_rate, 48000, quality="VHQ")
        sample_rate = 48000
    # float -> int16 con dither triangular (evita distorsión de cuantización)
    rng = np.random.default_rng()
    dither = (rng.random(audio.shape) - rng.random(audio.shape)) / 32768.0
    pcm = np.clip(audio + dither, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype("<i2")
    enc = lameenc.Encoder()
    enc.set_bit_rate(int(bitrate))
    enc.set_in_sample_rate(int(sample_rate))
    enc.set_channels(2)
    enc.set_quality(0)  # 0 = mejor calidad
    data = enc.encode(pcm.tobytes()) + enc.flush()
    with open(path, "wb") as fh:
        fh.write(data)


def tag_file(path: str | Path, title: str = "", artist: str = "") -> None:
    if not (title or artist):
        return
    try:
        from mutagen import File as MFile
        from mutagen.id3 import ID3, TIT2, TPE1, ID3NoHeaderError
        p = str(path)
        if p.lower().endswith(".mp3"):
            try:
                tags = ID3(p)
            except ID3NoHeaderError:
                tags = ID3()
            if title:
                tags.add(TIT2(encoding=3, text=title))
            if artist:
                tags.add(TPE1(encoding=3, text=artist))
            tags.save(p)
        elif p.lower().endswith(".wav"):
            f = MFile(p)
            if f is not None:
                if f.tags is None:
                    f.add_tags()
                if title:
                    f.tags.add(TIT2(encoding=3, text=title))
                if artist:
                    f.tags.add(TPE1(encoding=3, text=artist))
                f.save()
    except Exception as exc:  # las etiquetas son opcionales
        print("[export] no se pudieron escribir etiquetas:", exc)


def export_audio(path: str | Path, audio: np.ndarray, sample_rate: int, fmt: str,
                 wav_subtype: str = "FLOAT", mp3_bitrate: int = 320,
                 title: str = "", artist: str = "") -> Path:
    path = Path(path)
    fmt = fmt.lower()
    if path.suffix.lower() != f".{fmt}":
        path = path.with_suffix(f".{fmt}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "wav":
        write_wav(path, audio, sample_rate, wav_subtype)
    elif fmt == "mp3":
        write_mp3(path, audio, sample_rate, mp3_bitrate)
    else:
        raise ValueError(f"Formato no soportado: {fmt}")
    tag_file(path, title, artist)
    return path


def unique_path(folder: str | Path, base: str, ext: str) -> Path:
    folder = Path(folder)
    candidate = folder / f"{base}.{ext}"
    k = 2
    while candidate.exists():
        candidate = folder / f"{base} ({k}).{ext}"
        k += 1
    return candidate

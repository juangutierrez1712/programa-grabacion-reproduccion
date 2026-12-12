"""Pruebas del detector con audio sintético (no requieren Windows)."""
import numpy as np
import pytest

from grabadeck.recording.detector import DetectorConfig, SongEndDetector, SongEnded, SongStarted

SR = 48000


def tone(seconds, amp=0.3, freq=220.0):
    t = np.arange(int(seconds * SR)) / SR
    x = amp * np.sin(2 * np.pi * freq * t)
    return np.stack([x, x], axis=1).astype(np.float32)


def silence(seconds, noise=0.0):
    n = int(seconds * SR)
    x = np.random.default_rng(0).normal(0, noise, n) if noise else np.zeros(n)
    return np.stack([x, x], axis=1).astype(np.float32)


def run(det, audio, block=1024):
    events = []
    for k in range(0, len(audio), block):
        events += det.process(audio[k:k + block])
    return events


def ends(events):
    return [e for e in events if isinstance(e, SongEnded)]


def test_simple_song_then_silence_ends():
    det = SongEndDetector(SR, DetectorConfig(min_song_s=10))
    audio = np.concatenate([silence(1), tone(40), silence(4)])
    ev = run(det, audio)
    assert isinstance(ev[0], SongStarted)
    assert abs(ev[0].start_sample / SR - 0.9) < 0.15
    e = ends(ev)
    assert len(e) == 1 and e[0].reason == "silencio" and not e[0].fragment
    assert abs(e[0].end_sample / SR - 41.3) < 0.2


def test_short_pause_inside_song_is_not_end():
    det = SongEndDetector(SR, DetectorConfig(min_song_s=10, min_silence_s=2.0))
    audio = np.concatenate([tone(20), silence(1.2), tone(20), silence(3)])
    assert len(ends(run(det, audio))) == 1


def test_intentional_silence_kept_when_player_says_song_continues():
    det = SongEndDetector(SR, DetectorConfig(min_song_s=10, max_intentional_silence_s=12))
    det.update_remaining(60.0, 0)  # la pista dura 60 s según el reproductor
    audio = np.concatenate([tone(20), silence(5), tone(20)])
    assert ends(run(det, audio)) == []


def test_intentional_rule_has_safety_limit():
    det = SongEndDetector(SR, DetectorConfig(min_song_s=10, max_intentional_silence_s=6))
    det.update_remaining(200.0, 0)
    audio = np.concatenate([tone(20), silence(8)])
    e = ends(run(det, audio))
    assert len(e) == 1 and e[0].reason == "silencio largo"


def test_gapless_playlist_split_by_metadata():
    cfg = DetectorConfig(min_song_s=10)
    det = SongEndDetector(SR, cfg)
    a = tone(30, freq=220)
    dip = tone(0.15, amp=0.02)  # transición casi sin silencio
    b = tone(30, freq=330)
    events = run(det, a)
    events += run(det, dip)
    det.notify_track_change(len(a) + len(dip) + int(1.0 * SR))  # el título cambia ~1 s tarde
    events += run(det, b)
    e = ends(events)
    assert len(e) == 1 and e[0].reason == "metadatos"
    assert abs(e[0].end_sample / SR - 30.0) < 0.2
    assert e[0].next_start_sample == e[0].end_sample


def test_gapless_without_metadata_needs_tight_mode():
    audio = np.concatenate([tone(35), tone(0.4, amp=0.001), tone(35, freq=330), silence(3)])
    det = SongEndDetector(SR, DetectorConfig(min_song_s=10))
    assert len(ends(run(det, audio))) == 1      # solo el final real
    det2 = SongEndDetector(SR, DetectorConfig(min_song_s=10, tight_transitions=True))
    e = ends(run(det2, audio))
    assert e[0].reason == "caida" and abs(e[0].end_sample / SR - 35.2) < 0.3


def test_fragment_at_start_is_flagged():
    det = SongEndDetector(SR, DetectorConfig(min_song_s=30))
    audio = np.concatenate([tone(8), silence(3), tone(40), silence(3)])
    e = ends(run(det, audio))
    assert e[0].fragment and not e[1].fragment


def test_noise_floor_adapts():
    det = SongEndDetector(SR, DetectorConfig(min_song_s=10, silence_db=-60))
    audio = np.concatenate([silence(2, noise=0.002), tone(20), silence(4, noise=0.002)])
    assert len(ends(run(det, audio))) == 1


@pytest.mark.parametrize("block", [256, 4096, 9999])
def test_block_size_independent(block):
    det = SongEndDetector(SR, DetectorConfig(min_song_s=10))
    audio = np.concatenate([tone(15), silence(3)])
    assert len(ends(run(det, audio, block))) == 1

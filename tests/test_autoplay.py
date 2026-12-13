"""Pruebas de la reproducción continua de playlists."""
from grabadeck.library.store import LibraryStore
from grabadeck.player.autoplay import AutoPlay


def make(tmp_path, missing=()):
    st = LibraryStore(tmp_path / "lib.json")
    a = st.create("A")
    st.add_tracks(a.id, ["a1", "a2", "a3"])
    b = st.create("B")
    st.add_tracks(b.id, ["b1", "b2"])
    modes = {}
    ap = AutoPlay(st, modes, exists=lambda p: p not in missing)
    return st, ap, a, b


def names(ap, deck, n):
    out = []
    for _ in range(n):
        r = ap.advance(deck)
        out.append(r[0] if r else None)
    return out


def test_continue_stops_at_end(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.start(0, a.id, 0)
    assert names(ap, 0, 3) == ["a2", "a3", None]


def test_repeat_loops(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.set_mode("repeat", True)
    ap.start(0, a.id, 1)
    assert names(ap, 0, 4) == ["a3", "a1", "a2", "a3"]


def test_next_playlist(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.set_mode("next_playlist", True)
    ap.start(0, a.id, 2)
    assert names(ap, 0, 3) == ["b1", "b2", None]


def test_repeat_and_next_are_exclusive(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.set_mode("repeat", True)
    ap.set_mode("next_playlist", True)
    assert ap.mode("next_playlist") and not ap.mode("repeat")


def test_missing_files_are_skipped(tmp_path):
    st, ap, a, b = make(tmp_path, missing={"a2"})
    ap.start(0, a.id, 0)
    assert names(ap, 0, 2) == ["a3", None]


def test_shuffle_plays_each_once(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.set_mode("shuffle", True)
    ap.start(0, a.id, 0)
    got = names(ap, 0, 3)
    assert sorted(got[:2]) == ["a2", "a3"] and got[2] is None


def test_peek_matches_advance_and_survives_edits(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.set_mode("shuffle", True)
    ap.start(0, a.id, 0)
    assert ap.peek(0) == ap.advance(0)[0]
    ap.set_mode("shuffle", False)
    st.add_tracks(a.id, ["a4"])
    ap.start(1, a.id, 2)
    st.move(a.id, 2, 0)          # la canción actual se movió al principio
    assert ap.advance(1)[0] == "a1"


def test_previous(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.start(0, a.id, 2)
    assert ap.advance(0, -1)[0] == "a2"

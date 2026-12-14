"""Pruebas de la reproducción continua (playlists y Mix)."""
from grabadeck.library.store import MIX_ID, LibraryStore
from grabadeck.player.autoplay import AutoPlay


def make(tmp_path, missing=()):
    st = LibraryStore(tmp_path / "lib.json")
    a = st.create("A")
    st.add_tracks(a.id, ["a1", "a2", "a3"])
    b = st.create("B")
    st.add_tracks(b.id, ["b1", "b2"])
    ap = AutoPlay(st, {}, exists=lambda p: p not in missing)
    return st, ap, a, b


def names(ap, deck, n):
    out = []
    for _ in range(n):
        r = ap.advance(deck)
        out.append(r[0] if r else None)
    return out


def test_default_plays_in_order_and_stops(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.start(0, a.id, 0)
    assert names(ap, 0, 3) == ["a2", "a3", None]


def test_loop_list(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.set_mode("playlist", "repeat", True)
    ap.start(0, a.id, 1)
    assert names(ap, 0, 4) == ["a3", "a1", "a2", "a3"]


def test_loop_system_goes_through_all_playlists_and_wraps(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.set_mode("playlist", "system", True)
    ap.start(0, a.id, 2)
    assert names(ap, 0, 4) == ["b1", "b2", "a1", "a2"]


def test_loops_are_exclusive(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.set_mode("playlist", "repeat", True)
    ap.set_mode("playlist", "system", True)
    assert ap.active_mode("playlist") == "system"
    ap.set_mode("playlist", "repeat_one", True)
    assert ap.active_mode("playlist") == "repeat_one"


def test_mix_has_its_own_modes_and_no_system(tmp_path):
    st, ap, a, b = make(tmp_path)
    st.insert_tracks(MIX_ID, ["a3", "b1"])
    ap.set_mode("playlist", "repeat", True)        # solo afecta a las playlists
    ap.start(1, MIX_ID, 0)
    assert names(ap, 1, 2) == ["b1", None]
    ap.set_mode("mix", "repeat", True)
    ap.start(1, MIX_ID, 1)
    assert names(ap, 1, 2) == ["a3", "b1"]
    assert "system" not in ap.cfg["mix"]


def test_missing_files_are_skipped(tmp_path):
    st, ap, a, b = make(tmp_path, missing={"a2"})
    ap.start(0, a.id, 0)
    assert names(ap, 0, 2) == ["a3", None]


def test_peek_matches_advance_and_survives_edits(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.start(0, a.id, 0)
    assert ap.peek(0) == ap.advance(0)[0]
    st.add_tracks(a.id, ["a4"])
    ap.start(1, a.id, 2)
    st.move(a.id, 2, 0)          # la canción actual se movió al principio
    assert ap.advance(1)[0] == "a1"


def test_previous(tmp_path):
    st, ap, a, b = make(tmp_path)
    ap.start(0, a.id, 2)
    assert ap.advance(0, -1)[0] == "a2"

from booxctl.watch import INTERESTING, new_dirs, new_lines


def test_new_dirs_only_unpulled_stamps():
    listing = "20261122-101500\n20261122-090000\n.last\njunk\n"
    assert new_dirs(listing, {"20261122-090000"}) == ["20261122-101500"]


def test_interesting_keeps_crashes_drops_noise():
    assert INTERESTING.search("11-22 10:00:01.000 F/libc ( 812): Fatal signal 11 (SIGSEGV)")
    assert INTERESTING.search("I/boox ( 600): libbooxepdc: skip update nfb=2")
    assert not INTERESTING.search("D/Chromium( 999): tile raster done")


def test_interesting_keeps_touch_recovery():
    assert INTERESTING.search("11-22 15:00:01.000 I/boox-touch( 600): touch dead (DISABLED / off), driver rebound")


def test_up_survives_connect_timeout(tmp_path, monkeypatch):
    import subprocess
    from booxctl import watch

    def hang(*a, **k):
        raise subprocess.TimeoutExpired(a[0], k.get("timeout", 0))
    monkeypatch.setattr(watch.subprocess, "run", hang)
    assert watch.Watch("10.0.0.2", tmp_path).up() is False


def test_interesting_keeps_tablet_events_and_shim():
    assert INTERESTING.search("11-28 14:00:01.000 I/boox-event( 600): bat=80% screen off suspends=3/1")
    assert INTERESTING.search("11-28 14:00:01.000 I/boox-epdc( 1791): profile dark")


def test_new_lines_reads_only_growth_and_handles_rotation():
    lines, off = new_lines("a\nb\n", 0)
    assert lines == ["a", "b"] and off == 4
    assert new_lines("a\nb\nc\n", off) == (["c"], 6)
    assert new_lines("x\n", 6) == (["x"], 2)          # rotated: shorter file, read from start


def test_pickup_due_every_3h_in_daytime_only():
    from datetime import datetime
    from booxctl.watch import pickup_due
    noon = datetime(2026, 12, 6, 12, 0)
    assert pickup_due(None, noon)
    assert not pickup_due(noon.timestamp() - 3600, noon)
    assert pickup_due(noon.timestamp() - 3 * 3600, noon)
    assert not pickup_due(None, datetime(2026, 12, 6, 23, 30))
    assert not pickup_due(None, datetime(2026, 12, 6, 6, 59))

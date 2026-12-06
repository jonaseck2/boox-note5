"""The dead-touch detector in device/epdcshim/module/service.sh (tdead), run under /bin/sh.

2026-12-06: the touch controller raised interrupts on every tap, the driver reported healthy, and no
input event came out. tdead must fire on that state and stay quiet while events flow or nobody touches.
"""
import re
import subprocess
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[2] / "device/epdcshim/module/service.sh"


def tdead_src() -> str:
    m = re.search(r"^tdead\(\) \{[^\n]*\n.*?^\}\n", SERVICE.read_text(), re.S | re.M)
    assert m, "tdead() not found in service.sh"
    return m.group(0)


def run(tmp_path, steps) -> list[str]:
    """steps: (irq_count, now, event_stamp or None), one per 2-s check. Returns 'dead'/'ok' per step."""
    tev = tmp_path / "tev"
    lines = [f"TEV={tev}", "ev_t=1000; last_irq=500; busy=0", tdead_src()]
    for irq, now, stamp in steps:
        if stamp is not None:
            lines.append(f"echo {stamp} > {tev}")
        lines.append(f"if tdead {irq} {now}; then echo dead; else echo ok; fi")
    out = subprocess.run(["/bin/sh", "-c", "\n".join(lines)], capture_output=True, text=True, check=True)
    return out.stdout.split()


def tapping(n, t0=1000, irq0=500, per_check=50, stamp=False):
    return [(irq0 + per_check * i, t0 + 2 * i, (t0 + 2 * i) if stamp else None) for i in range(1, n + 1)]


def test_tapping_without_events_is_dead(tmp_path):
    # 25 IRQs/s for 16 s, no event: dead once 5 busy checks have passed and 15 s without an event.
    assert run(tmp_path, tapping(8)) == ["ok"] * 7 + ["dead"]


def test_tapping_with_events_is_not_dead(tmp_path):
    assert run(tmp_path, tapping(20, stamp=True)) == ["ok"] * 20


def test_idle_controller_interrupts_are_not_dead(tmp_path):
    """The idle controller interrupts 1-2 times per second (2026-12-06: 91 in 45 s, nobody touching).
    The first detector counted those as taps and fired 26 s after start."""
    assert run(tmp_path, tapping(200, per_check=4)) == ["ok"] * 200


def test_an_event_resets_the_count(tmp_path):
    steps = tapping(4) + [(750, 1010, 1010)] + tapping(4, t0=1010, irq0=750)
    assert run(tmp_path, steps) == ["ok"] * 9


def test_baseline_is_set_at_start():
    """2026-12-06: the first version started with ev_t=0, so the IRQs counted since boot read as a dead
    touchscreen 15 s after service.sh started, and it rebound the drivers under the user."""
    src = SERVICE.read_text()
    init = re.search(r"^ev_t=(.*)$", src, re.M)
    assert init and "date +%s" in init.group(1) and "last_irq=$(tirq)" in init.group(1)
    assert init.start() < src.index("while true; do\n  read p")

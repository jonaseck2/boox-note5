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
    """steps: (irq_count, now, event_stamp or None). Returns 'dead'/'ok' per step."""
    tev = tmp_path / "tev"
    lines = [f"TEV={tev}", "ev_t=1000; ev_irq=500", tdead_src()]
    for irq, now, stamp in steps:
        if stamp is not None:
            lines.append(f"echo {stamp} > {tev}")
        lines.append(f"if tdead {irq} {now}; then echo dead; else echo ok; fi")
    out = subprocess.run(["/bin/sh", "-c", "\n".join(lines)], capture_output=True, text=True, check=True)
    return out.stdout.split()


def test_irqs_without_events_is_dead(tmp_path):
    assert run(tmp_path, [(560, 1005, None), (700, 1016, None)]) == ["ok", "dead"]


def test_events_flowing_is_not_dead(tmp_path):
    steps = [(500 + 60 * i, 1000 + 4 * i, 1000 + 4 * i) for i in range(1, 10)]
    assert run(tmp_path, steps) == ["ok"] * 9


def test_no_touch_is_not_dead(tmp_path):
    assert run(tmp_path, [(505, 1100, None), (510, 5000, None)]) == ["ok", "ok"]


def test_event_moves_the_baseline(tmp_path):
    # 300 IRQs, but an event at 1020 rebased the count to 800: only 0 since, not dead at 1040.
    assert run(tmp_path, [(800, 1020, 1020), (800, 1040, None), (950, 1040, None)]) == ["ok", "ok", "dead"]


def test_baseline_is_set_at_start():
    """2026-12-06: the first version started with ev_t=0, so the IRQs counted since boot read as a dead
    touchscreen 15 s after service.sh started, and it rebound the drivers under the user."""
    src = SERVICE.read_text()
    init = re.search(r"^ev_t=(.*)$", src, re.M)
    assert init and "date +%s" in init.group(1) and "tirq" in init.group(1)
    assert init.start() < src.index("while true; do\n  read p")

"""`booxctl pickup <host>`: one pass of the owner's use (pick up, wake, use, put down), scored.

The owner's complaint (2026-12-06): picking the tablet up after hours away usually meets a fault. This
check runs that path over Wi-Fi adb and appends one JSON record per run to <out>/pickup.jsonl, the
quality baseline. `booxctl watch` runs it every few hours in the daytime.

Checks, each pass/fail:
- wake          WAKEUP key -> panel brightness > 0 within 6 s
- touch_driver  touch controller ENABLED / on and its input node present, within 6 s of the wake
- touch_alive   no dead-touch record in boox_events.log since the last run (service.sh detector; an
                injected tap enters above the kernel driver, so only real taps can show this fault)
- input         Settings opens, and a BACK key closes it (InputDispatcher -> app)
- redraw        the EPDC frame counter advances while Settings opens (the panel really updated)
- crashes       no new tombstone since the last run
- sleep         SLEEP key -> panel brightness 0 within 6 s
Metrics: battery %, drain %/h since the last run, suspend success/fail counts.
Skipped (nothing recorded) while the screen is on: someone is using the tablet.
"""
import json
import re
import subprocess
import time
from pathlib import Path

TP = "/sys/bus/i2c/devices/2-0024"
PANEL = "/sys/class/backlight/panel0-backlight/brightness"
SETTINGS = "com.android.settings"


def frame_count(status: str) -> int | None:
    m = re.search(r"frame\[(\d+):", status)
    return int(m.group(1)) if m else None


def focus(dumpsys_window: str) -> str:
    m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([^}\s]+)\}", dumpsys_window)
    return m.group(1) if m else ""


def drain_per_h(prev: dict | None, cur: dict) -> float | None:
    """Battery drain since the previous run; None without one or when it charged in between."""
    if not prev or cur["t"] <= prev["t"] or cur["bat"] > prev["bat"]:
        return None
    return round((prev["bat"] - cur["bat"]) * 3600 / (cur["t"] - prev["t"]), 2)


def summary(checks: dict) -> str:
    bad = [k for k, v in checks.items() if not v]
    s = f"pickup {len(checks) - len(bad)}/{len(checks)} ok"
    return s + (f", FAIL: {', '.join(bad)}" if bad else "")


def last_record(path: Path) -> dict | None:
    if not path.exists():
        return None
    lines = path.read_text().strip().splitlines()
    return json.loads(lines[-1]) if lines else None


def run(target: str, out: Path, log=print) -> dict:
    target = target if ":" in target else f"{target}:5555"
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    path = out / "pickup.jsonl"
    prev = last_record(path)

    def sh(cmd: str, timeout: float = 30) -> str:
        try:
            r = subprocess.run(["adb", "-s", target, "shell", cmd], capture_output=True, text=True, timeout=timeout)
            return r.stdout
        except subprocess.TimeoutExpired:
            return ""

    def su(cmd: str, timeout: float = 30) -> str:
        return sh(f"/debug_ramdisk/su -c '{cmd}'", timeout)

    def until(fn, secs: float = 6) -> bool:
        end = time.time() + secs
        while time.time() < end:
            if fn():
                return True
            time.sleep(0.5)
        return False

    try:
        subprocess.run(["adb", "connect", target], capture_output=True, timeout=15)
    except subprocess.TimeoutExpired:
        pass
    rec = {"t": int(time.time()), "checks": {}}
    if "ok" not in sh("echo ok", 10):
        rec["checks"]["reach"] = False
        rec["summary"] = summary(rec["checks"])
        with open(path, "a") as f:
            f.write(json.dumps(rec) + "\n")
        log(rec["summary"])
        return rec

    c = rec["checks"]
    panel = lambda: (su(f"cat {PANEL}").strip() or "0")
    if panel() != "0":   # someone is using it: never pull the tablet out of their hands
        log("pickup skipped: screen on")
        return {"t": rec["t"], "checks": {}, "summary": "pickup skipped: screen on"}
    ev_size = int((su("wc -c < /data/adb/boox_events.log").strip() or "0"))
    c["wake"] = until(lambda: sh("input keyevent WAKEUP") is not None and panel() != "0")

    def touch_ready() -> bool:
        st = su(f"head -n1 {TP}/drv_irq; cat {TP}/sleep_status; grep -c cyttsp5_mt /proc/bus/input/devices")
        return "ENABLED" in st and "\non\n" in st and st.strip().endswith("1")
    c["touch_driver"] = until(touch_ready)

    since = (prev or {}).get("ev_size", ev_size)
    new_ev = su(f"tail -c +{since + 1} /data/adb/boox_events.log") if since <= ev_size else \
        su("cat /data/adb/boox_events.log")
    dead = [l for l in new_ev.splitlines() if "touch dead" in l]
    c["touch_alive"] = not dead
    if dead:
        rec["touch_dead"] = dead[-3:]

    f0 = frame_count(sh("cat /sys/class/sepdc/debug/status"))
    sh(f"am start -W -a android.settings.SETTINGS", 20)
    opened = until(lambda: focus(sh("dumpsys window | grep mCurrentFocus")).startswith(SETTINGS))
    f1 = frame_count(sh("cat /sys/class/sepdc/debug/status"))
    sh("input keyevent BACK")
    closed = until(lambda: not focus(sh("dumpsys window | grep mCurrentFocus")).startswith(SETTINGS), 4)
    c["input"] = opened and closed
    c["redraw"] = f0 is not None and f1 is not None and f1 > f0
    rec["frames"] = [f0, f1]
    if not closed:
        sh("input keyevent HOME")

    tombs = sorted(n for n in su("ls /data/tombstones").split() if not n.endswith(".pb"))
    new_tombs = [n for n in tombs if prev and n not in prev.get("tombstones", [])]
    c["crashes"] = not new_tombs
    rec["tombstones"] = tombs
    if new_tombs:
        rec["new_tombstones"] = new_tombs

    c["sleep"] = until(lambda: sh("input keyevent SLEEP") is not None and panel() == "0")

    bat = sh("cat /sys/class/power_supply/battery/capacity").strip()
    rec["bat"] = int(bat) if bat.isdigit() else None
    rec["suspends"] = su("cat /sys/power/suspend_stats/success /sys/power/suspend_stats/fail").split()
    rec["ev_size"] = int((su("wc -c < /data/adb/boox_events.log").strip() or "0"))
    if rec["bat"] is not None:
        rec["drain_per_h"] = drain_per_h(prev if prev and prev.get("bat") is not None else None, rec)
    rec["summary"] = summary(c)
    with open(path, "a") as f:
        f.write(json.dumps(rec) + "\n")
    log(f"{rec['summary']} (bat {rec['bat']}%, drain {rec.get('drain_per_h')} %/h, frames {f0}->{f1})")
    return rec

"""Continuous monitoring of the tablet over adb-over-Wi-Fi.

Every poll_s (300 s): connect, sync, disconnect. No live stream: every packet to the tablet wakes it
from deep sleep (WLAN wake-on-packet), and a live logcat stream kept it awake in a feedback loop
(2026-11-28: 52 of 52 wakes were WLAN). The tablet keeps its own records while out of reach
(device/epdcshim/module/service.sh section 5), so a sync picks up where the last one stopped:
- new lines of /data/adb/boox_events.log -> TABLET events
- crash-relevant logcat lines since the last sync (logpersist files after a gap, ring buffer otherwise)
- new pstore panic records (/data/adb/boox_crash/<stamp>/, post-fs-data.sh) and the guard log
Everything lands in <out>/events.log, <out>/device-events.log, <out>/logcat.log, <out>/crash/<stamp>/.
"""
import re
import subprocess
import time
from datetime import datetime
from pathlib import Path

# Lines worth keeping from a full logcat: fatal signals, ANRs, the shim, SF/composer, input, power.
INTERESTING = re.compile(
    r"( F |FATAL|boox-touch|boox-event|boox-epdc|Fatal signal|ANR in|tombstone|libbooxepdc|epdc|SurfaceFlinger|composer|"
    r"DisplayPowerController|PowerManagerService.*(sleep|wake)|am_crash|am_anr|lowmemorykiller|"
    r"WindowManager.*(Display|Dozing))", re.I)


def new_lines(text: str, offset: int) -> tuple[list[str], int]:
    """Lines of a growing device file past byte offset; a shorter file means it rotated: read all."""
    data = text.encode()
    if len(data) < offset:
        offset = 0
    return data[offset:].decode(errors="replace").splitlines(), len(data)


def new_dirs(remote_listing: str, have: set[str]) -> list[str]:
    """Crash dirs on the device (one name per line) not yet pulled."""
    names = [n.strip() for n in remote_listing.splitlines()]
    return sorted(n for n in names if re.fullmatch(r"\d{8}-\d{6}", n) and n not in have)


def pickup_due(last_t: float | None, now: datetime, every_s: float = 3 * 3600, hours=(8, 21)) -> bool:
    """A pickup check is due every every_s, only between hours[0]:00 and hours[1]:59 (it lights the panel)."""
    if not hours[0] <= now.hour <= hours[1]:
        return False
    return last_t is None or now.timestamp() - last_t >= every_s


class Watch:
    def __init__(self, host: str, out: Path, adb: str = "adb"):
        self.target = host if ":" in host else f"{host}:5555"
        self.out = Path(out)
        self.adb_bin = adb
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "crash").mkdir(exist_ok=True)
        self.ev_offset = None          # byte offset into boox_events.log; None = first sync
        self.last_log = None           # logcat timestamp of the last synced line
        self.last_pickup = None        # time of the last pickup check (booxctl pickup)

    def event(self, msg: str):
        line = f"{datetime.now().isoformat(timespec='seconds')} {msg}"
        print(line, flush=True)
        with open(self.out / "events.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def adb(self, *args, timeout=30):
        try:
            return subprocess.run([self.adb_bin, "-s", self.target, *args], capture_output=True,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            return None

    def up(self) -> bool:
        try:
            subprocess.run([self.adb_bin, "connect", self.target], capture_output=True, timeout=15)
        except (subprocess.TimeoutExpired, OSError):
            return False
        r = self.adb("shell", "echo ok", timeout=10)
        return r is not None and r.returncode == 0 and b"ok" in r.stdout

    def disconnect(self):
        try:
            subprocess.run([self.adb_bin, "disconnect", self.target], capture_output=True, timeout=10)
        except (subprocess.TimeoutExpired, OSError):
            pass

    def su(self, cmd: str, timeout=60) -> str:
        r = self.adb("shell", f"/debug_ramdisk/su -c '{cmd}'", timeout=timeout)
        return r.stdout.decode(errors="replace") if r else ""

    def crashes(self):
        have = {p.name for p in (self.out / "crash").iterdir()}
        for d in new_dirs(self.su("ls -1 /data/adb/boox_crash"), have):
            dst = self.out / "crash" / d
            dst.mkdir()
            self.su(f"mkdir -p /data/local/tmp/bc && cp -r /data/adb/boox_crash/{d}/. /data/local/tmp/bc/ "
                    f"&& chmod -R 644 /data/local/tmp/bc/*")
            self.adb("pull", "/data/local/tmp/bc/.", str(dst), timeout=60)
            self.su("rm -rf /data/local/tmp/bc")
            text = "".join(p.read_text(errors="replace") for p in dst.iterdir() if p.is_file())
            cause = next((l.strip() for l in text.splitlines()
                          if re.search(r"Kernel panic|Unable to handle|BUG:|Internal error", l)), "?")
            self.event(f"PANIC LOG {d}: {cause}")
        (self.out / "guard.log").write_text(self.su("cat /data/adb/boox_guard.log"), encoding="utf-8")
        (self.out / "touch.log").write_text(self.su("cat /data/adb/boox_touch.log"), encoding="utf-8")

    def tablet_events(self):
        text = self.su("cat /data/adb/boox_events.log 2>/dev/null")
        first = self.ev_offset is None
        lines, self.ev_offset = new_lines(text, self.ev_offset or 0)
        with open(self.out / "device-events.log", "a", encoding="utf-8") as f:
            for l in (lines[-20:] if first else lines):   # first sync: show only the recent tail
                f.write(l + "\n")
                self.event("TABLET " + l)

    def logcat(self, after_gap: bool):
        pat = INTERESTING.pattern.replace("'", "")
        if after_gap:   # the ring buffer may have wrapped while out of reach: read logpersist files
            src = "cat $(ls -r /data/misc/logd/logcat* 2>/dev/null)"
        else:
            src = f"logcat -d -v time -T \"{self.last_log}\"" if self.last_log else "logcat -d -v time -t 500"
        out = self.su(f"{src} 2>/dev/null | grep -i -E \"{pat}\"", timeout=120)
        with open(self.out / "logcat.log", "a", encoding="utf-8") as f:
            for line in out.splitlines():
                f.write(line + "\n")
                if re.search(r"Fatal signal|FATAL EXCEPTION|ANR in", line):
                    self.event("APP/NATIVE CRASH: " + line.strip()[:200])
                elif "boox-touch" in line:
                    self.event("TOUCH RECOVERED: " + line.strip()[:200])
        stamps = re.findall(r"^(\d\d-\d\d \d\d:\d\d:\d\d\.\d{3})", out, re.M)
        if stamps:
            self.last_log = stamps[-1]

    def run(self, poll_s: float = 300):
        # The watcher must outlive whatever the tablet does: log an unexpected error and keep going.
        was_up, down_since = None, None
        while True:
            try:
                ok = self.up()
                if ok:
                    gap = was_up is not True
                    if gap:
                        self.event(f"UP {self.target}" + (f" after {int(time.time() - down_since)}s down" if down_since else ""))
                        self.crashes()
                    self.tablet_events()
                    self.logcat(after_gap=gap)
                    if pickup_due(self.last_pickup, datetime.now()):
                        from . import pickup
                        self.last_pickup = time.time()
                        rec = pickup.run(self.target, self.out, log=lambda m: None)
                        self.event(rec["summary"] + (f" drain {rec['drain_per_h']} %/h" if rec.get("drain_per_h") is not None else ""))
                    self.disconnect()
                elif was_up is not False:
                    down_since = time.time()
                    self.event(f"DOWN {self.target}")
                was_up = ok
            except KeyboardInterrupt:
                raise
            except Exception as e:  # noqa: BLE001
                self.event(f"WATCH ERROR {type(e).__name__}: {e}")
            time.sleep(poll_s)

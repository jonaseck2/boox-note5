"""Panel bench: the panel's own response, measured through the camera (plan 2026-11-29-panel-bench).

The tablet shows test patterns from einksettings' PatternActivity (same geometry as render() here). Every
pattern has a black strip and a white strip at the edges. Readings are normalised per frame against them:
(x - black) / (white - black). Camera auto-exposure cannot be locked through avfoundation.

wedge        input level -> normalised reflectance, bare panel (lut off) and through the shim curve
blend        fine patterns (checkers, 1-2 px lines, dithers) against flat greys of the same mean
transitions  full-content flat A -> B: flash (overshoot outside [A, B]), settle time, ghost vs a cleaned B
"""
import json
import threading
import time
from pathlib import Path

import numpy as np

W, H, REF = 1872, 1404, 192
CW = W - 2 * REF
BLEND = ["flat128", "checker1", "checker2", "linesh1", "linesv1", "flat64",
         "flat192", "dither25", "dither75", "linesh2", "linesv2", "flat0"]
BLEND_MEAN = {"flat128": 128, "checker1": 127.5, "checker2": 127.5, "linesh1": 127.5, "linesv1": 127.5,
              "flat64": 64, "flat192": 192, "dither25": 63.75, "dither75": 191.25, "linesh2": 127.5,
              "linesv2": 127.5, "flat0": 0}
LEVELS = [0, 64, 128, 192, 255]
COMPONENT = "org.boox.einksettings/.PatternActivity"


def _blend(k: str, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    f = {"checker1": (x + y) & 1, "checker2": ((x >> 1) + (y >> 1)) & 1, "linesh1": y & 1, "linesv1": x & 1,
         "linesh2": (y >> 1) & 1, "linesv2": (x >> 1) & 1}
    if k in f:
        return np.where(f[k] == 0, 0, 255)
    if k == "dither25":
        return np.where(((x & 1) == 0) & ((y & 1) == 0), 255, 0)
    if k == "dither75":
        return np.where(((x & 1) == 0) & ((y & 1) == 0), 0, 255)
    return np.full(x.shape, int(k[4:]))


def render(p: str, v: int = 128) -> np.ndarray:
    """The pattern PatternActivity draws, as a uint8 HxW grey image."""
    y, x = np.mgrid[0:H, 0:W]
    cx = x - REF
    if p == "flat":
        g = np.full((H, W), v)
    elif p == "blocks":                                     # ghost source: 96 px checker
        g = np.where(((np.clip(cx, 0, None) // 96 + y // 96) & 1) == 0, 0, 255)
    elif p == "wedge":
        g = np.minimum(255, np.clip(cx, 0, CW - 1) * 16 // CW * 17)   # 16 full-height columns (same glare)
    else:
        g = np.zeros((H, W), int)
        idx = np.clip(cx, 0, CW - 1) * 6 // CW + (y * 2 // H) * 6
        for i, k in enumerate(BLEND):
            m = idx == i
            g[m] = _blend(k, x[m], y[m])
    g = np.where(x < REF, 0, np.where(x >= W - REF, 255, g))
    return g.astype(np.uint8)


def patches(p: str, inset: float = 0.3):
    """(name, (x0, y0, x1, y1)) per patch, inset from the cell edges."""
    cols, rows = (16, 1) if p == "wedge" else (6, 2)
    names = [str(min(255, i * 17)) for i in range(16)] if p == "wedge" else BLEND
    cw, ch = CW / cols, H / rows
    out = []
    for i, n in enumerate(names):
        c, r = i % cols, i // cols
        x0, y0 = REF + c * cw, r * ch
        out.append((n, (int(x0 + inset * cw), int(y0 + inset * ch), int(x0 + (1 - inset) * cw),
                        int(y0 + (1 - inset) * ch))))
    return out


def refs(img: np.ndarray, scale: float = 1.0) -> tuple[float, float]:
    y0, y1 = int(H * 0.2 * scale), int(H * 0.8 * scale)
    b = img[y0:y1, int(REF * 0.3 * scale):int(REF * 0.7 * scale)]
    w = img[y0:y1, int((W - REF * 0.7) * scale):int((W - REF * 0.3) * scale)]
    return float(np.median(b)), float(np.median(w))


def _norm(img: np.ndarray) -> np.ndarray:
    b, w = refs(img)
    return (img.astype(float) - b) / max(w - b, 1.0)


def sample(img: np.ndarray, p: str, f0: np.ndarray | None = None, f255: np.ndarray | None = None) -> dict:
    """Normalised patch medians of a panel-aligned grey image (camera frame warped onto the panel grid).
    Each frame is first normalised by its own strips (exposure). With flat-field frames (content all 0 and
    all 255, same camera position) each pixel is then placed between its own black and white: glare from
    room light on the glass adds up to 0.3 on the top half otherwise (camera 2026-11-29)."""
    black, white = refs(img)
    n = _norm(img)
    if f0 is not None and f255 is not None:
        n0, n1 = _norm(f0), _norm(f255)
        n = (n - n0) / np.maximum(n1 - n0, 0.02)
    lv = {k: round(float(np.median(n[y0:y1, x0:x1])), 4) for k, (x0, y0, x1, y1) in patches(p)}
    return {"black": black, "white": white, "flat_field": f0 is not None, "levels": lv}


def ghost_metric(img: np.ndarray, f0=None, f255=None, margin: int = 24) -> float:
    """Spatial ghost on a flat frame: median over formerly black blocks minus median over formerly white
    blocks of the blocks pattern, block borders excluded (warp error). Negative = the old image shows."""
    n = _norm(img)
    if f0 is not None and f255 is not None:
        n0, n1 = _norm(f0), _norm(f255)
        n = (n - n0) / np.maximum(n1 - n0, 0.02)
    y, x = np.mgrid[0:H, 0:W]
    cx = x - REF
    inner = (cx >= 0) & (x < W - REF) & (cx % 96 >= margin) & (cx % 96 < 96 - margin) & \
            (y % 96 >= margin) & (y % 96 < 96 - margin)
    old_black = (((np.clip(cx, 0, None) // 96 + y // 96) & 1) == 0)
    return round(float(np.median(n[inner & old_black]) - np.median(n[inner & ~old_black])), 4)


def transition_metrics(s: np.ndarray, fps: float, tol: float = 0.02) -> dict:
    """s: normalised content reading per frame. start = first 0.5 s, final = last 0.5 s. flash = overshoot
    outside [start, final]. settle_ms = first departure from start -> last frame outside final +- tol."""
    s = np.asarray(s, float)
    k = max(int(fps * 0.5), 1)
    a, f = float(np.median(s[:k])), float(np.median(s[-k:]))
    flash = max(0.0, min(a, f) - s.min()) + max(0.0, s.max() - max(a, f))
    moved = np.nonzero(np.abs(s - a) > tol)[0]
    off = np.nonzero(np.abs(s - f) > tol)[0]
    settle = (off[-1] + 1 - moved[0]) / fps * 1000 if len(moved) and len(off) else 0.0
    return {"start": round(a, 4), "final": round(f, 4), "flash": round(flash, 4), "settle_ms": round(settle)}


# --- device side -------------------------------------------------------------------------------

def _show(dev, p: str, v: int = 128):
    dev.shell(f"am start -n {COMPONENT} --es p {p} --ei v {v}")


def _still(out: Path, corners, p: str, v: int = 128) -> np.ndarray:
    import cv2
    from . import camera, vision
    camera.capture(out)
    # Corner warp only: ECC alignment diverges on flat steps and repeated patterns (2026-11-29).
    return vision.warp_to_screen(cv2.imread(str(out)), corners=corners)


class _Props:
    """Set shim props for the bench and restore them afterwards (root setprop)."""

    def __init__(self, dev, **kv):
        self.dev, self.kv, self.old = dev, kv, {}

    def __enter__(self):
        for k, v in self.kv.items():
            self.old[k] = self.dev.getprop(k)
            self.dev.shell(f"/debug_ramdisk/su -c 'setprop {k} {v}'")
        return self

    def __exit__(self, *a):
        for k, v in self.old.items():
            self.dev.shell(f"/debug_ramdisk/su -c 'setprop {k} {v if v else chr(34) * 2}'")


def _prime(dev, p: str, v: int = 128, hold: float = 1.5):
    """Drive the content area black, then white, then show the pattern, all through normal updates.
    Not panel_clean: it leaves the EPDC believing the old image is shown, so the next partial update
    skips most pixels (camera 2026-11-29: half the black strip stayed light)."""
    for lv in (0, 255):
        _show(dev, "flat", lv)
        time.sleep(hold)
    _show(dev, p, v)


def flats(dev, out: Path, corners) -> tuple[np.ndarray, np.ndarray]:
    """Flat-field frames: content all 0 and all 255, tone pass off."""
    with _Props(dev, **{"persist.boox.lut.enable": 0, "persist.boox.epdc.clean_mode": 0}):
        res = []
        for v in (0, 255):
            _prime(dev, "flat", v)
            time.sleep(3)
            res.append(_still(out / f"flat-{v}.jpg", corners, "flat", v))
    return res[0], res[1]


def wedge(dev, out: Path, corners, log=print) -> dict:
    res = {}
    f0, f255 = flats(dev, out, corners)
    for mode, enable in (("raw", 0), ("curve", 1)):
        with _Props(dev, **{"persist.boox.lut.enable": enable, "persist.boox.epdc.clean_mode": 0}):
            for attempt in range(3):
                _prime(dev, "wedge")
                time.sleep(4)
                r = sample(_still(out / f"wedge-{mode}.jpg", corners, "wedge"), "wedge", f0, f255)
                # A capture where the panel kept the previous white frame reads ~1.0 everywhere (seen
                # twice on 2026-11-29). Retry it instead of recording it.
                if r["levels"]["255"] - r["levels"]["0"] >= 0.3:
                    break
                log(f"{mode}: no wedge on the panel (range {r['levels']['255'] - r['levels']['0']:.2f}), retrying")
        res[mode] = r
        log(mode, " ".join(f"{k}:{v:.3f}" for k, v in r["levels"].items()))
    return res


def blend(dev, out: Path, corners, log=print) -> dict:
    f0, f255 = flats(dev, out, corners)
    with _Props(dev, **{"persist.boox.lut.enable": 0, "persist.boox.epdc.clean_mode": 0}):
        _prime(dev, "blend")
        time.sleep(4)
        r = sample(_still(out / "blend.jpg", corners, "blend"), "blend", f0, f255)
    log(" ".join(f"{k}:{v:.3f}" for k, v in r["levels"].items()))
    return r


def _series(video: Path, corners, scale: float = 0.25):
    import cv2
    from . import flicker
    size = (int(W * scale), int(H * scale))
    frames = flicker.load_warped(video, corners=corners, size=size, skip_s=0.3)
    x0, x1 = int((REF + CW * 0.3) * scale), int((W - REF - CW * 0.3) * scale)
    y0, y1 = int(H * 0.3 * scale), int(H * 0.7 * scale)
    s = []
    for g in frames:
        b, w = refs(g, scale)
        s.append((float(np.median(g[y0:y1, x0:x1])) - b) / max(w - b, 1.0))
    return np.array(s)


def transitions(dev, out: Path, corners, levels=LEVELS, mode: int | None = None, log=print) -> list:
    from . import flicker
    props = {"persist.boox.lut.enable": 0, "persist.boox.epdc.clean_mode": 0}
    if mode is not None:
        props["persist.boox.epdc.list_mode"] = mode
    rows = []
    with _Props(dev, **props):
        clean_ref = {}
        for b in levels:                                   # each level after a clean: the ghost-free reading
            _prime(dev, "flat", b)
            time.sleep(3)
            g = _still(out / f"ref-{b}.jpg", corners, "flat", b)
            bl, wh = refs(g)
            c = g[int(H * 0.3):int(H * 0.7), int(REF + CW * 0.3):int(W - REF - CW * 0.3)]
            clean_ref[b] = (float(np.median(c)) - bl) / max(wh - bl, 1.0)
        for a in levels:
            for b in levels:
                if a == b:
                    continue
                _prime(dev, "flat", a)
                time.sleep(2.5)
                video = out / f"t-{a}-{b}.mp4"
                t = threading.Thread(target=flicker.record, args=(video, 6.0))
                t.start()
                time.sleep(3.0)                             # ffmpeg needs ~2 s to start
                _show(dev, "flat", b)
                t.join()
                m = transition_metrics(_series(video, corners), 30)
                m.update(a=a, b=b, ghost=round(m["final"] - clean_ref[b], 4))
                rows.append(m)
                log(f"{a:3d}->{b:3d}  flash {m['flash']:.3f}  settle {m['settle_ms']:4d} ms  ghost {m['ghost']:+.3f}")
    return rows


def ghost(dev, out: Path, corners, targets=(255, 192, 128), log=print) -> list:
    """Show the blocks checker, switch to flat v, read the ghost; then let the shim's idle clean (0x13) run
    and read it again. Curve on, as the owner sees the panel."""
    f0, f255 = flats(dev, out, corners)
    rows = []
    for v in targets:
        with _Props(dev, **{"persist.boox.epdc.clean_mode": 0}):
            _prime(dev, "blocks")
            time.sleep(3)
            _show(dev, "flat", v)
            time.sleep(3)
            g1 = ghost_metric(_still(out / f"ghost-{v}-1.jpg", corners, "flat", v), f0, f255)
            if abs(g1) > 0.5:      # the whole checker still showing: a stale camera frame or a lost update
                g1b = ghost_metric(_still(out / f"ghost-{v}-1b.jpg", corners, "flat", v), f0, f255)
                log(f"blocks -> {v}: first reading {g1:+.3f} (checker fully visible), again {g1b:+.3f}")
                g1 = g1b
        # clean_mode back to its value: allow one clean now (1 gesture, no minimum interval)
        with _Props(dev, **{"persist.boox.epdc.clean_after": 1, "persist.boox.epdc.clean_min_s": 0}):
            _show(dev, "flat", 255 - v if v != 128 else 127)   # one more update so the clean has a rect
            time.sleep(0.5)
            _show(dev, "flat", v)
            time.sleep(5)                                       # 1.5 s idle, then the clean
            g2 = ghost_metric(_still(out / f"ghost-{v}-clean.jpg", corners, "flat", v), f0, f255)
        rows.append({"target": v, "ghost": g1, "after_clean": g2})
        log(f"blocks -> {v:3d}: ghost {g1:+.3f}, after clean {g2:+.3f}")
    return rows


def drops(dev, out: Path, corners, n: int = 20, props: dict | None = None, log=print) -> dict:
    """Alternate flat 0/255 n times; a change is dropped when the camera still shows the old level although
    Android drew the new one. Tone pass and cleans off, so only the update path is tested."""
    def content(img):
        x = _norm(img)
        return float(np.median(x[int(H * 0.3):int(H * 0.7), int(REF + CW * 0.3):int(W - REF - CW * 0.3)]))
    kv = {"persist.boox.lut.enable": 0, "persist.boox.epdc.clean_mode": 0, **(props or {})}
    dropped, stale = [], []
    with _Props(dev, **kv):
        _show(dev, "flat", 255)
        time.sleep(3)
        lo = hi = None
        for i in range(n):
            v = 0 if i % 2 == 0 else 255
            _show(dev, "flat", v)
            time.sleep(3)
            c = content(_still(out / f"drop-{i}.jpg", corners, "flat", v))
            if v == 0:
                lo = c if lo is None else min(lo, c)
            else:
                hi = c if hi is None else max(hi, c)
            mid = ((lo if lo is not None else 0.45) + (hi if hi is not None else 1.05)) / 2
            ok = (c < mid) == (v == 0)
            note = ""
            if not ok:
                # Second capture: avfoundation can hand back the previous capture's frame (2026-11-29).
                c2 = content(_still(out / f"drop-{i}-again.jpg", corners, "flat", v))
                if (c2 < mid) == (v == 0):
                    note = f"  camera was stale (again: {c2:.2f})"
                    stale.append(i)
                else:
                    dropped.append(i)
                    note = f"  DROPPED (again: {c2:.2f})"
            log(f"{i:2d} -> {v:3d}  camera {c:.2f}{note}")
    res = {"n": n, "dropped": dropped, "stale_camera": stale, "rate": round(len(dropped) / n, 3)}
    log(f"dropped {len(dropped)} of {n}, stale camera frames {len(stale)}")
    return res


class _Light:
    """Front light through Android brightness (service.sh mirrors it to onyx_bl_br 0..28); restored after."""

    def __init__(self, dev, level: int):
        self.dev, self.level = dev, level

    def __enter__(self):
        g = lambda k: self.dev.shell(f"settings get system {k}").strip()
        self.old = (g("screen_brightness_mode"), g("screen_brightness"))
        self.dev.shell(f"settings put system screen_brightness_mode 0; settings put system screen_brightness {self.level}")
        time.sleep(1.5)
        return self

    def __exit__(self, *a):
        mode, br = self.old
        self.dev.shell(f"settings put system screen_brightness {br}; settings put system screen_brightness_mode {mode}")


def light(dev, out: Path, corners, levels=(0, 100, 255), log=print) -> dict:
    """Wedge (bare and through the curve) at several front-light levels, each with its own flat field.
    ratio = white strip / black strip in camera units: the panel's contrast under that light."""
    res = {}
    for lv in levels:
        with _Light(dev, lv):
            fl = out / f"light-{lv}"
            fl.mkdir(exist_ok=True)
            fr = dev.shell("cat /sys/class/backlight/onyx_bl_br/brightness").strip()
            w = wedge(dev, fl, corners, log=lambda *m: log(f"light {lv} (onyx {fr}):", *m))
            b, wh = w["raw"]["black"], w["raw"]["white"]
            res[str(lv)] = {"onyx": fr, "ratio": round(wh / max(b, 1.0), 2), **w}
            log(f"light {lv} (onyx {fr}): strip ratio {res[str(lv)]['ratio']}")
    return res


def run(dev, out_dir: Path, what: str, corners, mode: int | None = None, log=print) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    dev.shell("input keyevent WAKEUP")
    res = {"wedge": lambda: wedge(dev, out, corners, log), "blend": lambda: blend(dev, out, corners, log),
           "transitions": lambda: transitions(dev, out, corners, mode=mode, log=log),
           "light": lambda: light(dev, out, corners, log=log),
           "ghost": lambda: ghost(dev, out, corners, log=log),
           "drops": lambda: drops(dev, out, corners, log=log)}[what]()
    (out / f"{what}.json").write_text(json.dumps(res, indent=1))
    dev.shell("input keyevent BACK")
    return res

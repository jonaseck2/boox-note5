"""Visual-style audit: predict what the e-ink panel shows for a screen, then score every text and icon
element for contrast. The prediction replicates device/epdcshim's tone pass exactly (luma, 32 px
photo/text tiles, two curves, 1 px bold), so it is exact for the pixels the shim writes and free of
camera noise. Camera shots are only used to spot-check the worst findings."""
import json
import re
import time
from pathlib import Path

import numpy as np

B = 32  # shim band/tile size


# Shim lut.* props and their defaults (mirrors epdcshim.c build_lut). ONE curve per profile for every tile:
# a separate photo curve made the same input render differently in neighbouring 32 px tiles, so flat
# backgrounds and wallpapers showed squares (owner photo 2026-11-29; rejected design, see screen-quality).
# Light: (black,0)-(knee_in,knee_out) with a midtone lift, then steep to (white,255), so the 238 page tier
# renders grey and 249/255 cards white. Dark pages: black lifted to dark_floor (ghosting). Photo tiles only
# skip the bold pass. Bold acts on steps of at least bold_step, so image texture is not thickened.
# floor (bench 2026-11-29): waveform 0x904 renders outputs 0-68 as one black, so every grey starts at 76
# and only input <= black outputs 0 (true black, identical on wf4, a clean black under the 0x13 clean).
DEFAULTS = {"black": 32, "white": 248, "knee_in": 240, "knee_out": 208, "floor": 76, "mid": 30, "pct": 35, "adaptive": 1,
            "bold": 1, "bold_step": 64, "auto_dark": 1, "dark_black": 16, "dark_white": 160, "dark_floor": 64,
            "dark_frac": 60, "dark_photo_lo": 72, "edges": 1, "edge_level": 110}


def curve(i: int, black: int, white: int, knee_in: int = 0, knee_out: int = 0, floor: int = 0, mid: int = 0,
          zero_black: bool = False) -> int:
    """One LUT entry, in the shim's integer arithmetic (fill_lut). Knee: (black,floor)-(knee_in,knee_out)-
    (white,255). mid: t + mid% * t(1-t) on the lower segment (or the whole line without a knee)."""
    if white <= black:
        white = black + 1
    if i <= black:
        return 0 if zero_black else floor
    if i >= white:
        return 255
    knee = black < knee_in < white and knee_out > floor
    if knee and i > knee_in:
        return knee_out + (i - knee_in) * (255 - knee_out) // (white - knee_in)
    hi_i, hi_o = (knee_in, knee_out) if knee else (white, 255)
    if not mid:
        return floor + (i - black) * (hi_o - floor) // (hi_i - black)
    t = (i - black) * 1000 // (hi_i - black)
    t = t + mid * t * (1000 - t) // 100000
    return floor + t * (hi_o - floor) // 1000


def lut(black: int, white: int, knee_in: int = 0, knee_out: int = 0, floor: int = 0, mid: int = 0,
        zero_black: bool = False) -> np.ndarray:
    return np.array([curve(i, black, white, knee_in, knee_out, floor, mid, zero_black) for i in range(256)], np.uint8)


def _lut(black: int, white: int) -> np.ndarray:
    return lut(black, white)


def dark_frame(luma: np.ndarray, p: dict, was_dark: bool = False) -> bool:
    """Shim's dark-page detector: share of luma < 64 on a 4 px grid. Enters the dark profile above
    dark_frac %, leaves it below dark_frac - 10 % (hysteresis; the audit passes was_dark=False)."""
    if not p.get("auto_dark", 1):
        return False
    s = luma[::4, ::4]
    pct = np.count_nonzero(s < 64) * 100 / max(s.size, 1)
    return pct > p.get("dark_frac", 60) - (10 if was_dark else 0)


def edges(luma: np.ndarray, lo: int = 230, step: int = 4) -> np.ndarray:
    """Outline mask: the boundary between two FLAT near-white surfaces (Material surface tiers 238, 241-249,
    255 all map to white under the text curve, so containers vanish into their background). A pixel is an
    edge when it differs from its left (or upper) neighbour by >= step, both are >= lo, the neighbour equals
    the pixel before it, and this pixel equals the one after it. Antialiased text edges are not flat on
    both sides, so text is not outlined."""
    l = luma.astype(np.int16)
    m = np.zeros(l.shape, bool)
    a, b, c, d = l[:, :-3], l[:, 1:-2], l[:, 2:-1], l[:, 3:]          # x-2, x-1, x, x+1
    m[:, 2:-1] |= (abs(c - b) >= step) & (b >= lo) & (c >= lo) & (a == b) & (c == d)
    a, b, c, d = l[:-3], l[1:-2], l[2:-1], l[3:]                      # y-2, y-1, y, y+1
    m[2:-1] |= (abs(c - b) >= step) & (b >= lo) & (c >= lo) & (a == b) & (c == d)
    return m


def simulate(img_bgr: np.ndarray, p: dict) -> np.ndarray:
    """Predicted panel grey (uint8 HxW) for a BGR screencap, using the shim's lut.* props `p`.
    A mostly dark frame gets the dark profile: its own text curve, a higher photo threshold (Material
    dark surfaces sit at luma 30-70) and a bold pass that widens light strokes instead of dark ones."""
    r, g, b = (img_bgr[..., 2].astype(np.int32), img_bgr[..., 1].astype(np.int32), img_bgr[..., 0].astype(np.int32))
    luma = ((54 * r + 183 * g + 19 * b) >> 8).astype(np.uint8)
    h, w = luma.shape
    p = {**DEFAULTS, **p}
    dark = dark_frame(luma, p)
    lo = p.get("dark_photo_lo", 72) if dark else 48
    photo = np.zeros((h, w), bool)
    darkbg = np.zeros((h, w), bool)        # light-on-dark tile: bold keeps the lighter neighbour
    for y0 in range(0, h, B):
        band = luma[y0:y0 + B:2]
        for x0 in range(0, w, B):
            t = band[:, x0:x0 + B:2]
            if not t.size:
                continue
            if p.get("adaptive", 1) and np.count_nonzero((t >= lo) & (t <= 208)) * 100 > p.get("pct", 35) * t.size:
                photo[y0:y0 + B, x0:x0 + B] = True
            if int(t.astype(np.int64).sum()) < 128 * t.size:
                darkbg[y0:y0 + B, x0:x0 + B] = True
    if dark:
        text = lut(p["dark_black"], p["dark_white"], floor=p["dark_floor"])[luma]
    else:
        text = lut(p["black"], p["white"], p["knee_in"], p["knee_out"], p["floor"], p["mid"], zero_black=True)[luma]
    out = text
    if p.get("bold", 1):
        prev = text.copy()                              # no left neighbour (row start, after a photo pixel): itself
        prev[:, 1:] = np.where(photo[:, :-1], text[:, 1:], text[:, :-1])
        step = np.abs(prev.astype(int) - text.astype(int)) >= p["bold_step"]
        lighter = np.ones_like(darkbg) if dark else darkbg
        bolded = np.where(lighter, np.maximum(text, prev), np.minimum(text, prev))
        out = np.where(photo | ~step, text, bolded)
    if p.get("edges", 1) and not dark:
        out = np.where(edges(luma), np.minimum(out, p["edge_level"]), out)
    return out.astype(np.uint8)


def score(pred: np.ndarray, bounds) -> dict:
    """Paper = the box's dominant grey; ink = 10th percentile of the pixels that differ from it by
    more than 12 levels (text and glyph strokes cover only a few % of wide label boxes)."""
    x0, y0, x1, y1 = bounds
    c = pred[max(y0, 0):y1, max(x0, 0):x1].ravel()
    if c.size == 0:
        return {"contrast": 0, "ink": 0, "paper": 0, "verdict": "empty"}
    paper = int(np.bincount(c, minlength=256).argmax())
    fg = c[np.abs(c.astype(int) - paper) > 12]
    if fg.size < max(12, c.size // 2000):
        return {"contrast": 0, "ink": paper, "paper": paper, "verdict": "vanishes"}
    ink = int(np.percentile(fg, 10)) if paper > 127 else int(np.percentile(fg, 90))
    con = abs(paper - ink)
    if con < 40:
        v = "vanishes"
    elif con < 100 or min(paper, ink) > 120 or max(paper, ink) < 170:
        v = "low"
    else:
        v = "ok"
    return {"contrast": con, "ink": ink, "paper": paper, "verdict": v}


def align(cam: np.ndarray, pred: np.ndarray) -> np.ndarray:
    """Refine the corner warp (accurate to ~60-80 px, 2026-11-28) by ECC registration of the camera frame
    onto the predicted panel image, at quarter scale. Falls back to the unrefined frame."""
    import cv2
    q = lambda a: cv2.resize(a, (a.shape[1] // 4, a.shape[0] // 4)).astype(np.float32) / 255
    m = np.eye(3, dtype=np.float32)
    try:
        _, m = cv2.findTransformECC(q(pred), q(cam), m, cv2.MOTION_HOMOGRAPHY,
                                    (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 100, 1e-5), None, 5)
    except cv2.error:
        return cam
    s = np.diag([4, 4, 1]).astype(np.float32)
    full = s @ m @ np.linalg.inv(s)
    return cv2.warpPerspective(cam, full, (cam.shape[1], cam.shape[0]),
                               flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderValue=255)


CAM_SIGMA = 3.0   # camera blur in screencap px: makes the expected/camera ratio median 1.03 (2026-11-28)


def expected_camera(pred: np.ndarray, cam: np.ndarray) -> np.ndarray:
    """What the camera would see if the panel showed exactly `pred`: blurred to the camera's sharpness and
    scaled into this frame's grey range (1st..99th percentile)."""
    import cv2
    b = cv2.GaussianBlur(pred.astype(np.float32), (0, 0), CAM_SIGMA)
    lo, hi = np.percentile(cam, 1), np.percentile(cam, 99)
    return (lo + (hi - lo) * b / 255).astype(np.uint8)


def _box_contrast(img: np.ndarray, bounds, pad: int = 6) -> int:
    x0, y0, x1, y1 = bounds
    h, w = img.shape
    c = img[max(y0 - pad, 0):min(y1 + pad, h), max(x0 - pad, 0):min(x1 + pad, w)].ravel()
    return int(np.percentile(c, 90)) - int(np.percentile(c, 5)) if c.size else 0


def score_camera(cam: np.ndarray, bounds, expected: np.ndarray | None = None) -> dict:
    """Camera contrast of an element (90th - 5th percentile of its padded box on the rectified frame) and,
    with `expected`, its ratio to what a perfect panel would give. Small text has low camera contrast
    even when perfect (blur), so only the ratio says the panel lost contrast: < 0.5 vanishes, < 0.7 low."""
    con = _box_contrast(cam, bounds)
    out = {"cam_contrast": con}
    if expected is not None:
        e = _box_contrast(expected, bounds)
        if e >= 15:
            r = round(con / e, 2)
            out.update(cam_ratio=r, cam_verdict="vanishes" if r < 0.5 else "low" if r < 0.7 else "ok")
    return out


def rescore(out_dir: Path) -> dict:
    """Recompute every element's scores from a finished run's saved files (xml, pred, cam)."""
    import cv2
    out_dir = Path(out_dir)
    rep = json.loads((out_dir / "report.json").read_text())
    for s in rep["screens"]:
        name = s["name"]
        pred = cv2.imread(str(out_dir / f"{name}.pred.png"), cv2.IMREAD_GRAYSCALE)
        cam = cv2.imread(str(out_dir / f"{name}.cam.jpg"), cv2.IMREAD_GRAYSCALE)
        ex = expected_camera(pred, cam) if cam is not None else None
        items = []
        for n in nodes((out_dir / f"{name}.xml").read_text()):
            n.update(score(pred, n["bounds"]))
            if cam is not None:
                n.update(score_camera(cam, n["bounds"], ex))
            items.append(n)
        s["all"] = items
        s["elements"] = len(items)
        s["flagged"] = [n for n in items if n["verdict"] != "ok" or n.get("cam_verdict", "ok") != "ok"]
    (out_dir / "report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False))
    return rep


def nodes(xml: str) -> list:
    """Visible elements worth reading: text, or an icon with a content description."""
    out = []
    for m in re.finditer(r"<node [^>]*>", xml):
        n = m.group(0)
        t = re.search(r'text="([^"]*)"', n).group(1)
        d = re.search(r'content-desc="([^"]*)"', n).group(1)
        b = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', n)
        pkg = re.search(r'package="([^"]*)"', n).group(1)
        if not b or not (t or d):
            continue
        x0, y0, x1, y1 = map(int, b.groups())
        if x1 - x0 < 8 or y1 - y0 < 8 or (x1 - x0) * (y1 - y0) > 1872 * 1404 * 0.25:
            continue
        out.append({"label": t or d, "kind": "text" if t else "icon", "pkg": pkg, "bounds": [x0, y0, x1, y1]})
    return out


# name -> adb shell command that brings the screen up (run from Home)
SCREENS = [
    ("home", "input keyevent HOME"),
    ("app-drawer", "input keyevent HOME; sleep 1; input swipe 936 1300 936 300 300"),
    ("notifications", "cmd statusbar expand-notifications"),
    ("quick-settings", "cmd statusbar expand-settings"),
    ("volume-panel", "input keyevent VOLUME_DOWN"),
    ("recents", "input keyevent APP_SWITCH"),
    ("settings", "am start -n com.android.settings/.Settings"),
    ("settings-display", "am start -a android.settings.DISPLAY_SETTINGS"),
    ("settings-eink", "am start -n org.boox.einksettings/.EinkSettingsActivity"),
    ("settings-wifi", "am start -a android.settings.WIFI_SETTINGS"),
    ("settings-apps", "am start -a android.settings.APPLICATION_SETTINGS"),
    ("settings-battery", "am start -a android.intent.action.POWER_USAGE_SUMMARY"),
    ("settings-about", "am start -a android.settings.DEVICE_INFO_SETTINGS"),
    ("chrome-hn", "am start -a android.intent.action.VIEW -d https://news.ycombinator.com -n com.android.chrome/com.google.android.apps.chrome.Main"),
    ("chrome-omni", "am start -a android.intent.action.VIEW -d https://omni.se -n com.android.chrome/com.google.android.apps.chrome.Main"),
    ("chrome-menu", "am start -n com.android.chrome/com.google.android.apps.chrome.Main; sleep 3; input keyevent MENU"),
    ("play-books", "am start -n com.google.android.apps.books/.app.BooksActivity"),
    ("keep", "am start -n com.google.android.keep/.activities.BrowseActivity"),
    ("play-store", "am start -n com.android.vending/.AssetBrowserActivity"),
    ("calendar", "am start -n org.lineageos.etar/com.android.calendar.AllInOneActivity"),
    ("files", "am start -n com.android.documentsui/.LauncherActivity"),
    ("contacts", "am start -n com.android.contacts/.activities.PeopleActivity"),
    ("keyboard", "am start -a android.intent.action.VIEW -d https://www.google.com -n com.android.chrome/com.google.android.apps.chrome.Main; sleep 4; input tap 936 140"),
    ("storytel", "am start -n grit.storytel.app/.MainActivity"),
    ("power-menu", "input keyevent --longpress POWER"),
    ("settings-sound", "am start -a android.settings.SOUND_SETTINGS"),
    ("settings-notifications", "am start -a android.settings.NOTIFICATION_SETTINGS"),
    ("settings-security", "am start -a android.settings.SECURITY_SETTINGS"),
    ("web-commons-potd", "am start -a android.intent.action.VIEW -d https://commons.wikimedia.org/wiki/Commons:Picture_of_the_day -n com.android.chrome/com.google.android.apps.chrome.Main"),
    ("web-wikipedia-article", "am start -a android.intent.action.VIEW -d https://en.wikipedia.org/wiki/Mount_Fuji -n com.android.chrome/com.google.android.apps.chrome.Main"),
    ("web-image-search", "am start -a android.intent.action.VIEW -d 'https://www.google.com/search?q=landscape+photography&udm=2' -n com.android.chrome/com.google.android.apps.chrome.Main"),
]


def props(dev) -> dict:
    out = {}
    for k, d in DEFAULTS.items():
        v = dev.getprop(f"persist.boox.lut.{'photo_pct' if k == 'pct' else k}")
        out[k] = int(v) if v.isdigit() else d
    return out


def run(dev, out_dir: Path, screens=SCREENS, log=print, corners=None) -> dict:
    """corners: camera panel corners (booxctl calibrate). With them, each screen also gets a rectified
    camera frame (<name>.cam.jpg) and camera contrast per element, the ground truth the prediction misses
    (panel physics: large dark fills render mid-grey, 2026-11-28)."""
    import cv2
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    p = props(dev)
    report = {"props": p, "screens": []}
    for name, cmd in screens:
        dev.shell("cmd statusbar collapse; input keyevent BACK; input keyevent HOME")
        time.sleep(1.5)
        dev.shell(cmd)
        time.sleep(4)
        xml = dev.shell("uiautomator dump /sdcard/ui.xml >/dev/null 2>&1; cat /sdcard/ui.xml")
        (out_dir / f"{name}.xml").write_text(xml)
        dev.screencap(out_dir / f"{name}.png")
        img = cv2.imread(str(out_dir / f"{name}.png"))
        pred = simulate(img, p)
        cv2.imwrite(str(out_dir / f"{name}.pred.png"), pred)
        cam = None
        if corners is not None:
            from . import camera, vision
            time.sleep(2.5)                        # let the idle clean land: measure what the owner sees
            frame = camera.capture(out_dir / f"{name}.camraw.jpg")
            cam = align(vision.warp_to_screen(cv2.imread(str(frame)), corners=corners), pred)
            cv2.imwrite(str(out_dir / f"{name}.cam.jpg"), cam, [cv2.IMWRITE_JPEG_QUALITY, 80])
            (out_dir / f"{name}.camraw.jpg").unlink(missing_ok=True)
        ex = expected_camera(pred, cam) if cam is not None else None
        items = []
        for n in nodes(xml):
            n.update(score(pred, n["bounds"]))
            if cam is not None:
                n.update(score_camera(cam, n["bounds"], ex))
            items.append(n)
        bad = [n for n in items if n["verdict"] != "ok" or n.get("cam_verdict", "ok") != "ok"]
        report["screens"].append({"name": name, "elements": len(items), "flagged": bad, "all": items})
        log(f"{name}: {len(items)} elements, {len(bad)} flagged")
    (out_dir / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
    return report

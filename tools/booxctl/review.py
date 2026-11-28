"""Build the screen-review artifact from `booxctl audit` runs (the screen-quality skill's loop, step 4).

review.build(after_dir, out_dir, before_dir=None) writes out_dir/data.json and out_dir/img/<screen>-*.jpg.
The page (review_page.html, published by the session) renders them and stores the owner's verdict per
screen in the artifact's db collection "feedback", which the session reads back to calibrate verdicts.
"""
import json
from pathlib import Path

import cv2


def verdict(items: list) -> tuple[str, str]:
    """(verdict, why) from per-element scores, fitted to the owner's 30 ratings of 2026-11-28 (25 of 30 agree;
    the uncalibrated v1 rule agreed on 16). Camera-faint and predicted-vanishing elements did not predict the
    owner's verdict, so they no longer count. The owner's two "not navigable" screens (shade, Play Store) were
    invisible CONTAINERS, which element scores cannot see, so the rule never says "not navigable"."""
    n = max(len(items), 1)
    pv = sum(i["verdict"] == "vanishes" for i in items)
    cv = sum(i.get("cam_verdict") == "vanishes" for i in items)
    cl = sum(i.get("cam_verdict") == "low" for i in items)
    why = f"{n} elements: camera vanishing {cv} ({cv / n:.0%}), camera faint {cl}, predicted vanishing {pv}"
    return ("hard" if cv / n >= 0.18 else "navigable"), why


def _jpg(src: Path, dst: Path, width: int = 936):
    img = cv2.imread(str(src))
    if img is None:
        return False
    h = int(img.shape[0] * width / img.shape[1])
    cv2.imwrite(str(dst), cv2.resize(img, (width, h), interpolation=cv2.INTER_AREA), [cv2.IMWRITE_JPEG_QUALITY, 72])
    return True


def build(after_dir: Path, out_dir: Path, before_dir: Path | None = None, notes: dict | None = None,
          changes: list | None = None, prior: dict | None = None) -> dict:
    """prior: the owner's previous-round feedback per screen ({verdict, comment}), shown on each card."""
    after_dir, out_dir = Path(after_dir), Path(out_dir)
    (out_dir / "img").mkdir(parents=True, exist_ok=True)
    rep = json.loads((after_dir / "report.json").read_text())
    before = {}
    if before_dir and (Path(before_dir) / "report.json").exists():
        before = {s["name"]: s for s in json.loads((Path(before_dir) / "report.json").read_text())["screens"]}
    screens = []
    for s in rep["screens"]:
        name, items = s["name"], s.get("all", s["flagged"])
        imgs = {}
        for key, src in (("camera", after_dir / f"{name}.cam.jpg"), ("screen", after_dir / f"{name}.png"),
                         ("predicted", after_dir / f"{name}.pred.png")):
            if _jpg(src, out_dir / "img" / f"{name}-{key}.jpg"):
                imgs[key] = f"img/{name}-{key}.jpg"
        if before_dir and _jpg(Path(before_dir) / f"{name}.cam.jpg", out_dir / "img" / f"{name}-before.jpg"):
            imgs["before"] = f"img/{name}-before.jpg"
        v, why = verdict(items)
        bv = verdict(before[name].get("all", before[name]["flagged"]))[0] if name in before else None
        worst = sorted((i for i in items if i["verdict"] != "ok" or i.get("cam_verdict", "ok") != "ok"),
                       key=lambda i: (i.get("cam_contrast", 999), i["contrast"]))[:8]
        screens.append({"name": name, "verdict": v, "why": why, "before_verdict": bv, "images": imgs,
                        "note": (notes or {}).get(name, ""),
                        "prior": {k: (prior or {}).get(name, {}).get(k) for k in ("verdict", "comment")},
                        "worst": [{"label": i["label"][:60], "kind": i["kind"], "pred": i["contrast"],
                                   "cam": i.get("cam_contrast")} for i in worst]})
    data = {"props": rep["props"], "screens": screens, "changes": changes or []}
    (out_dir / "data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False))
    return data

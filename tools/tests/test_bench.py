import numpy as np
from booxctl import bench


def test_render_matches_activity_geometry():
    img = bench.render("wedge")
    assert img.shape == (1404, 1872) and img[700, 10] == 0 and img[700, 1870] == 255
    assert img[300, bench.REF + 5] == 0 and img[300, 1872 - bench.REF - 5] == 255 and img[1300, bench.REF + 5] == 0


def test_sample_normalises_out_camera_exposure():
    img = bench.render("wedge").astype(float)
    cam = (40 + img * 0.6).astype(np.uint8)            # camera sees 40..193, not 0..255
    r = bench.sample(cam, "wedge")
    assert abs(r["levels"]["136"] - 136 / 255) < 0.01 and abs(r["levels"]["0"]) < 0.01


def test_blend_patches_have_expected_means():
    img = bench.render("blend")
    for name, box in bench.patches("blend"):
        x0, y0, x1, y1 = box
        assert abs(img[y0:y1, x0:x1].mean() - bench.BLEND_MEAN[name]) < 2, name


def test_transition_metrics_find_flash_settle_and_level():
    fps = 30
    s = np.r_[np.full(30, 0.2), np.linspace(0.2, 0.0, 3), np.linspace(0.0, 0.8, 9), np.full(48, 0.8)]
    m = bench.transition_metrics(s, fps)
    assert abs(m["start"] - 0.2) < 1e-6 and abs(m["final"] - 0.8) < 1e-6
    assert abs(m["flash"] - 0.2) < 0.01                 # dipped to 0.0 below the start level
    assert 300 <= m["settle_ms"] <= 450


def test_flat_field_removes_glare_gradient():
    """Glare on the top half (camera 2026-11-29) must not reorder the wedge."""
    y = np.arange(1404)[:, None]
    glare = np.where(y < 702, 60.0, 0.0)                # added light on the top half only
    gain = 0.6
    def cam(img):
        return np.clip(30 + img.astype(float) * gain + glare, 0, 255).astype(np.uint8)
    f0, f255 = cam(bench.render("flat", 0)), cam(bench.render("flat", 255))
    r = bench.sample(cam(bench.render("wedge")), "wedge", f0, f255)
    assert abs(r["levels"]["119"] - 119 / 255) < 0.02 and abs(r["levels"]["136"] - 136 / 255) < 0.02


def test_ghost_metric_reads_the_old_checker_under_a_flat_frame():
    flat, blocks = bench.render("flat", 200).astype(float), bench.render("blocks").astype(float)
    cam = (flat * 0.9 + blocks * 0.1).astype(np.uint8)    # 10 % of the old image remains
    assert bench.ghost_metric(cam) < -0.05
    assert abs(bench.ghost_metric(bench.render("flat", 200))) < 0.01

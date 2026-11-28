from booxctl import review


def _items(n, cv=0, cl=0, pv=0):
    out = []
    for i in range(n):
        out.append({"verdict": "vanishes" if i < pv else "ok",
                    "cam_verdict": "vanishes" if i < cv else "low" if i < cv + cl else "ok"})
    return out


def test_faint_camera_elements_alone_do_not_make_a_screen_hard():
    """Owner 2026-11-28: home (cam faint 0.69) and Chrome menu (0.63) are navigable."""
    assert review.verdict(_items(16, cl=11))[0] == "navigable"


def test_predicted_vanishing_icons_alone_do_not_fail_a_screen():
    """Owner: app drawer navigable with 4 predicted-vanishing elements."""
    assert review.verdict(_items(26, pv=4))[0] == "navigable"


def test_camera_vanishing_share_makes_a_screen_hard():
    """Owner: Quick Settings (0.18), Storytel (0.83), image search (0.36) hard."""
    assert review.verdict(_items(33, cv=6))[0] == "hard"
    assert review.verdict(_items(6, cv=5))[0] == "hard"

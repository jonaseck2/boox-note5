import numpy as np
from booxctl import audit

# Curve v1 values: these tests pin the tile logic (photo test, bold, outlines), not the curve shape.
P = dict(black=40, white=235, knee_out=0, pblack=16, pwhite=245, pfloor=0, pmid=0, pct=35, adaptive=1, bold=1,
         edge_level=140)


def test_text_tile_curve_maps_near_white_to_white_and_dark_to_black():
    img = np.full((64, 64, 3), 240, np.uint8)
    img[10:12, :, :] = 60
    pred = audit.simulate(img, P)
    assert pred[0, 0] == 255 and pred[10, 5] == int((60 - 40) * 255 / 195)


def test_bold_extends_dark_stroke_one_pixel_right():
    img = np.full((32, 32, 3), 255, np.uint8)
    img[:, 10] = 0
    pred = audit.simulate(img, P)
    assert pred[5, 10] == 0 and pred[5, 11] == 0 and pred[5, 12] == 255


def test_photo_tile_gets_gentle_curve():
    img = np.tile(np.linspace(60, 200, 32, dtype=np.uint8), (32, 1))[:, :, None].repeat(3, 2)
    pred = audit.simulate(img, P)
    # a mid-grey photo tile keeps mid tones (gentle 16/245) instead of the strong curve
    assert abs(int(pred[0, 16]) - int((int(img[0, 16, 0]) - 16) * 255 / 229)) <= 1


def test_score_flags_light_grey_text_on_white():
    pred = np.full((40, 200), 255, np.uint8)
    pred[15:25, 20:180] = 235                            # faint text
    s = audit.score(pred, (0, 0, 200, 40))
    assert s["contrast"] < 40 and s["verdict"] == "vanishes"


def test_score_passes_black_text_on_white():
    pred = np.full((40, 200), 255, np.uint8)
    pred[15:25, 20:180:3] = 0
    assert audit.score(pred, (0, 0, 200, 40))["verdict"] == "ok"


def test_short_text_in_wide_box_is_found():
    pred = np.full((31, 1132), 255, np.uint8)
    pred[8:22, 0:115:3] = 0                              # "Brightness": ~1.6% of the box
    s = audit.score(pred, (0, 0, 1132, 31))
    assert s["verdict"] == "ok" and s["contrast"] > 200


DARK = dict(P, auto_dark=1, dark_black=20, dark_white=180, dark_floor=0, dark_frac=60, dark_photo_lo=72)


def _dark_page():
    img = np.full((64, 64, 3), 30, np.uint8)            # Material dark surface
    img[:, 10] = 180                                     # a 1 px light text stroke
    return img


def test_mostly_dark_frame_uses_dark_curve():
    pred = audit.simulate(_dark_page(), DARK)
    assert pred[5, 0] == (30 - 20) * 255 // 160 and pred[5, 10] == 255


def test_dark_frame_bold_extends_light_stroke():
    pred = audit.simulate(_dark_page(), DARK)
    assert pred[5, 11] == 255 and pred[5, 12] == (30 - 20) * 255 // 160


def test_dark_frame_dark_grey_card_is_not_a_photo():
    img = np.full((64, 64, 3), 30, np.uint8)
    img[32:, 32:] = 60                                   # surfaceContainer card: mid-grey under the light rule
    pred = audit.simulate(img, DARK)
    assert pred[40, 40] == (60 - 20) * 255 // 160        # text curve, not the photo curve


def test_auto_dark_off_keeps_light_curve_but_not_the_light_stroke_loss():
    pred = audit.simulate(_dark_page(), dict(DARK, auto_dark=0))
    v = (180 - 40) * 255 // 195
    # light curve on the surface; the dark tile's bold keeps the lighter neighbour, so the 1 px stroke stays
    assert pred[5, 0] == 0 and pred[5, 10] == v and pred[5, 11] == v


def test_dark_tile_in_light_frame_keeps_light_text():
    """Quick Settings active tile: light label on a dark fill inside a mostly white frame (2026-11-28)."""
    img = np.full((128, 128, 3), 255, np.uint8)
    img[32:64, 32:64] = 36                               # dark tile fill, one 32 px shim tile
    img[40:56, 44] = 218                                 # 1 px light label stroke
    pred = audit.simulate(img, P)
    assert pred[48, 44] >= 200 and pred[48, 45] >= 200   # kept and widened, not erased
    assert pred[48, 40] == 0                             # the fill stays black


def test_light_frame_ignores_dark_profile():
    img = np.full((64, 64, 3), 240, np.uint8)
    img[10:12, :, :] = 60
    pred = audit.simulate(img, DARK)
    assert pred[0, 0] == 255 and pred[10, 5] == int((60 - 40) * 255 / 195)


def test_outline_between_flat_near_white_surfaces():
    """Settings: a 249 card on a 238 page maps to one white; the boundary gets an outline."""
    img = np.full((64, 64, 3), 238, np.uint8)
    img[16:48, 16:48] = 249
    pred = audit.simulate(img, P)
    assert pred[30, 16] == 140 and pred[16, 30] == 140    # left and top card edges outlined
    assert pred[30, 30] == 255 and pred[30, 5] == 255     # fills stay white


def test_no_outline_on_antialiased_text_edge():
    img = np.full((32, 64, 3), 255, np.uint8)
    img[8:24, 20:26] = np.array([250, 240, 200, 120, 40, 40])[None, :, None]   # a soft glyph edge
    pred = audit.simulate(img, P)
    assert pred[15, 21] != 140 and pred[15, 20] != 140


# --- Curve v2 from owner review 2026-11-28 (defaults, no explicit props) ---

def test_page_background_tier_is_light_grey_and_cards_stay_white():
    """Settings x8: 'would prefer the grey behind ... visible rather than white'."""
    img = np.full((96, 96, 3), 238, np.uint8)
    img[32:64, 32:64] = 249
    pred = audit.simulate(img, {})
    assert 190 <= pred[10, 10] <= 220 and pred[48, 48] == 255


def test_secondary_grey_text_darker_than_old_linear_curve():
    assert audit.curve(150, 40, 248, 240, 208) < (150 - 40) * 255 // 195


def test_default_outline_is_darker():
    """Notifications: 'should have a slightly darker grey to outline the button base'."""
    img = np.full((64, 64, 3), 238, np.uint8)
    img[16:48, 16:48] = 249
    assert audit.simulate(img, {})[30, 16] <= 115


def test_dark_page_lifts_black_and_separates_panels():
    """Play Store: 'panels should be brighter against a dark background ... ghosting is brutal'."""
    img = np.full((128, 128, 3), 19, np.uint8)
    img[32:96, 32:96] = 31
    pred = audit.simulate(img, {})
    assert pred[10, 10] >= 60 and int(pred[64, 64]) - int(pred[10, 10]) >= 12


def test_photo_curve_has_floor_and_brighter_midtones():
    """Storytel / image search: 'avoid black'; Chrome: 'the beard is brighter than the prediction'."""
    lut = audit.lut(16, 245, floor=40, mid=30)
    assert lut[0] == 40 and lut[255] == 255 and lut[130] > 40 + (130 - 16) * 215 // 229


def test_dark_page_photo_uses_dark_floor_so_tiles_do_not_seam():
    img = np.full((128, 128, 3), 19, np.uint8)
    img[32:64, 32:64] = np.tile(np.linspace(80, 200, 32, dtype=np.uint8), (32, 1))[:, :, None]
    img[40, 40] = 19                                       # a black pixel inside the photo tile
    pred = audit.simulate(img, {})
    assert pred[40, 40] == pred[10, 10]

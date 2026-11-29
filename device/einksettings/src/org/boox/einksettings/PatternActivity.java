package org.boox.einksettings;

import android.app.Activity;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;

/**
 * Panel bench test patterns (tools/booxctl/bench.py, same geometry). Full screen at native resolution:
 *   am start -n org.boox.einksettings/.PatternActivity --es p wedge|blend|blocks|flat [--ei v 0..255]
 * singleTop: a second am start repaints in onNewIntent without an activity transition.
 * Every pattern has a black strip (x < REF) and a white strip (x >= W - REF): the camera's auto-exposure
 * is normalised out per frame against them.
 */
public class PatternActivity extends Activity {
    static final int W = 1872, H = 1404, REF = 192;
    static final String[] BLEND = {"flat128", "checker1", "checker2", "linesh1", "linesv1", "flat64",
                                   "flat192", "dither25", "dither75", "linesh2", "linesv2", "flat0"};
    private View view;
    private Bitmap bmp;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON | WindowManager.LayoutParams.FLAG_FULLSCREEN);
        view = new View(this) {
            @Override
            protected void onDraw(Canvas c) { if (bmp != null) c.drawBitmap(bmp, 0, 0, null); }
        };
        setContentView(view);
        getWindow().setDecorFitsSystemWindows(false);
        WindowInsetsController ic = getWindow().getInsetsController();
        if (ic != null) {
            ic.hide(WindowInsets.Type.systemBars());
            ic.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
        }
        paint(getIntent());
    }

    @Override
    protected void onNewIntent(Intent i) {
        super.onNewIntent(i);
        setIntent(i);
        paint(i);
    }

    private void paint(Intent i) {
        String p = i.getStringExtra("p");
        bmp = render(p == null ? "wedge" : p, i.getIntExtra("v", 128));
        bmp.setDensity(Bitmap.DENSITY_NONE);   // draw 1:1, never density-scaled
        view.invalidate();
    }

    static Bitmap render(String p, int v) {
        // Integer arithmetic only: a per-pixel string compare took seconds per pattern, longer than the
        // bench waited (2026-11-29).
        int[] px = new int[W * H];
        int cw = W - 2 * REF, mode = p.equals("flat") ? 0 : p.equals("wedge") ? 1 : p.equals("blocks") ? 3 : 2;
        int[] code = new int[BLEND.length];
        for (int k = 0; k < BLEND.length; k++) code[k] = blendCode(BLEND[k]);
        for (int y = 0; y < H; y++) {
            int row = y * 2 / H, o = y * W;
            for (int x = 0; x < W; x++) {
                int g;
                if (x < REF) g = 0;
                else if (x >= W - REF) g = 255;
                else if (mode == 0) g = v;
                else if (mode == 3) g = ((((x - REF) / 96) + (y / 96)) & 1) == 0 ? 0 : 255;   // ghost source
                else if (mode == 1) g = Math.min(255, (x - REF) * 16 / cw * 17);   // 16 full-height columns: every level sees the same glare
                else g = blend(code[(x - REF) * 6 / cw + row * 6], x, y);
                px[o + x] = 0xFF000000 | g << 16 | g << 8 | g;
            }
        }
        return Bitmap.createBitmap(px, W, H, Bitmap.Config.ARGB_8888);
    }

    static int blendCode(String k) {
        switch (k) {
            case "checker1": return -1; case "checker2": return -2; case "linesh1": return -3;
            case "linesv1": return -4; case "linesh2": return -5; case "linesv2": return -6;
            case "dither25": return -7; case "dither75": return -8;
            default: return Integer.parseInt(k.substring(4));      // flatN: the grey itself
        }
    }

    static int blend(int c, int x, int y) {
        switch (c) {
            case -1: return ((x + y) & 1) == 0 ? 0 : 255;
            case -2: return (((x >> 1) + (y >> 1)) & 1) == 0 ? 0 : 255;
            case -3: return (y & 1) == 0 ? 0 : 255;
            case -4: return (x & 1) == 0 ? 0 : 255;
            case -5: return ((y >> 1) & 1) == 0 ? 0 : 255;
            case -6: return ((x >> 1) & 1) == 0 ? 0 : 255;
            case -7: return (x & 1) == 0 && (y & 1) == 0 ? 255 : 0;    // mean 64
            case -8: return (x & 1) == 0 && (y & 1) == 0 ? 0 : 255;    // mean 191
            default: return c;
        }
    }
}

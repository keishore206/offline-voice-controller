package com.crvoice.app;

import android.content.Context;
import android.content.Intent;
import android.graphics.PixelFormat;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.Image;
import android.media.ImageReader;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.util.DisplayMetrics;
import android.view.WindowManager;

import java.nio.ByteBuffer;

/** Low-resolution live copy of the phone screen (MediaProjection -> ImageReader), for reading the hand and elixir. */
public final class ScreenGrabber {
    public static final int WIDTH = 540;
    private final MediaProjection mp;
    private final ImageReader reader;
    private final VirtualDisplay vd;
    private final HandlerThread ht = new HandlerThread("capture");
    private final int w, h;
    private volatile Vision.Frame last;
    private byte[] row;
    public volatile boolean stopped;

    public ScreenGrabber(Context c, int resultCode, Intent data, Runnable onStop) {
        ht.start();
        Handler hd = new Handler(ht.getLooper());
        MediaProjectionManager mpm = (MediaProjectionManager) c.getSystemService(Context.MEDIA_PROJECTION_SERVICE);
        mp = mpm.getMediaProjection(resultCode, data);
        mp.registerCallback(new MediaProjection.Callback() {
            @Override public void onStop() { stopped = true; if (onStop != null) onStop.run(); }
        }, hd);
        DisplayMetrics dm = new DisplayMetrics();
        ((WindowManager) c.getSystemService(Context.WINDOW_SERVICE)).getDefaultDisplay().getRealMetrics(dm);
        int rw = Math.min(dm.widthPixels, dm.heightPixels), rh = Math.max(dm.widthPixels, dm.heightPixels);   // portrait game
        w = WIDTH;
        h = Math.round((float) rh * WIDTH / rw);
        reader = ImageReader.newInstance(w, h, PixelFormat.RGBA_8888, 2);
        vd = mp.createVirtualDisplay("crvoice", w, h, Math.max(120, dm.densityDpi * WIDTH / rw),
                DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, reader.getSurface(), null, hd);
    }

    /** Newest screen frame (the previous one again if the screen did not change). */
    public synchronized Vision.Frame grab() {
        Image img = null;
        try {
            img = reader.acquireLatestImage();
            if (img == null) return last;
            Image.Plane p = img.getPlanes()[0];
            ByteBuffer buf = p.getBuffer();
            int ps = p.getPixelStride(), rs = p.getRowStride(), iw = img.getWidth(), ih = img.getHeight();
            int[] px = new int[iw * ih];
            if (row == null || row.length < rs) row = new byte[rs];
            for (int y = 0; y < ih; y++) {
                buf.position(y * rs);
                buf.get(row, 0, Math.min(rs, buf.remaining()));
                int o = y * iw;
                for (int x = 0; x < iw; x++) {
                    int i = x * ps;
                    px[o + x] = ((row[i] & 255) << 16) | ((row[i + 1] & 255) << 8) | (row[i + 2] & 255);
                }
            }
            last = new Vision.Frame(iw, ih, px, SystemClock.uptimeMillis());
            return last;
        } catch (Exception e) {
            return last;
        } finally {
            if (img != null) img.close();
        }
    }

    public void stop() {
        try { vd.release(); } catch (Exception ignored) { }
        try { reader.close(); } catch (Exception ignored) { }
        try { mp.stop(); } catch (Exception ignored) { }
        ht.quitSafely();
    }
}

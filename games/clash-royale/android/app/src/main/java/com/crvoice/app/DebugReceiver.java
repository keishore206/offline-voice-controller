package com.crvoice.app;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.SystemClock;

/**
 * Test hooks for USB debugging only (the manifest protects them with android.permission.DUMP, which only the adb shell
 * and the system hold).
 *   adb shell am broadcast -n com.crvoice.app/.DebugReceiver -a com.crvoice.app.SAY --es text "giant right bridge"
 *   adb shell am broadcast -n com.crvoice.app/.DebugReceiver -a com.crvoice.app.AI --ez on true
 */
public final class DebugReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context c, Intent i) {
        if ("com.crvoice.app.AI".equals(i.getAction())) {
            ControlService.setAi(c, i.getBooleanExtra("on", true));
            return;
        }
        ControlService cs = ControlService.inst;
        String t = i.getStringExtra("text");
        if (cs == null || t == null) return;
        ControlService.uiLog("adb command: " + t);
        cs.submit(t, SystemClock.uptimeMillis());
    }
}

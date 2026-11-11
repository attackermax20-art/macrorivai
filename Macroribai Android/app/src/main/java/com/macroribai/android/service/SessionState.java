package com.macroribai.android.service;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.List;
import java.util.Locale;

/** In-memory session status. Captured frames and logs are never uploaded automatically. */
public final class SessionState {
    private SessionState() {}

    public static volatile String message = "Ready for setup";
    public static volatile boolean captureReady;
    public static volatile boolean captureVisible = true;
    public static volatile boolean running;
    public static volatile boolean paused;
    public static volatile long frameCount;
    public static volatile long frameTimeMs;
    public static volatile long captureGeneration;
    public static volatile int captureWidth;
    public static volatile int captureHeight;
    private static final List<String> LOG = new ArrayList<>();

    public static synchronized void log(String text) {
        message = text;
        String when = new SimpleDateFormat("HH:mm:ss", Locale.US).format(new Date());
        LOG.add(when + "  " + text);
        while (LOG.size() > 160) LOG.remove(0);
    }

    public static synchronized List<String> logLines() {
        return new ArrayList<>(LOG);
    }

    public static synchronized void clearLog() {
        LOG.clear();
    }
}

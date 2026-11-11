package com.macroribai.android.service;

import android.accessibilityservice.AccessibilityService;
import android.accessibilityservice.GestureDescription;
import android.graphics.Path;
import android.graphics.PathMeasure;
import android.graphics.Rect;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.accessibility.AccessibilityEvent;
import android.view.accessibility.AccessibilityNodeInfo;
import android.view.WindowManager;

import com.macroribai.android.core.GestureStep;
import com.macroribai.android.core.PixelPoint;
import com.macroribai.android.core.PointN;
import com.macroribai.android.core.Viewport;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** One serialized gesture owner. No shell, ADB, root, or passive global-touch recording. */
public final class MacroAccessibilityService extends AccessibilityService {
    public static final String GAME_PACKAGE = "com.supercell.clashofclans";
    private static final long CHUNK_MS = 250;
    private static volatile MacroAccessibilityService service;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private volatile Run active;

    public static MacroAccessibilityService instance() { return service; }
    public static boolean isConnected() { return service != null; }
    public boolean isPlaybackIdle() { return active == null; }

    public static String foregroundPackage() {
        MacroAccessibilityService s = service;
        if (s == null) return "";
        try {
            AccessibilityNodeInfo root = s.getRootInActiveWindow();
            return root == null || root.getPackageName() == null ? "" : root.getPackageName().toString();
        } catch (RuntimeException disconnected) { return ""; }
    }

    /** Physical screen bounds of the currently active app window, not capture-buffer pixels. */
    public static Rect foregroundBounds() {
        MacroAccessibilityService s = service;
        if (s == null) return null;
        try {
            AccessibilityNodeInfo root = s.getRootInActiveWindow();
            if (root == null) return null;
            Rect rect = new Rect();
            root.getBoundsInScreen(rect);
            return rect.isEmpty() ? null : rect;
        } catch (RuntimeException disconnected) { return null; }
    }

    @Override protected void onServiceConnected() {
        service = this;
        SessionState.log("Touch service ready");
    }

    @Override public void onAccessibilityEvent(AccessibilityEvent event) {
        Run run = active;
        if (run == null || run.cancelled) return;
        if (event.getEventType() == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED
                || event.getEventType() == AccessibilityEvent.TYPE_WINDOWS_CHANGED) {
            String foreground = foregroundPackage();
            if (!foreground.isEmpty() && !run.allowedPackage.equals(foreground))
                cancel("Paused: target app is no longer in front", true);
        }
    }

    @Override public void onInterrupt() {
        cancel("Touch service interrupted — replay stopped", true);
    }

    @Override public void onDestroy() {
        cancel("Touch service disconnected", false);
        service = null;
        super.onDestroy();
    }

    /**
     * Replay only on the explicitly selected app. Own app allows a harmless test canvas;
     * game input additionally requires a fresh, live screen-capture session.
     */
    public void play(List<GestureStep> steps, Viewport viewport, String allowedPackage) {
        enqueue(steps, viewport, allowedPackage, false, false);
    }

    /** Explicit diagnostic action only. No camera movement is inserted into attack playback. */
    public void pinch(Viewport viewport, boolean zoomOut, String allowedPackage) {
        enqueue(Collections.singletonList(GestureStep.hold(0.5, 0.5, 500)),
                viewport, allowedPackage, true, zoomOut);
    }

    private void enqueue(List<GestureStep> steps, Viewport viewport, String allowedPackage,
                         boolean pinch, boolean zoomOut) {
        if (steps == null || steps.isEmpty() || viewport == null) {
            SessionState.log("Add a gesture and calibrate its area first");
            return;
        }
        List<GestureStep> copied = new ArrayList<>(steps);
        handler.post(() -> {
            if (active != null) {
                SessionState.log("Previous gesture is finishing — wait before replay");
                return;
            }
            if (!getPackageName().equals(allowedPackage) && !GAME_PACKAGE.equals(allowedPackage)) {
                SessionState.log("Replay target is not supported");
                return;
            }
            Run run = new Run(copied, viewport, allowedPackage, SessionState.captureGeneration);
            run.pinch = pinch;
            run.zoomOut = zoomOut;
            String error = readinessError(run);
            if (error != null) { SessionState.log(error); return; }
            active = run;
            SessionState.paused = false;
            SessionState.running = true;
            SessionState.log(pinch ? "Testing two-finger " + (zoomOut ? "zoom out" : "zoom in")
                    : "Replaying " + copied.size() + " gesture(s)");
            nextStep(run);
        });
    }

    public void stopPlayback() {
        handler.post(() -> cancel("Playback stopped", false));
    }

    /** Pause stops the sequence; a fresh explicit replay starts it from the beginning. */
    public void pausePlayback() {
        handler.post(() -> cancel("Paused — replay will start from the beginning", true));
    }

    private String readinessError(Run run) {
        // Package and bounds must come from the same live root snapshot. Do
        // not combine a previous game's package with a different app's bounds.
        AccessibilityNodeInfo root;
        try { root = getRootInActiveWindow(); }
        catch (RuntimeException disconnected) { return "Touch service disconnected — replay stopped"; }
        if (root == null || root.getPackageName() == null
                || !run.allowedPackage.contentEquals(root.getPackageName()))
            return "Open the selected app before replay";
        long viewportRight = (long) run.viewport.left + run.viewport.width;
        long viewportBottom = (long) run.viewport.top + run.viewport.height;
        if (viewportRight > Integer.MAX_VALUE || viewportBottom > Integer.MAX_VALUE)
            return "Game area is invalid — recalibrate before replay";
        Rect appBounds = new Rect();
        root.getBoundsInScreen(appBounds);
        if (appBounds.isEmpty() || !appBounds.contains(run.viewport.left, run.viewport.top,
                (int) viewportRight, (int) viewportBottom))
            return "Game area is outside the active app — recalibrate before replay";
        Rect displayBounds = getSystemService(WindowManager.class).getMaximumWindowMetrics().getBounds();
        if (!displayBounds.contains(run.viewport.left, run.viewport.top,
                (int) viewportRight, (int) viewportBottom))
            return "Game area is outside the display — recalibrate before replay";
        if (run.windowBounds == null) {
            run.windowBounds = new Rect(appBounds);
            run.displayBounds = new Rect(displayBounds);
        } else if (!run.windowBounds.equals(appBounds) || !run.displayBounds.equals(displayBounds)) {
            return "Window size changed — recalibrate before replay";
        }
        if (!getPackageName().equals(run.allowedPackage)) {
            if (!SessionState.captureReady) return "Start screen capture before game replay";
            if (!SessionState.captureVisible) return "Captured game is not visible — playback paused";
            if (run.captureGeneration != SessionState.captureGeneration)
                return "Screen layout changed — recalibrate before replay";
            if (SessionState.captureWidth != displayBounds.width()
                    || SessionState.captureHeight != displayBounds.height())
                return "Capture and display sizes differ — use full-screen capture and recalibrate";
            if (SystemClock.elapsedRealtime() - SessionState.frameTimeMs > 2000)
                return "No fresh game frame — playback paused";
        }
        return null;
    }

    private void nextStep(Run run) {
        if (active != run) return;
        if (run.cancelled) { finish(run); return; }
        String error = readinessError(run);
        if (error != null) { cancel(error, true); return; }
        if (run.index >= run.steps.size()) {
            long actual = SystemClock.elapsedRealtime() - run.started;
            active = null;
            SessionState.running = false;
            SessionState.paused = false;
            SessionState.log("Replay complete: " + run.steps.size() + " gesture(s), " + actual + " ms");
            return;
        }
        run.step = run.steps.get(run.index);
        run.elapsed = 0;
        run.previousStroke = null;
        run.previousStroke2 = null;
        Path path = new Path();
        boolean first = true;
        for (PointN p : run.step.points) {
            PixelPoint pixel = run.viewport.map(p);
            if (first) {
                path.moveTo(pixel.x, pixel.y);
                run.lastX = pixel.x;
                run.lastY = pixel.y;
                first = false;
            } else path.lineTo(pixel.x, pixel.y);
        }
        run.measure = new PathMeasure(path, false);
        run.length = run.measure.getLength();
        if (run.pinch) {
            double from = run.zoomOut ? 0.30 : 0.08;
            double to = run.zoomOut ? 0.08 : 0.30;
            PixelPoint leftFrom = run.viewport.map(new PointN(0.5 - from, 0.5));
            PixelPoint leftTo = run.viewport.map(new PointN(0.5 - to, 0.5));
            PixelPoint rightFrom = run.viewport.map(new PointN(0.5 + from, 0.5));
            PixelPoint rightTo = run.viewport.map(new PointN(0.5 + to, 0.5));
            Path left = new Path();
            left.moveTo(leftFrom.x, leftFrom.y);
            left.lineTo(leftTo.x, leftTo.y);
            Path right = new Path();
            right.moveTo(rightFrom.x, rightFrom.y);
            right.lineTo(rightTo.x, rightTo.y);
            run.measure = new PathMeasure(left, false);
            run.measure2 = new PathMeasure(right, false);
            run.length = run.measure.getLength();
            run.length2 = run.measure2.getLength();
            run.lastX = leftFrom.x;
            run.lastY = leftFrom.y;
            run.lastX2 = rightFrom.x;
            run.lastY2 = rightFrom.y;
        }
        dispatchChunk(run);
    }

    private void dispatchChunk(Run run) {
        if (active != run) return;
        if (run.cancelled) { releaseContinuation(run); return; }
        String error = readinessError(run);
        if (error != null) { cancel(error, true); return; }
        long chunk = Math.min(CHUNK_MS, run.step.durationMs - run.elapsed);
        boolean continues = run.elapsed + chunk < run.step.durationMs;
        Path part = new Path();
        float nextX = run.lastX;
        float nextY = run.lastY;
        if (run.length > 0) {
            float from = run.length * run.elapsed / run.step.durationMs;
            float to = run.length * (run.elapsed + chunk) / run.step.durationMs;
            if (!run.measure.getSegment(from, to, part, true)) part.moveTo(run.lastX, run.lastY);
            float[] end = new float[2];
            run.measure.getPosTan(to, end, null);
            nextX = end[0];
            nextY = end[1];
        } else part.moveTo(run.lastX, run.lastY);
        final float endX = nextX;
        final float endY = nextY;
        GestureDescription.StrokeDescription stroke = run.previousStroke == null
                ? new GestureDescription.StrokeDescription(part, 0, chunk, continues)
                : run.previousStroke.continueStroke(part, 0, chunk, continues);
        GestureDescription.Builder builder = new GestureDescription.Builder().addStroke(stroke);
        GestureDescription.StrokeDescription second = null;
        float[] secondEnd = {run.lastX2, run.lastY2};
        if (run.pinch) {
            Path part2 = new Path();
            float from = run.length2 * run.elapsed / run.step.durationMs;
            float to = run.length2 * (run.elapsed + chunk) / run.step.durationMs;
            if (!run.measure2.getSegment(from, to, part2, true)) part2.moveTo(run.lastX2, run.lastY2);
            run.measure2.getPosTan(to, secondEnd, null);
            second = run.previousStroke2 == null
                    ? new GestureDescription.StrokeDescription(part2, 0, chunk, continues)
                    : run.previousStroke2.continueStroke(part2, 0, chunk, continues);
            builder.addStroke(second);
        }
        final GestureDescription.StrokeDescription stroke2 = second;
        run.inFlight = true;
        run.willContinue = continues;
        boolean sent = sendGesture(builder.build(),
                new GestureResultCallback() {
                    @Override public void onCompleted(GestureDescription gestureDescription) {
                        run.inFlight = false;
                        run.elapsed += chunk;
                        run.lastX = endX;
                        run.lastY = endY;
                        run.lastX2 = secondEnd[0];
                        run.lastY2 = secondEnd[1];
                        run.previousStroke = continues ? stroke : null;
                        run.previousStroke2 = continues ? stroke2 : null;
                        if (run.cancelled) { releaseContinuation(run); return; }
                        if (continues) {
                            dispatchChunk(run);
                        } else {
                            run.index++;
                            SessionState.log("Gesture " + run.index + "/" + run.steps.size() + " delivered");
                            handler.postDelayed(() -> nextStep(run), run.step.delayAfterMs);
                        }
                    }
                    @Override public void onCancelled(GestureDescription gestureDescription) {
                        run.inFlight = false;
                        run.previousStroke = null;
                        run.previousStroke2 = null;
                        run.cancelled = true;
                        run.reason = "Gesture cancelled by Android or user input — replay stopped";
                        run.paused = true;
                        finish(run);
                    }
                });
        if (!sent) {
            run.inFlight = false;
            run.cancelled = true;
            run.reason = "Android rejected the gesture — replay stopped";
            run.paused = true;
            // If a preceding segment left the pointer held, only continue it
            // at that same location to lift; never synthesize an unrelated tap.
            releaseContinuation(run);
        }
    }

    private void cancel(String reason, boolean paused) {
        Run run = active;
        SessionState.running = false;
        SessionState.paused = paused;
        if (run == null) {
            if (paused) SessionState.log(reason);
            return;
        }
        run.cancelled = true;
        run.reason = reason;
        run.paused = paused;
        SessionState.log(reason);
        if (!run.inFlight) releaseContinuation(run);
        // Android has no public cancelGesture(). A current chunk finishes in
        // <=250 ms, then an existing held pointer is lifted at its last point.
    }

    private void releaseContinuation(Run run) {
        if (active != run || run.inFlight) return;
        if (run.previousStroke == null) { finish(run); return; }
        Path lift = new Path();
        lift.moveTo(run.lastX, run.lastY);
        GestureDescription.StrokeDescription finalStroke =
                run.previousStroke.continueStroke(lift, 0, 1, false);
        GestureDescription.Builder builder = new GestureDescription.Builder().addStroke(finalStroke);
        if (run.previousStroke2 != null) {
            Path lift2 = new Path();
            lift2.moveTo(run.lastX2, run.lastY2);
            builder.addStroke(run.previousStroke2.continueStroke(lift2, 0, 1, false));
        }
        run.previousStroke = null;
        run.previousStroke2 = null;
        run.inFlight = true;
        boolean sent = sendGesture(builder.build(),
                new GestureResultCallback() {
                    @Override public void onCompleted(GestureDescription gestureDescription) {
                        run.inFlight = false;
                        finish(run);
                    }
                    @Override public void onCancelled(GestureDescription gestureDescription) {
                        run.inFlight = false;
                        finish(run);
                    }
                });
        if (!sent) {
            run.inFlight = false;
            SessionState.log("Final pointer release was rejected by Android");
            finish(run);
        }
    }

    private void finish(Run run) {
        if (active != run) return;
        active = null;
        SessionState.running = false;
        SessionState.paused = run.paused;
        if (run.reason != null) SessionState.log(run.reason);
    }

    private boolean sendGesture(GestureDescription description, GestureResultCallback callback) {
        try {
            return dispatchGesture(description, callback, handler);
        } catch (RuntimeException disconnected) {
            SessionState.log("Touch service could not deliver input: " + disconnected.getClass().getSimpleName());
            return false;
        }
    }

    private static final class Run {
        final List<GestureStep> steps;
        final Viewport viewport;
        final String allowedPackage;
        final long captureGeneration;
        final long started = SystemClock.elapsedRealtime();
        int index;
        GestureStep step;
        PathMeasure measure;
        PathMeasure measure2;
        float length;
        float length2;
        float lastX;
        float lastY;
        float lastX2;
        float lastY2;
        long elapsed;
        boolean inFlight;
        boolean willContinue;
        boolean cancelled;
        boolean paused;
        boolean pinch;
        boolean zoomOut;
        String reason;
        GestureDescription.StrokeDescription previousStroke;
        GestureDescription.StrokeDescription previousStroke2;
        Rect windowBounds;
        Rect displayBounds;

        Run(List<GestureStep> steps, Viewport viewport, String allowedPackage, long captureGeneration) {
            this.steps = steps;
            this.viewport = viewport;
            this.allowedPackage = allowedPackage;
            this.captureGeneration = captureGeneration;
        }
    }
}

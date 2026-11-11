package com.macroribai.android.core;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** One complete pointer stroke and its following wait. Android executes it as one gesture. */
public final class GestureStep {
    public enum Kind { TAP, HOLD, DRAG }

    public final Kind kind;
    public final List<PointN> points;
    public final long durationMs;
    public final long delayAfterMs;

    public GestureStep(Kind kind, List<PointN> points, long durationMs, long delayAfterMs) {
        if (kind == null || points == null) throw new IllegalArgumentException("Gesture kind and path are required");
        if (durationMs < 1 || durationMs > 10_000 || delayAfterMs < 0 || delayAfterMs > 60_000) {
            throw new IllegalArgumentException("Gesture duration must be 1–10000 ms and delay 0–60000 ms");
        }
        if ((kind == Kind.DRAG && points.size() < 2)
                || (kind != Kind.DRAG && points.size() != 1)) {
            throw new IllegalArgumentException("Tap/hold needs one point; drag needs at least two points");
        }
        if (points.contains(null)) throw new IllegalArgumentException("Gesture points cannot be null");
        this.kind = kind;
        this.points = Collections.unmodifiableList(new ArrayList<>(points));
        this.durationMs = durationMs;
        this.delayAfterMs = delayAfterMs;
    }

    public static GestureStep tap(double x, double y) {
        return new GestureStep(Kind.TAP, Collections.singletonList(new PointN(x, y)), 80, 150);
    }

    public static GestureStep hold(double x, double y, long durationMs) {
        return new GestureStep(Kind.HOLD, Collections.singletonList(new PointN(x, y)), durationMs, 150);
    }

    public static GestureStep drag(List<PointN> points, long durationMs) {
        return new GestureStep(Kind.DRAG, points, durationMs, 150);
    }
}

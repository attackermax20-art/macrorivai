package com.macroribai.android.core;

/** Immutable point in a measured game viewport, independent of device pixels. */
public final class PointN {
    public final double x;
    public final double y;

    public PointN(double x, double y) {
        if (!Double.isFinite(x) || !Double.isFinite(y)
                || x < 0.0 || x > 1.0 || y < 0.0 || y > 1.0) {
            throw new IllegalArgumentException("Normalized coordinates must be finite and between 0 and 1");
        }
        this.x = x;
        this.y = y;
    }

    @Override
    public boolean equals(Object other) {
        if (!(other instanceof PointN)) return false;
        PointN point = (PointN) other;
        return Double.compare(x, point.x) == 0 && Double.compare(y, point.y) == 0;
    }

    @Override
    public int hashCode() {
        return 31 * Double.hashCode(x) + Double.hashCode(y);
    }

    @Override
    public String toString() {
        return "PointN(" + x + ", " + y + ")";
    }
}

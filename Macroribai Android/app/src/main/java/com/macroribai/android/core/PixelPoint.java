package com.macroribai.android.core;

/** An actual display or screenshot pixel; its coordinate space is supplied by Viewport. */
public final class PixelPoint {
    public final int x;
    public final int y;

    public PixelPoint(int x, int y) {
        this.x = x;
        this.y = y;
    }

    @Override
    public boolean equals(Object other) {
        if (!(other instanceof PixelPoint)) return false;
        PixelPoint point = (PixelPoint) other;
        return x == point.x && y == point.y;
    }

    @Override
    public int hashCode() {
        return 31 * x + y;
    }

    @Override
    public String toString() {
        return "PixelPoint(" + x + ", " + y + ")";
    }
}

package com.macroribai.android.core;

/** Measured game content rectangle. Never derive it from the full display by assumption. */
public final class Viewport {
    public final int left;
    public final int top;
    public final int width;
    public final int height;

    public Viewport(int left, int top, int width, int height) {
        if (left < 0 || top < 0 || width <= 0 || height <= 0
                || (long) left + width - 1L > Integer.MAX_VALUE
                || (long) top + height - 1L > Integer.MAX_VALUE) {
            throw new IllegalArgumentException("Viewport must have positive size and valid screen bounds");
        }
        this.left = left;
        this.top = top;
        this.width = width;
        this.height = height;
    }

    public boolean contains(int x, int y) {
        return x >= left && y >= top
                && (long) x < (long) left + width && (long) y < (long) top + height;
    }

    /** Both normalized edges map inside the rectangle, never onto a navigation-bar pixel. */
    public PixelPoint map(PointN point) {
        if (point == null) throw new IllegalArgumentException("Point is required");
        return new PixelPoint(left + (int) Math.round(point.x * (width - 1L)),
                top + (int) Math.round(point.y * (height - 1L)));
    }

    /** Reject outside touches instead of silently clamping a bad calibration into a saved attack. */
    public PointN normalized(int x, int y) {
        if (!contains(x, y)) throw new IllegalArgumentException("Point is outside the game viewport");
        return new PointN(width == 1 ? 0.0 : (x - left) / (double) (width - 1),
                height == 1 ? 0.0 : (y - top) / (double) (height - 1));
    }

    /** A change invalidates any touch work prepared against the previous measured layout. */
    public String fingerprint() {
        return left + ":" + top + ":" + width + ":" + height;
    }

    @Override
    public boolean equals(Object other) {
        if (!(other instanceof Viewport)) return false;
        Viewport viewport = (Viewport) other;
        return left == viewport.left && top == viewport.top
                && width == viewport.width && height == viewport.height;
    }

    @Override
    public int hashCode() {
        return ((31 * left + top) * 31 + width) * 31 + height;
    }
}

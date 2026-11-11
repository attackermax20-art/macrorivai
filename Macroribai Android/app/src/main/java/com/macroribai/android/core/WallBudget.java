package com.macroribai.android.core;

/** Currency rules shared by the planned Android wall selection and the budget preview. */
public final class WallBudget {
    public static final long GOLD_RESERVE = 100_000L;
    public static final int MAX_PER_BATCH = 170;

    private WallBudget() { }

    public static int count(long available, long price, int wallCount, boolean gold) {
        if (price <= 0) throw new IllegalArgumentException("Wall price must be positive");
        if (wallCount < 0) throw new IllegalArgumentException("Wall count cannot be negative");
        long reserve = gold ? GOLD_RESERVE : 0L;
        if (available <= reserve || wallCount == 0) return 0;
        long affordable = (available - reserve) / price;
        return (int) Math.min(Math.min(affordable, wallCount), MAX_PER_BATCH);
    }
}

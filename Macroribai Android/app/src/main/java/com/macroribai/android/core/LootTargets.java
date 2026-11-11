package com.macroribai.android.core;

/** Blank is null/ignored, never a zero threshold which accidentally matches every base. */
public final class LootTargets {
    public enum Mode { ANY, ALL }

    public final Long gold;
    public final Long elixir;
    public final Long dark;
    public final Mode mode;

    public LootTargets(Long gold, Long elixir, Long dark, Mode mode) {
        if (mode == null) throw new IllegalArgumentException("Target mode is required");
        validate(gold);
        validate(elixir);
        validate(dark);
        this.gold = gold;
        this.elixir = elixir;
        this.dark = dark;
        this.mode = mode;
    }

    private static void validate(Long target) {
        if (target != null && target <= 0) throw new IllegalArgumentException("Set targets must be positive; use null to ignore");
    }

    public boolean hasTargets() {
        return gold != null || elixir != null || dark != null;
    }

    public boolean matches(Long goldValue, Long elixirValue, Long darkValue) {
        if (!hasTargets()) return false;
        boolean goldMet = met(gold, goldValue);
        boolean elixirMet = met(elixir, elixirValue);
        boolean darkMet = met(dark, darkValue);
        if (mode == Mode.ANY) return goldMet || elixirMet || darkMet;
        return (gold == null || goldMet) && (elixir == null || elixirMet) && (dark == null || darkMet);
    }

    private static boolean met(Long target, Long value) {
        return target != null && value != null && value >= target;
    }
}

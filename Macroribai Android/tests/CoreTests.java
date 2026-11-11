import com.macroribai.android.core.GestureStep;
import com.macroribai.android.core.LootTargets;
import com.macroribai.android.core.PixelPoint;
import com.macroribai.android.core.PointN;
import com.macroribai.android.core.Viewport;
import com.macroribai.android.core.WallBudget;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/** Standalone headless invariants, runnable with javac/java without Android or a phone. */
public final class CoreTests {
    private static int checks;

    public static void main(String[] args) {
        coordinates();
        gestures();
        wallBudgets();
        lootTargets();
        System.out.println("PASS: " + checks + " core checks (headless; no device input)");
    }

    private static void coordinates() {
        for (Viewport viewport : Arrays.asList(new Viewport(0, 0, 1920, 1080),
                new Viewport(72, 0, 2268, 1080), new Viewport(0, 42, 2560, 1398),
                new Viewport(50, 35, 1772, 997), new Viewport(3, 4, 1, 1))) {
            check(viewport.map(new PointN(0, 0)).equals(new PixelPoint(viewport.left, viewport.top)), "top left edge");
            check(viewport.map(new PointN(1, 1)).equals(new PixelPoint(viewport.left + viewport.width - 1,
                    viewport.top + viewport.height - 1)), "bottom right stays inside viewport");
            for (int x = viewport.left; x < viewport.left + viewport.width; x += Math.max(1, viewport.width / 17)) {
                for (int y = viewport.top; y < viewport.top + viewport.height; y += Math.max(1, viewport.height / 13)) {
                    PixelPoint back = viewport.map(viewport.normalized(x, y));
                    check(back.x == x && back.y == y, "pixel roundtrip");
                }
            }
            invalid(() -> viewport.normalized(viewport.left - 1, viewport.top));
            invalid(() -> viewport.normalized(viewport.left + viewport.width, viewport.top));
            invalid(() -> viewport.normalized(viewport.left, viewport.top + viewport.height));
        }
        check(!new Viewport(1, 2, 100, 200).fingerprint().equals(new Viewport(2, 2, 100, 200).fingerprint()),
                "movement changes layout fingerprint");
        invalid(() -> new PointN(Double.NaN, 0));
        invalid(() -> new PointN(0, Double.POSITIVE_INFINITY));
        invalid(() -> new PointN(-0.1, 0));
        invalid(() -> new PointN(0, 1.1));
        invalid(() -> new Viewport(0, 0, 0, 100));
        invalid(() -> new Viewport(-1, 0, 100, 100));
        invalid(() -> new Viewport(Integer.MAX_VALUE, 0, 2, 100));
    }

    private static void gestures() {
        List<PointN> original = new ArrayList<>(Arrays.asList(new PointN(0.2, 0.3), new PointN(0.8, 0.4)));
        GestureStep drag = new GestureStep(GestureStep.Kind.DRAG, original, 1375, 333);
        original.clear();
        check(drag.points.size() == 2 && drag.durationMs == 1375 && drag.delayAfterMs == 333, "path copy and exact timings");
        try {
            drag.points.clear();
            throw new AssertionError("Gesture path must be immutable");
        } catch (UnsupportedOperationException expected) { checks++; }
        check(GestureStep.tap(0.5, 0.5).kind == GestureStep.Kind.TAP, "tap kind");
        check(GestureStep.hold(0.5, 0.5, 9999).durationMs == 9999, "hold duration");
        invalid(() -> GestureStep.hold(0.5, 0.5, 0));
        invalid(() -> GestureStep.drag(Arrays.asList(new PointN(0, 0)), 1000));
        invalid(() -> new GestureStep(GestureStep.Kind.TAP, Arrays.asList(new PointN(0, 0), new PointN(1, 1)), 80, 0));
        invalid(() -> new GestureStep(GestureStep.Kind.HOLD, Arrays.asList(new PointN(0, 0)), 10001, 0));
        invalid(() -> new GestureStep(GestureStep.Kind.TAP, Arrays.asList(new PointN(0, 0)), 80, -1));
        invalid(() -> new GestureStep(GestureStep.Kind.TAP, Arrays.asList((PointN) null), 80, 0));
    }

    private static void wallBudgets() {
        check(WallBudget.count(700_000, 50_000, 20, true) == 12, "100k Gold reserve");
        check(WallBudget.count(700_000, 50_000, 20, false) == 14, "Elixir no reserve");
        check(WallBudget.count(10_000_000, 50_000, 1000, true) == 170, "max 170");
        for (int availableWalls : new int[]{1, 2, 5, 7, 9, 10, 11, 36, 97, 170}) {
            check(WallBudget.count(100_000_000, 50_000, availableWalls, true) == availableWalls,
                    "available wall count cap");
        }
        check(WallBudget.count(100_000, 50_000, 100, true) == 0, "reserve boundary");
        check(WallBudget.count(149_999, 50_000, 100, true) == 0, "partial wall rejected");
        check(WallBudget.count(150_000, 50_000, 100, true) == 1, "first affordable wall");
        check(WallBudget.count(Long.MIN_VALUE, 1, 100, true) == 0, "negative amount does not overflow");
        check(WallBudget.count(Long.MAX_VALUE, 1, Integer.MAX_VALUE, false) == 170, "large affordability does not truncate");
        check(WallBudget.count(Long.MAX_VALUE, Long.MAX_VALUE, 100, false) == 1, "large price exact");
        invalid(() -> WallBudget.count(1_000_000, 0, 100, true));
        invalid(() -> WallBudget.count(1_000_000, -1, 100, true));
        invalid(() -> WallBudget.count(1_000_000, 10, -1, true));
    }

    private static void lootTargets() {
        LootTargets darkOnly = new LootTargets(null, null, 10_000L, LootTargets.Mode.ALL);
        check(darkOnly.matches(null, null, 10_000L), "blank Gold/Elixir ignored in All");
        check(!darkOnly.matches(99_000_000L, 99_000_000L, 9_999L), "set Dark target required");
        check(!darkOnly.matches(null, null, null), "missing OCR value cannot match");
        LootTargets all = new LootTargets(300_000L, 300_000L, null, LootTargets.Mode.ALL);
        check(!all.matches(300_000L, null, 100_000L), "unknown Elixir blocks All");
        check(all.matches(300_000L, 300_000L, null), "all set targets satisfied");
        LootTargets any = new LootTargets(300_000L, 300_000L, null, LootTargets.Mode.ANY);
        check(any.matches(null, 300_000L, null), "one known target satisfies Any");
        check(!new LootTargets(null, null, null, LootTargets.Mode.ALL).matches(0L, 0L, 0L), "no targets is not automatic success");
        invalid(() -> new LootTargets(0L, null, null, LootTargets.Mode.ALL));
        invalid(() -> new LootTargets(-1L, null, null, LootTargets.Mode.ANY));
    }

    private static void check(boolean condition, String description) {
        checks++;
        if (!condition) throw new AssertionError(description);
    }

    private static void invalid(Runnable action) {
        try {
            action.run();
            throw new AssertionError("Expected invalid input rejection");
        } catch (IllegalArgumentException expected) { checks++; }
    }
}

package com.macroribai.android.data;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.AtomicFile;
import com.macroribai.android.core.*;
import org.json.*;
import java.util.*;
import java.io.*;
import java.security.*;
import java.nio.charset.StandardCharsets;

/** Versioned, app-private prototype attacks. Updates never replace these with bundled defaults. */
public final class AttackStore {
    public static final int MAX_STEPS = 500;
    public static final int MAX_PATH_POINTS = 4096;
    public static final int MAX_TOTAL_POINTS = 20_000;
    public static final int MAX_DIMENSION = 8192;
    public static final long MAX_IMAGE_PIXELS = 20_000_000L;
    private AttackStore() {}
    public static boolean validDisplay(int width, int height) {
        return width > 0 && height > 0 && width <= MAX_DIMENSION && height <= MAX_DIMENSION
                && (long) width * height <= MAX_IMAGE_PIXELS;
    }
    public static final class Attack {
        public final String name;
        public final List<GestureStep> steps;
        public final Viewport viewport;
        public final int displayWidth, displayHeight;
        private final String previewKey;
        public Attack(String name, List<GestureStep> steps, Viewport viewport, int dw, int dh) {
            this(name, steps, viewport, dw, dh, "");
        }
        private Attack(String name, List<GestureStep> steps, Viewport viewport, int dw, int dh, String previewKey) {
            if (name == null || name.trim().isEmpty() || name.length() > 80 || steps == null || steps.isEmpty()
                    || steps.size() > MAX_STEPS || viewport == null || !validDisplay(dw, dh)
                    || viewport.left < 0 || viewport.top < 0 || (long) viewport.left + viewport.width > dw
                    || (long) viewport.top + viewport.height > dh) throw new IllegalArgumentException("Invalid attack or calibration");
            int totalPoints = 0;
            for (GestureStep step : steps) {
                if (step == null || step.points.size() > MAX_PATH_POINTS)
                    throw new IllegalArgumentException("Maximum " + MAX_PATH_POINTS + " points per gesture");
                totalPoints += step.points.size();
                if (totalPoints > MAX_TOTAL_POINTS)
                    throw new IllegalArgumentException("Maximum " + MAX_TOTAL_POINTS + " total path points per attack");
            }
            if (previewKey == null || (!previewKey.isEmpty() && !previewKey.matches("[a-f0-9]{32}")))
                throw new IllegalArgumentException("Invalid preview reference");
            this.name = name.trim(); this.steps = List.copyOf(steps); this.viewport = viewport;
            displayWidth = dw; displayHeight = dh;
            this.previewKey = previewKey;
        }
        public boolean matchesDisplay(int width, int height) { return displayWidth == width && displayHeight == height; }
    }
    public static List<Attack> load(Context context) {
        List<Attack> out = new ArrayList<>();
        String raw = context.getSharedPreferences("attacks", Context.MODE_PRIVATE).getString("v1", "[]");
        try {
            JSONArray list = new JSONArray(raw);
            for (int i=0; i<list.length(); i++) {
                try { out.add(decode(list.getJSONObject(i))); } catch (JSONException | IllegalArgumentException ignored) { }
            }
        } catch (JSONException ignored) { }
        return out;
    }
    public static void save(Context context, Attack attack) {
        List<Attack> entries = load(context);
        entries.removeIf(a -> a.name.equals(attack.name)); entries.add(attack);
        write(context, entries);
    }
    public static void delete(Context context, String name) {
        List<Attack> entries = load(context);
        Attack old = entries.stream().filter(a -> a.name.equals(name)).findFirst().orElse(null);
        entries.removeIf(a -> a.name.equals(name)); write(context, entries);
        if (old != null) new AtomicFile(previewFile(context,old)).delete();
        new AtomicFile(previewFile(context,name)).delete();
    }
    private static File previewFile(Context context, Attack attack) {
        return attack.previewKey.isEmpty() ? previewFile(context,attack.name)
                : new File(context.getFilesDir(), "preview-" + attack.previewKey + ".png");
    }
    private static File previewFile(Context context,String name) {
        try {
            byte[] hash=MessageDigest.getInstance("SHA-256").digest(name.getBytes(StandardCharsets.UTF_8));
            StringBuilder id=new StringBuilder();for(byte b:hash)id.append(String.format(Locale.ROOT,"%02x",b&255));
            return new File(context.getFilesDir(),"preview-"+id+".png");
        } catch(NoSuchAlgorithmException e) { throw new IllegalStateException(e); }
    }
    public static void savePreview(Context context,String name,Bitmap image) throws IOException {
        Attack saved = load(context).stream().filter(a -> a.name.equals(name)).findFirst().orElse(null);
        writePreview(saved == null ? previewFile(context,name) : previewFile(context,saved), image);
    }
    private static void writePreview(File target, Bitmap image) throws IOException {
        if (image == null || image.isRecycled() || !validDisplay(image.getWidth(), image.getHeight()))
            throw new IOException("Invalid preview size");
        AtomicFile file = new AtomicFile(target);
        FileOutputStream out = null;
        try {
            out = file.startWrite();
            if (!image.compress(Bitmap.CompressFormat.PNG,100,out)) throw new IOException("Could not save preview");
            out.getFD().sync();
            file.finishWrite(out);
        } catch (IOException | RuntimeException error) {
            if (out != null) file.failWrite(out);
            throw error;
        } catch (OutOfMemoryError error) {
            if (out != null) file.failWrite(out);
            throw new IOException("Not enough memory to save the preview",error);
        }
    }
    /** Publish image and coordinates together. The old pair survives any failed image/write commit. */
    public static void saveWithPreview(Context context, Attack attack, Bitmap image) throws IOException {
        if (image == null || image.isRecycled() || image.getWidth() != attack.displayWidth
                || image.getHeight() != attack.displayHeight) throw new IOException("Preview does not match attack calibration");
        String key = UUID.randomUUID().toString().replace("-", "");
        Attack saved = new Attack(attack.name, attack.steps, attack.viewport, attack.displayWidth, attack.displayHeight, key);
        File target = previewFile(context,saved);
        writePreview(target,image);
        List<Attack> entries = load(context);
        Attack old = entries.stream().filter(a -> a.name.equals(attack.name)).findFirst().orElse(null);
        entries.removeIf(a -> a.name.equals(attack.name));
        entries.add(saved);
        try { write(context,entries); }
        catch (RuntimeException error) { new AtomicFile(target).delete(); throw error; }
        // Cleanup happens only after the replacement reference is durable.
        if (old != null && !previewFile(context,old).equals(target)) new AtomicFile(previewFile(context,old)).delete();
    }
    public static Bitmap preview(Context context,String name) {
        Attack attack = load(context).stream().filter(a -> a.name.equals(name)).findFirst().orElse(null);
        if (attack == null) return null;
        AtomicFile file = new AtomicFile(previewFile(context,attack));
        BitmapFactory.Options options = new BitmapFactory.Options();
        options.inJustDecodeBounds = true;
        try {
            try(FileInputStream in=file.openRead()) {BitmapFactory.decodeStream(in,null,options);}
            if (!validDisplay(options.outWidth,options.outHeight)
                    || !attack.matchesDisplay(options.outWidth,options.outHeight)) return null;
            options.inJustDecodeBounds = false;
            options.inPreferredConfig = Bitmap.Config.ARGB_8888;
            try(FileInputStream in=file.openRead()) {return BitmapFactory.decodeStream(in,null,options);}
        } catch (IOException | RuntimeException | OutOfMemoryError error) { return null; }
    }
    private static void write(Context context, List<Attack> entries) {
        JSONArray list = new JSONArray();
        try { for (Attack entry : entries) list.put(encode(entry)); }
        catch (JSONException e) { throw new IllegalStateException("Could not encode attack", e); }
        if (!context.getSharedPreferences("attacks", Context.MODE_PRIVATE).edit().putString("v1", list.toString()).commit())
            throw new IllegalStateException("Could not save attack; check free storage");
    }
    public static JSONObject encode(Attack a) throws JSONException {
        JSONObject obj = new JSONObject().put("format",1).put("name",a.name).put("displayWidth",a.displayWidth).put("displayHeight",a.displayHeight);
        if (!a.previewKey.isEmpty()) obj.put("previewKey",a.previewKey);
        obj.put("viewport",new JSONArray(new int[]{a.viewport.left,a.viewport.top,a.viewport.width,a.viewport.height}));
        JSONArray events = new JSONArray();
        for (GestureStep g : a.steps) {
            JSONArray path = new JSONArray();
            for (PointN p : g.points) path.put(new JSONArray(new double[]{p.x,p.y}));
            events.put(new JSONObject().put("kind",g.kind.name()).put("duration",g.durationMs).put("delay",g.delayAfterMs).put("path",path));
        }
        return obj.put("steps",events);
    }
    public static Attack decode(JSONObject obj) throws JSONException {
        if (obj.getInt("format") != 1) throw new IllegalArgumentException("Unsupported attack format");
        int dw=obj.getInt("displayWidth"),dh=obj.getInt("displayHeight");
        if (!validDisplay(dw,dh)) throw new IllegalArgumentException("Invalid attack display size");
        JSONArray box = obj.getJSONArray("viewport"), events = obj.getJSONArray("steps");
        if (events.length()>MAX_STEPS) throw new IllegalArgumentException("Too many gestures");
        List<GestureStep> steps = new ArrayList<>();
        int totalPoints=0;
        for (int i=0; i<events.length(); i++) {
            JSONObject e=events.getJSONObject(i); JSONArray path=e.getJSONArray("path"); List<PointN> points=new ArrayList<>();
            if(path.length()>MAX_PATH_POINTS) throw new IllegalArgumentException("Gesture path too long");
            totalPoints+=path.length();
            if(totalPoints>MAX_TOTAL_POINTS) throw new IllegalArgumentException("Attack has too many path points");
            for(int j=0;j<path.length();j++) points.add(new PointN(path.getJSONArray(j).getDouble(0),path.getJSONArray(j).getDouble(1)));
            steps.add(new GestureStep(GestureStep.Kind.valueOf(e.getString("kind")),points,e.getLong("duration"),e.getLong("delay")));
        }
        return new Attack(obj.getString("name"),steps,new Viewport(box.getInt(0),box.getInt(1),box.getInt(2),box.getInt(3)),dw,dh,obj.optString("previewKey",""));
    }
}

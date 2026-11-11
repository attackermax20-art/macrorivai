package com.macroribai.android.service;

import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.hardware.display.DisplayManager;
import android.hardware.display.VirtualDisplay;
import android.media.Image;
import android.media.ImageReader;
import android.media.projection.MediaProjection;
import android.media.projection.MediaProjectionManager;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.SystemClock;
import android.view.WindowManager;

import com.macroribai.android.R;
import com.macroribai.android.update.UpdateWatch;

import java.nio.ByteBuffer;

/** User-authorized, foreground screen capture. A stopped grant is never reused. */
public final class CaptureService extends Service {
    public static final String ACTION_START = "com.macroribai.android.CAPTURE_START";
    public static final String ACTION_STOP = "com.macroribai.android.CAPTURE_STOP";
    public static final String ACTION_PAUSE = "com.macroribai.android.CAPTURE_PAUSE";
    public static final String EXTRA_RESULT_CODE = "projection_result_code";
    public static final String EXTRA_RESULT_DATA = "projection_result_data";
    private static final String CHANNEL = "macro_capture";
    private static final int NOTIFICATION_ID = 1001;
    private static final Object FRAME_LOCK = new Object();
    private static final long MAX_CAPTURE_PIXELS = 8_500_000;
    private static Bitmap latestFrame;
    private MediaProjection projection;
    private VirtualDisplay display;
    private volatile ImageReader reader;
    private HandlerThread worker;
    private Handler handler;
    private volatile boolean closing;
    private boolean receiverRegistered;
    private long lastFrameAt;
    private int width;
    private int height;
    private int density;

    /** Caller owns this copy and may recycle it after use. */
    public static Bitmap snapshot() {
        synchronized (FRAME_LOCK) {
            if (!SessionState.captureReady || !SessionState.captureVisible || latestFrame == null
                    || latestFrame.isRecycled() || SystemClock.elapsedRealtime() - SessionState.frameTimeMs > 2000)
                return null;
            try {
                return latestFrame.copy(Bitmap.Config.ARGB_8888, false);
            } catch (OutOfMemoryError error) {
                SessionState.log("Screenshot unavailable: not enough free memory");
                return null;
            }
        }
    }

    @Override public void onCreate() {
        super.onCreate();
        UpdateWatch.get(this).retain();
        worker = new HandlerThread("Macroribai-capture");
        worker.start();
        handler = new Handler(worker.getLooper());
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel(CHANNEL, "Active screen capture",
                NotificationManager.IMPORTANCE_LOW));
        registerReceiver(screenReceiver, new IntentFilter(Intent.ACTION_SCREEN_OFF), RECEIVER_NOT_EXPORTED);
        receiverRegistered = true;
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null || ACTION_STOP.equals(intent.getAction())) {
            shutdown("Screen capture stopped");
            stopSelf();
            return START_NOT_STICKY;
        }
        if (ACTION_PAUSE.equals(intent.getAction())) {
            MacroAccessibilityService input = MacroAccessibilityService.instance();
            if (input != null) input.pausePlayback();
            if (projection == null) stopSelf();
            return START_NOT_STICKY;
        }
        if (!ACTION_START.equals(intent.getAction())) return START_NOT_STICKY;
        if (projection != null) {
            SessionState.log("Capture already active");
            return START_NOT_STICKY;
        }
        int code = intent.getIntExtra(EXTRA_RESULT_CODE, Activity.RESULT_CANCELED);
        Intent data = intent.getParcelableExtra(EXTRA_RESULT_DATA, Intent.class);
        if (code != Activity.RESULT_OK || data == null) {
            SessionState.log("Screen capture permission was not granted");
            stopSelf();
            return START_NOT_STICKY;
        }
        try {
            startForeground(NOTIFICATION_ID, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION);
            MediaProjectionManager manager = getSystemService(MediaProjectionManager.class);
            projection = manager.getMediaProjection(code, data);
            if (projection == null) throw new IllegalStateException("Capture grant unavailable");
            closing = false;
            SessionState.captureReady = false;
            SessionState.captureVisible = true;
            SessionState.frameCount = 0;
            SessionState.frameTimeMs = 0;
            SessionState.captureGeneration++;
            projection.registerCallback(projectionCallback, handler);
            Rect bounds = getSystemService(WindowManager.class).getMaximumWindowMetrics().getBounds();
            density = getResources().getDisplayMetrics().densityDpi;
            width = bounds.width();
            height = bounds.height();
            reader = newReader(width, height);
            display = projection.createVirtualDisplay("Macroribai capture", width, height, density,
                    DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR, reader.getSurface(), null, handler);
            SessionState.log("Capture starting — waiting for a fresh frame");
        } catch (RuntimeException | OutOfMemoryError error) {
            String detail = error instanceof IllegalArgumentException ? error.getMessage()
                    : error.getClass().getSimpleName();
            shutdown("Capture failed: " + detail + ". Start capture again.");
            stopSelf();
        }
        return START_NOT_STICKY;
    }

    private Notification notification() {
        Intent stop = new Intent(this, CaptureService.class).setAction(ACTION_STOP);
        PendingIntent action = PendingIntent.getService(this, 11, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        PendingIntent pause = PendingIntent.getService(this, 13,
                new Intent(this, CaptureService.class).setAction(ACTION_PAUSE),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Intent launch = getPackageManager().getLaunchIntentForPackage(getPackageName());
        PendingIntent open = launch == null ? null : PendingIntent.getActivity(this, 12, launch,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_macro)
                .setContentTitle("Macroribai screen capture")
                .setContentText("Capture active • Pause playback or Stop session")
                .setContentIntent(open)
                .setOngoing(true)
                .addAction(new Notification.Action.Builder(null, "Pause", pause).build())
                .addAction(new Notification.Action.Builder(null, "Stop", action).build())
                .build();
    }

    private ImageReader newReader(int w, int h) {
        long allowedPixels = Math.min(MAX_CAPTURE_PIXELS, Runtime.getRuntime().maxMemory() / 24L);
        if (w <= 0 || h <= 0 || w > 8192 || h > 8192 || (long) w * h > allowedPixels)
            throw new IllegalArgumentException("Display exceeds the prototype's capture memory budget");
        ImageReader next = ImageReader.newInstance(w, h, PixelFormat.RGBA_8888, 2);
        next.setOnImageAvailableListener(this::receiveFrame, handler);
        return next;
    }

    private void receiveFrame(ImageReader source) {
        Image image = null;
        try {
            image = source.acquireLatestImage();
            if (image == null || closing || source != reader) return;
            long now = SystemClock.elapsedRealtime();
            if (now - lastFrameAt < 350) return; // Prototype: about 3 FPS, not a video recorder.
            lastFrameAt = now;
            Image.Plane plane = image.getPlanes()[0];
            int pixelStride = plane.getPixelStride();
            int rowStride = plane.getRowStride();
            if (pixelStride != 4 || rowStride < image.getWidth() * pixelStride) return;
            int paddedWidth = rowStride / pixelStride;
            ByteBuffer buffer = plane.getBuffer();
            buffer.rewind();
            long requiredBytes = (long) rowStride * image.getHeight();
            if (requiredBytes > Integer.MAX_VALUE || requiredBytes > Runtime.getRuntime().maxMemory() / 6L) {
                shutdown("Capture stopped: frame exceeds memory budget");
                stopSelf();
                return;
            }
            int required = (int) requiredBytes;
            if (buffer.remaining() < required) {
                // Some devices omit padding after the last image row. Pad
                // that unused tail rather than rejecting every captured frame.
                if (buffer.remaining() < (long) rowStride * (image.getHeight() - 1)
                        + (long) image.getWidth() * pixelStride)
                    return;
                ByteBuffer completeRows = ByteBuffer.allocateDirect(required);
                completeRows.put(buffer);
                completeRows.rewind();
                buffer = completeRows;
            }
            Bitmap padded = Bitmap.createBitmap(paddedWidth, image.getHeight(), Bitmap.Config.ARGB_8888);
            padded.copyPixelsFromBuffer(buffer);
            Bitmap frame = paddedWidth == image.getWidth() ? padded
                    : Bitmap.createBitmap(padded, 0, 0, image.getWidth(), image.getHeight());
            if (frame != padded) padded.recycle();
            synchronized (FRAME_LOCK) {
                // A Stop/resize can run while pixels are being copied. Never
                // publish an old frame after teardown has marked capture off.
                if (closing || source != reader) {
                    frame.recycle();
                    return;
                }
                Bitmap old = latestFrame;
                latestFrame = frame;
                if (old != null && old != frame) old.recycle();
                SessionState.captureWidth = frame.getWidth();
                SessionState.captureHeight = frame.getHeight();
                SessionState.frameTimeMs = now;
                SessionState.frameCount++;
                boolean first = !SessionState.captureReady;
                SessionState.captureReady = true;
                if (first) SessionState.log("Capture ready: " + frame.getWidth() + " × " + frame.getHeight());
            }
        } catch (OutOfMemoryError error) {
            shutdown("Capture stopped: not enough memory for this display size");
            stopSelf();
        } catch (RuntimeException error) {
            SessionState.log("Capture frame unavailable: " + error.getClass().getSimpleName());
        } finally {
            if (image != null) {
                try { image.close(); } catch (RuntimeException alreadyClosed) { /* Reader was stopped. */ }
            }
        }
    }

    private final MediaProjection.Callback projectionCallback = new MediaProjection.Callback() {
        @Override public void onCapturedContentVisibilityChanged(boolean visible) {
            SessionState.captureVisible = visible;
            if (!visible) {
                MacroAccessibilityService input = MacroAccessibilityService.instance();
                if (input != null) input.pausePlayback();
                SessionState.log("Paused: captured game is not visible");
            }
        }

        @Override public void onStop() {
            shutdown("Capture ended by Android — approve a new capture to continue");
            stopSelf();
        }

        @Override public void onCapturedContentResize(int w, int h) {
            if (closing || display == null || w <= 0 || h <= 0 || (w == width && h == height)) return;
            SessionState.captureReady = false;
            SessionState.captureGeneration++;
            MacroAccessibilityService input = MacroAccessibilityService.instance();
            if (input != null) input.pausePlayback();
            try {
                ImageReader old = reader;
                ImageReader next = newReader(w, h);
                display.setSurface(null);
                display.resize(w, h, density);
                reader = next;
                width = w;
                height = h;
                display.setSurface(next.getSurface());
                if (old != null) old.close();
                SessionState.log("Capture resized — recalibrate before replay");
            } catch (RuntimeException | OutOfMemoryError error) {
                shutdown("Capture resize failed — start capture again");
                stopSelf();
            }
        }
    };

    private final BroadcastReceiver screenReceiver = new BroadcastReceiver() {
        @Override public void onReceive(Context context, Intent intent) {
            if (Intent.ACTION_SCREEN_OFF.equals(intent.getAction())) {
                shutdown("Screen turned off — start a new capture when unlocked");
                stopSelf();
            }
        }
    };

    private synchronized void shutdown(String reason) {
        if (closing) return;
        closing = true;
        SessionState.captureReady = false;
        SessionState.captureVisible = false;
        SessionState.captureGeneration++;
        MacroAccessibilityService input = MacroAccessibilityService.instance();
        if (input != null) input.stopPlayback();
        if (display != null) { display.release(); display = null; }
        if (reader != null) { reader.close(); reader = null; }
        MediaProjection old = projection;
        projection = null;
        if (old != null) {
            old.unregisterCallback(projectionCallback);
            old.stop();
        }
        synchronized (FRAME_LOCK) {
            if (latestFrame != null) latestFrame.recycle();
            latestFrame = null;
        }
        SessionState.captureWidth = 0;
        SessionState.captureHeight = 0;
        SessionState.frameTimeMs = 0;
        SessionState.log(reason);
        stopForeground(STOP_FOREGROUND_REMOVE);
    }

    @Override public void onDestroy() {
        shutdown("Screen capture stopped");
        if (receiverRegistered) {
            unregisterReceiver(screenReceiver);
            receiverRegistered = false;
        }
        if (worker != null) worker.quitSafely();
        UpdateWatch.get(this).release();
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent intent) { return null; }
}

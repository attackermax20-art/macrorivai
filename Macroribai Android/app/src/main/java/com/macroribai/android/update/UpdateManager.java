package com.macroribai.android.update;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;

import com.macroribai.android.R;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.net.URISyntaxException;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.CopyOnWriteArraySet;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.function.Consumer;

import javax.net.ssl.HttpsURLConnection;

/**
 * Checks metadata separately from APK transfer. Only an explicit UI call to
 * download(info) starts a download; checking, reconnecting, and restoring state
 * never consent to that transfer on the user's behalf.
 */
public final class UpdateManager {
    public enum Status {
        NOT_CONFIGURED, IDLE, CHECKING, UP_TO_DATE, AVAILABLE,
        DOWNLOADING, VERIFYING, READY, ERROR
    }

    /** Immutable, validated metadata for one APK. No trust is placed in this until APK verification. */
    public static final class UpdateInfo {
        public final String applicationId;
        public final long versionCode;
        public final String versionName;
        public final int minSdk;
        public final String apkUrl;
        public final String sha256;
        public final long sizeBytes;
        public final String notes;

        private UpdateInfo(String applicationId, long versionCode, String versionName,
                           int minSdk, String apkUrl, String sha256, long sizeBytes, String notes) {
            this.applicationId = applicationId;
            this.versionCode = versionCode;
            this.versionName = versionName;
            this.minSdk = minSdk;
            this.apkUrl = apkUrl;
            this.sha256 = sha256;
            this.sizeBytes = sizeBytes;
            this.notes = notes;
        }

        /** Identifies the exact proposed transfer, not merely a version label. */
        public boolean sameCandidate(UpdateInfo other) {
            return other != null && applicationId.equals(other.applicationId)
                    && versionCode == other.versionCode && versionName.equals(other.versionName)
                    && minSdk == other.minSdk && apkUrl.equals(other.apkUrl)
                    && sha256.equals(other.sha256) && sizeBytes == other.sizeBytes;
        }

        public JSONObject toJson() throws JSONException {
            return new JSONObject().put("schemaVersion", 1).put("applicationId", applicationId)
                    .put("versionCode", versionCode).put("versionName", versionName)
                    .put("minSdk", minSdk).put("apkUrl", apkUrl).put("sha256", sha256)
                    .put("sizeBytes", sizeBytes).put("notes", notes);
        }
    }

    /** One atomic UI snapshot. Listeners receive no partially updated progress fields. */
    public static final class State {
        public final Status status;
        public final String message;
        public final UpdateInfo available;
        public final File downloadedFile;
        public final boolean downloadedVerified;
        public final long current;
        public final long total;
        public final String phase;

        private State(Status status, String message, UpdateInfo available, File downloadedFile,
                      boolean downloadedVerified, long current, long total, String phase) {
            this.status = status;
            this.message = message;
            this.available = available;
            this.downloadedFile = downloadedFile;
            this.downloadedVerified = downloadedVerified;
            this.current = current;
            this.total = total;
            this.phase = phase;
        }
    }

    private enum Job { NONE, CHECK, DOWNLOAD, VERIFY }
    private static final long AUTO_CHECK_INTERVAL_MS = 30 * 60 * 1000L;
    private static final int FEED_LIMIT_BYTES = 64 * 1024;
    public static final long MAX_APK_BYTES = 100 * 1024 * 1024L;
    private static final String PREF_FEED = "feed_url";
    private static final String PREF_LAST_CHECK = "last_check_ms";
    private static final String PREF_CANDIDATE = "candidate_v1";
    private static volatile UpdateManager singleton;

    private final Context app;
    private final SharedPreferences preferences;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor(r -> {
        Thread thread = new Thread(r, "Macroribai-updates");
        thread.setDaemon(true);
        return thread;
    });
    private final Set<Runnable> listeners = new CopyOnWriteArraySet<>();
    private final Object lock = new Object();
    private final File directory;
    private final File candidateFile;
    private final File partialFile;
    private volatile State state;
    private long generation;
    private Job job = Job.NONE;
    private HttpsURLConnection connection;
    private boolean installHandoff;
    private final Runnable notifyListeners = () -> {
        for (Runnable listener : listeners) {
            try { listener.run(); } catch (RuntimeException ignored) { /* One view cannot block others. */ }
        }
    };

    public static UpdateManager get(Context context) {
        if (singleton == null) {
            synchronized (UpdateManager.class) {
                if (singleton == null) singleton = new UpdateManager(context.getApplicationContext());
            }
        }
        return singleton;
    }

    private UpdateManager(Context context) {
        app = context;
        preferences = app.getSharedPreferences("app_updates_v1", Context.MODE_PRIVATE);
        directory = new File(app.getFilesDir(), "updates");
        candidateFile = new File(directory, "candidate.apk");
        partialFile = new File(directory, "candidate.apk.part");
        boolean configured = !feedUrl().isEmpty();
        boolean invalidSource = false;
        if (configured) {
            try { httpsUrl(feedUrl()); }
            catch (IOException invalid) { configured = false; invalidSource = true; }
        }
        state = simple(invalidSource ? Status.ERROR : configured ? Status.IDLE : Status.NOT_CONFIGURED,
                invalidSource ? "The update source must be a valid HTTPS JSON link"
                        : configured ? "Ready to check for updates" : "Online updates are not configured", null);
        String saved = preferences.getString(PREF_CANDIDATE, "");
        boolean restoring = false;
        if (configured && saved != null && !saved.isEmpty()) {
            try {
                JSONObject persisted = new JSONObject(saved);
                if (feedUrl().equals(persisted.getString("feedUrl"))) {
                    UpdateInfo info = parseInfo(persisted.getJSONObject("update"));
                    state = new State(Status.VERIFYING, "Checking the saved update", info,
                            candidateFile, false, 0, info.sizeBytes, "Verifying saved APK");
                    job = Job.VERIFY;
                    restoring = true;
                    long token = generation;
                    worker.execute(() -> verifyJob(token, info, null));
                } else preferences.edit().remove(PREF_CANDIDATE).apply();
            } catch (JSONException | IOException invalid) {
                preferences.edit().remove(PREF_CANDIDATE).apply();
            }
        }
        if (!restoring) {
            preferences.edit().remove(PREF_CANDIDATE).apply();
            long token = generation;
            worker.execute(() -> cleanupCache(token));
        }
    }

    public State snapshot() { return state; }

    public void addListener(Runnable listener) {
        if (listener == null) return;
        listeners.add(listener);
        main.post(() -> {
            if (listeners.contains(listener)) {
                try { listener.run(); } catch (RuntimeException ignored) { /* Detached/destroyed view. */ }
            }
        });
    }

    public void removeListener(Runnable listener) { listeners.remove(listener); }

    public String feedUrl() {
        String configured = preferences.contains(PREF_FEED)
                ? preferences.getString(PREF_FEED, "") : app.getString(R.string.default_update_feed);
        return configured == null ? "" : configured.trim();
    }

    /** Empty disables checks. HTTPS validation does not perform a request. */
    public void setFeedUrl(String value) {
        String url = value == null ? "" : value.trim();
        if (!url.isEmpty()) {
            try { httpsUrl(url); }
            catch (IOException invalid) { throw new IllegalArgumentException("Enter a valid HTTPS update-feed URL"); }
        }
        HttpsURLConnection stale;
        final long cleanupToken;
        synchronized (lock) {
            if (installHandoff) throw new IllegalStateException("Close the Android installer before changing update settings");
            if (url.equals(feedUrl())) return;
            generation++;
            cleanupToken = generation;
            stale = connection;
            connection = null;
            job = Job.NONE;
            preferences.edit().putString(PREF_FEED, url).remove(PREF_CANDIDATE)
                    .remove(PREF_LAST_CHECK).apply();
            state = simple(url.isEmpty() ? Status.NOT_CONFIGURED : Status.IDLE,
                    url.isEmpty() ? "Online updates are not configured" : "Update source saved — ready to check", null);
        }
        if (stale != null) stale.disconnect();
        publish();
        worker.execute(() -> cleanupCache(cleanupToken));
    }

    /** Metadata only. Automatic calls are throttled; manual calls bypass the 30-minute interval. */
    public void check(boolean manual) {
        final String feed;
        final long token;
        final State previous;
        synchronized (lock) {
            feed = feedUrl();
            if (feed.isEmpty()) {
                state = simple(Status.NOT_CONFIGURED, "Online updates are not configured", null);
                publish();
                return;
            }
            if (installHandoff || job != Job.NONE || (!manual && state.downloadedVerified)) return;
            long now = System.currentTimeMillis();
            long last = preferences.getLong(PREF_LAST_CHECK, 0);
            if (!manual && last > 0 && now >= last && now - last < AUTO_CHECK_INTERVAL_MS) return;
            if (!hasValidatedInternet()) {
                state = errorState("No internet connection — checking will be available when you reconnect", state);
                publish();
                return;
            }
            token = generation;
            job = Job.CHECK;
            previous = state;
            preferences.edit().putLong(PREF_LAST_CHECK, now).apply();
            state = new State(Status.CHECKING, "Checking for updates…", previous.available,
                    previous.downloadedFile, previous.downloadedVerified, 0, 0, "Checking metadata");
        }
        publish();
        worker.execute(() -> {
            try {
                UpdateInfo info = parseInfo(new JSONObject(readFeed(feed, token)));
                requireCurrent(token);
                PackageInfo installed = installedPackage();
                if (!app.getPackageName().equals(info.applicationId))
                    throw new UpdateFailure("This update feed belongs to a different app edition");
                if (info.versionCode <= installed.getLongVersionCode()) {
                    synchronized (lock) {
                        requireCurrent(token);
                        preferences.edit().remove(PREF_CANDIDATE).apply();
                        deleteQuietly(candidateFile);
                        deleteQuietly(partialFile);
                    }
                    complete(token, simple(Status.UP_TO_DATE, "You have the latest published version", null));
                } else if (info.minSdk > Build.VERSION.SDK_INT) {
                    throw new UpdateFailure("The published update requires a newer Android version");
                } else if (previous.downloadedVerified && info.sameCandidate(previous.available)
                        && previous.downloadedFile != null && previous.downloadedFile.equals(candidateFile)) {
                    complete(token, ready(info));
                } else {
                    synchronized (lock) {
                        requireCurrent(token);
                        preferences.edit().remove(PREF_CANDIDATE).apply();
                    }
                    complete(token, simple(Status.AVAILABLE,
                            "Version " + info.versionName + " is available — download only with your permission", info));
                }
            } catch (Cancelled ignored) {
                // Changing sources invalidates this result; the newer state owns the UI.
            } catch (JSONException invalidJson) {
                failed(token, "The update feed is not valid JSON metadata", previous);
            } catch (IOException | PackageManager.NameNotFoundException error) {
                failed(token, failureMessage(error, "Could not check for updates. Check the connection and try again."), previous);
            } catch (RuntimeException error) {
                failed(token, "Could not read the update details. Check the source and try again.", previous);
            } finally {
                endJob(token, Job.CHECK);
            }
        });
    }

    /**
     * Consent boundary: callers invoke this only from the user's Download/Retry
     * confirmation. A stale or different offer is refused, not substituted.
     */
    public void download(UpdateInfo requested) {
        final long token;
        final UpdateInfo info;
        synchronized (lock) {
            if (installHandoff || job != Job.NONE) return;
            info = state.available;
            if (requested == null || info == null || !info.sameCandidate(requested)) {
                state = simple(Status.ERROR, "Update details changed — check again before downloading", info);
                publish();
                return;
            }
            if (state.downloadedVerified && candidateFile.equals(state.downloadedFile)) return;
            token = ++generation;
            job = Job.DOWNLOAD;
            preferences.edit().remove(PREF_CANDIDATE).apply();
            state = new State(Status.DOWNLOADING, "Downloading " + info.versionName, info,
                    null, false, 0, info.sizeBytes, "Downloading APK");
        }
        publish();
        worker.execute(() -> downloadJob(token, info));
    }

    public void cancelDownload() {
        HttpsURLConnection stale;
        synchronized (lock) {
            if (installHandoff || job != Job.DOWNLOAD) return;
            generation++;
            stale = connection;
            connection = null;
            job = Job.NONE;
            state = simple(Status.AVAILABLE, "Download cancelled — tap Download to start again", state.available);
        }
        if (stale != null) stale.disconnect();
        publish();
    }

    public void verifyDownloaded() { verifyDownloaded(null); }

    /** Rehash and recheck the APK immediately before the UI offers it to Android's installer. */
    public void verifyDownloaded(Consumer<File> onVerified) {
        final long token;
        final UpdateInfo info;
        synchronized (lock) {
            if (installHandoff || job != Job.NONE || state.status != Status.READY
                    || !state.downloadedVerified || state.available == null
                    || !candidateFile.equals(state.downloadedFile)) {
                deliver(onVerified, null);
                return;
            }
            token = generation;
            info = state.available;
            job = Job.VERIFY;
            state = new State(Status.VERIFYING, "Verifying the update before installation…", info,
                    candidateFile, false, 0, info.sizeBytes, "Checking APK");
        }
        publish();
        worker.execute(() -> verifyJob(token, info, onVerified));
    }

    /** Freeze the exact verified file while Android's installer reads the granted content URI. */
    public boolean markInstallHandoff() {
        synchronized (lock) {
            if (installHandoff || job != Job.NONE || state.status != Status.READY
                    || !state.downloadedVerified || !candidateFile.equals(state.downloadedFile)
                    || state.available == null || !candidateFile.isFile()
                    || candidateFile.length() != state.available.sizeBytes) return false;
            installHandoff = true;
            return true;
        }
    }

    public void clearInstallHandoff() { synchronized (lock) { installHandoff = false; } }

    private void downloadJob(long token, UpdateInfo info) {
        HttpsURLConnection open = null;
        try {
            requireCurrent(token);
            ensureDirectory();
            deleteIfPresent(partialFile);
            MessageDigest digest = sha256();
            open = connect(httpsUrl(info.apkUrl), token, "application/vnd.android.package-archive");
            long declared = open.getContentLengthLong();
            if (declared >= 0 && declared != info.sizeBytes)
                throw new UpdateFailure("The APK download size does not match its update details");
            long received = 0;
            long lastProgress = 0;
            try (InputStream input = open.getInputStream(); FileOutputStream out = new FileOutputStream(partialFile, false)) {
                byte[] bytes = new byte[64 * 1024];
                for (int n; (n = input.read(bytes)) != -1;) {
                    requireCurrent(token);
                    if (n == 0) continue;
                    received += n;
                    if (received > info.sizeBytes || received > MAX_APK_BYTES)
                        throw new UpdateFailure("The APK download is larger than expected");
                    digest.update(bytes, 0, n);
                    out.write(bytes, 0, n);
                    long now = SystemClock.elapsedRealtime();
                    if (now - lastProgress >= 250) {
                        progress(token, info, received, "Downloading APK");
                        lastProgress = now;
                    }
                }
                out.flush();
                out.getFD().sync();
            }
            requireCurrent(token);
            if (received != info.sizeBytes) throw new UpdateFailure("The APK download ended before it was complete");
            if (!MessageDigest.isEqual(digest.digest(), decodeHash(info.sha256)))
                throw new UpdateFailure("The downloaded APK failed its SHA-256 check. It was not kept.");
            verifying(token, info, "Checking package and signing identity");
            verifyArchive(partialFile, info);
            synchronized (lock) {
                requireCurrent(token);
                Files.move(partialFile.toPath(), candidateFile.toPath(),
                        StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
                persistCandidate(info);
                job = Job.NONE;
                state = ready(info);
            }
            publish();
        } catch (Cancelled ignored) {
            deleteQuietly(partialFile);
        } catch (IOException | JSONException | PackageManager.NameNotFoundException error) {
            deleteQuietly(partialFile);
            failed(token, failureMessage(error,
                    "Download did not finish. Nothing will retry without your permission."), null);
        } catch (RuntimeException error) {
            deleteQuietly(partialFile);
            failed(token, "Could not verify or store the APK. Download it again when ready.", null);
        } finally {
            close(open);
            endJob(token, Job.DOWNLOAD);
        }
    }

    private void verifyJob(long token, UpdateInfo info, Consumer<File> callback) {
        File result = null;
        try {
            requireCurrent(token);
            if (installedPackage().getLongVersionCode() >= info.versionCode) {
                synchronized (lock) {
                    requireCurrent(token);
                    preferences.edit().remove(PREF_CANDIDATE).apply();
                    deleteQuietly(candidateFile);
                    deleteQuietly(partialFile);
                }
                complete(token, simple(Status.UP_TO_DATE, "This update is already installed", null));
                return;
            }
            // A killed or cancelled transfer is never resumed automatically.
            // Only the verified candidate is eligible for an Install prompt.
            deleteQuietly(partialFile);
            verifyFile(token, candidateFile, info);
            synchronized (lock) {
                requireCurrent(token);
                persistCandidate(info);
                job = Job.NONE;
                state = ready(info);
                result = candidateFile;
            }
            publish();
        } catch (Cancelled ignored) {
            // No stale installer callback may outlive a changed source/session.
        } catch (IOException | JSONException | PackageManager.NameNotFoundException error) {
            synchronized (lock) {
                if (token == generation) {
                    preferences.edit().remove(PREF_CANDIDATE).apply();
                    deleteQuietly(candidateFile);
                }
            }
            failed(token, failureMessage(error, "The saved update could not be verified. Download it again."), null);
        } catch (RuntimeException error) {
            synchronized (lock) {
                if (token == generation) {
                    preferences.edit().remove(PREF_CANDIDATE).apply();
                    deleteQuietly(candidateFile);
                }
            }
            failed(token, "The saved update could not be verified. Download it again.", null);
        } finally {
            endJob(token, Job.VERIFY);
            File verified = result;
            if (callback != null) main.post(() -> {
                synchronized (lock) {
                    if (token != generation || state.status != Status.READY || !state.downloadedVerified) {
                        callback.accept(null);
                        return;
                    }
                }
                callback.accept(verified);
            });
        }
    }

    private void verifyFile(long token, File file, UpdateInfo info)
            throws IOException, PackageManager.NameNotFoundException {
        requireCurrent(token);
        if (!file.isFile() || file.length() != info.sizeBytes)
            throw new UpdateFailure("The saved APK is missing or incomplete. Download it again.");
        MessageDigest digest = sha256();
        long read = 0;
        try (FileInputStream in = new FileInputStream(file)) {
            byte[] bytes = new byte[64 * 1024];
            for (int n; (n = in.read(bytes)) != -1;) {
                requireCurrent(token);
                read += n;
                if (read > info.sizeBytes) throw new UpdateFailure("The saved APK size changed");
                digest.update(bytes, 0, n);
            }
        }
        if (read != info.sizeBytes || !MessageDigest.isEqual(digest.digest(), decodeHash(info.sha256)))
            throw new UpdateFailure("The saved APK failed its SHA-256 check. Download it again.");
        requireCurrent(token);
        verifyArchive(file, info);
    }

    private void verifyArchive(File file, UpdateInfo info) throws IOException, PackageManager.NameNotFoundException {
        PackageManager pm = app.getPackageManager();
        PackageInfo archive = pm.getPackageArchiveInfo(file.getAbsolutePath(),
                PackageManager.PackageInfoFlags.of(PackageManager.GET_SIGNING_CERTIFICATES));
        PackageInfo installed = installedPackage();
        if (archive == null || archive.applicationInfo == null)
            throw new UpdateFailure("The file is not a readable Android APK");
        if (!app.getPackageName().equals(info.applicationId) || !info.applicationId.equals(archive.packageName))
            throw new UpdateFailure("The APK belongs to a different app edition");
        if (archive.getLongVersionCode() != info.versionCode || !info.versionName.equals(archive.versionName))
            throw new UpdateFailure("The APK version does not match its update details");
        if (archive.getLongVersionCode() <= installed.getLongVersionCode())
            throw new UpdateFailure("This APK is not newer than the installed app");
        if (archive.applicationInfo.minSdkVersion != info.minSdk
                || archive.applicationInfo.minSdkVersion > Build.VERSION.SDK_INT)
            throw new UpdateFailure("The APK Android requirement does not match this update");
        if (!signers(installed).equals(signers(archive)))
            throw new UpdateFailure("The APK signing identity differs from the installed app. It was rejected.");
    }

    private List<String> signers(PackageInfo info) throws UpdateFailure {
        if (info.signingInfo == null) throw new UpdateFailure("The APK signing identity could not be checked");
        Signature[] signatures = info.signingInfo.getApkContentsSigners();
        if (signatures == null || signatures.length == 0)
            throw new UpdateFailure("The APK signing identity is missing");
        List<String> result = new ArrayList<>();
        for (Signature signature : signatures) result.add(hex(sha256().digest(signature.toByteArray())));
        Collections.sort(result);
        return result;
    }

    private PackageInfo installedPackage() throws PackageManager.NameNotFoundException {
        return app.getPackageManager().getPackageInfo(app.getPackageName(),
                PackageManager.PackageInfoFlags.of(PackageManager.GET_SIGNING_CERTIFICATES));
    }

    private String readFeed(String feed, long token) throws IOException {
        HttpsURLConnection open = null;
        try {
            open = connect(httpsUrl(feed), token, "application/json");
            long size = open.getContentLengthLong();
            if (size > FEED_LIMIT_BYTES) throw new UpdateFailure("The update feed is too large");
            try (InputStream input = open.getInputStream(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[4096];
                for (int n; (n = input.read(buffer)) != -1;) {
                    requireCurrent(token);
                    if (out.size() + n > FEED_LIMIT_BYTES) throw new UpdateFailure("The update feed is too large");
                    out.write(buffer, 0, n);
                }
                if (size >= 0 && size != out.size()) throw new UpdateFailure("The update feed download was incomplete");
                return out.toString(StandardCharsets.UTF_8.name());
            }
        } finally { close(open); }
    }

    /** Follow at most five redirects, validating HTTPS before every connection. */
    private HttpsURLConnection connect(URL start, long token, String accept) throws IOException {
        URL next = start;
        for (int redirects = 0; redirects <= 5; redirects++) {
            requireCurrent(token);
            URL validated = httpsUrl(next.toExternalForm());
            HttpsURLConnection open = (HttpsURLConnection) validated.openConnection();
            open.setInstanceFollowRedirects(false);
            open.setConnectTimeout(15000);
            open.setReadTimeout(25000);
            open.setUseCaches(false);
            open.setRequestProperty("Accept", accept);
            open.setRequestProperty("Accept-Encoding", "identity");
            open.setRequestProperty("Cache-Control", "no-cache");
            open.setRequestProperty("User-Agent", "Macroribai-Android-Updater/1");
            synchronized (lock) {
                requireCurrent(token);
                connection = open;
            }
            try {
                int status = open.getResponseCode();
                requireCurrent(token);
                if (status == HttpURLConnection.HTTP_OK) {
                    String encoding = open.getHeaderField("Content-Encoding");
                    if (encoding != null && !encoding.isEmpty() && !"identity".equalsIgnoreCase(encoding))
                        throw new UpdateFailure("The update server returned an unsupported download encoding");
                    return open;
                }
                if (status == 301 || status == 302 || status == 303 || status == 307 || status == 308) {
                    if (redirects == 5) throw new UpdateFailure("The update server redirected too many times");
                    String destination = open.getHeaderField("Location");
                    if (destination == null || destination.length() > 2048)
                        throw new UpdateFailure("The update server sent an invalid redirect");
                    next = httpsUrl(new URL(validated, destination).toExternalForm());
                    close(open);
                    continue;
                }
                throw new UpdateFailure("The update server returned HTTP " + status + ". Try again later.");
            } catch (IOException error) {
                close(open);
                throw error;
            }
        }
        throw new UpdateFailure("The update server redirected too many times");
    }

    private static URL httpsUrl(String value) throws IOException {
        try {
            if (value == null || value.length() > 2048) throw new URISyntaxException("", "URL length");
            URI uri = new URI(value);
            if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null
                    || uri.getRawUserInfo() != null || uri.getRawFragment() != null
                    || (uri.getPort() != -1 && (uri.getPort() < 1 || uri.getPort() > 65535)))
                throw new URISyntaxException("", "HTTPS required");
            return uri.toURL();
        } catch (URISyntaxException | IllegalArgumentException invalid) {
            throw new UpdateFailure("Only valid HTTPS update URLs are allowed");
        }
    }

    private static UpdateInfo parseInfo(JSONObject json) throws JSONException, IOException {
        if (integer(json, "schemaVersion", 1, 1) != 1) throw new UpdateFailure("Unsupported update-feed format");
        String applicationId = text(json, "applicationId", 200, false);
        if (!applicationId.matches("[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z][A-Za-z0-9_]*)+"))
            throw new UpdateFailure("The update-feed application ID is invalid");
        long versionCode = integer(json, "versionCode", 1, Long.MAX_VALUE);
        String versionName = text(json, "versionName", 100, false);
        int minSdk = (int) integer(json, "minSdk", 1, 1000);
        String apkUrl = text(json, "apkUrl", 2048, false);
        httpsUrl(apkUrl);
        String hash = text(json, "sha256", 64, false).toLowerCase(Locale.ROOT);
        if (!hash.matches("[0-9a-f]{64}")) throw new UpdateFailure("The update-feed SHA-256 is invalid");
        long size = integer(json, "sizeBytes", 1, MAX_APK_BYTES);
        String notes = text(json, "notes", 8000, true);
        return new UpdateInfo(applicationId, versionCode, versionName, minSdk, apkUrl, hash, size, notes);
    }

    private static long integer(JSONObject json, String key, long min, long max) throws JSONException, UpdateFailure {
        Object raw = json.get(key);
        if (!(raw instanceof Integer) && !(raw instanceof Long))
            throw new UpdateFailure("The update-feed field " + key + " must be an integer");
        long value = ((Number) raw).longValue();
        if (value < min || value > max) throw new UpdateFailure("The update-feed field " + key + " is out of range");
        return value;
    }

    private static String text(JSONObject json, String key, int max, boolean emptyAllowed)
            throws JSONException, UpdateFailure {
        Object raw = json.get(key);
        if (!(raw instanceof String)) throw new UpdateFailure("The update-feed field " + key + " must be text");
        String value = ((String) raw).trim();
        if (value.length() > max || (!emptyAllowed && value.isEmpty()))
            throw new UpdateFailure("The update-feed field " + key + " is invalid");
        return value;
    }

    private void persistCandidate(UpdateInfo info) throws JSONException, IOException {
        String saved = new JSONObject().put("feedUrl", feedUrl()).put("update", info.toJson()).toString();
        if (!preferences.edit().putString(PREF_CANDIDATE, saved).commit())
            throw new UpdateFailure("The verified update details could not be saved. Try downloading again.");
    }

    private State ready(UpdateInfo info) {
        return new State(Status.READY, "Version " + info.versionName + " is verified — tap Install when ready",
                info, candidateFile, true, info.sizeBytes, info.sizeBytes, "Ready to install");
    }

    private static State simple(Status status, String message, UpdateInfo info) {
        return new State(status, message, info, null, false, 0, info == null ? 0 : info.sizeBytes, "");
    }

    private void verifying(long token, UpdateInfo info, String phase) throws Cancelled {
        synchronized (lock) {
            requireCurrent(token);
            state = new State(Status.VERIFYING, "Verifying " + info.versionName, info, null,
                    false, info.sizeBytes, info.sizeBytes, phase);
        }
        publish();
    }

    private void progress(long token, UpdateInfo info, long received, String phase) throws Cancelled {
        synchronized (lock) {
            requireCurrent(token);
            state = new State(Status.DOWNLOADING, "Downloading " + info.versionName, info,
                    null, false, received, info.sizeBytes, phase);
        }
        publish();
    }

    private void complete(long token, State finished) throws Cancelled {
        synchronized (lock) {
            requireCurrent(token);
            job = Job.NONE;
            state = finished;
        }
        publish();
    }

    private void failed(long token, String message, State previous) {
        synchronized (lock) {
            if (token != generation) return;
            job = Job.NONE;
            State keep = previous == null ? state : previous;
            state = errorState(message, keep);
        }
        publish();
    }

    private void endJob(long token, Job expected) {
        synchronized (lock) { if (token == generation && job == expected) job = Job.NONE; }
    }

    private void publish() {
        main.removeCallbacks(notifyListeners);
        main.post(notifyListeners);
    }

    private void deliver(Consumer<File> callback, File result) {
        if (callback != null) main.post(() -> callback.accept(result));
    }

    private void requireCurrent(long token) throws Cancelled {
        synchronized (lock) { if (token != generation) throw new Cancelled(); }
    }

    private void close(HttpsURLConnection open) {
        if (open == null) return;
        synchronized (lock) { if (connection == open) connection = null; }
        open.disconnect();
    }

    private void ensureDirectory() throws IOException {
        if (!directory.isDirectory() && !directory.mkdirs()) throw new IOException("Cannot create update cache");
    }

    private boolean hasValidatedInternet() {
        try {
            ConnectivityManager manager = app.getSystemService(ConnectivityManager.class);
            if (manager == null) return false;
            Network network = manager.getActiveNetwork();
            NetworkCapabilities caps = network == null ? null : manager.getNetworkCapabilities(network);
            return caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                    && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED);
        } catch (RuntimeException unavailable) { return false; }
    }

    private State errorState(String message, State keep) {
        if (keep.downloadedVerified && keep.available != null && candidateFile.equals(keep.downloadedFile)) {
            return new State(Status.READY, message + " The verified downloaded update is still ready to install.",
                    keep.available, candidateFile, true, keep.available.sizeBytes, keep.available.sizeBytes,
                    "Ready to install");
        }
        return new State(Status.ERROR, message, keep.available, null, false,
                0, keep.available == null ? 0 : keep.available.sizeBytes, "");
    }

    /** Exact updater-owned cache entries only; never traverse or delete user data. */
    private void cleanupCache(long token) {
        synchronized (lock) {
            if (token != generation || installHandoff) return;
            deleteQuietly(partialFile);
            deleteQuietly(candidateFile);
        }
    }

    private static void deleteIfPresent(File file) throws IOException {
        if (file.exists() && !file.delete()) throw new IOException("Cannot replace the previous partial update");
    }

    private static void deleteQuietly(File file) { if (file.exists()) file.delete(); }

    private static MessageDigest sha256() {
        try { return MessageDigest.getInstance("SHA-256"); }
        catch (NoSuchAlgorithmException impossible) { throw new IllegalStateException(impossible); }
    }

    private static byte[] decodeHash(String hash) {
        byte[] bytes = new byte[32];
        for (int i = 0; i < bytes.length; i++) bytes[i] = (byte) Integer.parseInt(hash.substring(i * 2, i * 2 + 2), 16);
        return bytes;
    }

    private static String hex(byte[] bytes) {
        StringBuilder result = new StringBuilder(bytes.length * 2);
        for (byte value : bytes) result.append(String.format(Locale.ROOT, "%02x", value & 0xff));
        return result.toString();
    }

    private static String failureMessage(Exception error, String generic) {
        return error instanceof UpdateFailure ? error.getMessage() : generic;
    }

    private static final class UpdateFailure extends IOException {
        UpdateFailure(String message) { super(message); }
    }

    private static final class Cancelled extends IOException { }
}

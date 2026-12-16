package ru.wokker.nativepilot;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.ClipData;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.pm.Signature;
import android.net.Uri;
import android.os.Build;
import android.os.SystemClock;
import android.provider.Settings;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.UUID;
import java.util.concurrent.atomic.AtomicBoolean;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

final class DirectUpdate {
    static final String APK = "application/vnd.android.package-archive";
    private static final long LIMIT = 80L * 1024 * 1024;
    private static final AtomicBoolean BUSY = new AtomicBoolean();
    static final int INSTALL_REQUEST = 4826;
    private static File installing;
    private DirectUpdate() {}

    static String origin(android.content.Context a) {
        try {
            String s = a.getPackageManager().getApplicationInfo(a.getPackageName(),
                PackageManager.GET_META_DATA).metaData.getString("wokker.updates.origin", "");
            return "https://wokkeruser.ru".equals(s) ? s : "";
        } catch (PackageManager.NameNotFoundException | NullPointerException e) {
            return "";
        }
    }

    private static final class Release {
        final int version;
        final long bytes;
        final String hash;
        Release(int version, long bytes, String hash) {
            this.version = version; this.bytes = bytes; this.hash = hash;
        }
    }

    private static Release latest(android.content.Context a, String origin, String bearer) throws Exception {
        JSONObject m;
        try (ByteArrayOutputStream data = new ByteArrayOutputStream()) {
            fetch(origin, "/updates/latest", bearer, data, 4096);
            m = new JSONObject(new String(data.toByteArray(), StandardCharsets.UTF_8));
        }
        Object v = m.get("versionCode"), size = m.get("size");
        String hash = m.getString("sha256");
        if (!(v instanceof Integer) || (!(size instanceof Integer) && !(size instanceof Long)) ||
            !a.getPackageName().equals(m.getString("packageName")) ||
            (Integer)v <= 0 || (Integer)v > 2100000000 ||
            m.getLong("size") <= 0 || m.getLong("size") > LIMIT || !hash.matches("[a-f0-9]{64}"))
            throw new IOException("invalid metadata");
        int version = (Integer)v;
        return version > version(a.getPackageManager().getPackageInfo(a.getPackageName(), 0)) ?
            new Release(version, m.getLong("size"), hash) : null;
    }

    static int verifiedNewer(android.content.Context host,String session) throws Exception {
        String origin=origin(host);
        if(origin.isEmpty()||!NativeHttp.validToken(session))return 0;
        Release release=latest(host,origin,session);
        return release==null?0:release.version;
    }

    interface Discovery { void complete(int version); }

    static void discover(Activity a, String bearer, Discovery callback) {
        String origin = origin(a);
        if (origin.isEmpty() || !NativeHttp.validToken(bearer)) { callback.complete(0); return; }
        new Thread(() -> {
            int code = 0;
            try {
                Release release = latest(a, origin, bearer);
                if (release != null) code = release.version;
            } catch (Exception unavailable) {
                // A failed or denied probe never advertises an update.
            }
            final int confirmed = code;
            tell(a, () -> callback.complete(confirmed));
        }, "wokker-update-discovery").start();
    }

    static void check(Activity a, String bearer) {
        check(a,bearer,()->true,null);
    }

    interface UpdateOffer { void show(int code,Runnable download); }

    static void check(Activity a,String bearer,java.util.function.BooleanSupplier visible,UpdateOffer offer) {
        String origin = origin(a);
        if (origin.isEmpty() || !NativeHttp.validToken(bearer) || !visible.getAsBoolean()) return;
        if (installing != null) { message(a, "Установщик Android уже открыт."); return; }
        work(a, () -> {
            Release release=latest(a,origin,bearer);
            if(release==null){
                tell(a, () -> {if(visible.getAsBoolean())message(a, "Установлена актуальная версия.");});
                return;
            }
            int version=release.version;
            long bytes=release.bytes;
            String hash=release.hash;
            tell(a, () -> {
                if(!visible.getAsBoolean())return;
                Runnable transfer=()->{if(visible.getAsBoolean())download(a, origin, bearer, version, bytes, hash);};
                if(offer!=null){offer.show(version,transfer);return;}
                new AlertDialog.Builder(a).setTitle("Доступно обновление")
                    .setMessage("Скачать обновление Wokker (" + ((bytes + 1048575) / 1048576) + " МБ)?")
                    .setNegativeButton("Не сейчас", null)
                    .setPositiveButton("Скачать", (d,w) -> transfer.run()).show();
            });
        },visible);
    }

    private static void download(Activity a, String origin, String bearer, int code, long bytes, String hash) {
        if (!a.getPackageManager().canRequestPackageInstalls()) {
            new AlertDialog.Builder(a).setTitle("Разрешение Android")
                .setMessage("Разреши Wokker устанавливать обновления. Затем вернись и повтори проверку.")
                .setNegativeButton("Отмена", null).setPositiveButton("Настройки", (d,w) -> {
                    try {
                        a.startActivity(new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                            Uri.parse("package:" + a.getPackageName())));
                    } catch (RuntimeException e) { message(a, "Настройки установки недоступны."); }
                }).show();
            return;
        }
        work(a, () -> {
            File dir = new File(a.getCacheDir(), "wokker-update");
            if (!dir.mkdirs() && !dir.isDirectory()) throw new IOException("cache unavailable");
            File[] old = dir.listFiles();
            if (old != null) for (File file : old) {
                if (file.getName().matches("[a-f0-9-]{36}\\.(apk|part\\.apk)") &&
                    System.currentTimeMillis() - file.lastModified() > 86400000L) file.delete();
            }
            int retained = 0;
            File[] current = dir.listFiles();
            if (current != null) for (File file : current) {
                if (file.getName().matches("[a-f0-9-]{36}\\.(apk|part\\.apk)")) retained++;
            }
            if (retained >= 2) throw new IOException("update cache limit");
            String name = UUID.randomUUID().toString();
            File part = new File(dir, name + ".part.apk"), apk = new File(dir, name + ".apk");
            MessageDigest digest = MessageDigest.getInstance("SHA-256");
            try {
                long n;
                try (OutputStream out = new java.security.DigestOutputStream(new FileOutputStream(part), digest)) {
                    n = fetch(origin, "/updates/apk/" + code, bearer, out, bytes);
                }
                if (n != bytes || !hex(digest.digest()).equals(hash)) throw new IOException("digest or size mismatch");
                verify(a, part, code);
                if (!part.renameTo(apk)) throw new IOException("cannot stage");
            } finally { part.delete(); }
            tell(a, () -> new AlertDialog.Builder(a).setTitle("Обновление скачано")
                .setMessage("Android попросит подтвердить установку.")
                .setNegativeButton("Отмена", (d,w) -> apk.delete())
                .setOnCancelListener(d -> apk.delete())
                .setPositiveButton("Установить", (d,w) -> install(a, apk)).show());
        });
    }

    private static void install(Activity a, File apk) {
        if (installing != null) { apk.delete(); message(a, "Установщик Android уже открыт."); return; }
        Uri uri = Uri.parse("content://" + a.getPackageName() + ".update/" + apk.getName());
        Intent i = new Intent(Intent.ACTION_INSTALL_PACKAGE).setData(uri)
            .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            .putExtra(Intent.EXTRA_RETURN_RESULT, true);
        i.setClipData(ClipData.newRawUri("Wokker APK", uri));
        try {
            android.content.pm.ResolveInfo ri = a.getPackageManager().resolveActivity(i, PackageManager.MATCH_SYSTEM_ONLY);
            if (ri == null || ri.activityInfo == null) throw new IllegalStateException("system installer missing");
            i.setClassName(ri.activityInfo.packageName, ri.activityInfo.name);
            installing = apk;
            a.startActivityForResult(i, INSTALL_REQUEST);
        }
        catch (RuntimeException e) { installing = null; apk.delete(); message(a, "Не удалось открыть установщик Android."); }
    }

    static void installerReturned() {
        File completed = installing;
        installing = null;
        if (completed != null) completed.delete();
    }

    static void verify(Activity a, File apk, int expected) throws Exception {
        PackageManager pm = a.getPackageManager();
        int flags = Build.VERSION.SDK_INT >= 28 ? PackageManager.GET_SIGNING_CERTIFICATES : PackageManager.GET_SIGNATURES;
        PackageInfo installed = pm.getPackageInfo(a.getPackageName(), flags);
        PackageInfo candidate = pm.getPackageArchiveInfo(apk.getAbsolutePath(), flags);
        if (candidate == null || !installed.packageName.equals(candidate.packageName) ||
            version(candidate) != expected || version(candidate) <= version(installed) ||
            !MessageDigest.isEqual(cert(installed), cert(candidate))) throw new IOException("invalid APK identity");
    }

    private static byte[] cert(PackageInfo p) throws IOException {
        Signature[] sig = Build.VERSION.SDK_INT >= 28 ?
            (p.signingInfo == null ? null : p.signingInfo.getApkContentsSigners()) : p.signatures;
        if (sig == null || sig.length != 1) throw new IOException("expected a single signing certificate");
        return sig[0].toByteArray();
    }

    private static long version(PackageInfo p) {
        return Build.VERSION.SDK_INT >= 28 ? p.getLongVersionCode() : p.versionCode;
    }

    private static long fetch(String origin, String path, String bearer, OutputStream output, long max) throws IOException {
        HttpsURLConnection c = (HttpsURLConnection)new URL(origin + NativeHttp.PREFIX + path).openConnection();
        c.setInstanceFollowRedirects(false);
        c.setConnectTimeout(5000);
        c.setReadTimeout(7000);
        c.setUseCaches(false);
        c.setRequestProperty("Accept-Encoding", "identity");
        c.setRequestProperty("Authorization", "Bearer " + bearer);
        long start = SystemClock.elapsedRealtime();
        try {
            if (c.getResponseCode() != 200 || c.getContentLengthLong() > max)
                throw new IOException("invalid HTTP response");
            byte[] buf = new byte[16384];
            long total = 0;
            try (InputStream input = c.getInputStream()) {
                for (int n; (n = input.read(buf)) != -1;) {
                    total += n;
                    if (total > max || SystemClock.elapsedRealtime() - start > 120000)
                        throw new IOException("download limit exceeded");
                    output.write(buf, 0, n);
                }
            }
            return total;
        } finally { c.disconnect(); }
    }

    private static String hex(byte[] value) {
        StringBuilder s = new StringBuilder(value.length * 2);
        for (byte b : value) s.append(Character.forDigit((b & 255) >> 4, 16)).append(Character.forDigit(b & 15, 16));
        return s.toString();
    }

    private interface Job { void run() throws Exception; }
    private static void work(Activity a, Job job) { work(a,job,()->true); }
    private static void work(Activity a, Job job, java.util.function.BooleanSupplier visible) {
        if (!BUSY.compareAndSet(false, true)) { message(a, "Обновление уже проверяется или скачивается."); return; }
        new Thread(() -> {
            try { job.run(); }
            catch (Exception e) { tell(a, () -> { if(visible.getAsBoolean()) message(a, "Не удалось проверить или скачать обновление."); }); }
            finally { BUSY.set(false); }
        }, "wokker-direct-update").start();
    }
    private static void tell(Activity a, Runnable action) {
        a.runOnUiThread(() -> { if (!a.isFinishing() && !a.isDestroyed()) action.run(); });
    }
    private static void message(Activity a, String text) {
        new AlertDialog.Builder(a).setTitle("Обновление Wokker")
            .setMessage(text).setPositiveButton("Закрыть", null).show();
    }
}

package ru.wokker.one.pilot;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.util.Base64;
import androidx.core.content.FileProvider;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLException;
import javax.net.ssl.TrustManagerFactory;
import org.json.JSONObject;

@CapacitorPlugin(name = "MobileSession")
public class MobileSessionPlugin extends Plugin {
    private static final ExecutorService SESSION_IO = Executors.newSingleThreadExecutor();
    private static final String PREFIX = "/api/mobile/v1";
    private static final String LOOPBACK_ORIGIN = "https://127.0.0.1:18443";
    private static final int MIB = 1024 * 1024;
    private volatile long pdfCheckId;
    private volatile String pdfAccess;

    @Override
    public void load() {
        clearControlPdf();
    }

    @PluginMethod
    public void login(PluginCall call) {
        submit(call, store -> {
            clearControlPdf();
            String login = call.getString("login", "");
            String password = call.getString("password", "");
            if (login.length() > 32 || password.isEmpty() || password.length() > 256) {
                throw new SessionFailure("invalid_credentials");
            }
            JSONObject payload = new JSONObject().put("login", login).put("password", password);
            return saveTokens(store, request("/session/login", payload, null));
        });
    }

    @PluginMethod
    public void refresh(PluginCall call) {
        submit(call, store -> {
            String token = readRefresh(store);
            if (token == null) return new JSObject().put("signed_out", true);
            try {
                return saveTokens(store, request("/session/refresh", new JSONObject().put("refresh_token", token), null));
            } catch (SessionFailure error) {
                if (error.code.equals("invalid_session")) {
                    clearControlPdf();
                    store.clear();
                }
                throw error;
            }
        });
    }

    @PluginMethod
    public void me(PluginCall call) {
        submit(call, store -> {
            String access = call.getString("access_token", "");
            if (!access.matches("wma_[A-Za-z0-9_-]{43}")) throw new SessionFailure("invalid_session");
            return JSObject.fromJSONObject(request("/me", null, access));
        });
    }

    @PluginMethod
    public void workspace(PluginCall call) {
        submit(call, store -> {
            String access = call.getString("access_token", "");
            String section = call.getString("section", "");
            if (!access.matches("wma_[A-Za-z0-9_-]{43}")) throw new SessionFailure("invalid_session");
            if (!section.matches("home|people|restaurants|standards|control|sales|timesheet|personal_timesheet")) {
                throw new SessionFailure("forbidden");
            }
            return JSObject.fromJSONObject(request("/workspace/" + section, null, access));
        });
    }

    @PluginMethod
    public void control(PluginCall call) {
        submit(call, store -> {
            String access = call.getString("access_token", "");
            if (!access.matches("wma_[A-Za-z0-9_-]{43}")) throw new SessionFailure("invalid_session");
            String operation = call.getString("operation", "");
            String path = switch (operation) {
                case "checks" -> "/checks";
                case "catalog" -> "/checks/self-catalog";
                case "start" -> "/checks/self-start";
                case "draft" -> "/checks/draft";
                case "save" -> "/checks/draft/save";
                case "photo" -> "/checks/photo";
                case "draftPhoto" -> "/checks/draft/photo";
                case "removePhoto" -> "/checks/draft/photo/delete";
                case "receipt", "receiptChunk" -> "/checks/draft/receipt";
                case "complete" -> "/checks/complete";
                case "report" -> "/checks/operational";
                case "reportPhoto" -> "/checks/report/photo";
                case "pdf" -> "/checks/operational/pdf";
                case "tasks" -> "/tasks";
                case "task" -> "/tasks/change";
                case "taskEvidence" -> "/tasks/evidence";
                case "taskPhoto" -> "/tasks/evidence/photo";
                case "correctionPhoto" -> "/checks/operational/evidence";
                default -> null;
            };
            if (path == null) throw new SessionFailure("forbidden");
            return controlRequest(operation, path, call.getObject("body", new JSObject()), access);
        });
    }

    @PluginMethod
    public void openControlPdf(PluginCall call) {
        getBridge().executeOnMainThread(() -> {
            File file = controlPdf();
            long checkId = call.getData().optLong("id", 0);
            String access = call.getString("access_token", "");
            if (checkId <= 0 || checkId != pdfCheckId || !access.equals(pdfAccess) || !file.isFile()) {
                call.reject("PDF unavailable", "not_found");
                return;
            }
            Uri uri = FileProvider.getUriForFile(getContext(), getContext().getPackageName() + ".control-files", file);
            Intent intent = new Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/pdf")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            try {
                getActivity().startActivity(intent);
                call.resolve();
            } catch (ActivityNotFoundException error) {
                call.reject("PDF viewer unavailable", "no_pdf_viewer");
            }
        });
    }

    @PluginMethod
    public void logout(PluginCall call) {
        submit(call, store -> {
            clearControlPdf();
            String token;
            try {
                token = readRefresh(store);
            } catch (SessionFailure error) {
                token = null;
            }
            store.clear();
            if (token == null) return new JSObject().put("server_revoked", false);
            try {
                request("/session/logout", new JSONObject().put("refresh_token", token), null);
                return new JSObject().put("server_revoked", true);
            } catch (IOException | SessionFailure error) {
                return new JSObject().put("server_revoked", false);
            }
        });
    }

    private File controlPdf() {
        return new File(new File(getContext().getCacheDir(), "control-reports"), "WOKKER-Control.pdf");
    }

    private void clearControlPdf() {
        pdfAccess = null;
        pdfCheckId = 0;
        File file = controlPdf();
        if (file.exists()) file.delete();
        File pending = new File(file.getParentFile(), "pending.pdf");
        if (pending.exists()) pending.delete();
    }

    private void writeControlPdf(InputStream input) throws Exception {
        byte[] signature = new byte[5];
        new DataInputStream(input).readFully(signature);
        if (!new String(signature, StandardCharsets.US_ASCII).equals("%PDF-")) throw new SessionFailure("server_error");
        File file = controlPdf();
        File directory = file.getParentFile();
        if (!directory.isDirectory() && !directory.mkdirs()) throw new SessionFailure("document_error");
        File pending = new File(directory, "pending.pdf");
        try {
            try (FileOutputStream output = new FileOutputStream(pending)) {
                output.write(signature);
                copyLimited(input, output, 40 * MIB - signature.length);
            }
            if (!pending.renameTo(file)) throw new SessionFailure("document_error");
        } finally {
            if (pending.exists()) pending.delete();
        }
    }

    private JSObject controlRequest(String operation, String path, JSObject body, String access) throws Exception {
        boolean photo = operation.endsWith("Photo") && !operation.equals("removePhoto");
        boolean pdf = operation.equals("pdf");
        int timeout = operation.equals("photo") ? 90_000 : pdf ? 45_000 : operation.equals("receiptChunk") ? 30_000 : 20_000;
        HttpsURLConnection connection = connect("/api/control" + path, access,
            pdf ? "application/pdf" : photo ? "image/jpeg, image/png" : "application/json", timeout);
        try {
            byte[] payload;
            if (operation.equals("receiptChunk")) {
                String key = body.optString("receipt_key");
                String expected = body.isNull("expected_key") ? "" : body.optString("expected_key");
                if (!key.matches("[a-f0-9]{32}") || (!expected.isEmpty() && !expected.matches("[a-f0-9]{32}"))) {
                    throw new SessionFailure("invalid_receipt");
                }
                payload = decodeBinary(body.optString("chunk"), 512 * 1024, "invalid_receipt");
                connection.setRequestProperty("X-Control-Check-Id", Long.toString(body.getLong("id")));
                connection.setRequestProperty("X-Control-Chunk-Offset", Long.toString(body.getLong("offset")));
                connection.setRequestProperty("X-Control-Upload-Length", Long.toString(body.getLong("upload_length")));
                connection.setRequestProperty("X-Control-Receipt-Key", key);
                if (!expected.isEmpty()) connection.setRequestProperty("X-Control-Expected-Key", expected);
                if (body.optBoolean("replace")) connection.setRequestProperty("X-Control-Replace-Upload", "1");
                if (body.optBoolean("finalize")) connection.setRequestProperty("X-Control-Finalize-Upload", "1");
                writeBody(connection, payload, "application/octet-stream");
            } else if (operation.equals("photo")) {
                String key = body.optString("question_key");
                String requestId = body.optString("request_id");
                long slot = body.optLong("gallery_slot", -1);
                long revision = body.optLong("revision", -1);
                long id = body.optLong("id", -1);
                if (!key.matches("[0-9]{1,3}:[0-9]{1,3}") || !requestId.matches("[a-f0-9]{32}") ||
                        slot < 0 || slot > 32767 || revision < 0 || id <= 0) throw new SessionFailure("invalid_photo");
                payload = decodeBinary(body.optString("photo"), 5 * MIB, "invalid_photo");
                connection.setRequestProperty("X-Control-Check-Id", Long.toString(id));
                connection.setRequestProperty("X-Control-Question-Key", key);
                connection.setRequestProperty("X-Control-Revision", Long.toString(revision));
                connection.setRequestProperty("X-Control-Gallery-Slot", Long.toString(slot));
                connection.setRequestProperty("X-Control-Request-Id", requestId);
                writeBody(connection, payload, "application/octet-stream");
            } else {
                payload = body.toString().getBytes(StandardCharsets.UTF_8);
                if (payload.length > 7 * MIB) throw new SessionFailure("request_limit");
                writeBody(connection, payload, "application/json");
            }
            int status = connection.getResponseCode();
            if (status != 200 && status != 201) throw controlError(connection, status);
            String rawType = connection.getContentType();
            String mime = rawType == null ? "" : rawType.split(";", 2)[0].trim().toLowerCase(Locale.ROOT);
            try (InputStream input = connection.getInputStream()) {
                if (pdf && mime.equals("application/pdf")) {
                    long id = body.getLong("id");
                    writeControlPdf(input);
                    pdfCheckId = id;
                    pdfAccess = access;
                    return new JSObject().put("name", "WOKKER-Control.pdf").put("size", controlPdf().length());
                }
                if (photo) {
                    if (!mime.equals("image/jpeg") && !mime.equals("image/png")) throw new SessionFailure("server_error");
                    return new JSObject().put("mime", mime).put("base64", Base64.encodeToString(readLimited(input, 5 * MIB), Base64.NO_WRAP));
                }
                if (mime.equals("application/json") && !pdf) {
                    return new JSObject(new String(readLimited(input, 12 * MIB), StandardCharsets.UTF_8));
                }
                throw new SessionFailure("server_error");
            }
        } finally {
            connection.disconnect();
        }
    }

    private static byte[] decodeBinary(String encoded, int limit, String code) throws SessionFailure {
        if (encoded.isEmpty() || encoded.length() > ((limit + 2) / 3) * 4) throw new SessionFailure(code);
        try {
            byte[] data = Base64.decode(encoded, Base64.NO_WRAP);
            if (data.length == 0 || data.length > limit) throw new SessionFailure(code);
            return data;
        } catch (IllegalArgumentException error) {
            throw new SessionFailure(code);
        }
    }

    private SessionFailure controlError(HttpsURLConnection connection, int status) {
        if (status == 401) return new SessionFailure("invalid_session");
        if (status == 403) return new SessionFailure("forbidden");
        if (status == 408 || status == 502 || status == 503 || status == 504) return new SessionFailure("network");
        try (InputStream input = connection.getErrorStream()) {
            if (input != null) {
                String code = new JSONObject(new String(readLimited(input, 8192), StandardCharsets.UTF_8)).optString("error");
                if (code.matches("[a-z0-9_]{1,60}")) return new SessionFailure(code);
            }
        } catch (Exception ignored) {
            // Return a known HTTP status instead of server text.
        }
        return new SessionFailure(status == 404 ? "not_found" : "server_error");
    }

    private static byte[] readLimited(InputStream input, int limit) throws IOException, SessionFailure {
        ByteArrayOutputStream output = new ByteArrayOutputStream();
        copyLimited(input, output, limit);
        return output.toByteArray();
    }

    private static void copyLimited(InputStream input, OutputStream output, int limit) throws IOException, SessionFailure {
        byte[] block = new byte[8192];
        int size = 0;
        for (int count; (count = input.read(block)) != -1;) {
            size += count;
            if (size > limit) throw new SessionFailure("response_limit");
            output.write(block, 0, count);
        }
    }

    private HttpsURLConnection connect(String path, String access, String accept, int readTimeout) throws Exception {
        String origin = BuildConfig.MOBILE_API_ORIGIN;
        if (origin.isEmpty()) throw new SessionFailure("mobile_unavailable");
        HttpsURLConnection connection = (HttpsURLConnection) URI.create(origin + path).toURL().openConnection();
        try {
            useStandCertificate(connection, origin);
            connection.setInstanceFollowRedirects(false);
            connection.setUseCaches(false);
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(readTimeout);
            connection.setRequestProperty("Accept", accept);
            if (access != null) connection.setRequestProperty("Authorization", "Bearer " + access);
            return connection;
        } catch (Exception error) {
            connection.disconnect();
            throw error;
        }
    }

    private static void writeBody(HttpsURLConnection connection, byte[] body, String mime) throws IOException {
        connection.setRequestMethod("POST");
        connection.setDoOutput(true);
        connection.setRequestProperty("Content-Type", mime);
        connection.setFixedLengthStreamingMode(body.length);
        try (OutputStream output = connection.getOutputStream()) {
            output.write(body);
        }
    }

    private String readRefresh(RefreshStore store) throws SessionFailure {
        try {
            return store.read();
        } catch (Exception error) {
            try {
                store.clear();
            } catch (Exception ignored) {
                throw new SessionFailure("secure_storage");
            }
            throw new SessionFailure("invalid_session");
        }
    }

    private JSObject saveTokens(RefreshStore store, JSONObject tokens) throws Exception {
        String refresh = tokens.optString("refresh_token");
        String access = tokens.optString("access_token");
        int expires = tokens.optInt("expires_in");
        if (!refresh.matches("wmr_[A-Za-z0-9_-]{43}") || !access.matches("wma_[A-Za-z0-9_-]{43}")
                || expires <= 0 || expires > 900) {
            throw new SessionFailure("server_error");
        }
        try {
            store.save(refresh);
        } catch (Exception error) {
            // The server may already have rotated. Revoke the newly issued family if reachable.
            try {
                request("/session/logout", new JSONObject().put("refresh_token", refresh), null);
            } catch (Exception ignored) {
                // Storage failure is the error returned to the caller.
            }
            store.clear();
            throw new SessionFailure("secure_storage");
        }
        return new JSObject().put("access_token", access).put("expires_in", expires);
    }

    private JSONObject request(String path, JSONObject body, String access) throws Exception {
        HttpsURLConnection connection = connect(PREFIX + path, access, "application/json", 7000);
        try {
            if (body != null) writeBody(connection, body.toString().getBytes(StandardCharsets.UTF_8), "application/json");
            int status = connection.getResponseCode();
            if (status == 400 && path.equals("/session/login")) throw new SessionFailure("invalid_credentials");
            if (status == 401) throw new SessionFailure(path.equals("/session/login") ? "invalid_credentials" : "invalid_session");
            if (status == 403) throw new SessionFailure("forbidden");
            if (status == 429) throw new SessionFailure("too_many_attempts");
            if (status == 503) throw new SessionFailure("mobile_unavailable");
            String contentType = connection.getContentType();
            if (status != 200 || contentType == null || !contentType.split(";", 2)[0].trim().equalsIgnoreCase("application/json")) {
                throw new SessionFailure("server_error");
            }
            try (InputStream input = connection.getInputStream()) {
                int responseLimit = path.startsWith("/workspace/") ? 2 * MIB : 256 * 1024;
                return new JSONObject(new String(readLimited(input, responseLimit), StandardCharsets.UTF_8));
            }
        } finally {
            connection.disconnect();
        }
    }

    private void useStandCertificate(HttpsURLConnection connection, String origin) throws Exception {
        if (!BuildConfig.DEBUG || !origin.equals(LOOPBACK_ORIGIN)) return;
        // The isolated emulator harness may provision a public trust anchor via adb run-as.
        File standCertificate = new File(getContext().getNoBackupFilesDir(), "wokker-stand.pem");
        if (!standCertificate.isFile()) return;
        Certificate certificate;
        try (InputStream input = new FileInputStream(standCertificate)) {
            certificate = CertificateFactory.getInstance("X.509").generateCertificate(input);
        }
        KeyStore trust = KeyStore.getInstance(KeyStore.getDefaultType());
        trust.load(null);
        trust.setCertificateEntry("wokker-ci-loopback", certificate);
        TrustManagerFactory factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        factory.init(trust);
        SSLContext ssl = SSLContext.getInstance("TLS");
        ssl.init(null, factory.getTrustManagers(), null);
        connection.setSSLSocketFactory(ssl.getSocketFactory());
    }

    private interface SessionAction {
        JSObject run(RefreshStore store) throws Exception;
    }

    private void submit(PluginCall call, SessionAction action) {
        SESSION_IO.execute(() -> {
            try {
                call.resolve(action.run(new RefreshStore(getContext())));
            } catch (SessionFailure error) {
                call.reject("Session request failed", error.code);
            } catch (SSLException error) {
                call.reject("TLS connection failed", "tls");
            } catch (IOException error) {
                call.reject("Network unavailable", "network");
            } catch (org.json.JSONException error) {
                call.reject("Invalid session response", "server_error");
            } catch (Exception error) {
                call.reject("Session storage unavailable", "secure_storage");
            }
        });
    }

    private static final class SessionFailure extends Exception {
        final String code;

        SessionFailure(String code) {
            super(code);
            this.code = code;
        }
    }
}

package ru.wokker.one.pilot;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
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

    @PluginMethod
    public void login(PluginCall call) {
        submit(call, store -> {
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
                if (error.code.equals("invalid_session")) store.clear();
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
    public void logout(PluginCall call) {
        submit(call, store -> {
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
        String origin = BuildConfig.MOBILE_API_ORIGIN;
        if (origin.isEmpty()) throw new SessionFailure("mobile_unavailable");
        HttpsURLConnection connection = (HttpsURLConnection) URI.create(origin + PREFIX + path).toURL().openConnection();
        try {
            useStandCertificate(connection, origin);
            connection.setInstanceFollowRedirects(false);
            connection.setUseCaches(false);
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(7000);
            connection.setRequestProperty("Accept", "application/json");
            if (access != null) connection.setRequestProperty("Authorization", "Bearer " + access);
            if (body != null) {
                byte[] json = body.toString().getBytes(StandardCharsets.UTF_8);
                connection.setRequestMethod("POST");
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json");
                connection.setFixedLengthStreamingMode(json.length);
                try (OutputStream output = connection.getOutputStream()) {
                    output.write(json);
                }
            }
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
            try (InputStream input = connection.getInputStream(); ByteArrayOutputStream output = new ByteArrayOutputStream()) {
                int responseLimit = path.startsWith("/workspace/") ? 2 * 1024 * 1024 : 256 * 1024;
                byte[] block = new byte[4096];
                for (int count; (count = input.read(block)) != -1;) {
                    if (output.size() + count > responseLimit) throw new SessionFailure("server_error");
                    output.write(block, 0, count);
                }
                return new JSONObject(new String(output.toByteArray(), StandardCharsets.UTF_8));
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

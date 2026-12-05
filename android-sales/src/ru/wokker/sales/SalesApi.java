package ru.wokker.sales;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONObject;

/** Fixed-origin, authenticated read client. No password or response is written to disk. */
final class SalesApi {
    static final class Failure extends IOException {
        final int code;
        Failure(int code) { super("HTTP " + code); this.code = code; }
    }

    static JSONObject body(Object... args) throws Exception {
        JSONObject json = new JSONObject();
        for (int i = 0; i < args.length; i += 2)
            json.put((String) args[i], args[i + 1] == null ? JSONObject.NULL : args[i + 1]);
        return json;
    }

    enum Route {
        LOGIN("login"), LOGOUT("logout"), DASHBOARD("dashboard"), RESTAURANTS("restaurants"), RESTAURANT_TURNOVER("restaurant-turnover"), PLANS("plans"), RATING("rating");
        final String path;
        Route(String path) { this.path = path; }
    }

    static JSONObject post(Route route, String token, JSONObject input) throws Exception {
        if (route != Route.LOGIN && (token == null || token.isEmpty())) throw new Failure(401);
        HttpsURLConnection http = (HttpsURLConnection) new URL("https://wokkeruser.ru/api/sales/" + route.path).openConnection();
        try {
            http.setInstanceFollowRedirects(false);
            http.setUseCaches(false);
            http.setConnectTimeout(10000);
            http.setReadTimeout(18000);
            http.setRequestMethod("POST");
            http.setRequestProperty("Content-Type", "application/json");
            http.setRequestProperty("Accept", "application/json");
            if (token != null) http.setRequestProperty("Authorization", "Bearer " + token);
            byte[] out = input.toString().getBytes(StandardCharsets.UTF_8);
            http.setFixedLengthStreamingMode(out.length);
            http.setDoOutput(true);
            try (java.io.OutputStream dest = http.getOutputStream()) { dest.write(out); }
            int code = http.getResponseCode();
            if (code != 200) throw new Failure(code);
            try (InputStream stream = http.getInputStream(); ByteArrayOutputStream bytes = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[8192];
                for (int n; (n = stream.read(buffer)) != -1;) {
                    if (bytes.size() + n > 8 * 1024 * 1024) throw new IOException("Response too large");
                    bytes.write(buffer, 0, n);
                }
                JSONObject result = new JSONObject(bytes.toString("UTF-8"));
                if (!result.optBoolean("success")) throw new IOException("Sales request failed");
                return result;
            }
        } finally { http.disconnect(); }
    }
}


package org.telegram.messenger;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Handler;
import android.os.Looper;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class WolfGramAuth {

    private static final String API =
            "https://wolfgram-api.onrender.com";

    private static final String PREFS = "wolfgram_auth";

    private static final ExecutorService executor =
            Executors.newSingleThreadExecutor();

    private static final Handler main =
            new Handler(Looper.getMainLooper());

    public interface Callback {
        void onSuccess(JSONObject result);
        void onError(String message);
    }

    private WolfGramAuth() {}

    public static void requestCode(String phone, Callback callback) {
        request("/auth/request-code", phone, null, callback);
    }

    public static void verifyCode(
            String phone,
            String code,
            Callback callback
    ) {
        request("/auth/verify-code", phone, code, callback);
    }

    private static void request(
            String endpoint,
            String phone,
            String code,
            Callback callback
    ) {
        executor.execute(() -> {
            HttpURLConnection connection = null;

            try {
                JSONObject body = new JSONObject();
                body.put("phone", phone.trim());

                if (code != null) {
                    body.put("code", code.trim());
                }

                URL url = new URL(API + endpoint);

                connection = (HttpURLConnection) url.openConnection();
                connection.setRequestMethod("POST");
                connection.setConnectTimeout(15000);
                connection.setReadTimeout(15000);
                connection.setDoOutput(true);
                connection.setRequestProperty(
                        "Content-Type",
                        "application/json"
                );

                try (OutputStream output = connection.getOutputStream()) {
                    output.write(body.toString().getBytes(
                            StandardCharsets.UTF_8
                    ));
                }

                int status = connection.getResponseCode();

                InputStream stream = status >= 200 && status < 300
                        ? connection.getInputStream()
                        : connection.getErrorStream();

                StringBuilder response = new StringBuilder();

                try (BufferedReader reader = new BufferedReader(
                        new InputStreamReader(
                                stream,
                                StandardCharsets.UTF_8
                        )
                )) {
                    String line;
                    while ((line = reader.readLine()) != null) {
                        response.append(line);
                    }
                }

                JSONObject result =
                        new JSONObject(response.toString());

                if (status < 200 || status >= 300) {
                    String error = result.optString(
                            "detail",
                            "Ошибка авторизации"
                    );

                    main.post(() -> callback.onError(error));
                    return;
                }

                if (endpoint.equals("/auth/verify-code")) {
                    String token = result.optString(
                            "session_token",
                            ""
                    );

                    if (token.isEmpty()) {
                        main.post(() -> callback.onError(
                                "Сервер не выдал сессию"
                        ));
                        return;
                    }
                }

                main.post(() -> callback.onSuccess(result));

            } catch (Exception e) {
                main.post(() -> callback.onError(
                        "Не удалось подключиться к WolfGram"
                ));
            } finally {
                if (connection != null) {
                    connection.disconnect();
                }
            }
        });
    }

    public static void saveSession(
            Context context,
            String phone,
            String token
    ) {
        SharedPreferences preferences =
                context.getSharedPreferences(
                        PREFS,
                        Context.MODE_PRIVATE
                );

        preferences.edit()
                .putString("phone", phone)
                .putString("session_token", token)
                .apply();
    }

    public static String getSessionToken(Context context) {
        return context.getSharedPreferences(
                PREFS,
                Context.MODE_PRIVATE
        ).getString("session_token", null);
    }

    public static String getPhone(Context context) {
        return context.getSharedPreferences(
                PREFS,
                Context.MODE_PRIVATE
        ).getString("phone", null);
    }

    public static void logout(Context context) {
        context.getSharedPreferences(
                PREFS,
                Context.MODE_PRIVATE
        ).edit().clear().apply();
    }
}

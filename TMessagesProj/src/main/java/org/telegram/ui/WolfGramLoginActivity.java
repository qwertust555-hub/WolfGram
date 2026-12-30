
package org.telegram.ui;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.graphics.Color;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import org.json.JSONObject;
import org.telegram.messenger.WolfGramAuth;

public class WolfGramLoginActivity extends Activity {

    private EditText phoneInput;
    private EditText codeInput;
    private TextView status;
    private Button action;
    private boolean codeRequested = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        showLogin();
    }

    private void showLogin() {
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setGravity(Gravity.CENTER);
        root.setPadding(32, 32, 32, 32);
        root.setBackgroundColor(Color.rgb(18, 24, 34));

        TextView title = new TextView(this);
        title.setText("WolfGram");
        title.setTextColor(Color.WHITE);
        title.setTextSize(32);
        title.setGravity(Gravity.CENTER);
        root.addView(title);

        TextView subtitle = new TextView(this);
        subtitle.setText("Вход по номеру WolfGram");
        subtitle.setTextColor(Color.LTGRAY);
        subtitle.setGravity(Gravity.CENTER);
        root.addView(subtitle);

        phoneInput = new EditText(this);
        phoneInput.setSingleLine(true);
        phoneInput.setHint("+380... или +7...");
        phoneInput.setTextColor(Color.WHITE);
        phoneInput.setHintTextColor(Color.GRAY);
        root.addView(phoneInput);

        codeInput = new EditText(this);
        codeInput.setSingleLine(true);
        codeInput.setInputType(2);
        codeInput.setHint("Код из Telegram-бота");
        codeInput.setTextColor(Color.WHITE);
        codeInput.setHintTextColor(Color.GRAY);
        codeInput.setVisibility(View.GONE);
        root.addView(codeInput);

        status = new TextView(this);
        status.setTextColor(Color.LTGRAY);
        root.addView(status);

        action = new Button(this);
        action.setText("Получить код");
        root.addView(action);

        action.setOnClickListener(v -> onAction());

        setContentView(root);
    }

    private void onAction() {
        String phone = phoneInput.getText().toString().trim();

        if (phone.isEmpty()) {
            status.setText("Введи номер WolfGram");
            return;
        }

        action.setEnabled(false);

        if (!codeRequested) {
            status.setText("Отправляем код...");

            WolfGramAuth.requestCode(phone,
                    new WolfGramAuth.Callback() {
                @Override
                public void onSuccess(JSONObject result) {
                    codeRequested = true;
                    codeInput.setVisibility(View.VISIBLE);
                    action.setText("Войти");
                    status.setText("Код отправлен ботом WolfGram");
                    action.setEnabled(true);
                }

                @Override
                public void onError(String message) {
                    status.setText(message);
                    action.setEnabled(true);
                }
            });

        } else {
            String code = codeInput.getText().toString().trim();

            if (code.length() != 6) {
                status.setText("Введи шестизначный код");
                action.setEnabled(true);
                return;
            }

            status.setText("Проверяем код...");

            WolfGramAuth.verifyCode(phone, code,
                    new WolfGramAuth.Callback() {
                @Override
                public void onSuccess(JSONObject result) {
                    String token = result.optString(
                            "session_token", ""
                    );

                    WolfGramAuth.saveSession(
                            WolfGramLoginActivity.this,
                            phone,
                            token
                    );

                    status.setText("Вход выполнен!");
                    action.setText("Продолжить");
                    action.setEnabled(true);
                    action.setOnClickListener(v -> {
    startActivity(new Intent(WolfGramLoginActivity.this, LaunchActivity.class));
    finish();
});
                }

                @Override
                public void onError(String message) {
                    status.setText(message);
                    action.setEnabled(true);
                }
            });
        }
    }
}

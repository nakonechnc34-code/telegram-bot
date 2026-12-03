package ru.wokker.one.pilot;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

final class RefreshStore {
    private static final String ALIAS = "wokker_mobile_refresh_v1";
    private static final String ENTRY = "encrypted_refresh";
    private static final int IV_BYTES = 12;
    private final SharedPreferences preferences;

    RefreshStore(Context context) {
        preferences = context.getSharedPreferences("wokker_mobile_session", Context.MODE_PRIVATE);
    }

    private KeyStore keyStore() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        return store;
    }

    private SecretKey key(boolean create) throws Exception {
        KeyStore store = keyStore();
        SecretKey existing = (SecretKey) store.getKey(ALIAS, null);
        if (existing != null || !create) return existing;
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
        generator.init(new KeyGenParameterSpec.Builder(ALIAS,
            KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
            .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256)
            .build());
        return generator.generateKey();
    }

    String read() throws Exception {
        String encoded = preferences.getString(ENTRY, null);
        if (encoded == null) return null;
        SecretKey key = key(false);
        byte[] cipherText = Base64.decode(encoded, Base64.NO_WRAP);
        if (key == null || cipherText.length <= IV_BYTES) throw new IllegalStateException("Refresh unavailable");
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, cipherText, 0, IV_BYTES));
        return new String(cipher.doFinal(cipherText, IV_BYTES, cipherText.length - IV_BYTES), StandardCharsets.UTF_8);
    }

    void save(String value) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, key(true));
        byte[] iv = cipher.getIV();
        if (iv.length != IV_BYTES) throw new IllegalStateException("Unexpected IV size");
        byte[] encrypted = cipher.doFinal(value.getBytes(StandardCharsets.UTF_8));
        byte[] combined = Arrays.copyOf(iv, iv.length + encrypted.length);
        System.arraycopy(encrypted, 0, combined, iv.length, encrypted.length);
        if (!preferences.edit().putString(ENTRY, Base64.encodeToString(combined, Base64.NO_WRAP)).commit()) {
            throw new IllegalStateException("Refresh unavailable");
        }
    }

    void clear() throws Exception {
        // Deleting the key also invalidates any residual ciphertext on disk.
        try {
            keyStore().deleteEntry(ALIAS);
        } finally {
            if (!preferences.edit().clear().commit()) throw new IllegalStateException("Refresh unavailable");
        }
    }
}

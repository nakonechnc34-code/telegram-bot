package ru.wokker.sales;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Store only the revocable Sales token. Key material never leaves Android Keystore. */
final class SessionVault {
    private static final String ALIAS="ru.wokker.sales.token.aes.v1", VALUE="session";
    private final SharedPreferences preferences;
    SessionVault(Context c){preferences=c.getSharedPreferences("wokker_sales_vault_v1",Context.MODE_PRIVATE);}
    private SecretKey key(boolean create)throws Exception {
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");store.load(null);
        java.security.Key existing=store.getKey(ALIAS,null);
        if(existing instanceof SecretKey)return (SecretKey) existing;
        if(!create)return null;
        KeyGenerator kg=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");
        kg.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
            .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
            .setKeySize(256).setRandomizedEncryptionRequired(true).build());
        return kg.generateKey();
    }
    boolean has(){return preferences.contains(VALUE);}
    synchronized String read(){
        String record=preferences.getString(VALUE,"");
        if(record.isEmpty())return null;
        try{
            String[] parts=record.split("\\.",2);
            SecretKey secret=key(false);if(parts.length!=2||secret==null)throw new IllegalStateException();
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE,secret,new GCMParameterSpec(128,Base64.decode(parts[0],Base64.NO_WRAP)));
            String token=new String(cipher.doFinal(Base64.decode(parts[1],Base64.NO_WRAP)),StandardCharsets.UTF_8);
            if(!token.matches("[A-Za-z0-9_-]{20,128}"))throw new IllegalArgumentException();
            return token;
        }catch(Exception e){clear();return null;}
    }
    synchronized boolean save(String token){
        if(!token.matches("[A-Za-z0-9_-]{20,128}"))return false;
        try{
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE,key(true));
            String v=Base64.encodeToString(cipher.getIV(),Base64.NO_WRAP)+"."+Base64.encodeToString(cipher.doFinal(token.getBytes(StandardCharsets.UTF_8)),Base64.NO_WRAP);
            return preferences.edit().putString(VALUE,v).commit();
        }catch(Exception e){clear();return false;}
    }
    synchronized void clear(){preferences.edit().remove(VALUE).commit();}
}

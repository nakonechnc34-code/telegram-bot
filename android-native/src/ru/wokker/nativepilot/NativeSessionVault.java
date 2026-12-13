package ru.wokker.nativepilot;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Keystore-protected, private/no-backup, and never mirrored in Activity state or preferences. */
final class NativeSessionVault {
    private static final String PROVIDER="AndroidKeyStore", KEY_ALIAS="ru.wokker.nativepilot.session.aes.v1";
    private static final byte VERSION=1;
    private static final byte[] AAD="ru.wokker.nativepilot:native-session:v1".getBytes(StandardCharsets.US_ASCII);
    private static final int IV_BYTES=12, TAG_BYTES=16;
    private static final int FILE_BYTES=1+IV_BYTES+NativeSessionTicket.RECORD_BYTES+TAG_BYTES;
    private static final Object LOCK=new Object(), KEYS=new Object();
    private static long generation;
    private final AtomicFile file;

    NativeSessionVault(Context context){
        File privateDirectory=context.getNoBackupFilesDir();
        if(privateDirectory==null)throw new IllegalStateException("Private storage unavailable");
        file=new AtomicFile(new File(privateDirectory,"native-session-v1.bin"));
    }
    static long generation(){synchronized(LOCK){return generation;}}
    private static KeyStore keyStore()throws Exception{
        KeyStore keys=KeyStore.getInstance(PROVIDER);keys.load(null);return keys;
    }
    private static SecretKey key(boolean create)throws Exception{
        synchronized(KEYS){
            KeyStore keys=keyStore();
            java.security.Key current=keys.getKey(KEY_ALIAS,null);
            if(current instanceof SecretKey)return (SecretKey)current;
            if(!create)throw new IllegalStateException("Missing native session key");
            KeyGenerator generator=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,PROVIDER);
            generator.init(new KeyGenParameterSpec.Builder(KEY_ALIAS,
                KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256).setRandomizedEncryptionRequired(true).build());
            return generator.generateKey();
        }
    }
    void clear(){
        synchronized(LOCK){invalidate();}
    }
    void clearIf(long expected){
        synchronized(LOCK){if(generation==expected)invalidate();}
    }
    private void invalidate(){
        ++generation;
        file.delete();
        try{synchronized(KEYS){keyStore().deleteEntry(KEY_ALIAS);}}catch(Exception ignored){}
    }
    NativeSessionTicket load(long expected){
        byte[] sealed=new byte[FILE_BYTES], raw=null;
        try{
            synchronized(LOCK){
                if(expected!=generation)return null;
                try(FileInputStream in=file.openRead()){
                    int count=0;
                    while(count<sealed.length){
                        int n=in.read(sealed,count,sealed.length-count);
                        if(n<=0)break;
                        count+=n;
                    }
                    if(count!=sealed.length||in.read()!=-1||sealed[0]!=VERSION)throw new IllegalArgumentException();
                }
            }
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE,key(false),new GCMParameterSpec(TAG_BYTES*8,sealed,1,IV_BYTES));
            cipher.updateAAD(AAD);
            raw=cipher.doFinal(sealed,1+IV_BYTES,sealed.length-1-IV_BYTES);
            NativeSessionTicket restored=NativeSessionTicket.decode(raw);
            synchronized(LOCK){return generation==expected?restored:null;}
        }catch(java.io.FileNotFoundException missing){return null;}
        catch(Exception malformed){clearIf(expected);return null;}
        finally{Arrays.fill(sealed,(byte)0);if(raw!=null)Arrays.fill(raw,(byte)0);}
    }
    boolean save(NativeSessionTicket ticket,long expected){
        byte[] raw=ticket.encode(), sealed=null;
        try{
            if(expected!=generation())return false;
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE,key(true));cipher.updateAAD(AAD);
            byte[] iv=cipher.getIV();
            if(iv==null||iv.length!=IV_BYTES)return false;
            sealed=cipher.doFinal(raw);
            if(sealed.length!=FILE_BYTES-1-IV_BYTES)return false;
            synchronized(LOCK){
                if(expected!=generation)return false;
                FileOutputStream out=file.startWrite();
                try{out.write(VERSION);out.write(iv);out.write(sealed);file.finishWrite(out);}
                catch(Exception e){file.failWrite(out);return false;}
                return file.getBaseFile().isFile();
            }
        }catch(Exception unavailable){return false;}
        finally{Arrays.fill(raw,(byte)0);if(sealed!=null)Arrays.fill(sealed,(byte)0);}
    }
}

package ru.wokker.nativepilot;

import java.nio.charset.StandardCharsets;
import java.nio.ByteBuffer;

/** A native bearer plus the lifetime returned by the existing login contract. */
final class NativeSessionTicket {
    static final int MAX_TTL_SECONDS=43_200;
    static final int TOKEN_BYTES=58; // wn1. + ten-digit issuance + '.' + 43 URL-safe characters
    static final int RECORD_BYTES=4+TOKEN_BYTES;
    final String token;
    final int ttl;
    private final long issueSeconds;

    NativeSessionTicket(String token,int ttl){
        if(!NativeHttp.validToken(token)||ttl<=0||ttl>MAX_TTL_SECONDS)throw new IllegalArgumentException("Invalid native session");
        this.token=token;this.ttl=ttl;this.issueSeconds=Long.parseLong(token.substring(4,14));
    }
    long remainingMillis(long now){
        long issue=issueSeconds*1000L;
        if(now<issue-120_000L||now>=issue+1000L*ttl)return 0;
        return Math.min(1000L*ttl,issue+1000L*ttl-now);
    }
    byte[] encode(){
        return ByteBuffer.allocate(RECORD_BYTES).putInt(ttl).put(token.getBytes(StandardCharsets.US_ASCII)).array();
    }
    static NativeSessionTicket decode(byte[] record){
        if(record.length!=RECORD_BYTES)throw new IllegalArgumentException("Invalid native session record");
        return new NativeSessionTicket(new String(record,4,TOKEN_BYTES,StandardCharsets.US_ASCII),ByteBuffer.wrap(record).getInt());
    }
}

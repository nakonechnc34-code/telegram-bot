package ru.wokker.nativepilot;

import java.util.Arrays;

final class NativeSessionTicketTest {
    private static void ensure(boolean ok){if(!ok)throw new AssertionError();}
    private static void reject(Runnable test){
        try{test.run();}catch(IllegalArgumentException expected){return;}
        throw new AssertionError("Invalid native session accepted");
    }
    public static void main(String[] args){
        long issue=1780000000000L;
        String token="wn1.1780000000."+new String(new char[43]).replace('\0','A');
        NativeSessionTicket original=new NativeSessionTicket(token,30);
        byte[] record=original.encode();
        NativeSessionTicket read=NativeSessionTicket.decode(record);
        ensure(read.token.equals(token)&&read.ttl==30&&record.length==NativeSessionTicket.RECORD_BYTES);
        ensure(read.remainingMillis(issue)==30_000);
        ensure(read.remainingMillis(issue+29_999)==1);
        ensure(read.remainingMillis(issue+30_000)==0);
        ensure(read.remainingMillis(issue-20_000)==30_000);
        ensure(read.remainingMillis(issue-120_001)==0);
        reject(()->new NativeSessionTicket(token,0));
        reject(()->new NativeSessionTicket(token,43_201));
        reject(()->new NativeSessionTicket("web-cookie",30));
        reject(()->NativeSessionTicket.decode(Arrays.copyOf(record,record.length-1)));
        System.out.println("PASS: native ticket bounded serialization, strict namespace, expiry and no TTL extension");
    }
}

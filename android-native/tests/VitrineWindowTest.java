package ru.wokker.nativepilot;
import java.time.Instant;

public final class VitrineWindowTest {
    private static void check(boolean value){if(!value)throw new AssertionError();}
    public static void main(String[] args){
        long start=Instant.parse("2026-12-19T21:00:00Z").toEpochMilli();
        check(start==VitrineWindow.START);
        long[] range=VitrineWindow.parse(start,start-1000,start+59000,300,400);
        check(!VitrineWindow.visible(1399,range[0],range[1],true,true,true));
        check(VitrineWindow.visible(1400,range[0],range[1],true,true,true));
        check(!VitrineWindow.visible(1400,range[0],range[1],false,true,true));
        check(!VitrineWindow.visible(1400,range[0],range[1],true,false,true));
        check(!VitrineWindow.visible(1400,range[0],range[1],true,true,false));
        check(!VitrineWindow.visible(range[1],range[0],range[1],true,true,true));
        check(VitrineWindow.parse(start,start-1000,start+59000,300,8000)==null);
        check(!VitrineWindow.gifts(320,1.5f,false));
        check(!VitrineWindow.gifts(390,1.5f,false));
        check(!VitrineWindow.gifts(390,1f,true));
        check(VitrineWindow.gifts(390,1f,false));
        System.out.println("PASS: native Vitrine Moscow activation, lease expiry, compact / font / IME and fail closed");
    }
}

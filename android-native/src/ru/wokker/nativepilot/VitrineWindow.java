package ru.wokker.nativepilot;

/** Cross-platform UTC boundary validated against a short, monotonic server lease. */
final class VitrineWindow {
    static final long START=1797714000000L, LEASE=60_000L;
    static long[] parse(long start,long source,long until,long sent,long delivered) {
        if(start!=START||source<1||until<=source||until-source>LEASE||sent<0
                ||delivered<sent||delivered-sent>5000||START-source>=LEASE)return null;
        long begin=delivered+Math.max(0,START-source), stop=sent+until-source;
        return begin<stop?new long[]{begin,stop}:null;
    }
    static boolean visible(long now,long start,long stop,boolean foreground,boolean online,boolean artReady){
        return foreground&&online&&artReady&&now>=start&&now<stop;
    }
    static boolean gifts(int width,float font,boolean keyboard){return width>=360&&font<1.3f&&!keyboard;}
}

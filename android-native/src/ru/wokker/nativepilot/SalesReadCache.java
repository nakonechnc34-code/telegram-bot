package ru.wokker.nativepilot;

import java.util.LinkedHashMap;

/** Main-thread-only, bounded memory cache. No credentials or report data leave memory. */
final class SalesReadCache<V> {
    static final class Entry<V> {
        final V value;
        final long at;
        Entry(V value,long at){this.value=value;this.at=at;}
    }
    private final int limit;
    private final long ttl;
    private final LinkedHashMap<String,Entry<V>> entries=new LinkedHashMap<>(8,.75f,true);
    SalesReadCache(int limit,long ttl){
        if(limit<1||ttl<1)throw new IllegalArgumentException("Invalid cache bounds");
        this.limit=limit;this.ttl=ttl;
    }
    static String key(String route,String date,String request){return route+':'+date+':'+request;}
    Entry<V> get(String key,long now){
        Entry<V> entry=entries.get(key);
        if(entry!=null&&(now<entry.at||now-entry.at>=ttl)){entries.remove(key);return null;}
        return entry;
    }
    void put(String key,V value,long now){
        entries.put(key,new Entry<>(value,now));
        if(entries.size()>limit)entries.remove(entries.keySet().iterator().next());
    }
    void clear(){entries.clear();}
}

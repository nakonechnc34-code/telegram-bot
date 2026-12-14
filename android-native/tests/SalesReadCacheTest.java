package ru.wokker.nativepilot;

final class SalesReadCacheTest {
    private static void ensure(boolean test){if(!test)throw new AssertionError();}
    public static void main(String[] args){
        SalesReadCache<String> cache=new SalesReadCache<>(2,30_000);
        String day="2026-12-13",route="PLANS";
        String all=SalesReadCache.key(route,day,"{\"channel\":\"all\"}");
        String points=SalesReadCache.key(route,day,"{\"channel\":\"all\",\"restaurant_keys\":[\"a\"]}");
        String hall=SalesReadCache.key(route,day,"{\"channel\":\"hall\"}");
        cache.put(all,"all",100);
        ensure("all".equals(cache.get(all,101).value));
        ensure(cache.get(points,101)==null);
        ensure(cache.get(hall,101)==null);
        ensure(cache.get(SalesReadCache.key(route,"2026-12-14","{\"channel\":\"all\"}"),101)==null);
        cache.put(points,"points",102);
        ensure(cache.get(all,103)!=null); // make all the most recently accessed
        cache.put(hall,"hall",104);
        ensure(cache.get(points,105)==null&&cache.get(all,105)!=null&&cache.get(hall,105)!=null);
        ensure(cache.get(all,30_100)==null);
        cache.clear();
        ensure(cache.get(hall,106)==null);
        System.out.println("PASS: exact Sales request key, Moscow-day separation, TTL, capacity, scope clear");
    }
}

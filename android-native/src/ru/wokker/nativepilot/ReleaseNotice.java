package ru.wokker.nativepilot;

/** In-memory, single-UI-thread state. Only verified latest responses enter here. */
final class ReleaseNotice {
    static final long INTERVAL = 300_000L;
    private long serial, pending, lastCheck = -INTERVAL, confirmedAt = -INTERVAL;
    private int version;
    long begin(long now) {
        if(pending!=0||now-lastCheck<INTERVAL)return 0;
        lastCheck=now;
        return pending=++serial;
    }
    boolean complete(long request,int confirmed,long now) {
        if(request==0||request!=pending)return false;
        pending=0;
        boolean changed=version!=confirmed || (confirmed>0&&!visible(now));
        version=confirmed; confirmedAt=now;
        return changed;
    }
    boolean visible(long now) {
        // A still-running recheck does not extend an old banner past its freshness deadline.
        return version>0 && now-confirmedAt<INTERVAL;
    }
    void clear() {
        pending=0; lastCheck=-INTERVAL; confirmedAt=-INTERVAL; version=0;
    }
}

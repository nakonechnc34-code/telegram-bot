package ru.wokker.nativepilot;

import android.app.Activity;
import android.content.Context;
import java.util.concurrent.atomic.AtomicBoolean;

/** Optional provider ABI. The ordinary native builds contain no Firebase library. */
final class ReleasePush {
    interface Transport {
        boolean available();
        boolean subscribed();
        void optIn(String session, java.util.function.Consumer<Boolean> result);
        void optOut(String session);
        void refresh(String session);
    }
    private static final AtomicBoolean ARRIVAL=new AtomicBoolean();
    private static final AtomicBoolean WORK_ARRIVAL=new AtomicBoolean();
    private ReleasePush(){}
    static void verifiedWorkTap(){ WORK_ARRIVAL.set(true); }
    static boolean consumeWorkTap(){ return WORK_ARRIVAL.getAndSet(false); }
    static void verifiedTap(){ ARRIVAL.set(true); }
    static boolean pendingTap(){ return ARRIVAL.get()||WORK_ARRIVAL.get(); }
    static boolean consumeTap(){ return ARRIVAL.getAndSet(false); }
    static Transport optional(Activity host){
        try {
            return (Transport)Class.forName("ru.wokker.nativepilot.FcmTransport")
                .getConstructor(Context.class).newInstance(host.getApplicationContext());
        }catch(ReflectiveOperationException|LinkageError absent){return null;}
    }
}

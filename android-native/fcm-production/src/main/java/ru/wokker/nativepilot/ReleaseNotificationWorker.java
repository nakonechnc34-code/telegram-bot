package ru.wokker.nativepilot;

import android.content.Context;
import androidx.work.Worker;
import androidx.work.WorkerParameters;

public final class ReleaseNotificationWorker extends Worker {
    public ReleaseNotificationWorker(Context host,WorkerParameters params){ super(host,params); }
    @Override public Result doWork(){
        Context host=getApplicationContext();
        FcmTransport transport=new FcmTransport(host);
        if(!transport.subscribed()||!transport.notificationAllowed())return Result.success();
        NativeSessionTicket ticket=transport.session();
        if(ticket==null)return Result.success();
        try{
            if(!new org.json.JSONObject(new NativeHttp().request(NativeHttp.Route.PUSH_STATUS,ticket.token,null))
                .optBoolean("ok",false))return Result.success();
            int confirmed=DirectUpdate.verifiedNewer(host,ticket.token);
            if(confirmed==0)return Result.success();
            transport.displayConfirmed(ticket.token,confirmed,()->ReleaseNotificationCard.show(host,ReleaseNotificationActivity.class));
        }catch(Exception staleOrUnavailable){/* No unsigned, revoked or ambiguous update is advertised. */}
        return Result.success();
    }
}

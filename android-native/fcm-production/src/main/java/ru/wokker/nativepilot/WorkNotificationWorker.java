package ru.wokker.nativepilot;

import android.content.Context;
import androidx.work.Worker;
import androidx.work.WorkerParameters;
import org.json.JSONObject;

/** The transport message conveys no event identity, target, or URL. */
public final class WorkNotificationWorker extends Worker {
    public WorkNotificationWorker(Context host,WorkerParameters params){ super(host,params); }
    @Override public Result doWork(){
        Context host=getApplicationContext();
        FcmTransport transport=new FcmTransport(host);
        if(!transport.subscribed()||!transport.notificationAllowed())return Result.success();
        NativeSessionTicket ticket=transport.session();
        if(ticket==null)return Result.success();
        try{
            JSONObject envelope=new JSONObject(new NativeHttp().request(NativeHttp.Route.WORK_NOTICE,ticket.token,null));
            JSONObject notice=envelope.optJSONObject("notice");
            if(notice!=null)transport.displayWork(ticket.token,notice.optString("notice"),()->
                ReleaseNotificationCard.showWork(host,WorkNotificationActivity.class,notice.optString("notice")));
        }catch(Exception unavailable){/* No unverified event reaches the lock screen. */}
        return Result.success();
    }
}

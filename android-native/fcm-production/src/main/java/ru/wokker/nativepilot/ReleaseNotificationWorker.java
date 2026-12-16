package ru.wokker.nativepilot;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Context;
import android.content.Intent;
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
            transport.displayConfirmed(ticket.token,confirmed,()->{
                NotificationManager manager=host.getSystemService(NotificationManager.class);
                if(manager==null)return;
                manager.createNotificationChannel(new NotificationChannel(FcmTransport.CHANNEL,
                    "Обновления Wokker",NotificationManager.IMPORTANCE_DEFAULT));
                PendingIntent open=PendingIntent.getActivity(host,FcmTransport.NOTICE,
                    new Intent(host,ReleaseNotificationActivity.class),PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
                Notification notice=new Notification.Builder(host,FcmTransport.CHANNEL)
                    .setSmallIcon(R.drawable.ws_download).setContentTitle("Wokker")
                    .setContentText("Доступна новая версия").setVisibility(Notification.VISIBILITY_PRIVATE)
                    .setContentIntent(open).setAutoCancel(true).build();
                manager.notify(FcmTransport.NOTICE,notice);
            });
        }catch(Exception staleOrUnavailable){/* No unsigned, revoked or ambiguous update is advertised. */}
        return Result.success();
    }
}

package ru.wokker.nativepilot;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;

/** No payload or deep-link argument; only an app-owned non-exported destination. */
final class ReleaseNotificationCard {
    static final int NOTICE=10719, WORK_NOTICE=10720;
    static final String CHANNEL="wokker_releases", WORK_ID="wokker_authorized_notice";
    private ReleaseNotificationCard(){}
    static void show(Context host,Class<? extends Activity> tap){
        build(host,new Intent(host,tap),NOTICE,CHANNEL,"Обновления Wokker","Доступна новая версия");
    }
    static void showWork(Context host,Class<? extends Activity> tap,String opaqueId){
        if(opaqueId==null||!opaqueId.matches("[1-9][0-9]{0,18}"))return;
        build(host,new Intent(host,tap).putExtra(WORK_ID,opaqueId),WORK_NOTICE,"wokker_work",
            "Рабочие уведомления Wokker","Есть рабочее уведомление");
    }
    private static void build(Context host,Intent tap,int id,String channel,String group,String message){
        NotificationManager manager=host.getSystemService(NotificationManager.class);
        if(manager==null||!manager.areNotificationsEnabled())return;
        manager.createNotificationChannel(new NotificationChannel(channel,
            group,NotificationManager.IMPORTANCE_DEFAULT));
        PendingIntent open=PendingIntent.getActivity(host,id,tap,
            PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        Notification notice=new Notification.Builder(host,channel)
            .setSmallIcon(R.drawable.ws_download).setContentTitle("Wokker")
            .setContentText(message).setVisibility(Notification.VISIBILITY_PRIVATE)
            .setContentIntent(open).setAutoCancel(true).build();
        manager.notify(id,notice);
    }
}

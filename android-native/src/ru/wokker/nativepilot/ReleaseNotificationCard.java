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
    static final int NOTICE=10719;
    static final String CHANNEL="wokker_releases";
    private ReleaseNotificationCard(){}
    static void show(Context host,Class<? extends Activity> tap){
        NotificationManager manager=host.getSystemService(NotificationManager.class);
        if(manager==null||!manager.areNotificationsEnabled())return;
        manager.createNotificationChannel(new NotificationChannel(CHANNEL,
            "Обновления Wokker",NotificationManager.IMPORTANCE_DEFAULT));
        PendingIntent open=PendingIntent.getActivity(host,NOTICE,new Intent(host,tap),
            PendingIntent.FLAG_IMMUTABLE|PendingIntent.FLAG_UPDATE_CURRENT);
        Notification notice=new Notification.Builder(host,CHANNEL)
            .setSmallIcon(R.drawable.ws_download).setContentTitle("Wokker")
            .setContentText("Доступна новая версия").setVisibility(Notification.VISIBILITY_PRIVATE)
            .setContentIntent(open).setAutoCancel(true).build();
        manager.notify(NOTICE,notice);
    }
}

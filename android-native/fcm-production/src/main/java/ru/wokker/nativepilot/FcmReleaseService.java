package ru.wokker.nativepilot;

import androidx.work.*;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;

public final class FcmReleaseService extends FirebaseMessagingService {
    @Override public void onMessageReceived(RemoteMessage message){
        FcmTransport transport=new FcmTransport(this);
        boolean work=ReleaseHint.acceptsWork(message.getData());
        if(message.getNotification()!=null||(!work&&!ReleaseHint.accepts(message.getData()))||
            !transport.subscribed()||!transport.notificationAllowed())return;
        OneTimeWorkRequest work=new OneTimeWorkRequest.Builder(work?WorkNotificationWorker.class:ReleaseNotificationWorker.class)
            .setConstraints(new Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST).build();
        WorkManager.getInstance(this).enqueueUniqueWork(work?"wokker-work-confirm":"wokker-release-confirm",ExistingWorkPolicy.KEEP,work);
    }
    @Override public void onNewToken(String token){
        FcmTransport provider=new FcmTransport(this);
        NativeSessionTicket ticket=provider.session();
        if(ticket!=null&&provider.subscribed())provider.refresh(ticket.token);
    }
}

package ru.wokker.nativepilot;

import androidx.work.*;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;

public final class FcmReleaseService extends FirebaseMessagingService {
    @Override public void onMessageReceived(RemoteMessage message){
        FcmTransport transport=new FcmTransport(this);
        boolean workHint=ReleaseHint.acceptsWork(message.getData());
        if(message.getNotification()!=null||(!workHint&&!ReleaseHint.accepts(message.getData()))||
            !transport.subscribed()||!transport.notificationAllowed())return;
        OneTimeWorkRequest request=new OneTimeWorkRequest.Builder(workHint?WorkNotificationWorker.class:ReleaseNotificationWorker.class)
            .setConstraints(new Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST).build();
        WorkManager.getInstance(this).enqueueUniqueWork(workHint?"wokker-work-confirm":"wokker-release-confirm",ExistingWorkPolicy.KEEP,request);
    }
    @Override public void onNewToken(String token){
        FcmTransport provider=new FcmTransport(this);
        NativeSessionTicket ticket=provider.session();
        if(ticket!=null&&provider.subscribed())provider.refresh(ticket.token);
    }
}

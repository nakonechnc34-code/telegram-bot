package ru.wokker.nativepilot;

import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;

/** Compile-time transport adapter only, never posts a notification without a verified consumer. */
public final class FcmReleaseHintService extends FirebaseMessagingService {
    @Override public void onMessageReceived(RemoteMessage message) {
        if (message.getNotification()==null && ReleaseHint.accepts(message.getData()))
            FcmBuildProbe.receiveHint();
    }
}

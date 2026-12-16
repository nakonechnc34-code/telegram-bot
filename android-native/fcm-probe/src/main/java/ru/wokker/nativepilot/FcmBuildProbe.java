package ru.wokker.nativepilot;

import android.content.Context;
import com.google.firebase.FirebaseApp;
import com.google.firebase.FirebaseOptions;

final class FcmBuildProbe {
    private static volatile Runnable verifiedConsumer;
    private FcmBuildProbe() {}

    // No production caller. An authorized client may supply public Firebase client identifiers
    // only after explicit user opt-in and Google Play services/permission checks.
    static FirebaseApp initialize(Context context, String applicationId, String projectId,
            String senderId, String publicApiKey) {
        return FirebaseApp.initializeApp(context.getApplicationContext(), new FirebaseOptions.Builder()
            .setApplicationId(applicationId).setProjectId(projectId)
            .setGcmSenderId(senderId).setApiKey(publicApiKey).build());
    }

    // Consumer may only trigger fresh authenticated revalidation. There is deliberately no
    // release updater route, server registration, or token emission reachable in this probe.
    static void setVerifiedConsumer(Runnable consumer) { verifiedConsumer=consumer; }
    static void receiveHint() {
        Runnable consumer=verifiedConsumer;
        if(consumer!=null)consumer.run();
    }
}

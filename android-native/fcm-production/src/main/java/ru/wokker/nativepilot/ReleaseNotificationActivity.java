package ru.wokker.nativepilot;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;

/** Only an app-created immutable PendingIntent can reach this non-exported entry. */
public final class ReleaseNotificationActivity extends Activity {
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        if(new FcmTransport(this).subscribed()) {
            ReleasePush.verifiedTap();
            startActivity(new Intent(this,MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP|Intent.FLAG_ACTIVITY_SINGLE_TOP));
        }
        finish();
    }
}

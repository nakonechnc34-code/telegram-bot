package ru.wokker.nativepilot;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;

public final class WorkNotificationActivity extends Activity {
    @Override public void onCreate(Bundle state){
        super.onCreate(state);
        if(new FcmTransport(this).subscribed()){
            ReleasePush.verifiedWorkTap(getIntent().getStringExtra(ReleaseNotificationCard.WORK_ID));
            startActivity(new Intent(this,MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP|Intent.FLAG_ACTIVITY_SINGLE_TOP));
        }
        finish();
    }
}

package ru.wokker.nativepilot;
public final class FcmApplication extends android.app.Application {
    @Override public void onCreate(){
        super.onCreate();
        FcmTransport provider=new FcmTransport(this);
        if(provider.subscribed()&&provider.notificationAllowed()&&provider.session()!=null)provider.initialize();
    }
}

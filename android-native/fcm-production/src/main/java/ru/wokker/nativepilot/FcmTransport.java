package ru.wokker.nativepilot;

import android.app.NotificationManager;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import com.google.android.gms.common.ConnectionResult;
import com.google.android.gms.common.GoogleApiAvailabilityLight;
import com.google.firebase.FirebaseApp;
import com.google.firebase.FirebaseOptions;
import com.google.firebase.messaging.FirebaseMessaging;
import org.json.JSONObject;
import java.io.InputStream;
import java.util.Objects;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;
import java.util.function.Consumer;

public final class FcmTransport implements ReleasePush.Transport {
    private static final ExecutorService IO=Executors.newSingleThreadExecutor();
    private static final AtomicLong GENERATION=new AtomicLong();
    private static final AtomicBoolean REGISTERING=new AtomicBoolean();
    private static final Object STATE=new Object();
    static final int NOTICE=ReleaseNotificationCard.NOTICE;
    static final String CHANNEL=ReleaseNotificationCard.CHANNEL;
    private final Context host;
    private final SharedPreferences state;

    public FcmTransport(Context context){
        host=context.getApplicationContext();
        state=host.getSharedPreferences("wokker_release_consent",Context.MODE_PRIVATE);
    }
    private JSONObject options() throws Exception {
        try(InputStream input=host.getAssets().open("wokker-firebase.json")){
            byte[] data=new byte[1024];
            int len=0,n;
            while((n=input.read(data,len,data.length-len))>0)len+=n;
            if(len==0||len==data.length)throw new IllegalArgumentException();
            return new JSONObject(new String(data,0,len,java.nio.charset.StandardCharsets.UTF_8));
        }
    }
    @Override public boolean available(){
        try{
            if(DirectUpdate.origin(host).isEmpty()||GoogleApiAvailabilityLight.getInstance()
                .isGooglePlayServicesAvailable(host)!=ConnectionResult.SUCCESS)return false;
            options();return true;
        }catch(Exception|LinkageError unavailable){return false;}
    }
    @Override public boolean subscribed(){ return state.getBoolean("consent",false); }
    boolean notificationAllowed(){
        NotificationManager manager=host.getSystemService(NotificationManager.class);
        if(manager==null||!manager.areNotificationsEnabled())return false;
        if(Build.VERSION.SDK_INT>=33&&host.checkSelfPermission("android.permission.POST_NOTIFICATIONS")
            !=PackageManager.PERMISSION_GRANTED)return false;
        android.app.NotificationChannel channel=manager.getNotificationChannel(CHANNEL);
        return channel==null||channel.getImportance()!=NotificationManager.IMPORTANCE_NONE;
    }
    boolean initialize(){
        synchronized(STATE){
            try{
                if(!available())return false;
                for(FirebaseApp app:FirebaseApp.getApps(host))if(FirebaseApp.DEFAULT_APP_NAME.equals(app.getName()))
                    return true;
                JSONObject opt=options();
                return FirebaseApp.initializeApp(host,new FirebaseOptions.Builder()
                    .setApplicationId(opt.getString("appId")).setProjectId(opt.getString("projectId"))
                    .setGcmSenderId(opt.getString("senderId")).setApiKey(opt.getString("publicApiKey"))
                    .build())!=null;
            }catch(Exception|LinkageError unavailable){return false;}
        }
    }
    NativeSessionTicket session(){
        try {
            NativeSessionTicket ticket=new NativeSessionVault(host).load(NativeSessionVault.generation());
            return ticket!=null&&ticket.remainingMillis(System.currentTimeMillis())>0?ticket:null;
        }catch(Exception invalid){return null;}
    }
    boolean current(String bearer){
        NativeSessionTicket ticket=session();
        return ticket!=null&&Objects.equals(ticket.token,bearer);
    }
    @Override public void optIn(String session,Consumer<Boolean> result){register(session,true,result);}
    @Override public void refresh(String session){
        if(!subscribed())return;
        if(!notificationAllowed()){optOut(session);return;}
        register(session,false,ignored->{});
    }
    private void register(String bearer,boolean consent,Consumer<Boolean> result){
        if(!notificationAllowed()||!current(bearer)||(!consent&&!subscribed())||!initialize()||
            !REGISTERING.compareAndSet(false,true)){result.accept(false);return;}
        long generation=GENERATION.get();
        try{FirebaseMessaging.getInstance().getToken().addOnCompleteListener(task->{
            if(!task.isSuccessful()){REGISTERING.set(false);result.accept(false);return;}
            IO.execute(()->{
                boolean ok=false;
                try{
                    if(GENERATION.get()!=generation||!current(bearer)||!notificationAllowed())return;
                    JSONObject body=new JSONObject().put("token",task.getResult())
                        .put("versionCode",installed()).put("workConsent",true);
                    if(installed()>18)body.put("pointCapability","personal_schedule_point_v7");
                    ok=new JSONObject(new NativeHttp().request(NativeHttp.Route.PUSH_REGISTER,bearer,body.toString()))
                        .optBoolean("ok",false);
                    synchronized(STATE){
                        if(ok&&GENERATION.get()==generation&&current(bearer)&&notificationAllowed())
                            state.edit().putBoolean("consent",true).apply();
                        else ok=false;
                    }
                }catch(Exception unavailable){
                    // The fallback remains active; never log a device token or session.
                }finally{REGISTERING.set(false);result.accept(ok);}
            });
        });}catch(RuntimeException unavailable){REGISTERING.set(false);result.accept(false);}
    }
    int installed() throws Exception {
        android.content.pm.PackageInfo info=host.getPackageManager().getPackageInfo(host.getPackageName(),0);
        return Build.VERSION.SDK_INT>=28?(int)info.getLongVersionCode():info.versionCode;
    }
    @Override public void optOut(String bearer){
        synchronized(STATE){
            GENERATION.incrementAndGet();
            state.edit().remove("consent").remove("lastVersion").remove("workNotice").apply();
        }
        NotificationManager manager=host.getSystemService(NotificationManager.class);
        if(manager!=null){manager.cancel(NOTICE);manager.cancel(ReleaseNotificationCard.WORK_NOTICE);}
        IO.execute(()->{
            if(NativeHttp.validToken(bearer)){
                try{new NativeHttp().request(NativeHttp.Route.PUSH_REVOKE,bearer,null);}
                catch(Exception unavailable){/* Server also checks revoked and expired sessions. */}
            }
            // Do not race a future explicit re-enable or initialize an opted-out account.
            synchronized(STATE){if(!subscribed()&&FirebaseApp.getApps(host).stream()
                .anyMatch(app->FirebaseApp.DEFAULT_APP_NAME.equals(app.getName())))
                FirebaseMessaging.getInstance().deleteToken();}
        });
    }
    boolean displayWork(String bearer,String notice,Runnable show){
        synchronized(STATE){
            if(!subscribed()||!notificationAllowed()||!current(bearer)||
                !notice.matches("[1-9][0-9]{0,18}")||notice.equals(state.getString("workNotice","")))return false;
            show.run();
            state.edit().putString("workNotice",notice).apply();
            return true;
        }
    }
    boolean displayConfirmed(String bearer,int version,Runnable show){
        synchronized(STATE){
            if(!subscribed()||!notificationAllowed()||!current(bearer)||
                version<=state.getInt("lastVersion",0))return false;
            show.run();
            state.edit().putInt("lastVersion",version).apply();
            return true;
        }
    }
}

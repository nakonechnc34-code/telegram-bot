package ru.wokker.nativepilot;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.app.AlertDialog;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.text.SpannableString;
import android.text.Spanned;
import android.text.style.ForegroundColorSpan;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.view.WindowManager;
import android.widget.*;
import java.text.NumberFormat;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.RejectedExecutionException;
import java.util.concurrent.Executors;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.ThreadPoolExecutor;
import java.util.concurrent.TimeUnit;
import org.json.JSONArray;
import org.json.JSONObject;

public final class MainActivity extends Activity {
    private static final int PAPER=0xfff4f6fa, WHITE=Color.WHITE, INK=0xff172338, MUTED=0xff52647a,
        LINE=0xffdfe6f0, GROUP=0xffeaf0f6, RED=0xff932435, TINT=0xfff8e9ed;
    private static final Locale RU=new Locale("ru");
    private static final DateTimeFormatter DATE=DateTimeFormatter.ofPattern("dd.MM.yyyy",RU);
    private final ExecutorService queue=Executors.newSingleThreadExecutor();
    // Discard only queued obsolete read-only reports, never login/access/logout.
    private final ThreadPoolExecutor reportReads=new ThreadPoolExecutor(
        2,2,15,TimeUnit.SECONDS,new ArrayBlockingQueue<>(1),new ThreadPoolExecutor.DiscardOldestPolicy());
    private final ThreadPoolExecutor directoryReads=new ThreadPoolExecutor(
        2,2,15,TimeUnit.SECONDS,new ArrayBlockingQueue<>(1),new ThreadPoolExecutor.DiscardOldestPolicy());
    private final ThreadPoolExecutor homeReads=new ThreadPoolExecutor(
        2,2,15,TimeUnit.SECONDS,new ArrayBlockingQueue<>(1),new ThreadPoolExecutor.DiscardOldestPolicy());
    // A visible Sales screen can join this read. Optional news/directory reads must not evict it.
    private final ThreadPoolExecutor homeOverviewReads=new ThreadPoolExecutor(
        2,2,15,TimeUnit.SECONDS,new ArrayBlockingQueue<>(1));
    private static final long DIRECTORY_WARM_GAP_MS=30_000;
    // Only exact reports from the verified session can be shown, never another filter.
    private static final long REPORT_DISPLAY_MAX_AGE_MS=300_000;
    private final SalesReadCache<JSONObject> reports=new SalesReadCache<>(8,REPORT_DISPLAY_MAX_AGE_MS);
    private final SalesReadCache<Map<String,String>> directories=new SalesReadCache<>(1,30_000);
    // One speculative Rating read after server authorization. No durable Sales state.
    private String warmingRatingKey;
    private String warmingHomeOverview;
    private int homeOverviewWait=-1;
    private boolean homeOverviewFailed;
    private boolean secondarySalesWarmPending,secondaryRatingWarmPending;
    private int ratingWaitRevision=-1;
    private long lastRatingWarmAt=-60_000;
    private final ThreadPoolExecutor ratingWarmReads=new ThreadPoolExecutor(
        1,1,15,TimeUnit.SECONDS,new ArrayBlockingQueue<>(1),new ThreadPoolExecutor.DiscardOldestPolicy());
    private volatile long readsScope;
    private boolean directoryLoading;
    private int directoryRequestedTab=-1;
    private long lastDirectoryWarmAt=-DIRECTORY_WARM_GAP_MS;
    private String currentReportKey;
    // Lifetime is one freshly authorized workspace, never disk or another employee.
    private JSONObject homePermit,latestNews;
    private ControlScreen controlScreen;
    private boolean controlPermit;
    private OrdersScreen ordersScreen;
    private boolean ordersPermit, ownerOrders;
    private MedbooksScreen medbooks;
    private boolean medbooksPermit, teamPermit;
    private TeamScreen teamScreen;
    private PersonalWeek weekScreen;
    private TeamScheduleScreen teamScheduleScreen;
    private ManagerScheduleV7 managerScheduleV7;
    private ManagerScheduleV7.Selection managerScheduleResume;
    private boolean managerScheduleV7Permit,managerScheduleOwn,managerScheduleFacts;
    private boolean teamSchedulePermit;
    private boolean restoreTeamScheduleFocus;
    private boolean weekPermit;
    private JSONArray homeRestaurants;
    private String homeRole="";
    private boolean homeDirectoryLoading,homeDirectoryFailed;
    private int homeTab,homeContentTab=-1;
    private FrameLayout homeFrame;
    private ScrollView homeContent;
    private PortalDock homeDock;
    private final Handler main=new Handler(Looper.getMainLooper());
    private final NativeHttp api=new NativeHttp();
    private final HolidayVitrine vitrine=new HolidayVitrine(this,api);
    private final PilotFilters.Selection[] periods={new PilotFilters.Selection(),new PilotFilters.Selection(),new PilotFilters.Selection()};
    private final Set<String> selected=new LinkedHashSet<>();
    private final Map<String,String> restaurantNames=new LinkedHashMap<>();
    private String token, name="", status="", kitchen="all";
    private final ReleaseNotice releaseNotice = new ReleaseNotice();
    private NativeSessionVault sessionVault;
    private ReleasePush.Transport releasePush;
    private String notificationPermissionSession;
    private static final int RELEASE_PUSH_PERMISSION=4827;
    private NativeSessionTicket unverifiedTicket;
    private boolean restoreMode,openingSession;
    private View verifyingEntry;
    private boolean grant, sales, busy, suspended, descending=true, mixChecks;
    private static final long REFRESH_INTERVAL_MS=60_000, REFRESH_MAX_AGE_MS=55_000;
    private long expireAt, latestReportAt;
    private int refreshRevision=-1;
    private ScrollView salesScrollView;
    private FrameLayout salesFrame;
    private SalesDock salesDock;
    private int revision, tab, category=2;
    private final SalesControls.SwitchMotion mixMotion=new SalesControls.SwitchMotion();
    private final SalesControls.SwitchMotion planMotion=new SalesControls.SwitchMotion();
    private final SalesControls.SwitchMotion ratingMotion=new SalesControls.SwitchMotion();
    private long salesPeriodStarted;
    private int salesPeriodTab=-1;
    private float salesPeriodStart=-1;
    private boolean salesTransitionPending;
    private long salesContentStarted;
    private boolean salesContentHasReport;
    private JSONObject report;
    private AlertDialog popup;
    private android.app.Dialog workspaceSheet;
    void trackWorkspaceSheet(android.app.Dialog sheet){
        dismissWorkspaceSheet();workspaceSheet=sheet;
        sheet.setOnDismissListener(d->{if(workspaceSheet==sheet)workspaceSheet=null;});
    }
    void dismissWorkspaceSheet(){
        android.app.Dialog sheet=workspaceSheet;workspaceSheet=null;
        if(sheet!=null){if(sheet.getWindow()!=null){sheet.getWindow().setWindowAnimations(0);
            sheet.getWindow().getDecorView().setVisibility(View.INVISIBLE);}sheet.dismiss();}
    }
    boolean directoryPresentationActive(){
        return homeTab==1&&!busy&&!suspended&&WokkerHome.has(homePermit,"directory")&&active();
    }
    private Runnable pendingReply;
    private volatile boolean disposed;
    private final Runnable expire=()->{if(!suspended&&token!=null&&SystemClock.elapsedRealtime()>=expireAt)clear("Сессия истекла. Войдите снова.");};

    private final Runnable refreshTick=new Runnable(){
        @Override public void run(){
            if(suspended||isFinishing()||isDestroyed())return;
            refreshIfVisible();
            main.postDelayed(this,REFRESH_INTERVAL_MS);
        }
    };

    @Override public void onCreate(Bundle state){
        super.onCreate(state);getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        getWindow().setStatusBarColor(PAPER);getWindow().setNavigationBarColor(PAPER);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        try{sessionVault=new NativeSessionVault(this);}catch(RuntimeException unavailable){sessionVault=null;}
        releasePush=ReleasePush.optional(this);
        if(sessionVault!=null)restoreSession();else render();
    }
    @Override protected void onNewIntent(android.content.Intent intent){
        super.onNewIntent(intent);
        if(ReleasePush.pendingTap()&&token!=null&&!suspended)workspace();
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] results){
        super.onRequestPermissionsResult(code,permissions,results);
        if(code!=RELEASE_PUSH_PERMISSION)return;
        String requested=notificationPermissionSession;notificationPermissionSession=null;
        if(requested!=null&&Objects.equals(requested,token)&&results.length==1&&
            results[0]==android.content.pm.PackageManager.PERMISSION_GRANTED)activateReleasePush(requested);
    }
    private void activateReleasePush(String session){
        if(releasePush==null||!active()||!Objects.equals(session,token))return;
        releasePush.optIn(session,success->main.post(()->{
            if(!alive()||suspended||!Objects.equals(session,token))return;
            android.widget.Toast.makeText(this,success?"Уведомления включены":
                "Не удалось подключить уведомления. Проверка обновлений в приложении доступна.",
                android.widget.Toast.LENGTH_SHORT).show();
            if(homeTab==2&&!busy&&!sales)render();
        }));
    }
    private void appendReleasePush(LinearLayout body){
        if(releasePush==null||!releasePush.available())return;
        boolean optedIn=releasePush.subscribed();
        add(body,btn(optedIn?"Отключить уведомления Wokker":"Включить уведомления Wokker",false,()->{
            if(!active())return;
            if(releasePush.subscribed()){releasePush.optOut(token);render();return;}
            new AlertDialog.Builder(this).setTitle("Уведомления Wokker")
                .setMessage("Новые версии и рабочие события, к которым у тебя есть доступ. Можно отключить в профиле.")
                .setNegativeButton("Не сейчас",null)
                .setPositiveButton("Включить",(d,w)->requestWorkNotificationPermission()).show();
        }),8);
    }
    private void requestWorkNotificationPermission(){
        if(!active())return;
        if(android.os.Build.VERSION.SDK_INT>=33&&checkSelfPermission("android.permission.POST_NOTIFICATIONS")
                !=android.content.pm.PackageManager.PERMISSION_GRANTED){
                notificationPermissionSession=token;
                requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},RELEASE_PUSH_PERMISSION);
        }else activateReleasePush(token);
    }
    @Override protected void onPause(){
        suspended=true;
        vitrine.pause();
        dismissWorkspaceSheet();
        if(medbooks!=null)medbooks.suspend();
        if(teamScreen!=null)teamScreen.clear();
        if(weekScreen!=null)weekScreen.clear();
        if(teamScheduleScreen!=null)teamScheduleScreen.clear();
        if(managerScheduleV7!=null){managerScheduleResume=managerScheduleV7.selection();managerScheduleV7.clear();}
        main.removeCallbacks(refreshTick);
        super.onPause();
    }
    @Override protected void onActivityResult(int requestCode,int resultCode,android.content.Intent data){
        super.onActivityResult(requestCode,resultCode,data);
        if(requestCode==DirectUpdate.INSTALL_REQUEST) DirectUpdate.installerReturned();
    }

    @Override protected void onResume(){
        super.onResume();
        boolean fromBackground=suspended;
        suspended=false;
        vitrine.resume();
        Runnable pending=pendingReply;
        pendingReply=null;
        if(token!=null&&SystemClock.elapsedRealtime()>=expireAt)active();
        // Orders may have been submitted, but a stale callback is not authorization.
        else if(ReleasePush.pendingTap()&&token!=null&&!busy)workspace();
        else if(fromBackground&&(managerScheduleV7!=null||teamScheduleScreen!=null||weekScreen!=null||ordersScreen!=null||medbooks!=null||teamScreen!=null||controlScreen!=null)&&token!=null)workspace();
        else if(pending!=null)pending.run();
        else if(fromBackground&&token!=null&&!busy)workspace();
        main.removeCallbacks(refreshTick);
        main.postDelayed(refreshTick,REFRESH_INTERVAL_MS);
    }
    @Override protected void onDestroy(){
        disposed=true;
        vitrine.close();
        ++revision;
        pendingReply=null;
        token=null;unverifiedTicket=null;
        report=null;
        dismissPopup();
        main.removeCallbacksAndMessages(null);
        resetReadScope();
        queue.shutdownNow();
        reportReads.shutdownNow();
        directoryReads.shutdownNow();ratingWarmReads.shutdownNow();homeReads.shutdownNow();homeOverviewReads.shutdownNow();
        super.onDestroy();
    }
    private void dismissPopup(){
        dismissWorkspaceSheet();
        AlertDialog current=popup;
        popup=null;
        if(current!=null){
            // Session/revocation/lifecycle exits must not fade out confidential content.
            if(current.getWindow()!=null){
                current.getWindow().setWindowAnimations(0);
                current.getWindow().getDecorView().setVisibility(View.INVISIBLE);
            }
            current.dismiss();
        }
    }
    private interface Load { JSONObject run() throws Exception; }
    private interface Reply { void use(JSONObject payload) throws Exception; }
    private interface Fail { void run(Exception e); }
    private boolean alive(){return !disposed&&!isFinishing()&&!isDestroyed();}
    private void deliver(int id,Runnable action){
        if(disposed)return;
        main.post(()->{
            if(!alive()||id!=revision)return;
            if(suspended)pendingReply=()->{if(alive()&&id==revision)action.run();};
            else action.run();
        });
    }
    private void run(Load work,Reply onOk,Fail onErr){ dispatch(queue,work,onOk,onErr); }
    private void runReport(Load work,Reply onOk,Fail onErr){ dispatch(reportReads,work,onOk,onErr); }
    private void dispatch(ExecutorService executor,Load work,Reply onOk,Fail onErr){
        if(!alive())return;
        int id=++revision;
        long scope=readsScope;
        pendingReply=null;
        executor.execute(()->{
            try{
                JSONObject response=work.run();
                deliver(id,()->{if(scope==readsScope)try{onOk.use(response);}catch(Exception e){onErr.run(e);}});
            }catch(Exception e){
                if(executor!=reportReads||(code(e)!=401&&code(e)!=403)){
                    deliver(id,()->{if(scope==readsScope)onErr.run(e);});
                }else if(!disposed) main.post(()->{if(alive()&&scope==readsScope)denySalesRead(e);});
            }
        });
    }
    private void denySalesRead(Exception error){
        if(!suspended){reportFailure(error);return;}
        // Revocation beats any successful sales reply still queued for this paused Activity.
        int denied=++revision;
        resetReadScope();
        report=null;
        pendingReply=()->{if(alive()&&denied==revision)reportFailure(error);};
    }
    private void resetReadScope(){
        ++readsScope;reports.clear();directories.clear();reportReads.getQueue().clear();directoryReads.getQueue().clear();ratingWarmReads.getQueue().clear();homeOverviewReads.getQueue().clear();
        currentReportKey=null;warmingRatingKey=null;ratingWaitRevision=-1;directoryLoading=false;directoryRequestedTab=-1;restaurantNames.clear();
        warmingHomeOverview=null;homeOverviewWait=-1;homeOverviewFailed=false;
        secondarySalesWarmPending=false;secondaryRatingWarmPending=false;
    }
    private String reportCacheKey(NativeHttp.Route route, LocalDate today,JSONObject input){
        return SalesReadCache.key(route.name(),today.toString(),input.toString());
    }
    private void storeReport(String key,JSONObject value,long stamp){
        if(key!=null&&value.toString().length()<=512*1024)reports.put(key,value,stamp);
    }
    private JSONObject read(NativeHttp.Route route,String key,JSONObject input)throws Exception{
        return new JSONObject(api.request(route,key,input==null?null:input.toString()));
    }
    private int code(Exception e){return e instanceof NativeHttp.Status?((NativeHttp.Status)e).status:0;}
    private String signInError(Exception e){
        switch(code(e)){
            case 404:return "Нативный доступ пока не включён.";
            case 429:return "Слишком много попыток. Попробуйте позже.";
            case 403:return "Для этой учётной записи вход недоступен.";
            case 409:return "Необходимо сменить пароль на странице Wokker.";
            case 400:case 401:return "Проверьте рабочий логин и пароль.";
            default:return "Не удалось связаться с Wokker. Попробуйте ещё раз.";
        }
    }
    private void signIn(String login,String password){
        if(busy)return;
        if(login.trim().isEmpty()||password.isEmpty()){status="Укажите рабочий логин и пароль.";render();return;}
        if(restoreMode)return;
        if(sessionVault!=null)sessionVault.clear();
        long epoch=NativeSessionVault.generation();
        openingSession=true;busy=true;status="Входим…";render();
        run(()->{
            JSONObject response=read(NativeHttp.Route.LOGIN,null,new JSONObject().put("login",login.trim()).put("password",password));
            NativeSessionTicket ticket=loginTicket(response);
            if(ticket.remainingMillis(System.currentTimeMillis())<=0)throw new IllegalStateException();
            if(sessionVault!=null)sessionVault.save(ticket,epoch);
            return response;
        },body->{
            if(epoch!=NativeSessionVault.generation()){openingSession=false;busy=false;status="";render();return;}
            if(!acceptTicket(loginTicket(body))){clear("Сессия истекла. Войдите снова.");return;}
            workspace();
        },e->{openingSession=false;busy=false;status=signInError(e);render();
            if(code(e)==409)new AlertDialog.Builder(this).setTitle("Смена пароля")
                .setMessage("Смените пароль в браузере, затем вернитесь в Wokker и войдите с новым паролем.")
                .setNegativeButton("Позже",null)
                .setPositiveButton("Открыть", (dialog,which)->{
                    try{startActivity(new android.content.Intent(android.content.Intent.ACTION_VIEW,
                        android.net.Uri.parse("https://wokkeruser.ru/first-login?mobile=1")));}
                    catch(android.content.ActivityNotFoundException ex){status="Откройте wokkeruser.ru/first-login в браузере.";render();}
                }).show();
        });
    }
    private NativeSessionTicket loginTicket(JSONObject response)throws Exception{
        if(!"Bearer".equals(response.getString("token_type")))throw new IllegalStateException();
        return new NativeSessionTicket(response.getString("access_token"),response.getInt("expires_in"));
    }
    private boolean acceptTicket(NativeSessionTicket ticket){
        long left=ticket.remainingMillis(System.currentTimeMillis());
        if(left<=0)return false;
        token=ticket.token;expireAt=SystemClock.elapsedRealtime()+left;
        main.removeCallbacks(expire);main.postDelayed(expire,left);
        return true;
    }
    private void restoreSession(){
        if(sessionVault==null||token!=null)return;
        long epoch=NativeSessionVault.generation();
        NativeSessionTicket[] attempted=new NativeSessionTicket[1];
        restoreMode=true;busy=true;status="Проверяем сохранённый вход…";render();
        run(()->{
            NativeSessionTicket saved=sessionVault.load(epoch);
            if(saved==null)return new JSONObject();
            if(saved.remainingMillis(System.currentTimeMillis())<=0){sessionVault.clearIf(epoch);return new JSONObject();}
            attempted[0]=saved;
            return read(NativeHttp.Route.WORKSPACE,saved.token,null);
        },response->{
            if(attempted[0]==null||epoch!=NativeSessionVault.generation()){
                unverifiedTicket=null;restoreMode=false;busy=false;status="";render();return;
            }
            // Validate the fresh workdesk response before installing or displaying the bearer.
            response.getString("name");response.getJSONArray("modules");
            if(!acceptTicket(attempted[0])){clear("Сессия истекла. Войдите снова.");return;}
            unverifiedTicket=null;restoreMode=false;
            acceptWorkspace(response);
        },error->{
            token=null;expireAt=0;main.removeCallbacks(expire);grant=false;sales=false;report=null;resetReadScope();clearHomeData();
            if(epoch!=NativeSessionVault.generation()){
                unverifiedTicket=null;restoreMode=false;busy=false;status="";render();return;
            }
            NativeSessionTicket attemptedTicket=attempted[0];
            if(code(error)==401||code(error)==403){
                clear("Сохранённый вход больше недоступен. Войдите снова.");return;
            }
            if(attemptedTicket==null||attemptedTicket.remainingMillis(System.currentTimeMillis())<=0){
                clear(attemptedTicket!=null?"Сессия истекла. Войдите снова.":"Не удалось восстановить вход.");return;
            }
            restoreMode=true;unverifiedTicket=attemptedTicket;busy=false;
            status="Не удалось проверить сохранённый вход. Проверьте подключение и повторите.";
            render();
        });
    }
    private boolean active(){
        if(token==null || SystemClock.elapsedRealtime()>=expireAt){clear("Сессия истекла. Войдите снова.");return false;}
        return true;
    }
    private void workspace(){
        if(!active())return;
        dismissPopup();
        resetReadScope();clearHomeData();String key=token;busy=true;report=null;status="Проверяем доступ…";render();
        run(()->read(NativeHttp.Route.WORKSPACE,key,null),this::acceptWorkspace,e->{
            if(code(e)==401||code(e)==403){clear("Сохранённый вход больше недоступен. Войдите снова.");return;}
            report=null;grant=false;name="";sales=false;openingSession=false;busy=false;selected.clear();restaurantNames.clear();status=signInError(e);render();
        });
    }
    private void acceptWorkspace(JSONObject response)throws Exception{
        String label=response.getString("name");JSONArray modules=response.getJSONArray("modules");
        name=label.trim().isEmpty()?"Сотрудник":label;
        homePermit=response.optJSONObject("home");homeRole=response.optString("role","");
        if(homeTab==1&&!WokkerHome.has(homePermit,"directory"))homeTab=0;
        weekPermit=false;teamSchedulePermit=false;managerScheduleV7Permit=false;
        grant=false;ordersPermit=false;ownerOrders=false;medbooksPermit=false;teamPermit=false;controlPermit=false;
        for(int i=0;i<modules.length();i++){
            if("sales".equals(modules.optString(i)))grant=true;
            if("orders".equals(modules.optString(i)))ordersPermit=true;
            if("orders_owner_read".equals(modules.optString(i))){ordersPermit=true;ownerOrders=true;}
            if("control".equals(modules.optString(i)))controlPermit=true;
            if("medbooks".equals(modules.optString(i)))medbooksPermit=true;
            if("team".equals(modules.optString(i)))teamPermit=true;
            if("personal_week".equals(modules.optString(i)))weekPermit=true;
            if("team_schedule".equals(modules.optString(i)))teamSchedulePermit=WokkerHome.includes(homePermit,"tiles","team_schedule");
        }
        managerScheduleV7Permit=teamSchedulePermit&&Boolean.TRUE.equals(response.opt("team_schedule_v7"));
        managerScheduleOwn=managerScheduleV7Permit&&Boolean.TRUE.equals(response.opt("team_schedule_v7_single_restaurant"));
        managerScheduleFacts=managerScheduleV7Permit&&!managerScheduleOwn&&Boolean.TRUE.equals(response.opt("team_schedule_v7_facts"));
        openingSession=false;busy=false;status="";
        checkReleaseHint();
        if(releasePush!=null)releasePush.refresh(token);
        boolean updateTap=ReleasePush.consumeTap();String workTap=ReleasePush.consumeWorkTap();
        if(updateTap||workTap!=null){sales=false;homeTab=0;}
        if(!grant){sales=false;selected.clear();restaurantNames.clear();}
        secondarySalesWarmPending=grant;secondaryRatingWarmPending=grant&&!sales;
        if(sales)loadReport();else{
            // Start the full overview before optional Sales reads. The same result
            // populates the home card and the first Sales screen (one request).
            if(homeTab==0)warmHomeOverview();
            render();
            if(WokkerHome.has(homePermit,"news"))loadHomeRead(NativeHttp.Route.HOME_NEWS);
            if(homeTab==1)loadHomeDirectory();
            if(homeTab==0)warmSecondarySalesReads(true);
        }
        if(managerScheduleResume!=null){
            ManagerScheduleV7.Selection saved=managerScheduleResume;managerScheduleResume=null;
            if(!updateTap&&workTap==null&&managerScheduleV7Permit&&!sales){openManagerSchedule(saved);return;}
        }
        if(workTap!=null)openWorkNotification(workTap);
        else if(updateTap)openDirectUpdater();
    }
    private void openWorkNotification(String notice){
        if(!active())return;
        String checked=token;
        run(()->{
            JSONObject request=new JSONObject().put("notice",notice);
            android.content.pm.PackageInfo info=getPackageManager().getPackageInfo(getPackageName(),0);
            long installed=android.os.Build.VERSION.SDK_INT>=28?info.getLongVersionCode():info.versionCode;
            if(installed>18)request.put("capability","personal_schedule_point_v7");
            return read(NativeHttp.Route.WORK_NOTICE_OPEN,checked,request);
        },response->{
            if(!Objects.equals(checked,token)||!active())return;
            JSONObject item=response.optJSONObject("notice");
            if(item==null){workUnavailable();return;}
            switch(item.optString("target")){
                case "orders":
                    if(ordersPermit){openOrders();return;}
                    break;
                case "news":
                    if(WokkerHome.has(homePermit,"news")){
                        loadHomeRead(NativeHttp.Route.HOME_NEWS);
                        String title=item.optString("title").trim();
                        if(title.isEmpty())break;
                        showSalesDialog(new AlertDialog.Builder(this).setTitle("Новости Wokker")
                            .setMessage(title.substring(0,Math.min(title.length(),240)))
                            .setPositiveButton("Закрыть",null).create());
                        return;
                    }
                    break;
                case "medbooks":
                    if(medbooksPermit){openMedbooks();return;}
                    break;
                case "personal_schedule":
                    if (item.has("capability")) {
                        if ("personal_schedule_point_v7".equals(item.optString("capability"))
                                && showPointNotice(item,checked)) return;
                        break;
                    }
                    String day=item.optString("day");
                    if(!day.matches("[0-9]{4}-[0-9]{2}-[0-9]{2}"))break;
                    StringBuilder message=new StringBuilder(day);
                    JSONArray shifts=item.optJSONArray("shifts");
                    int included=0;
                    for(int i=0;shifts!=null&&i<Math.min(16,shifts.length());i++){
                        JSONArray range=shifts.optJSONArray(i);
                        if(range==null||range.length()!=2)continue;
                        int start=range.optInt(0,-1),end=range.optInt(1,-1);
                        if(start<0||end<=start||end>2880)continue;
                        message.append("\n").append(shiftTime(start)).append(" — ").append(shiftTime(end));
                        included++;
                    }
                    if(included==0)message.append("\nУ тебя нет смен в этой публикации.");
                    showSalesDialog(new AlertDialog.Builder(this).setTitle("Моё расписание")
                        .setMessage(message.toString()).setPositiveButton("Закрыть",null).create());
                    return;
            }
            workUnavailable();
        },error->workUnavailable());
    }
    private static String shiftTime(int minutes){
        return String.format(java.util.Locale.ROOT,"%02d:%02d",minutes/60%24,minutes%60)+(minutes>=1440?" (+1 день)":"");
    }
    private void workUnavailable(){
        android.widget.Toast.makeText(this,"Рабочее уведомление больше недоступно.",android.widget.Toast.LENGTH_SHORT).show();
    }
    private void clearHomeData(){
        if(weekScreen!=null){weekScreen.clear();getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);}
        weekScreen=null;weekPermit=false;
        if(teamScheduleScreen!=null){teamScheduleScreen.clear();getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);}
        teamScheduleScreen=null;teamSchedulePermit=false;
        if(managerScheduleV7!=null){managerScheduleV7.clear();getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);}
        managerScheduleV7=null;managerScheduleV7Permit=false;managerScheduleOwn=false;managerScheduleFacts=false;
        controlScreen=null;controlPermit=false;
        ordersScreen=null;ordersPermit=false;ownerOrders=false;
        if(medbooks!=null){medbooks.suspend();getWindow().clearFlags(WindowManager.LayoutParams.FLAG_SECURE);}
        medbooks=null;medbooksPermit=false;teamScreen=null;teamPermit=false;
        homeRole="";homePermit=null;latestNews=null;homeRestaurants=null;homeDirectoryLoading=false;homeDirectoryFailed=false;
        homeReads.getQueue().clear();
    }
    private void clear(String message){
        releaseNotice.clear();
        notificationPermissionSession=null;
        if(releasePush!=null&&releasePush.subscribed())releasePush.optOut(token);
        if(sessionVault!=null)sessionVault.clear();
        restoreMode=false;openingSession=false;unverifiedTicket=null;restoreTeamScheduleFocus=false;managerScheduleResume=null;
        clearHomeData();homeTab=0;name="";
        ++revision;pendingReply=null;resetReadScope();lastDirectoryWarmAt=-DIRECTORY_WARM_GAP_MS;lastRatingWarmAt=-60_000;dismissPopup();
        main.removeCallbacks(expire);token=null;expireAt=0;name="";grant=false;sales=false;busy=false;report=null;
        tab=0;category=2;kitchen="all";descending=true;mixChecks=false;selected.clear();restaurantNames.clear();
        for(PilotFilters.Selection p:periods){p.period=0;p.from=null;p.to=null;}
        status=message;render();
    }
    private void logout(){
        String key=token!=null?token:unverifiedTicket==null?null:unverifiedTicket.token;
        clear("Выходим…");
        if(key==null){status="Вы вышли из Wokker.";render();return;}
        busy=true;render();
        run(()->read(NativeHttp.Route.LOGOUT,key,null),response->clear("Вы вышли из Wokker."),
            e->clear("Вы вышли на устройстве. Сервер не подтвердил завершение сессии."));
    }
    private void reportFailure(Exception e){
        if(code(e)==401){clear("Сессия истекла. Войдите снова.");return;}
        if(code(e)==403){++revision;resetReadScope();dismissPopup();sales=false;grant=false;report=null;busy=false;selected.clear();restaurantNames.clear();status="Доступ к Sales больше не предоставлен.";render();return;}
        busy=false;status="Не удалось загрузить данные. Попробуйте ещё раз.";render();
    }
    private JSONObject homeOverviewInput(LocalDate today){
        return new JSONObject(PilotFilters.payload(NativeHttp.Route.OVERVIEW,new PilotFilters.Selection(),today,
            Collections.emptySet(),"all",0));
    }
    private void warmHomeOverview(){
        if(!alive()||suspended||!grant||token==null||homePermit==null||warmingHomeOverview!=null)return;
        long now=SystemClock.elapsedRealtime();
        if(now>=expireAt)return;
        LocalDate day=LocalDate.now(PilotFilters.MSK);
        JSONObject request=homeOverviewInput(day);
        String signature=reportCacheKey(NativeHttp.Route.OVERVIEW,day,request);
        SalesReadCache.Entry<JSONObject> cached=reports.get(signature,now);
        if(cached!=null&&now-cached.at<REFRESH_MAX_AGE_MS)return;
        String session=token;long scope=readsScope;
        warmingHomeOverview=signature;homeOverviewFailed=false;
        try{
            homeOverviewReads.execute(()->{
                if(disposed||scope!=readsScope)return;
                try{
                    JSONObject result=read(NativeHttp.Route.OVERVIEW,session,request);
                    if(result.has("success")&&!result.optBoolean("success"))throw new IllegalStateException();
                    main.post(()->completeHomeOverview(scope,session,day,signature,result,null));
                }catch(Exception error){main.post(()->completeHomeOverview(scope,session,day,signature,null,error));}
            });
        }catch(RejectedExecutionException error){
            // Do not leave a phantom in-flight request after a rejected enqueue.
            completeHomeOverview(scope,session,day,signature,null,error);
        }
    }
    private void completeHomeOverview(long scope,String session,LocalDate day,String signature,JSONObject result,Exception error){
        if(!alive()||scope!=readsScope||!grant||!Objects.equals(session,token)||!signature.equals(warmingHomeOverview))return;
        int waiting=homeOverviewWait;warmingHomeOverview=null;homeOverviewWait=-1;
        long now=SystemClock.elapsedRealtime();
        if(now>=expireAt){if(!suspended)active();return;}
        if(error!=null&&(code(error)==401||code(error)==403)){denySalesRead(error);return;}
        boolean current=day.equals(LocalDate.now(PilotFilters.MSK));
        if(result!=null&&current)storeReport(signature,result,now);
        homeOverviewFailed=error!=null;
        if(!sales){
            if(!suspended&&homeTab==0&&ordersScreen==null&&medbooks==null&&teamScreen==null&&controlScreen==null){
                render();
                if(result!=null&&current)warmSecondarySalesReads(true);
            }
            return;
        }
        if(waiting!=revision||tab!=0||!signature.equals(currentReportKey))return;
        deliver(waiting,()->{
            if(scope!=readsScope||!active()||!signature.equals(currentReportKey))return;
            if(!day.equals(LocalDate.now(PilotFilters.MSK))){loadReport();return;}
            if(result==null){
                if(report==null)reportFailure(error);
                else {busy=false;status="Не удалось обновить отчёт. Показаны последние данные.";renderKeepingPosition();}
                return;
            }
            report=result;latestReportAt=now;busy=false;status="";renderKeepingPosition();
            warmSecondarySalesReads(true);
        });
    }
    // No directory/rating speculation may compete with the first overview.
    // Explicit filters and the rating tab still load immediately on user action.
    private void warmSecondarySalesReads(boolean rating){
        if(!secondarySalesWarmPending||!alive()||suspended||!grant||busy||warmingHomeOverview!=null)return;
        secondarySalesWarmPending=false;
        if(directories.get("restaurants",SystemClock.elapsedRealtime())==null)warmDirectory();
        if(rating&&secondaryRatingWarmPending)warmRating();
        secondaryRatingWarmPending=false;
    }
    private void warmRating(){
        if(!alive()||suspended||!grant||token==null||warmingRatingKey!=null||ratingWarmReads.getActiveCount()!=0)return;
        long now=SystemClock.elapsedRealtime();
        if(now>=expireAt||now-lastRatingWarmAt<60_000)return;
        LocalDate today=LocalDate.now(PilotFilters.MSK);
        JSONObject input;
        try{
            input=new JSONObject(PilotFilters.payload(NativeHttp.Route.RATING,periods[2],today,
                new TreeSet<>(selected),kitchen,category));
        }catch(Exception invalid){return;}
        String signature=reportCacheKey(NativeHttp.Route.RATING,today,input);
        if(reports.get(signature,now)!=null)return;
        String session=token;long scope=readsScope;
        warmingRatingKey=signature;lastRatingWarmAt=now;
        ratingWarmReads.execute(()->{
            if(disposed||scope!=readsScope)return;
            try{
                JSONObject result=read(NativeHttp.Route.RATING,session,input);
                if(!result.optBoolean("success",result.has("rows"))||
                    result.optJSONArray("rows")==null)throw new IllegalStateException();
                main.post(()->completeRatingWarm(scope,session,today,signature,result,null));
            }catch(Exception error){
                main.post(()->completeRatingWarm(scope,session,today,signature,null,error));
            }
        });
    }
    private void completeRatingWarm(long scope,String session,LocalDate day,String signature,JSONObject result,Exception error){
        if(!alive()||scope!=readsScope||!grant||!Objects.equals(session,token)||!signature.equals(warmingRatingKey))return;
        int waiting=ratingWaitRevision;
        warmingRatingKey=null;ratingWaitRevision=-1;
        long now=SystemClock.elapsedRealtime();
        if(now>=expireAt){if(!suspended)active();return;}
        if(error!=null&&(code(error)==401||code(error)==403)){denySalesRead(error);return;}
        boolean current=day.equals(LocalDate.now(PilotFilters.MSK));
        if(result!=null&&current)storeReport(signature,result,now);
        if(waiting!=revision||!signature.equals(currentReportKey)||!sales||tab!=2)return;
        deliver(waiting,()->{
            if(scope!=readsScope||!active()||!signature.equals(currentReportKey))return;
            if(!day.equals(LocalDate.now(PilotFilters.MSK))){loadReport();return;}
            if(result==null){reportFailure(error);return;}
            report=result;latestReportAt=now;busy=false;status="";renderKeepingPosition();
        });
    }
    private void loadReport(){loadReport(false);}
    private void loadReport(boolean keepPosition){
        final int offset=keepPosition&&salesScrollView!=null?salesScrollView.getScrollY():0;
        if(!active()||!grant)return;
        if(tab==3){++revision;currentReportKey=null;report=null;busy=false;status="";render();return;}
        NativeHttp.Route endpoint=tab==0?NativeHttp.Route.OVERVIEW:tab==1?NativeHttp.Route.PLANS:NativeHttp.Route.RATING;
        if(endpoint==NativeHttp.Route.RATING)secondaryRatingWarmPending=false;
        JSONObject input;String key=token;LocalDate today=LocalDate.now(PilotFilters.MSK);
        try{input=new JSONObject(PilotFilters.payload(endpoint,periods[tab],today,new TreeSet<>(selected),kitchen,category));}
        catch(IllegalArgumentException e){report=null;currentReportKey=null;reportFailure(e);return;}
        String signature=reportCacheKey(endpoint,today,input);
        long now=SystemClock.elapsedRealtime();
        SalesReadCache.Entry<JSONObject> cached=reports.get(signature,now);
        currentReportKey=signature;
        report=cached==null?null:cached.value;
        latestReportAt=cached==null?0:cached.at;
        busy=cached==null;status="";
        if(keepPosition)renderKeepingPosition();else render();
        if(cached!=null&&now-cached.at<REFRESH_MAX_AGE_MS){
            // A previous tab's delayed reply must not replace this exact cached report.
            ++revision;pendingReply=null;
            warmSecondarySalesReads(tab==0);
            return;
        }
        if(endpoint==NativeHttp.Route.OVERVIEW&&signature.equals(warmingHomeOverview)){
            pendingReply=null;homeOverviewWait=++revision;return;
        }
        if(cached==null&&endpoint==NativeHttp.Route.RATING&&signature.equals(warmingRatingKey)){
            // The same scope/filters are already in flight; this revision may consume the reply.
            pendingReply=null;ratingWaitRevision=++revision;
            return;
        }
        // While showing cached numbers, the timed refresh must not launch a second read.
        refreshRevision=revision+1;
        runReport(()->read(endpoint,key,input),body->{
            refreshRevision=-1;
            if(body.has("success")&&!body.optBoolean("success"))throw new IllegalStateException();
            // A full result replaces only this exact report; lightweight refresh never enters this path.
            if(!today.equals(LocalDate.now(PilotFilters.MSK))){loadReport();return;}
            report=endpoint==NativeHttp.Route.PLANS ? body.getJSONObject("data") : body;
            latestReportAt=SystemClock.elapsedRealtime();storeReport(signature,report,latestReportAt);
            busy=false;status="";
            if(cached==null){render();if(keepPosition)restoreSalesPosition(offset);}else renderKeepingPosition();
            warmSecondarySalesReads(tab==0);
        },error->{
            refreshRevision=-1;
            if(cached==null||code(error)==401||code(error)==403){reportFailure(error);return;}
            if(reports.get(signature,SystemClock.elapsedRealtime())==null){report=null;reportFailure(error);return;}
            busy=false;status="Не удалось обновить отчёт. Показаны последние данные.";renderKeepingPosition();
        });
    }
    private boolean unobstructedReport(){
        return !suspended&&sales&&grant&&tab!=3&&!busy&&report!=null&&(popup==null||!popup.isShowing());
    }
    private void refreshIfVisible(){
        if(unobstructedReport()&&SystemClock.elapsedRealtime()-latestReportAt>=REFRESH_MAX_AGE_MS){
            quietRefresh(tab==0&&periods[0].period==0&&report.optJSONObject("live_today")!=null);
        }
    }
    private void quietRefresh(boolean light){
        if(!unobstructedReport()||refreshRevision==revision||!active())return;
        NativeHttp.Route endpoint=tab==0?NativeHttp.Route.OVERVIEW:tab==1?NativeHttp.Route.PLANS:NativeHttp.Route.RATING;
        JSONObject previous=report;String session=token;JSONObject input;
        LocalDate today=LocalDate.now(PilotFilters.MSK);String previousKey=currentReportKey;
        try{
            input=new JSONObject(PilotFilters.payload(endpoint,periods[tab],today,new TreeSet<>(selected),kitchen,category));
            if(!Objects.equals(previousKey,reportCacheKey(endpoint,today,input))){loadReport();return;}
            if(light)input.put("mobile_refresh",true);
        }catch(Exception e){return;}
        refreshRevision=revision+1;
        runReport(()->read(endpoint,session,input),result->{
            refreshRevision=-1;
            if(!unobstructedReport()||report!=previous||!Objects.equals(previousKey,currentReportKey))return;
            if(!today.equals(LocalDate.now(PilotFilters.MSK))){loadReport();return;}
            if(result.has("success")&&!result.optBoolean("success"))throw new IllegalStateException();
            if(light){
                JSONObject before=previous.optJSONObject("live_today"), next=result.optJSONObject("live_today");
                if(before==null||next==null||!before.has("date")||!before.has("closed_revision")
                    ||!Objects.equals(before.opt("date"),next.opt("date"))
                    ||!Objects.equals(before.opt("closed_revision"),next.opt("closed_revision"))){
                    quietRefresh(false);return;
                }
                // Keep the accepted closed snapshot immutable in the full-report cache.
                report=new JSONObject(previous.toString()).put("live_today",next);
            }else report=endpoint==NativeHttp.Route.PLANS?result.getJSONObject("data"):result;
            latestReportAt=SystemClock.elapsedRealtime();
            storeReport(previousKey,report,latestReportAt);
            status="";renderKeepingPosition();
        },error->{
            refreshRevision=-1;
            if(code(error)==401||code(error)==403){dismissPopup();reportFailure(error);}
            else if(unobstructedReport()&&report==previous){status="Не удалось обновить отчёт. Показаны последние данные.";renderKeepingPosition();}
        });
    }
    private void renderKeepingPosition(){
        int offset=salesScrollView==null?0:salesScrollView.getScrollY();
        render();restoreSalesPosition(offset);
    }
    private void restoreSalesPosition(int offset){
        ScrollView replacement=salesScrollView;
        if(replacement!=null)replacement.post(()->{if(replacement==salesScrollView)replacement.scrollTo(0,offset);});
    }
    private void warmDirectory(){
        long now=SystemClock.elapsedRealtime();
        if(directoryLoading||now-lastDirectoryWarmAt<DIRECTORY_WARM_GAP_MS)return;
        lastDirectoryWarmAt=now;
        requestDirectory();
    }
    private void directory(){
        if(!active()||!sales||!grant||tab==3||directoryRequestedTab==tab)return;
        SalesReadCache.Entry<Map<String,String>> cached=directories.get("restaurants",SystemClock.elapsedRealtime());
        if(cached!=null){showDirectory(cached.value,readsScope);return;}
        directoryRequestedTab=tab;renderKeepingPosition();
        // Join the authorized prefetch, if it is still running.
        requestDirectory();
    }
    private void requestDirectory(){
        if(directoryLoading||!alive()||!grant||token==null)return;
        long scope=readsScope;String access=token;
        directoryLoading=true;
        directoryReads.execute(()->{
            if(disposed||scope!=readsScope)return;
            try{
                JSONObject body=read(NativeHttp.Route.RESTAURANTS,access,null);
                if(body.has("success")&&!body.optBoolean("success"))throw new IllegalStateException();
                List<JSONObject> source=rows(body.getJSONArray("restaurants"));
                java.text.Collator order=java.text.Collator.getInstance(RU);
                source.sort((a,b)->order.compare(a.optString("name"),b.optString("name")));
                Map<String,String> directory=new LinkedHashMap<>();
                for(JSONObject row:source){
                    String id=row.optString("key"), label=row.optString("name");
                    if(!id.isEmpty()&&!label.isEmpty())directory.putIfAbsent(id,label);
                }
                main.post(()->{
                    if(scope!=readsScope||!alive())return;
                    directoryLoading=false;
                    boolean requested=directoryRequestedTab==tab;
                    directoryRequestedTab=-1;
                    if(SystemClock.elapsedRealtime()>=expireAt){
                        if(!suspended)active();
                        return;
                    }
                    if(directory.size()<=500)directories.put("restaurants",directory,SystemClock.elapsedRealtime());
                    if(!grant)return;
                    String previousLabel=restaurantsLabel();
                    restaurantNames.clear();restaurantNames.putAll(directory);
                    if(suspended||!sales)return;
                    if(requested||!previousLabel.equals(restaurantsLabel()))renderKeepingPosition();
                    if(requested&&(popup==null||!popup.isShowing())&&active())showDirectory(directory,scope);
                });
            }catch(Exception e){main.post(()->{
                if(scope!=readsScope||!alive())return;
                directoryLoading=false;
                boolean requested=directoryRequestedTab==tab;
                directoryRequestedTab=-1;
                if(code(e)==401||code(e)==403){denySalesRead(e);return;}
                if(!suspended&&sales&&grant&&requested){
                    status="Не удалось загрузить список ресторанов. Попробуйте ещё раз.";renderKeepingPosition();
                }
            });}
        });
    }
    private void showDirectory(Map<String,String> directory,long scope){
        new SalesFiltersDialog(this).restaurants(directory,selected,keys->{
            if(scope!=readsScope||!active()||!sales||!grant)return;
            selected.clear();selected.addAll(keys);loadReport();
        });
    }
    private void dates(){
        LocalDate now=LocalDate.now(PilotFilters.MSK);
        LocalDate min=tab==2?now.minusDays(29):LocalDate.of(1900,1,1);
        PilotFilters.Selection p=periods[tab];int original=tab;
        new SalesFiltersDialog(this).calendar(now,min,p.start(now),p.end(now),(start,finish)->{
            if(tab==original){p.from=start;p.to=finish;p.period=4;loadReport();}
        });
    }
    private String restaurantsLabel(){
        if(selected.isEmpty())return "Все рестораны";
        if(selected.size()==1){String name=restaurantNames.get(selected.iterator().next());if(name!=null)return name;}
        return "Выбрано: "+selected.size();
    }

    private int dp(float n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private LinearLayout col(){LinearLayout box=new LinearLayout(this);box.setOrientation(LinearLayout.VERTICAL);return box;}
    private GradientDrawable shape(int color,int radius){
        GradientDrawable g=new GradientDrawable();g.setColor(color);g.setCornerRadius(dp(radius));g.setStroke(dp(1),LINE);return g;
    }
    private TextView text(String value,int sp,int color,boolean bold){
        TextView t=new TextView(this);t.setText(value);t.setTextSize(sp);t.setTextColor(color);
        if(bold)t.setTypeface(Typeface.create("sans-serif-medium",Typeface.NORMAL));return t;
    }
    private void add(LinearLayout parent,View item,int gutter){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(gutter);parent.addView(item,p);
    }
    private void label(LinearLayout parent,String value,int size,int top,boolean bold){add(parent,text(value,size,bold?INK:MUTED,bold),top);}
    private LinearLayout card(int fill){
        LinearLayout box=col();box.setBackground(shape(fill,14));box.setPadding(dp(13),dp(10),dp(13),dp(10));return box;
    }
    private Button btn(String label,boolean on,Runnable action){
        Button b=new Button(this);b.setAllCaps(false);b.setGravity(Gravity.CENTER);b.setMinHeight(dp(44));b.setMinimumHeight(dp(44));
        b.setMinWidth(0);b.setMinimumWidth(0);b.setTextSize(13);b.setText(label);b.setTextColor(on?RED:INK);
        b.setStateListAnimator(null);new SalesControls(this).actionStyle(b,on?TINT:WHITE,LINE,11);
        b.setPadding(dp(4),dp(5),dp(4),dp(5));b.setOnClickListener(v->action.run());return b;
    }
    private void buttons(LinearLayout parent,int top,Button... all){
        // Use two columns at 320 dp or large font sizes so Russian labels can wrap without clipping.
        int max=getResources().getConfiguration().screenWidthDp<360||getResources().getConfiguration().fontScale>1.2f?2:all.length;
        for(int i=0;i<all.length;){
            LinearLayout row=new LinearLayout(this);row.setGravity(Gravity.CENTER_VERTICAL);
            for(int j=0;j<max&&i<all.length;j++,i++){
                LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-2,1);if(j>0)p.leftMargin=dp(4);row.addView(all[i],p);
            }
            add(parent,row,top);
        }
    }
    private void render(){
        boolean checking=busy&&(openingSession||restoreMode);
        boolean entry=token==null||checking;
        getWindow().setStatusBarColor(entry?LoginScreen.PAPER:PAPER);
        getWindow().setNavigationBarColor(entry?LoginScreen.BASE:PAPER);
        getWindow().setSoftInputMode(entry?WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE:
            WindowManager.LayoutParams.SOFT_INPUT_ADJUST_UNSPECIFIED);
        if(checking){
            vitrine.bind(null,false);
            homeFrame=null;homeDock=null;homeContent=null;homeContentTab=-1;
            // Keep one view from credential submission through the workspace reply.
            if(verifyingEntry==null){
                verifyingEntry=new LoginScreen(this).verification(true,status,this::restoreSession,this::logout);
                setContentView(verifyingEntry);
            }
            return;
        }
        verifyingEntry=null;
        if(token==null){
            LoginScreen screen=new LoginScreen(this);
            View loginView=restoreMode?screen.verification(false,status,this::restoreSession,this::logout):
                screen.create(busy,status,this::signIn);
            setContentView(loginView);vitrine.bind(restoreMode?null:loginView,true);
            return;
        }
        if((managerScheduleV7!=null&&managerScheduleV7Permit)||(teamScheduleScreen!=null&&teamSchedulePermit)||(weekScreen!=null&&weekPermit)||(ordersScreen!=null&&ordersPermit)||(medbooks!=null&&medbooksPermit)
                ||(teamScreen!=null&&teamPermit)||(controlScreen!=null&&controlPermit)){vitrine.bind(null,false);return;}
        if(!sales||!grant){
            salesFrame=null;salesDock=null;salesScrollView=null;
            salesTransitionPending=false;salesContentStarted=0;
            mixMotion.reset();planMotion.reset();ratingMotion.reset();
            renderPortal();return;
        }
        vitrine.bind(null,false);
        homeFrame=null;homeDock=null;homeContent=null;homeContentTab=-1;
        // A short overview must keep its intrinsic height. A second, full-height
        // measure stretches the equal-height KPI children into the unused space.
        ScrollView root=new ScrollView(this);root.setBackgroundColor(PAPER);root.setFillViewport(tab!=0);
        LinearLayout body=col();body.setPadding(dp(16),dp(10),dp(16),dp(22));root.addView(body);
        body.setFocusableInTouchMode(true);body.requestFocus();
        salesPage(body);
        if(!status.isEmpty())label(body,status,14,9,false);
        salesScrollView=root;
        if(salesFrame==null){
                salesFrame=new FrameLayout(this);salesFrame.setBackgroundColor(PAPER);
                salesFrame.addView(root,new FrameLayout.LayoutParams(-1,-1));
                salesDock=new SalesDock(this,tab,index->{if(tab!=index){directoryRequestedTab=-1;tab=index;requestSalesTransition();loadReport();}});
                FrameLayout.LayoutParams bottom=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM|Gravity.CENTER_HORIZONTAL);
                bottom.setMargins(dp(12),0,dp(12),dp(2));salesFrame.addView(salesDock,bottom);
                salesDock.addOnLayoutChangeListener((view,l,t,r,b,ol,ot,or,ob)->{
                    if(salesScrollView!=null)padForDock((LinearLayout)salesScrollView.getChildAt(0));
                });
                padForDock(body);setContentView(salesFrame);
        }else{
            salesFrame.removeViewAt(0);salesFrame.addView(root,0,new FrameLayout.LayoutParams(-1,-1));
            salesDock.setActive(tab);padForDock(body);
        }
    }
    private void padForDock(LinearLayout body){
        int bottom=salesDock!=null&&salesDock.getHeight()>0?salesDock.getHeight()+dp(10):dp(71);
        if(body.getPaddingBottom()!=bottom||body.getPaddingLeft()!=dp(12))body.setPadding(dp(12),dp(10),dp(12),bottom);
    }
    // An optional transport may only request this revalidation, supplying no URL or metadata.
    void checkReleaseHint(){
        if(suspended||!alive()||busy||token==null||SystemClock.elapsedRealtime()>=expireAt||
            DirectUpdate.origin(this).isEmpty())return;
        String bearer=token;
        long request=releaseNotice.begin(SystemClock.elapsedRealtime());
        if(request==0)return;
        DirectUpdate.discover(this,bearer,version->{
            if(!alive()||!Objects.equals(bearer,token)||SystemClock.elapsedRealtime()>=expireAt)return;
            boolean changed=releaseNotice.complete(request,version,SystemClock.elapsedRealtime());
            if(changed&&!suspended&&!busy&&!sales&&homeTab==0&&ordersScreen==null&&medbooks==null&&
                teamScreen==null&&controlScreen==null)render();
        });
    }
    private void openDirectUpdater(){
        if(!active())return;
        String bearer=token;
        DirectUpdate.check(this,bearer,()->alive()&&!suspended&&Objects.equals(bearer,token)&&
            SystemClock.elapsedRealtime()<expireAt,null);
    }
    private void renderPortal(){
        WokkerHome design=new WokkerHome(this);
        ScrollView scroll=new ScrollView(this);scroll.setBackgroundColor((territoryPresentation()||homeTab==2)?WorkspaceStyle.PAPER:WokkerHome.PAPER);scroll.setFillViewport(true);
        LinearLayout body=col();int edge=dp((territoryPresentation()||homeTab==2)?15:16);body.setPadding(edge,dp(12),edge,dp(80));scroll.addView(body);
        body.setFocusableInTouchMode(true);body.requestFocus();
        if(busy){
            homeFrame=null;homeDock=null;homeContent=null;homeContentTab=-1;
            design.locked(body);setContentView(scroll);vitrine.bind(null,false);return;
        }
        boolean directory=WokkerHome.has(homePermit,"directory");
        if(!directory&&homeTab==1)homeTab=0;
        switch(homeTab){
            case 1:
                new TerritoryDirectory(this).draw(body,homeRestaurants,
                    homeDirectoryLoading||homeRestaurants==null&&!homeDirectoryFailed,homeDirectoryFailed,this::loadHomeDirectory);
                break;
            case 2:
                Runnable exit=()->showSalesDialog(new AlertDialog.Builder(this).setTitle("Выйти из Wokker?")
                    .setNegativeButton("Отмена",null).setPositiveButton("Выйти",(d,w)->logout()).create());
                // One native profile for every role. Actions depend only on current server grants.
                String loggedToken=token;long loggedRevision=revision;
                new TerritoryProfile(this).draw(body,name,WorkspaceStyle.value(homePermit,"position"),territoryPresentation(),
                    directory?()->selectHomeTab(1):null,teamPermit?this::openTeam:null,exit,loggedToken,
                    ()->homeTab==2&&!busy&&!suspended&&teamScreen==null&&ordersScreen==null&&revision==loggedRevision&&
                        java.util.Objects.equals(loggedToken,token)&&active());
                appendReleasePush(body);
                break;
            default:
                LocalDate day=LocalDate.now(PilotFilters.MSK);
                long now=SystemClock.elapsedRealtime();
                String signature=reportCacheKey(NativeHttp.Route.OVERVIEW,day,homeOverviewInput(day));
                SalesReadCache.Entry<JSONObject> preview=grant&&homePermit!=null?reports.get(signature,now):null;
                Runnable openSales=()->{
                    if(!grant||!active())return;
                    sales=true;tab=0;loadReport();
                };
                Runnable updateAction=releaseNotice.visible(now)?this::openDirectUpdater:null;
                if(territoryPresentation()){
                    new TerritoryHome(this).draw(body,homePermit,latestNews,preview==null?null:preview.value,
                        preview==null&&signature.equals(warmingHomeOverview),homeOverviewFailed,
                        preview!=null&&now-preview.at>=REFRESH_MAX_AGE_MS,grant?openSales:null,
                        ordersPermit?this::openOrders:null,medbooksPermit?this::openMedbooks:null,
                        teamPermit?this::openTeam:null,controlPermit?this::openControl:null,
                        teamSchedulePermit?this::openTeamSchedule:null,updateAction);
                }else{
                    if(updateAction!=null)add(body,btn("Доступно обновление Wokker",false,updateAction),8);
                    design.main(body,homePermit,grant,latestNews,preview==null?null:preview.value,
                        preview==null&&signature.equals(warmingHomeOverview),homeOverviewFailed,
                        preview!=null&&now-preview.at>=REFRESH_MAX_AGE_MS,openSales,
                        ordersPermit?this::openOrders:null,medbooksPermit?this::openMedbooks:null,
                        teamPermit?this::openTeam:null,controlPermit?this::openControl:null,
                        weekPermit?()->openWeek(false):null,teamSchedulePermit?this::openTeamSchedule:null,ownerOrders);
                }
        }
        if(!status.isEmpty()){
            label(body,status,13,9,false);
            if(homeTab==0)add(body,btn("Проверить доступ",false,this::workspace),8);
        }
        int index=homeTab==2?(directory?2:1):homeTab;
        int savedScroll=homeContentTab==homeTab&&homeContent!=null?homeContent.getScrollY():0;
        homeContent=scroll;homeContentTab=homeTab;
        if(homeFrame==null){
            homeFrame=new FrameLayout(this);homeFrame.setBackgroundColor(WokkerHome.PAPER);
            homeFrame.addView(scroll,new FrameLayout.LayoutParams(-1,-1));
            String[] labels=directory?new String[]{"Главная","Рестораны","Профиль"}:new String[]{"Главная","Профиль"};
            int[] icons=directory?new int[]{R.drawable.home_home,R.drawable.home_pin,R.drawable.home_profile}:
                new int[]{R.drawable.home_home,R.drawable.home_profile};
            homeDock=new PortalDock(this,index,labels,icons,next->selectHomeTab(!directory&&next==1?2:next));
            FrameLayout.LayoutParams place=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM|Gravity.CENTER_HORIZONTAL);
            place.setMargins(dp(15),0,dp(15),dp(4));
            homeFrame.addView(homeDock,place);
            homeDock.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->padHome());
            padHome();setContentView(homeFrame);
        }else{
            homeFrame.removeViewAt(0);homeFrame.addView(scroll,0,new FrameLayout.LayoutParams(-1,-1));
            homeDock.setActive(index);padHome();
        }
        vitrine.bind(homeTab==0?scroll:null,false);
        if(restoreTeamScheduleFocus&&homeTab==0){
            View tile=scroll.findViewWithTag("wokker_team_schedule_tile");
            if(tile!=null){restoreTeamScheduleFocus=false;tile.post(tile::requestFocus);}
            else if(!busy)restoreTeamScheduleFocus=false;
        }
        if(savedScroll>0)scroll.post(()->{if(homeContent==scroll)scroll.scrollTo(0,savedScroll);});
    }
    private void padHome(){
        if(homeContent==null||homeDock==null||homeDock.getHeight()==0)return;
        LinearLayout body=(LinearLayout)homeContent.getChildAt(0);
        boolean territorial=territoryPresentation()||homeTab==2;
        int overlap=territorial?homeDock.getHeight()+dp(8):0;
        FrameLayout.LayoutParams content=(FrameLayout.LayoutParams)homeContent.getLayoutParams();
        if(content.bottomMargin!=overlap){content.bottomMargin=overlap;homeContent.setLayoutParams(content);}
        int safe=territorial?dp(12):homeDock.getHeight()+dp(12);
        int edge=dp(territorial?15:16);
        if(body.getPaddingBottom()!=safe)body.setPadding(edge,dp(12),edge,safe);
    }
    private void selectHomeTab(int selectedTab){
        if(!active()||homeTab==selectedTab||busy)return;
        if(selectedTab==1&&!WokkerHome.has(homePermit,"directory"))return;
        homeTab=selectedTab;
        if(homeTab==0&&secondarySalesWarmPending)warmHomeOverview();
        render();
        if(homeTab==0)warmSecondarySalesReads(true);
        if(homeTab==1&&homeRestaurants==null&&!homeDirectoryLoading)loadHomeDirectory();
        if(homeContent!=null&&SalesControls.motionEnabled()){
            homeContent.setAlpha(.84f);homeContent.setTranslationY(dp(5));
            homeContent.animate().alpha(1f).translationY(0).setDuration(155)
                    .setInterpolator(new android.view.animation.DecelerateInterpolator()).start();
        }
    }
    private void loadHomeDirectory(){
        if(homeDirectoryLoading||!WokkerHome.has(homePermit,"directory")||!active())return;
        homeDirectoryLoading=true;homeDirectoryFailed=false;
        if(!sales&&homeTab==1)render();
        loadHomeRead(NativeHttp.Route.HOME_DIRECTORY);
    }
    private void loadHomeRead(NativeHttp.Route route){
        final String key=token;
        final long scope=readsScope;
        homeReads.execute(()->{
            try{
                JSONObject result=read(route,key,null);
                main.post(()->{
                    if(!alive()||suspended||scope!=readsScope||!Objects.equals(key,token)||!active())return;
                    if(route==NativeHttp.Route.HOME_DIRECTORY){
                        homeDirectoryLoading=false;homeRestaurants=result.optJSONArray("items");
                        homeDirectoryFailed=homeRestaurants==null;
                    }else latestNews=result.optJSONObject("item");
                    if(!sales&&!busy&&(route==NativeHttp.Route.HOME_DIRECTORY?homeTab==1:homeTab==0))render();
                });
            }catch(Exception error){main.post(()->{
                if(!alive()||scope!=readsScope||!Objects.equals(key,token))return;
                int statusCode=code(error);
                if(statusCode==401){
                    if(!suspended)clear("Сессия истекла. Войдите снова.");
                    // Foreground return always revalidates the workspace before opening home data.
                    return;
                }
                if(statusCode==403){
                    if(homePermit!=null)homePermit.remove(route==NativeHttp.Route.HOME_DIRECTORY?"directory":"news");
                    if(route==NativeHttp.Route.HOME_DIRECTORY){
                        dismissWorkspaceSheet();
                        homeRestaurants=null;homeDirectoryLoading=false;homeDirectoryFailed=false;
                        if(homeTab==1)homeTab=0;
                        homeFrame=null;homeDock=null;homeContent=null;homeContentTab=-1;
                    }else latestNews=null;
                    if(!suspended&&!sales&&!busy)render();
                    return;
                }
                if(suspended||route!=NativeHttp.Route.HOME_DIRECTORY)return;
                homeDirectoryLoading=false;homeDirectoryFailed=true;
                if(!sales&&homeTab==1&&!busy)render();
            });}
        });
    }
    // Only explicit controls request motion. Refreshes and fast replies continue the existing
    // timeline rather than restarting it when render() replaces the report views.
    private void requestSalesTransition(){
        salesTransitionPending=true;salesContentStarted=0;salesContentHasReport=false;
    }
    private void animateSalesContent(LinearLayout panel,boolean hasReport){
        if(!SalesControls.motionEnabled()){salesTransitionPending=false;salesContentStarted=0;return;}
        long now=SystemClock.uptimeMillis(), duration=SalesControls.periodDuration();
        if(salesTransitionPending&&(salesContentStarted==0||(!salesContentHasReport&&hasReport&&now-salesContentStarted>=duration))){
            salesContentStarted=now;salesContentHasReport=hasReport;
            if(hasReport)salesTransitionPending=false;
        }else if(hasReport){salesContentHasReport=true;salesTransitionPending=false;}
        if(salesContentStarted==0||now-salesContentStarted>=duration)return;
        long remaining=duration-(now-salesContentStarted);
        float fraction=SalesControls.motionCurve().getInterpolation(1f-remaining/(float)duration);
        panel.setAlpha(.38f+.62f*fraction);panel.setTranslationY(dp(12)*(1f-fraction));
        float durationScale=android.os.Build.VERSION.SDK_INT>=33?android.animation.ValueAnimator.getDurationScale():1f;
        panel.animate().alpha(1).translationY(0).setDuration(Math.max(1,Math.round(remaining/Math.max(.01f,durationScale))))
            .setInterpolator(SalesControls.motionCurve()).start();
    }
    private void salesPage(LinearLayout body){
        TextView salesTitle=text("",21,INK,true);
        SpannableString signature=new SpannableString("W | Sales");
        signature.setSpan(new ForegroundColorSpan(RED),0,3,Spanned.SPAN_EXCLUSIVE_EXCLUSIVE);
        salesTitle.setText(signature);
        if(android.os.Build.VERSION.SDK_INT>=28)salesTitle.setAccessibilityHeading(true);
        add(body,salesTitle,0);
        if(tab==3){LinearLayout item=card(WHITE);label(item,"Аккаунт",15,0,true);
            label(item,"Права и рестораны назначает администратор WOKKER.",13,7,false);
            add(item,btn("Вернуться на портал",false,this::home),7);add(body,item,14);animateSalesContent(item,true);return;}
        SalesControls polished=new SalesControls(this);
        add(body,polished.periods(PilotFilters.PERIOD_LABELS,periods[tab].period,salesPeriodTab==tab?salesPeriodStart:-1,salesPeriodStarted,index->{
            if(periods[tab].period!=index){
                long now=SystemClock.uptimeMillis();
                int from=periods[tab].period;
                if(salesPeriodTab==tab&&salesPeriodStart>=0&&from<4&&now-salesPeriodStarted<SalesControls.periodDuration()&&android.animation.ValueAnimator.areAnimatorsEnabled()){
                    float elapsed=(now-salesPeriodStarted)/(float)SalesControls.periodDuration();
                    salesPeriodStart+=(from-salesPeriodStart)*SalesControls.motionCurve().getInterpolation(elapsed);
                }else salesPeriodStart=from<4?from:-1;
                salesPeriodTab=tab;salesPeriodStarted=now;periods[tab].period=index;requestSalesTransition();loadReport(true);
            }
        }),7);
        add(body,polished.filters((directoryRequestedTab==tab)?"Загружаем рестораны…":restaurantsLabel(),(directoryRequestedTab==tab),periods[tab].period==4,this::directory,this::dates),8);
        if(periods[tab].period==4)label(body,periods[tab].from.equals(periods[tab].to)?DATE.format(periods[tab].from):DATE.format(periods[tab].from)+" — "+DATE.format(periods[tab].to),12,5,false);
        if(tab==1)add(body,polished.plan("hall".equals(kitchen),planMotion,index->{
            String next=index==1?"hall":"all";if(!next.equals(kitchen)){kitchen=next;requestSalesTransition();loadReport(true);}
        }),6);
        if(tab==2)add(body,polished.categories(PilotFilters.CATEGORIES,category,ratingMotion,index->{
            if(index!=category){category=index;requestSalesTransition();loadReport(true);}
        }),7);
        LinearLayout panel=col();add(body,panel,0);
        if(busy){add(panel,new SalesLoading(this,tab,"Загружаем данные…"),9);animateSalesContent(panel,false);return;}
        if(report==null){add(panel,btn("Повторить загрузку",false,this::loadReport),8);animateSalesContent(panel,true);return;}
        if(tab==0)new SalesOverview(this,report,periods[0],!selected.isEmpty(),mixChecks).draw(panel,LocalDate.now(PilotFilters.MSK));else if(tab==1)plans(panel);else rating(panel);
        animateSalesContent(panel,true);
    }
    private static List<JSONObject> rows(JSONArray a){
        List<JSONObject> result=new ArrayList<>();for(int i=0;i<a.length();i++){JSONObject row=a.optJSONObject(i);if(row!=null)result.add(row);}return result;
    }
    private String number(Double value){
        if(value==null)return "—";NumberFormat f=NumberFormat.getNumberInstance(RU);f.setMaximumFractionDigits(1);return f.format(value);
    }
    private String money(Double value){return value==null?"—":number(value)+" ₽";}
    private void plans(LinearLayout body){
        new SalesPlans(this,report,periods[1],!selected.isEmpty(),"hall".equals(kitchen)).draw(body);
    }
    void loadPlanBreakdown(AlertDialog owner,String key,LocalDate from,LocalDate to,
                           java.util.function.Consumer<JSONObject> ready,Runnable unavailable){
        if(!active()||!grant||key.isEmpty()){unavailable.run();return;}
        boolean isToday=from.equals(to)&&from.equals(LocalDate.now(PilotFilters.MSK));
        String access=token;
        run(()->{
            JSONObject input=new JSONObject().put("mobile_summary",true).put("channel","all")
                .put("restaurant_key",key).put("period",isToday?"1d":"custom");
            if(!isToday)input.put("date_from",from.toString()).put("date_to",to.toString());
            return read(NativeHttp.Route.OVERVIEW,access,input);
        },body->{if(popup==owner&&owner.isShowing())ready.accept(body);},error->{
            if(code(error)==401||code(error)==403){owner.dismiss();reportFailure(error);}
            else if(popup==owner&&owner.isShowing())unavailable.run();
        });
    }
    private void rating(LinearLayout body){
        boolean configured=report.optBoolean("configured");
        LinearLayout goal=card(0xfff9f1ef), goalRow=new LinearLayout(this);
        goalRow.setGravity(Gravity.CENTER_VERTICAL);
        Double target=PilotData.value(report,"period_goal");
        goalRow.addView(text("Цель на ресторан",14,INK,true),new LinearLayout.LayoutParams(0,-2,1));
        TextView goalValue=text(target==null?"—":number(target)+" шт.",18,INK,true);
        goalValue.setGravity(Gravity.END);
        goalRow.addView(goalValue,new LinearLayout.LayoutParams(-2,-2));
        add(goal,goalRow,0);add(body,goal,8);
        List<JSONObject> listing=rows(PilotData.array(report,"rows"));
        if(!configured)label(body,"Товары категории или кассовый канал ещё не настроены.",13,7,false);
        else if(listing.stream().anyMatch(row->PilotData.value(row,"quantity")==null)){
            label(body,"Данные за выбранный период ещё не полные.",13,7,false);
        }
        LinearLayout table=card(WHITE), headings=new LinearLayout(this);
        headings.setGravity(Gravity.CENTER_VERTICAL);
        headings.addView(text("Ресторан",12,MUTED,true),new LinearLayout.LayoutParams(0,-2,1));
        Button orderButton=new Button(this);
        orderButton.setText("Продано");
        orderButton.setAllCaps(false);
        orderButton.setTextSize(12);
        orderButton.setTextColor(listing.isEmpty()?MUTED:RED);
        orderButton.setGravity(Gravity.END|Gravity.CENTER_VERTICAL);
        orderButton.setMinimumWidth(dp(48));orderButton.setMinWidth(dp(48));
        orderButton.setMinimumHeight(dp(44));orderButton.setMinHeight(dp(44));
        orderButton.setPadding(dp(7),0,0,0);
        orderButton.setStateListAnimator(null);
        new SalesControls(this).actionStyle(orderButton,WHITE,0,5);
        orderButton.setContentDescription(descending?"Продано, от большего к меньшему":"Продано, от меньшего к большему");
        orderButton.setEnabled(!listing.isEmpty());
        orderButton.setOnClickListener(v->{descending=!descending;renderKeepingPosition();});
        headings.addView(orderButton,new LinearLayout.LayoutParams(-2,-2));
        add(table,headings,0);
        Comparator<Double> order=descending?Comparator.reverseOrder():Comparator.naturalOrder();
        java.text.Collator alphabet=java.text.Collator.getInstance(RU);
        listing.sort((a,b)->{
            int compared=Comparator.nullsLast(order).compare(PilotData.value(a,"quantity"),PilotData.value(b,"quantity"));
            return compared!=0?compared:alphabet.compare(a.optString("name"),b.optString("name"));
        });
        for(JSONObject row:listing){
            Double q=PilotData.value(row,"quantity");View divider=new View(this);divider.setBackgroundColor(LINE);
            table.addView(divider,new LinearLayout.LayoutParams(-1,dp(1)));
            LinearLayout item=new LinearLayout(this);item.setGravity(Gravity.CENTER_VERTICAL);item.setMinimumHeight(dp(44));
            item.setPadding(0,dp(5),0,dp(5));
            item.addView(text(row.optString("name","Ресторан"),14,INK,true),new LinearLayout.LayoutParams(0,-2,1.35f));
            int tone=q==null?MUTED:target==null?INK:q>=target?0xff16704b:RED;
            TextView value=text(q==null?"Нет данных":number(q)+" шт.",13,tone,true);value.setGravity(Gravity.END);
            item.addView(value,new LinearLayout.LayoutParams(0,-2,1));add(table,item,1);
        }
        if(listing.isEmpty())label(table,configured?"Нет доступных ресторанов.":"Категория не настроена в Sales.",13,6,false);
        add(body,table,8);
    }
    void showSalesDialog(AlertDialog dialog){
        if(!alive()||suspended)return;
        dismissPopup();
        popup=dialog;
        dialog.setOnDismissListener(ignored->{if(popup==dialog)popup=null;});
        Window window=dialog.getWindow();
        if(window!=null)SalesDialog.prepare(this,window);
        dialog.show();
    }
    SalesControls.SwitchMotion salesMixMotion(){return mixMotion;}
    void salesMixChanged(boolean checks){mixChecks=checks;}
    private void openControl(){
        if(!controlPermit||!active()||busy||sales||controlScreen!=null||ordersScreen!=null||medbooks!=null)return;
        controlScreen=new ControlScreen(this,this::callControl,tab->{homeTab=tab;workspace();},
            name,homePermit==null?"":homePermit.optString("position",""));
        controlScreen.start();
    }
    private void callControl(NativeHttp.Route route,JSONObject args,ControlScreen.Result ok,
                             java.util.function.IntConsumer onError){
        if(!controlPermit||controlScreen==null||!active())return;
        ControlScreen expected=controlScreen;String key=token;
        run(()->read(route,key,args),response->{
            if(controlScreen==expected&&controlPermit&&active())ok.accept(response);
        },error->{
            if(controlScreen!=expected||!active())return;
            int http=code(error);
            if(http==401){clear("Сессия истекла. Войдите снова.");return;}
            if(http==403||http==404&&route==NativeHttp.Route.CONTROL_LIST){
                workspace();return;
            }
            onError.accept(Math.max(0,http));
        });
    }
    private boolean territoryPresentation(){
        return "territory_manager".equals(homeRole);
    }
    private void openOrders(){
        if(!ordersPermit||!active()||busy||sales||ordersScreen!=null)return;
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        ordersScreen=new OrdersScreen(this,this::callOrders,()->{
            ordersScreen=null;homeTab=0;workspace();
        },ownerOrders,territoryPresentation());
        ordersScreen.start();
    }
    private void callOrders(NativeHttp.Route route,JSONObject args,OrdersScreen.Result ok,
                            java.util.function.IntConsumer onError){
        if(!ordersPermit||ordersScreen==null||!active())return;
        OrdersScreen expected=ordersScreen;
        String key=token;
        run(()->read(route,key,args),response->{
            if(ordersScreen!=expected||!ordersPermit||!active())return;
            ok.accept(response.getJSONObject("data"));
        },error->{
            if(ordersScreen!=expected)return;
            int http=code(error);
            if(http==401){clear("Сессия истекла. Войдите снова.");return;}
            if(http==403||http==404&&route==NativeHttp.Route.ORDERS_SETUP){
                dismissPopup();ordersScreen=null;ordersPermit=false;
                status="Заказы недоступны на устройстве.";render();return;
            }
            onError.accept(Math.max(0,http));
        });
    }
    private void openMedbooks(){
        if(!medbooksPermit||!active()||busy||sales||ordersScreen!=null||medbooks!=null)return;
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        medbooks=new MedbooksScreen(this,this::callMedbooks,()->{homeTab=0;workspace();});
        medbooks.start();
    }
    private void callMedbooks(NativeHttp.Route route,JSONObject args,MedbooksScreen.Result ok,
                              java.util.function.IntConsumer onError){
        if(!medbooksPermit||medbooks==null||!active())return;
        MedbooksScreen expected=medbooks;String key=token;
        run(()->read(route,key,args),response->{
            if(medbooks==expected&&medbooksPermit&&active())ok.accept(response);
        },error->{
            if(medbooks!=expected)return;
            int http=code(error);
            if(http==401){clear("Сессия истекла. Войдите снова.");return;}
            if(http==403||http==404&&route==NativeHttp.Route.MEDBOOKS_LIST){
                workspace();return;
            }
            onError.accept(Math.max(0,http));
        });
    }
    // Only future compatible clients receive this explicit contract; other
    // notification payloads retain the established home-only dialog.
    private boolean showPointNotice(JSONObject item,String checked){
        if(!weekPermit||!active()||!Objects.equals(checked,token))return false;
        String point=item.optString("restaurant").trim(), week=item.optString("week");
        if(point.isEmpty()||!item.has("cancelled_at_point")
                ||!(item.opt("cancelled_at_point") instanceof Boolean)
                ||(!"current".equals(week)&&!"next".equals(week)))return false;
        LocalDate day;
        try{day=LocalDate.parse(item.optString("day"));}catch(Exception e){return false;}
        JSONArray shifts=item.optJSONArray("point_shifts");
        if(shifts==null||shifts.length()<1||shifts.length()>16)return false;
        boolean cancelled=item.optBoolean("cancelled_at_point");
        StringBuilder text=new StringBuilder(day.toString()).append("\n").append(point);
        for(int i=0;i<shifts.length();i++){
            JSONObject row=shifts.optJSONObject(i);
            if(row==null||!point.equals(row.optString("restaurant"))||row.optString("position").trim().isEmpty())return false;
            Object a=row.opt("start"),b=row.opt("end");
            if(!(a instanceof Integer)||!(b instanceof Integer))return false;
            int start=(Integer)a,end=(Integer)b;
            if(start<0||start>=end||end>1440)return false;
            text.append("\n").append(shiftTime(start)).append(" — ").append(shiftTime(end))
                .append(", ").append(row.optString("position"));
        }
        showSalesDialog(new AlertDialog.Builder(this).setTitle(cancelled?"Отмена смены в ресторане":"Изменение смены в ресторане")
            .setMessage(text.toString()).setNegativeButton("Закрыть",null)
            .setPositiveButton("Открыть расписание",(d,w)->{
                if(active()&&Objects.equals(checked,token))openWeek("next".equals(week),day);
            }).create());
        return true;
    }
    private void openWeek(boolean next){openWeek(next,null);}
    private void openWeek(boolean next,LocalDate requestedDay){
        if(!weekPermit||!active()||busy||sales||ordersScreen!=null||medbooks!=null
                ||teamScreen!=null||controlScreen!=null)return;
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        PersonalWeek current=new PersonalWeek(this,next,this::workspace,this::openWeek,requestedDay);
        weekScreen=current;
        String key=token;
        NativeHttp.Route route=next?NativeHttp.Route.WEEK_NEXT:NativeHttp.Route.WEEK_CURRENT;
        run(()->read(route,key,null), data->{
            if(weekScreen==current&&weekPermit&&active())current.render(data);
        }, error->{
            if(weekScreen!=current)return;
            int http=code(error);
            if(http==401){clear("Сессия истекла. Войдите снова.");return;}
            if(http==403||http==404){workspace();return;}
            current.failed();
        });
    }
    private void leaveTeamSchedule(){
        homeTab=0;restoreTeamScheduleFocus=true;managerScheduleResume=null;workspace();
    }
    private void openTeamSchedule(){
        if(managerScheduleV7Permit){openManagerSchedule(null);return;}
        if(!teamSchedulePermit||!active()||busy||sales||teamScheduleScreen!=null||weekScreen!=null
                ||ordersScreen!=null||medbooks!=null||teamScreen!=null||controlScreen!=null)return;
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        vitrine.bind(null,false);
        // Force recreation of the home container on returning from this separate content view.
        homeFrame=null;homeDock=null;homeContent=null;homeContentTab=-1;
        teamScheduleScreen=new TeamScheduleScreen(this,this::leaveTeamSchedule,this::loadTeamSchedule,this::loadTeamFacts);
        teamScheduleScreen.open();
    }
    private void openManagerSchedule(ManagerScheduleV7.Selection resume){
        if(!managerScheduleV7Permit||!active()||busy||sales||managerScheduleV7!=null||teamScheduleScreen!=null
                ||weekScreen!=null||ordersScreen!=null||medbooks!=null||teamScreen!=null||controlScreen!=null)return;
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        vitrine.bind(null,false);homeFrame=null;homeDock=null;homeContent=null;homeContentTab=-1;
        managerScheduleV7=new ManagerScheduleV7(this,this::leaveTeamSchedule,this::loadManagerDay,resume,managerScheduleOwn,managerScheduleFacts);
        managerScheduleV7.open();
    }
    private void loadManagerDay(String day,String restaurant,boolean planOnly,int request){
        ManagerScheduleV7 screen=managerScheduleV7;
        String checked=token;
        run(()->{
            JSONObject input=new JSONObject().put("date",day);
            if(planOnly)input.put("plan_only",true);
            if(restaurant!=null)input.put("restaurant",restaurant);
            return read(NativeHttp.Route.TEAM_SCHEDULE_V7,checked,input);
        },response->{
            if(managerScheduleV7!=screen||!screen.accepts(request)||!Objects.equals(checked,token)
                    ||!managerScheduleV7Permit||!active())return;
            screen.render(response);
        },error->{
            if(managerScheduleV7!=screen||!screen.accepts(request)||!Objects.equals(checked,token))return;
            int http=code(error);
            if(http==401){clear("Сессия истекла. Войдите снова.");return;}
            if(http==403||http==404){leaveTeamSchedule();return;}
            screen.failed();
        });
    }
    private void loadTeamSchedule(String restaurant,String week,int screenRevision){
        TeamScheduleScreen screen=teamScheduleScreen;
        String credential=token;
        run(()->{
            JSONObject body=new JSONObject();
            if(restaurant!=null)body.put("restaurant",restaurant).put("week",week);
            return read(NativeHttp.Route.TEAM_SCHEDULE,credential,body);
        },data->{
            if(teamScheduleScreen!=screen||!screen.accepts(screenRevision)||!Objects.equals(credential,token)
                    ||!teamSchedulePermit||!active())return;
            if(restaurant==null)screen.restaurants(data);else screen.week(data);
        },error->{
            if(teamScheduleScreen!=screen||!screen.accepts(screenRevision)||!Objects.equals(credential,token))return;
            int http=code(error);
            if(http==401){clear("Сессия истекла. Войдите снова.");return;}
            if(http==403||http==404){leaveTeamSchedule();return;}
            screen.failed();
        });
    }
    private void loadTeamFacts(String restaurant,String week,String day,int requestId){
        TeamScheduleScreen screen=teamScheduleScreen;
        String credential=token;
        run(()->read(NativeHttp.Route.TEAM_ATTENDANCE_DAY,credential,new JSONObject()
                .put("restaurant",restaurant).put("week",week).put("attendance_date",day)),data->{
            if(teamScheduleScreen!=screen||!screen.acceptsFact(requestId)||!Objects.equals(credential,token)
                    ||!teamSchedulePermit||!active())return;
            screen.factResult(restaurant,day,data);
        },error->{
            if(teamScheduleScreen!=screen||!screen.acceptsFact(requestId)||!Objects.equals(credential,token))return;
            int status=code(error);
            if(status==401){clear("Сессия истекла. Войдите снова.");return;}
            screen.factFailed(status);
        });
    }
    private void openTeam(){
        if(!teamPermit||!active()||busy||sales||ordersScreen!=null||medbooks!=null||teamScreen!=null)return;
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        TeamScreen current=new TeamScreen(this,()->{homeTab=0;workspace();},
            territoryPresentation()?tab->{homeTab=tab;workspace();}:null,WokkerHome.has(homePermit,"directory"));
        teamScreen=current;String key=token;
        current.loading();
        run(()->read(NativeHttp.Route.TEAM,key,null), data->{
            if(teamScreen==current&&teamPermit&&active())current.render(data);
        }, error->{
            if(teamScreen!=current)return;
            int http=code(error);
            if(http==401){clear("Сессия истекла. Войдите снова.");return;}
            if(http==403||http==404){workspace();return;}
            current.failed(()->{teamScreen=null;openTeam();});
        });
    }
    private void home(){if(sales){sales=false;homeTab=0;workspace();}}
    @Override public void onBackPressed(){
        if(controlScreen!=null){controlScreen.back();return;}
        if(ordersScreen!=null){ordersScreen.back();return;}
        if(medbooks!=null){medbooks.back();return;}
        if(managerScheduleV7!=null){managerScheduleV7.back();return;}
        if(teamScheduleScreen!=null){leaveTeamSchedule();return;}
        if(weekScreen!=null||teamScreen!=null){homeTab=0;workspace();return;}
        if(sales)home();else if(token!=null&&!busy&&homeTab!=0)selectHomeTab(0);else super.onBackPressed();
    }
}

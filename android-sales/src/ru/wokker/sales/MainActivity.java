package ru.wokker.sales;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.res.ColorStateList;
import android.graphics.*;
import android.graphics.drawable.GradientDrawable;
import android.os.*;
import android.text.InputType;
import android.view.*;
import android.view.inputmethod.InputMethodManager;
import android.widget.*;
import org.json.*;
import java.text.NumberFormat;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.concurrent.*;

public final class MainActivity extends Activity {
    private static final int PAPER=0xfff4f7fb, INK=0xff172338, MUTED=0xff4f6077, RED=0xffbc2335,
        LIGHT=0xfffff0f2, LINE=0xffdce4ee, GREEN=0xff14734d, WHITE=0xffffffff;
    private static final String[] PERIODS={"Сегодня","Вчера","7 дней","30 дней","Свои даты"};
    private static final String[] TABS={"Обзор","Рестораны","План и факт","Рейтинг","Ещё"};
    private static final Locale RU=new Locale("ru","RU");
    private static final ZoneId MSK=ZoneId.of("Europe/Moscow");
    private final ExecutorService calls=Executors.newFixedThreadPool(2);
    private SessionVault vault;
    private final Handler timer=new Handler(Looper.getMainLooper());
    private LinearLayout shell, area, pane;
    private ScrollView scroll;
    private TextView status, liveAmount, liveStamp;
    private String session, planChannel="all";
    private String selectedName="";
    private boolean picking, accumulated;
    private JSONArray directory=new JSONArray();
    private LinkedHashSet<String> selected=new LinkedHashSet<>();
    private JSONObject current;
    private int tab, period; private volatile int version;
    private boolean foreground, busy, rootDrawn;
    private LocalDate start, end;
    private final Runnable tick=new Runnable() {
        public void run() {
            if(foreground && session!=null && tab==0 && period==0 && !busy && liveAmount!=null) refreshLive();
            if(foreground) timer.postDelayed(this,60000);
        }
    };
    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        getWindow().setStatusBarColor(PAPER);
        getWindow().setNavigationBarColor(PAPER);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        vault=new SessionVault(this);
        if(vault.has())restore();else login("");
    }
    @Override protected void onStart(){super.onStart();foreground=true;timer.postDelayed(tick,60000);}
    @Override protected void onStop(){foreground=false;timer.removeCallbacks(tick);super.onStop();}
    @Override protected void onDestroy(){version++;timer.removeCallbacksAndMessages(null);calls.shutdownNow();session=null;super.onDestroy();}
    @Override public void onBackPressed(){if(session!=null && tab!=0){tab=0;showAndLoad();}else super.onBackPressed();}
    private int dp(float v){return Math.round(v*getResources().getDisplayMetrics().density);}
    private GradientDrawable bg(int color,int radius,boolean border){
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));if(border)d.setStroke(dp(1),LINE);return d;
    }
    private LinearLayout col(){LinearLayout a=new LinearLayout(this);a.setOrientation(LinearLayout.VERTICAL);return a;}
    private TextView label(String t,int size,int c,boolean heavy){
        TextView a=new TextView(this);a.setText(t);a.setTextSize(size);a.setTextColor(c);
        a.setBreakStrategy(android.text.Layout.BREAK_STRATEGY_HIGH_QUALITY);a.setHyphenationFrequency(android.text.Layout.HYPHENATION_FREQUENCY_NORMAL);
        if(heavy)a.setTypeface(Typeface.DEFAULT,Typeface.BOLD);return a;
    }
    private void pad(View v,int n){v.setPadding(dp(n),dp(n),dp(n),dp(n));}
    private void put(LinearLayout v,View w,int gap){LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(gap);v.addView(w,p);}
    private Button btn(String t,boolean active,Runnable click){
        Button b=new Button(this);b.setAllCaps(false);b.setText(t);b.setTextSize(14);b.setTextColor(active?RED:INK);
        b.setMinHeight(dp(48));b.setMinimumHeight(dp(48));b.setSingleLine(false);
        b.setBackground(new android.graphics.drawable.RippleDrawable(ColorStateList.valueOf(0x20a5253d),bg(active?LIGHT:WHITE,14,!active),null));
        b.setPadding(dp(9),dp(8),dp(9),dp(8));b.setOnClickListener(v->click.run());return b;
    }
    private boolean spacious(){return getResources().getConfiguration().screenWidthDp>=360 && getResources().getConfiguration().fontScale<=1.22f;}
    private void row(LinearLayout parent,int gap,View... children){
        LinearLayout l=new LinearLayout(this);l.setOrientation(spacious()?LinearLayout.HORIZONTAL:LinearLayout.VERTICAL);
        for(int i=0;i<children.length;i++){View view=children[i];
            LinearLayout.LayoutParams p=spacious()?new LinearLayout.LayoutParams(0,-2,1):new LinearLayout.LayoutParams(-1,-2);
            if(i>0){if(spacious())p.setMarginStart(dp(8));else p.topMargin=dp(6);}l.addView(view,p);
        }put(parent,l,gap);
    }
    private LinearLayout card(LinearLayout parent,int tint,int gap){LinearLayout c=col();pad(c,15);c.setBackground(bg(tint,18,tint==WHITE));put(parent,c,gap);return c;}
    private void prepare(){
        shell=col();shell.setBackgroundColor(PAPER);
        shell.setOnApplyWindowInsetsListener((v,i)->{
            if(Build.VERSION.SDK_INT>=30){android.graphics.Insets a=i.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout()|WindowInsets.Type.ime());
                v.setPadding(a.left,a.top,a.right,a.bottom);}
            return i;
        });
        if(Build.VERSION.SDK_INT>=30)getWindow().setDecorFitsSystemWindows(false);
        scroll=new ScrollView(this);scroll.setFillViewport(true);area=col();pad(area,16);
        scroll.addView(area,new ScrollView.LayoutParams(-1,-2));shell.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));setContentView(shell);
        shell.requestApplyInsets();
    }
    private EditText field(String hint,boolean secret){
        EditText f=new EditText(this);f.setHint(hint);f.setContentDescription(hint);f.setSingleLine();
        f.setTextSize(16);f.setInputType(InputType.TYPE_CLASS_TEXT|(secret?InputType.TYPE_TEXT_VARIATION_PASSWORD:InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD));
        f.setSaveEnabled(false);if(Build.VERSION.SDK_INT>=26)f.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        f.setTextColor(INK);f.setHintTextColor(MUTED);f.setMinHeight(dp(52));pad(f,12);f.setBackground(bg(WHITE,12,true));return f;
    }
    private void restore(){
        final int run=++version;
        prepare();brand();
        put(area,label("Открываем WOKKER Sales",24,INK,true),20);
        TextView note=label("Восстанавливаем вход…",15,MUTED,false);put(area,note,7);
        calls.execute(()->{
            String recovered=vault.read();
            runOnUiThread(()->{
                if(run!=version)return;
                if(recovered==null){login("");return;}
                session=recovered;
                // The first authenticated dashboard verifies the token and access.
                // No local business data is read or displayed before it succeeds.
                showAndLoad();
            });
        });
    }
    private void login(String notice){
        rootDrawn=false;version++;session=null;current=null;directory=new JSONArray();selected.clear();selectedName="";picking=false;busy=false;
        liveAmount=null;liveStamp=null;tab=0;period=0;planChannel="all";prepare();
        brand();
        put(area,label("Продажи сети",32,INK,true),20);
        put(area,label("Вход для сотрудников с доступом к Sales",16,MUTED,false),5);
        LinearLayout c=card(area,WHITE,20);EditText user=field("Логин",false), pass=field("Пароль",true);
        put(c,user,0);put(c,pass,10);TextView msg=label(notice,14,RED,false);msg.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        final Button[] go=new Button[1];
        Runnable action=()->{
            if(busy)return;
            String name=user.getText().toString().trim(),pw=pass.getText().toString();
            if(name.isEmpty()||pw.isEmpty()){msg.setText("Введи логин и пароль.");return;}
            int generation=++version;busy=true;go[0].setEnabled(false);msg.setText("Входим…");pass.setText("");
            ((InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(user.getWindowToken(),0);
            calls.execute(()->{
                try {
                    JSONObject reply=SalesApi.post(SalesApi.Route.LOGIN,null,SalesApi.body("login",name,"password",pw));
                    String token=reply.getString("token");if(token.isEmpty())throw new IllegalStateException();
                    if(generation!=version)return;
                    boolean saved=vault.save(token);
                    runOnUiThread(()->{if(generation!=version)return;session=token;busy=false;showAndLoad();if(!saved)Toast.makeText(this,"Не удалось сохранить вход на этом устройстве",Toast.LENGTH_LONG).show();});
                }catch(Exception e){runOnUiThread(()->{if(generation!=version)return;busy=false;go[0].setEnabled(true);msg.setText(loginError(e));});}
            });
        };
        go[0]=btn("Войти",true,action);pass.setImeOptions(android.view.inputmethod.EditorInfo.IME_ACTION_DONE);
        pass.setOnEditorActionListener((w,id,key)->{if(id==android.view.inputmethod.EditorInfo.IME_ACTION_DONE){action.run();return true;}return false;});
        put(c,go[0],12);put(c,msg,8);
    }
    private String loginError(Exception e){
        int n=e instanceof SalesApi.Failure?((SalesApi.Failure)e).code:0;
        if(n==401||n==400)return "Проверь логин и пароль.";
        if(n==403)return "Доступ к Sales не назначен. Обратись к администратору.";
        if(n==429)return "Слишком много попыток. Повтори позже.";
        return "Не удалось связаться с Sales. Проверь интернет и повтори.";
    }
    private void logout(){
        String token=session;vault.clear();login("");if(token==null)return;
        calls.execute(()->{try{SalesApi.post(SalesApi.Route.LOGOUT,token,SalesApi.body());}
            catch(Exception e){runOnUiThread(()->{if(!isFinishing()&&session==null&&!rootDrawn)Toast.makeText(this,"Выход на телефоне выполнен. Сервер не подтвердил завершение сессии.",Toast.LENGTH_LONG).show();});}});
    }
    private LocalDate today(){return LocalDate.now(MSK);}
    private LocalDate to(){return period==4?end:period==1?today().minusDays(1):today();}
    private LocalDate from(){return period==4?start:to().minusDays(period==2?6:period==3?29:0);}
    private String date(LocalDate d){return d.format(DateTimeFormatter.ofPattern("dd.MM.yyyy",RU));}
    private String span(){return from().equals(to())?date(from()):date(from())+" — "+date(to());}
    private void brand(){
        LinearLayout header=new LinearLayout(this);header.setGravity(Gravity.CENTER_VERTICAL);
        TextView mark=label("W",18,WHITE,true);mark.setGravity(Gravity.CENTER);mark.setBackground(bg(RED,10,false));
        header.addView(mark,new LinearLayout.LayoutParams(dp(32),dp(32)));
        LinearLayout.LayoutParams nameP=new LinearLayout.LayoutParams(0,-2,1);nameP.setMarginStart(dp(9));
        header.addView(label("WOKKER Sales",19,INK,true),nameP);put(area,header,0);
    }
    private void divider(LinearLayout parent,int gap){
        View line=new View(this);line.setBackgroundColor(LINE);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(1));p.topMargin=dp(gap);parent.addView(line,p);
    }
    private void showAndLoad(){
        if(session==null)return;
        ++version;busy=false;picking=false;rootDrawn=true;current=null;liveAmount=null;liveStamp=null;prepare();
        brand();divider(area,11);
        put(area,label(tab<=2?span().toUpperCase(RU):"WOKKER SALES",11,MUTED,true),11);
        put(area,label(tab==0?"Обзор продаж":TABS[tab],28,INK,true),3);
        if(tab<=2){
            LinearLayout dates=col();pad(dates,3);dates.setBackground(bg(0xffedf2f7,14,true));
            if(getResources().getConfiguration().screenWidthDp>=360 && getResources().getConfiguration().fontScale<=1.12f){
                LinearLayout group=new LinearLayout(this);
                for(int i=0;i<5;i++){Button b=periodButton(i);b.setTextSize(11);b.setPadding(dp(2),dp(6),dp(2),dp(6));group.addView(b,new LinearLayout.LayoutParams(0,-2,1));}
                put(dates,group,0);
            }else{
                row(dates,0,periodButton(0),periodButton(1),periodButton(2));
                row(dates,5,periodButton(3),periodButton(4));
            }
            put(area,dates,11);
            LinearLayout scope=new LinearLayout(this);scope.setGravity(Gravity.CENTER_VERTICAL);
            Button filter=btn(pickerLabel(),false,this::picker);filter.setGravity(Gravity.CENTER_VERTICAL|Gravity.START);
            Button refresh=btn("↻",false,this::showAndLoad);refresh.setContentDescription("Обновить");refresh.setTextSize(20);
            scope.addView(filter,new LinearLayout.LayoutParams(0,-2,1));
            LinearLayout.LayoutParams rp=new LinearLayout.LayoutParams(dp(49),-2);rp.setMarginStart(dp(6));scope.addView(refresh,rp);put(area,scope,9);
        }
        status=label(tab<=2?"Загружаем выручку…":"",13,MUTED,false);status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        put(area,status,5);if(tab>2)status.setVisibility(View.GONE);
        pane=col();put(area,pane,0);
        if(tab<=2){LinearLayout placeholder=card(pane,WHITE,6);put(placeholder,label("Товарооборот",15,MUTED,true),0);ProgressBar progress=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);progress.setIndeterminate(true);put(placeholder,progress,8);}
        LinearLayout nav=new LinearLayout(this);nav.setOrientation(LinearLayout.HORIZONTAL);pad(nav,4);nav.setBackgroundColor(WHITE);
        String[] small={"Обзор","Точки","План","Рейтинг","Ещё"};
        for(int i=0;i<TABS.length;i++){final int index=i;
            LinearLayout chip=col();chip.setGravity(Gravity.CENTER);chip.setMinimumHeight(dp(53));chip.setFocusable(true);chip.setClickable(true);
            chip.setContentDescription(TABS[i]);chip.setSelected(tab==i);
            chip.setBackground(new android.graphics.drawable.RippleDrawable(ColorStateList.valueOf(0x20bc2335),bg(tab==i?LIGHT:WHITE,13,false),null));
            NavGlyph glyph=new NavGlyph(i,tab==i?RED:MUTED);chip.addView(glyph,new LinearLayout.LayoutParams(dp(20),dp(20)));
            TextView word=label(spacious()?TABS[i]:small[i],10,tab==i?RED:MUTED,tab==i);word.setGravity(Gravity.CENTER);word.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);put(chip,word,2);
            chip.setAccessibilityDelegate(new View.AccessibilityDelegate(){@Override public void onInitializeAccessibilityNodeInfo(View host,android.view.accessibility.AccessibilityNodeInfo info){super.onInitializeAccessibilityNodeInfo(host,info);info.setClassName("android.widget.Button");}});
            chip.setOnClickListener(v->{if(tab!=index){tab=index;showAndLoad();}});
            LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-1,1);p.setMarginStart(dp(2));p.setMarginEnd(dp(2));nav.addView(chip,p);
        }shell.addView(nav,new LinearLayout.LayoutParams(-1,dp(60)));
        if(tab<=2)load();
        else if(tab==3){
            LinearLayout c=card(pane,WHITE,14);put(c,label("Рейтинг продаж",18,INK,true),0);
            put(c,label("Рабочий рейтинг ещё не подключён. Тестовые цифры здесь не показываем.",15,MUTED,false),6);
        }else{
            LinearLayout c=card(pane,WHITE,14);put(c,label("Аккаунт Sales",18,INK,true),0);
            put(c,label("Права и рестораны назначает администратор WOKKER.",14,MUTED,false),6);
            put(c,btn("Выйти из Sales",false,()->new AlertDialog.Builder(this).setTitle("Выйти из Sales?").setNegativeButton("Отмена",null).setPositiveButton("Выйти",(d,w)->logout()).show()),15);
        }
    }
    private final class NavGlyph extends View{
        final int index,color;final Paint brush=new Paint(Paint.ANTI_ALIAS_FLAG);
        NavGlyph(int i,int c){super(MainActivity.this);index=i;color=c;setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
        @Override protected void onDraw(Canvas c){c.save();c.scale(getWidth()/24f,getHeight()/24f);brush.setColor(color);brush.setStrokeWidth(1.65f);brush.setStyle(Paint.Style.STROKE);
            if(index==0){for(int y=3;y<=14;y+=11)for(int x=3;x<=14;x+=11)c.drawRoundRect(x,y,x+7,y+7,1.3f,1.3f,brush);}
            else if(index==1){c.drawRoundRect(4,8,20,20,2,2,brush);c.drawLine(4,11,20,11,brush);c.drawRect(10,14,14,20,brush);}
            else if(index==2){c.drawCircle(12,12,8,brush);c.drawCircle(12,12,4,brush);c.drawCircle(12,12,1,brush);}
            else if(index==3){c.drawRect(3,14,7,21,brush);c.drawRect(10,9,14,21,brush);c.drawRect(17,4,21,21,brush);}
            else{brush.setStyle(Paint.Style.FILL);for(int x=5;x<22;x+=7)c.drawCircle(x,12,1.55f,brush);}c.restore();}
    }
    private Button periodButton(int p){Button b=btn(PERIODS[p],period==p,()->{if(p==4)chooseDates();else if(period!=p){period=p;showAndLoad();}});b.setSelected(period==p);return b;}
    private void chooseDates(){
        LocalDate first=period==4?start:from(), last=period==4?end:to();
        askDate("Начало периода",first,a->askDate("Конец периода",last.isBefore(a)?a:last,b->{
            if(b.isBefore(a)||java.time.temporal.ChronoUnit.DAYS.between(a,b)>366){new AlertDialog.Builder(this).setTitle("Проверь даты").setMessage("Конец не раньше начала. Максимум 367 дней.").setPositiveButton("Понятно",null).show();return;}
            start=a;end=b;period=4;showAndLoad();
        }));
    }
    private interface DateChosen{void accept(LocalDate d);}
    private void askDate(String title,LocalDate d,DateChosen consumer){
        android.content.res.Configuration config=new android.content.res.Configuration(getResources().getConfiguration());
        config.setLocale(RU);
        android.content.Context localized=createConfigurationContext(config);
        int layout=getResources().getIdentifier("sales_date_picker","layout",getPackageName());
        DatePicker picker=(DatePicker)LayoutInflater.from(localized).inflate(layout,null);
        Calendar limit=Calendar.getInstance();
        LocalDate moscowToday=today();
        limit.set(moscowToday.getYear(),moscowToday.getMonthValue()-1,moscowToday.getDayOfMonth(),12,0,0);
        picker.setMaxDate(limit.getTimeInMillis());
        picker.init(d.getYear(),d.getMonthValue()-1,d.getDayOfMonth(),null);
        new AlertDialog.Builder(this).setTitle(title).setView(picker).setNegativeButton("Отмена",null)
            .setPositiveButton("Готово",(dialog,which)->{
                picker.clearFocus();
                consumer.accept(LocalDate.of(picker.getYear(),picker.getMonth()+1,picker.getDayOfMonth()));
            }).show();
    }
    private String pickerLabel(){
        if(selected.isEmpty())return "Все рестораны";
        if(selected.size()==1&&!selectedName.isEmpty())return selectedName;
        return "Рестораны: "+selected.size();
    }
    private void picker(){
        if(picking||session==null)return;
        picking=true;int run=version;
        String token=session;int p=period;LocalDate first=from(),last=to();
        status.setVisibility(View.VISIBLE);status.setText("Загружаем список ресторанов…");
        calls.execute(()->{
            try{
                JSONObject input=SalesApi.body("directory_only",true);
                if(p!=0){input.put("date_from",first.toString());input.put("date_to",last.toString());}
                JSONArray entries=SalesApi.post(SalesApi.Route.RESTAURANTS,token,input).getJSONArray("data");
                runOnUiThread(()->{if(run!=version)return;picking=false;directory=entries;if(current!=null){status.setText("");status.setVisibility(View.GONE);}openPicker();});
            }catch(Exception e){runOnUiThread(()->{if(run==version){picking=false;if(e instanceof SalesApi.Failure&&(((SalesApi.Failure)e).code==401||((SalesApi.Failure)e).code==403)){failed(run,e);}else status.setText("Список ресторанов не загрузился. Нажми на фильтр ещё раз.");}});}
        });
    }
    private void openPicker(){
        ArrayList<String> keys=new ArrayList<>(),names=new ArrayList<>();
        for(int i=0;i<directory.length();i++){JSONObject o=directory.optJSONObject(i);if(o==null)continue;keys.add(o.optString("key"));names.add(o.optString("name"));}
        if(keys.isEmpty()){new AlertDialog.Builder(this).setTitle("Рестораны").setMessage("Нет доступных ресторанов за этот период.").setPositiveButton("Понятно",null).show();return;}
        LinkedHashSet<String> draft=new LinkedHashSet<>(selected);
        draft.retainAll(keys);
        boolean[] checked=new boolean[keys.size()];for(int i=0;i<checked.length;i++)checked[i]=draft.contains(keys.get(i));
        new AlertDialog.Builder(this).setTitle("Выбрать рестораны").setMultiChoiceItems(names.toArray(new String[0]),checked,(d,p,on)->{if(on)draft.add(keys.get(p));else draft.remove(keys.get(p));})
            .setNeutralButton("Все рестораны",(d,w)->{selected.clear();selectedName="";showAndLoad();})
            .setNegativeButton("Отмена",null).setPositiveButton("Применить",(d,w)->{
                selected=draft;selectedName=draft.size()==1?names.get(keys.indexOf(draft.iterator().next())):"";showAndLoad();
            }).show();
    }
    private void load(){
        final int run=++version,p=period,screen=tab;
        final String token=session, channel=planChannel;
        final LocalDate first=from(),last=to();
        final LinkedHashSet<String> selection=new LinkedHashSet<>(selected);
        busy=true;
        calls.execute(()->{
            try{
                if(run!=version)return;
                JSONArray keys=selection.isEmpty()?null:new JSONArray(selection);
                JSONObject body=SalesApi.body("restaurant_keys",keys,"channel",screen==2?channel:"all");
                String preset=p==0?"1d":p==2?"7d":p==3?"30d":"custom";
                body.put("date_from",first.toString());body.put("date_to",last.toString());
                if(screen==2)body.put("action","get");else{body.put("period",preset);if(p==0&&screen==0)body.put("live_turnover","include");}
                JSONObject data=SalesApi.post(screen==2?SalesApi.Route.PLANS:SalesApi.Route.DASHBOARD,token,body).getJSONObject("data");
                runOnUiThread(()->{if(run!=version)return;busy=false;current=data;if(!picking){status.setText("");status.setVisibility(View.GONE);}render();});
            }catch(Exception e){runOnUiThread(()->failed(run,e));}
        });
    }
    private void failed(int generation,Exception e){
        if(generation!=version)return;busy=false;
        int n=e instanceof SalesApi.Failure?((SalesApi.Failure)e).code:0;
        if(n==401||n==403){vault.clear();login("Сессия завершена или доступ к Sales отозван.");return;}
        status.setVisibility(View.VISIBLE);if(current==null&&pane!=null)pane.removeAllViews();status.setText("Не удалось обновить данные. Проверь интернет и нажми «Обновить».");
    }
    private void refreshLive(){
        if(busy||session==null||current==null)return;
        final int run=version;final String token=session;
        final JSONArray keys=selected.isEmpty()?null:new JSONArray(selected);busy=true;
        calls.execute(()->{
            try{
                JSONObject response=SalesApi.post(SalesApi.Route.DASHBOARD,token,SalesApi.body("period","1d","channel","all","restaurant_keys",keys,"live_turnover","only"));
                JSONObject live=response.getJSONObject("data").getJSONObject("live_today");
                runOnUiThread(()->{
                    if(run!=version)return;busy=false;
                    if(liveAmount==null || liveStamp==null || current==null)return;
                    JSONObject old=obj(obj(current,"overview"),"live_today");
                    if(!live.optString("date").equals(old.optString("date"))||!live.optString("closed_revision").equals(old.optString("closed_revision"))){showAndLoad();return;}
                    liveAmount.setText(money(number(live,"turnover")));liveStamp.setText(updateText(live));if(!picking){status.setText("");status.setVisibility(View.GONE);}
                    try{current.getJSONObject("overview").put("live_today",live);}catch(JSONException ignored){}
                    if(channelPanel!=null){channelPanel.removeAllViews();renderChannels(channelPanel,array(live,"channels"),"sales");}
                });
            }catch(Exception e){runOnUiThread(()->failed(run,e));}
        });
    }
    private JSONObject obj(JSONObject source,String key){JSONObject o=source.optJSONObject(key);return o==null?new JSONObject():o;}
    private JSONArray array(JSONObject source,String key){JSONArray o=source.optJSONArray(key);return o==null?new JSONArray():o;}
    private Double number(JSONObject source,String key){double n=source.optDouble(key);return Double.isNaN(n)||Double.isInfinite(n)?null:n;}
    private String fmt(double n,int decimals){NumberFormat f=NumberFormat.getNumberInstance(RU);f.setMaximumFractionDigits(decimals);return f.format(n);}
    private String money(Double n){return n==null?"Нет данных":fmt(n,0)+" ₽";}
    private String compare(Double now,Double prior,boolean currency){
        if(now==null||prior==null)return "Нет сравнения";
        double d=now-prior;String text="Было "+(currency?money(prior):fmt(prior,0));
        return text+" · "+(d>0?"+":"")+fmt(d,currency?0:1)+(currency?" ₽":"")+(prior>0?" ("+(d>0?"+":"")+fmt(100*d/prior,1)+"%)":"");
    }
    private String deltaOnly(Double value,Double prior,boolean currency){
        if(value==null||prior==null)return "Нет сравнения";
        double d=value-prior;
        return (d>0?"+":d<0?"−":"")+fmt(Math.abs(d),0)+(currency?" ₽":" шт.")+
            (prior>0&&d!=0?" · "+(d>0?"+":"−")+fmt(100*Math.abs(d)/prior,1)+"%":"");
    }
    private int trendColor(Double value,Double prior){return value==null||prior==null||value.doubleValue()==prior.doubleValue()?MUTED:value>prior?GREEN:RED;}
    private String displayMetric(Double value,boolean currency){return currency?money(value):value==null?"Нет данных":fmt(value,0)+" шт.";}
    private LinearLayout metric(String title,Double value,Double prior,boolean currency){
        LinearLayout m=col();pad(m,11);m.setMinimumHeight(dp(83));m.setGravity(Gravity.CENTER_VERTICAL);
        m.setBackground(new android.graphics.drawable.RippleDrawable(ColorStateList.valueOf(0x20bc2335),bg(WHITE,13,true),null));
        put(m,label(title+"  ›",13,MUTED,true),0);put(m,label(displayMetric(value,currency),21,INK,true),3);
        put(m,label(deltaOnly(value,prior,currency),12,trendColor(value,prior),true),3);
        m.setClickable(true);m.setFocusable(true);
        m.setContentDescription(title+", "+displayMetric(value,currency)+", "+deltaOnly(value,prior,currency));
        m.setOnClickListener(v->{
            LinearLayout body=col();pad(body,19);
            put(body,label("Выбранный период",13,MUTED,false),0);
            put(body,label(displayMetric(value,currency),23,INK,true),5);
            put(body,label("Ранее: "+displayMetric(prior,currency),15,MUTED,false),13);
            put(body,label(deltaOnly(value,prior,currency),15,trendColor(value,prior),true),7);
            new AlertDialog.Builder(this).setTitle(title).setView(body).setPositiveButton("Закрыть",null).show();
        });
        return m;
    }
    private LinearLayout compareCell(String text,Double amount){
        LinearLayout cell=col();put(cell,label(text,11,MUTED,false),0);put(cell,label(money(amount),15,INK,true),3);return cell;
    }
    private LinearLayout comparisonCard(LinearLayout total,Double now,Double prior,int cutoff){
        LinearLayout box=card(total,WHITE,10);
        put(box,label("Сравнение",14,INK,true),0);
        put(box,label(cutoff>=0?String.format(RU,"Оба дня до %02d:00 МСК",cutoff):"За выбранный период",12,MUTED,false),2);
        TextView delta=label(deltaOnly(now,prior,true),12,trendColor(now,prior),true);
        delta.setBackground(bg(trendColor(now,prior)==GREEN?0xffeaf5ee:trendColor(now,prior)==RED?LIGHT:0xffeef2f6,8,false));
        delta.setPadding(dp(7),dp(5),dp(7),dp(5));
        LinearLayout actual=compareCell(period==0?"Сегодня":"Текущий период",now), previous=compareCell("Ранее",prior);
        if(spacious())row(box,5,actual,previous,delta);
        else{row(box,5,actual,previous);put(box,delta,6);}
        return box;
    }
    private String updateText(JSONObject live){String stamped=live.optString("loaded_at","");return stamped.isEmpty()?"Нет отметки о загрузке":"Последнее обновление: "+stamped+" МСК";}
    private LinearLayout channelPanel;
    private void render(){
        pane.removeAllViews();channelPanel=null;
        if(tab==2){plans();return;}
        JSONObject overview=obj(current,"overview"), prior=obj(overview,"previous_metrics"), live=obj(overview,"live_today");
        if(tab==1){restaurantRows(pane);return;}
        boolean hasLive=period==0&&live.has("date");
        LinearLayout total=card(pane,0xfff7f9fc,8);total.setBackground(bg(0xfff7f9fc,17,true));
        TextView headline=label("Товарооборот",15,INK,true);if(hasLive)headline.setContentDescription("Товарооборот сейчас");put(total,headline,0);
        liveAmount=label(money(hasLive?number(live,"turnover"):overview.optBoolean("has_data")?number(overview,"total_sales"):null),35,INK,true);put(total,liveAmount,5);
        liveStamp=label(hasLive?updateText(live):span(),13,MUTED,false);put(total,liveStamp,3);
        int cutoff=overview.optInt("cutoff_hour",-1);
        comparisonCard(total,overview.optBoolean("has_data")?number(overview,"total_sales"):null,number(prior,"total_sales"),cutoff);
        put(pane,label("Показатели",17,INK,true),12);
        row(pane,6,metric("Чеки",number(overview,"checks"),number(prior,"checks"),false),metric("Средний чек",number(overview,"avg_check"),number(prior,"avg_check"),true));
        JSONArray channels=array(current,"by_order_type");Double app=null,prevApp=null;
        for(int j=0;j<channels.length();j++){JSONObject item=channels.optJSONObject(j);if(item!=null&&"Приложение".equals(item.optString("type"))){app=number(item,"sales");prevApp=number(item,"previous_sales");break;}}
        View discount=metric("Скидки",number(overview,"discounts"),number(prior,"discounts"),true);
        if((app!=null&&app!=0)||(prevApp!=null&&prevApp!=0))row(pane,8,discount,metric("Приложение",app,prevApp,true));else put(pane,discount,8);
        LinearLayout chart=card(pane,WHITE,12);put(chart,label("Динамика ТО",17,INK,true),0);
        JSONObject series=obj(current,"turnover_chart");JSONArray points=array(series,"points");
        if(points.length()==0)put(chart,label("Нет данных за выбранный период",14,MUTED,false),7);
        else{
            Chart drawing=new Chart(points);
            LinearLayout modes=new LinearLayout(this);
            String units="hour".equals(series.optString("granularity"))||overview.optInt("period_days")==1?"По часам":"По дням";
            Button interval=btn(units,!accumulated,()->{}), sum=btn("Накопительно",accumulated,()->{});
            interval.setOnClickListener(v->{accumulated=false;interval.setTextColor(RED);sum.setTextColor(MUTED);drawing.invalidate();});
            sum.setOnClickListener(v->{accumulated=true;interval.setTextColor(MUTED);sum.setTextColor(RED);drawing.invalidate();});
            modes.addView(interval,new LinearLayout.LayoutParams(0,-2,1));modes.addView(sum,new LinearLayout.LayoutParams(0,-2,1));put(chart,modes,6);
            put(chart,drawing,8);
            put(chart,label("Красный: текущий период · синий: сравнение",12,MUTED,false),4);
            put(chart,btn("Данные графика",false,()->chartDetails(points)),8);
        }
        LinearLayout ch=card(pane,WHITE,12);put(ch,label("Структура продаж",17,INK,true),0);channelPanel=col();put(ch,channelPanel,0);
        renderChannels(channelPanel,hasLive?array(live,"channels"):channels,"sales");
        restaurantRows(pane);
    }
    private void chartDetails(JSONArray points){
        ArrayList<String> entries=new ArrayList<>();
        for(int i=0;i<points.length();i++){
            JSONObject o=points.optJSONObject(i);if(o==null)continue;
            Double n=o.optBoolean("has_data",true)?number(o,"total"):null;
            Double last=o.optBoolean("previous_has_data",true)?number(obj(o,"previous"),"total"):null;
            entries.add(o.optString("label")+"  ·  "+money(n)+"\nРанее: "+money(last));
        }
        new AlertDialog.Builder(this).setTitle("Данные графика").setItems(entries.toArray(new String[0]),null).setPositiveButton("Закрыть",null).show();
    }
    private void renderChannels(LinearLayout p,JSONArray data,String amount){
        int count=0;for(int i=0;i<data.length();i++){JSONObject o=data.optJSONObject(i);if(o==null)continue;Double n=number(o,amount);if(n==null||n==0)continue;
            String name=o.optString("type",o.optString("name"));if("Зал".equals(name))name="Касса";
            put(p,label(name+" · "+money(n),15,INK,true),10);count++;
        }if(count==0)put(p,label("Нет продаж в каналах за период",14,MUTED,false),8);
    }
    private void restaurantRows(LinearLayout p){
        LinearLayout c=card(p,WHITE,13);put(c,label("Товарооборот по ресторанам",17,INK,true),0);
        ArrayList<JSONObject> ordered=new ArrayList<>();JSONArray data=array(current,"by_restaurant");
        for(int i=0;i<data.length();i++){JSONObject o=data.optJSONObject(i);if(o!=null)ordered.add(o);}
        ordered.sort((a,b)->Double.compare(b.optDouble("total_sales",0),a.optDouble("total_sales",0)));
        if(ordered.isEmpty())put(c,label("Нет данных за выбранный период",14,MUTED,false),8);
        for(JSONObject r:ordered){
            LinearLayout item=card(c,PAPER,8);put(item,label(r.optString("name"),16,INK,true),0);put(item,label(money(number(r,"total_sales")),19,INK,true),4);
            final String key=r.optString("key");if(!key.isEmpty()&&!(selected.size()==1&&selected.contains(key)))put(item,btn("Открыть ресторан",false,()->{selected.clear();selected.add(key);selectedName=r.optString("name");tab=0;showAndLoad();}),5);
        }
        if(period==0)put(c,label("В этом списке только завершённые часы. Сумма за открытый час входит в «Товарооборот сейчас».",13,MUTED,false),10);
    }
    private void plans(){
        row(pane,10,btn("Весь ТО",planChannel.equals("all"),()->{if(!planChannel.equals("all")){planChannel="all";showAndLoad();}}),
            btn("Касса",planChannel.equals("hall"),()->{if(!planChannel.equals("hall")){planChannel="hall";showAndLoad();}}));
        JSONArray entries=array(current,"restaurants");int days=current.optInt("days",0);
        if(entries.length()==0)put(pane,label("Нет планов или факта за период",15,MUTED,false),12);
        for(int j=0;j<entries.length();j++){
            JSONObject o=entries.optJSONObject(j);if(o==null)continue;LinearLayout c=card(pane,WHITE,10);put(c,label(o.optString("name"),17,INK,true),0);
            int pd=o.optInt("plan_days"),ad=o.optInt("actual_days");
            Double p=number(o,"plan"),f=number(o,"actual");
            put(c,label("План: "+(p==null?"не задан":money(p))+"  ·  "+pd+"/"+days+" дн.",15,INK,false),7);
            put(c,label("Факт: "+money(f)+"  ·  "+ad+"/"+days+" дн.",15,INK,false),3);
            boolean full=p!=null&&f!=null&&pd==days&&ad==days&&days>0;
            put(c,label(full&&p>0?"Выполнение "+fmt(100*f/p,1)+"%":full?"План равен нулю":"Нет полного плана или факта",14,full&&p>0&&f>=p?GREEN:MUTED,true),5);
        }
    }
    private final class Chart extends View{
        final JSONArray items;final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
        Chart(JSONArray p){super(MainActivity.this);items=p;setContentDescription("График текущего периода и периода сравнения");setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_YES);}
        @Override protected void onMeasure(int w,int h){setMeasuredDimension(MeasureSpec.getSize(w),dp(110));}
        double[] values(JSONObject o){return new double[]{o.optBoolean("has_data",true)?o.optDouble("total",Double.NaN):Double.NaN,
                o.optBoolean("previous_has_data",true)?obj(o,"previous").optDouble("total",Double.NaN):Double.NaN};}
        @Override protected void onDraw(Canvas c){
            float left=dp(4), right=getWidth()-dp(4), top=dp(8), bottom=getHeight()-dp(8);
            paint.setColor(LINE);paint.setStrokeWidth(dp(1));for(int j=0;j<4;j++){float y=top+(bottom-top)*j/3;c.drawLine(left,y,right,y,paint);}
            double lower=0,upper=0;double[] sums={0,0};double[][] plotted=new double[items.length()][2];
            for(int i=0;i<items.length();i++){
                JSONObject o=items.optJSONObject(i);double[] point=o==null?new double[]{Double.NaN,Double.NaN}:values(o);
                for(int j=0;j<2;j++){double n=point[j];if(Double.isFinite(n)){
                    if(accumulated){sums[j]+=n;n=sums[j];}
                    lower=Math.min(lower,n);upper=Math.max(upper,n);
                }plotted[i][j]=n;}
            }
            if(upper==lower)upper=lower+1;float dx=(right-left)/Math.max(1,items.length()-1);
            for(int j=1;j>=0;j--){paint.setColor(j==0?RED:0xff536f90);paint.setStrokeWidth(dp(j==0?3:2));paint.setStrokeCap(Paint.Cap.ROUND);
                paint.setPathEffect(j==1?new DashPathEffect(new float[]{dp(4),dp(3)},0):null);float oldX=0,oldY=0;boolean filled=false;
                for(int i=0;i<items.length();i++){double n=plotted[i][j];
                    if(!Double.isFinite(n)){filled=false;continue;}float x=left+dx*i,y=(float)(bottom-(bottom-top)*(n-lower)/(upper-lower));
                    if(filled)c.drawLine(oldX,oldY,x,y,paint);else c.drawCircle(x,y,dp(2),paint);oldX=x;oldY=y;filled=true;
                }paint.setPathEffect(null);
            }
        }
    }
}

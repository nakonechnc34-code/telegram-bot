package ru.wokker.sales;

import android.animation.ObjectAnimator;
import android.animation.PropertyValuesHolder;
import android.animation.ValueAnimator;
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
import java.text.Collator;
import java.text.NumberFormat;
import java.time.*;
import java.time.format.DateTimeFormatter;
import java.util.*;
import java.util.concurrent.*;

public final class MainActivity extends Activity {
    private static final int PAPER=0xfff4f7fb, INK=0xff172338, MUTED=0xff4f6077, RED=0xffbc2335,
        LIGHT=0xfffff0f2, LINE=0xffdce4ee, GREEN=0xff14734d, WHITE=0xffffffff;
    private static final String[] PERIODS={"Сегодня","Вчера","7 дней","30 дней","Свои даты"};
    private static final String[] TABS={"Сводка","Рестораны","Рейтинг","Ещё"};
    private static final Locale RU=new Locale("ru","RU");
    private static final ZoneId MSK=ZoneId.of("Europe/Moscow");
    private final ExecutorService calls=Executors.newFixedThreadPool(2);
    private SessionVault vault;
    private final Handler timer=new Handler(Looper.getMainLooper());
    private LinearLayout shell, area, pane;
    private ScrollView scroll;
    private TextView status, liveAmount, liveStamp;
    private android.app.Dialog restaurantDetail;
    private static final int REST_INK=0xff25252b, REST_SUB=0xff5d5d67, REST_LINE=0xffe6e7ea;
    private static final int REST_RED=0xffa13b50, REST_GREEN=0xff28744f, REST_AMBER=0xff9d4f26;
    private Query meterQuery;
    private final Map<String,Integer> restaurantMeters=new HashMap<>();
    private String session, planChannel="all";
    private String selectedName="";
    private boolean picking;
    // Keep only recent, server-authorized payloads in RAM for this session.
    private final Map<Query,JSONObject> snapshots=new LinkedHashMap<>();
    private final Set<Query> pending=new HashSet<>(), errors=new HashSet<>();
    private final Map<Query,Long> fetchedAt=new HashMap<>();
    private Query shown;
    private static final class Query {
        final boolean restaurants; final int preset;
        boolean liveRestaurants(){return restaurants&&preset==0;} final LocalDate first,last;
        final SortedSet<String> keys; final String channel;
        Query(boolean restaurants,int preset,LocalDate first,LocalDate last,Set<String> keys,String channel){
            this.restaurants=restaurants;this.preset=preset;this.first=first;this.last=last;
            this.keys=new TreeSet<>(keys);this.channel=channel;
        }
        @Override public boolean equals(Object other){
            if(!(other instanceof Query))return false;
            Query q=(Query)other;
            return restaurants==q.restaurants&&preset==q.preset&&first.equals(q.first)&&last.equals(q.last)
                &&keys.equals(q.keys)&&channel.equals(q.channel);
        }
        @Override public int hashCode(){return Objects.hash(restaurants,preset,first,last,keys,channel);}
    }
    private Query query(){
        return new Query(tab==1,period,from(),to(),selected,tab==1?planChannel:"all");
    }
    private void save(Query key,JSONObject value){
        snapshots.remove(key);snapshots.put(key,value);fetchedAt.put(key,SystemClock.elapsedRealtime());
        while(snapshots.size()>6){
            Query oldest=snapshots.keySet().iterator().next();snapshots.remove(oldest);errors.remove(oldest);fetchedAt.remove(oldest);
        }
    }
    private JSONArray directory=new JSONArray();
    private LinkedHashSet<String> selected=new LinkedHashSet<>();
    private JSONObject current;
    private static final String[] RATING_KEYS={"starters", "extras", "topping", "lemonades"};
    private int ratingCategory = 2;
    private volatile int ratingSequence;
    private RatingBoard ratingBoard;
    private boolean ratingInFlight, ratingLoaded;
    private String ratingDay;

    private int tab, period; private volatile int version;
    private boolean foreground, busy, rootDrawn;
    private LocalDate start, end;
    private final int[] tabPeriods={0,0,0,0};
    private final LocalDate[] tabStarts=new LocalDate[4], tabEnds=new LocalDate[4];
    private void selectTab(int next){
        if(next==tab)return;
        tabPeriods[tab]=period;tabStarts[tab]=start;tabEnds[tab]=end;
        tab=next;period=tabPeriods[tab];start=tabStarts[tab];end=tabEnds[tab];
        showAndLoad();
    }
    private final Runnable tick=new Runnable() {
        public void run() {
            if(foreground && session!=null && tab==0 && !busy && liveAmount!=null){
                if(period==0)refreshLive();else load(false);
            }
            if(foreground && session!=null && tab==2 && !ratingInFlight) loadRating(false);
            if(foreground) timer.postDelayed(this,60000);
        }
    };
    private final Runnable restaurantTick=new Runnable(){
        public void run(){
            if(!foreground)return;
            if(session!=null&&tab==1&&period==0)refresh();
            timer.postDelayed(this,30000);
        }
    };
    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        getWindow().setStatusBarColor(PAPER);
        getWindow().setNavigationBarColor(WHITE);
        getWindow().getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        vault=new SessionVault(this);
        if(vault.has())restore();else login("");
    }
    @Override protected void onStart(){super.onStart();foreground=true;timer.postDelayed(tick,60000);timer.post(restaurantTick);
        if(session!=null&&tab==2&&!ratingInFlight)loadRating(false);
        else if(session!=null&&tab==0)load(false);}

    @Override protected void onStop(){foreground=false;timer.removeCallbacks(tick);timer.removeCallbacks(restaurantTick);super.onStop();}
    @Override protected void onDestroy(){version++;timer.removeCallbacksAndMessages(null);calls.shutdownNow();session=null;super.onDestroy();}
    @Override public void onBackPressed(){if(session!=null && tab!=0){selectTab(0);}else super.onBackPressed();}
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
        shell=col();boolean restaurantSurface=session!=null&&tab==1;
        shell.setBackgroundColor(restaurantSurface?WHITE:PAPER);
        getWindow().setStatusBarColor(restaurantSurface?WHITE:PAPER);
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
        if(restaurantDetail!=null)restaurantDetail.dismiss();
        rootDrawn=false;version++;session=null;current=null;directory=new JSONArray();selected.clear();selectedName="";picking=false;busy=false;
        snapshots.clear();pending.clear();errors.clear();fetchedAt.clear();restaurantMeters.clear();meterQuery=null;shown=null;liveAmount=null;liveStamp=null;tab=0;period=0;start=null;end=null;planChannel="all";
        java.util.Arrays.fill(tabPeriods,0);java.util.Arrays.fill(tabStarts,null);java.util.Arrays.fill(tabEnds,null);
        ratingSequence++;ratingCategory=2;ratingInFlight=false;ratingLoaded=false;ratingBoard=null;ratingDay=null;prepare();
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
    private void showAndLoad(){
        if(session==null)return;
        ++version;ratingSequence++;ratingBoard=null;ratingInFlight=false;ratingLoaded=false;ratingDay=null;
        if(tab==2&&period==4&&(from().isBefore(today().minusDays(29))||to().isAfter(today())))period=1;
        busy=false;picking=false;rootDrawn=true;shown=tab<=1?query():null;current=snapshots.get(shown);liveAmount=null;liveStamp=null;prepare();
        if(tab==1){
            area.setPadding(dp(12),dp(8),dp(12),dp(14));
            restaurantFilters();
        }else if(tab<3){
            LinearLayout dates=col();dates.setClipChildren(false);
            area.setClipToPadding(false);area.setClipChildren(false);
            if(spacious())segments(dates,0,0,4);
            else{segments(dates,0,0,2);segments(dates,3,2,4);}
            put(area,dates,0);
            Button filter=btn(pickerLabel(),false,this::picker);
            filter.setGravity(Gravity.CENTER_VERTICAL|Gravity.START);filter.setStateListAnimator(null);
            Button calendar=calendarButton();
            if(spacious())filterRow(filter,calendar,null);
            else {put(area,filter,8);filterRow(null,calendar,null);}
            if(period==4)put(area,label(span(),12,MUTED,false),5);
        }
        status=label("",12,MUTED,false);status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        put(area,status,3);status.setVisibility(View.GONE);
        pane=col();put(area,pane,0);
        addBottomNav();
        if(tab<=1){if(current!=null)render(false);else placeholders();load(false);}
        else if(tab==2){
            ratingBoard=new RatingBoard(this,ratingCategory,category->{ratingCategory=category;loadRating(true);});
            put(pane,ratingBoard,0);
            loadRating(true);
        }else{
            LinearLayout c=card(pane,WHITE,14);put(c,label("Аккаунт",18,INK,true),0);
            put(c,label("Права и рестораны назначает администратор WOKKER.",14,MUTED,false),6);
            put(c,btn("Выйти из Sales",false,()->new AlertDialog.Builder(this).setTitle("Выйти из Sales?").setNegativeButton("Отмена",null).setPositiveButton("Выйти",(d,w)->logout()).show()),15);
        }
    }
    private void loadRating(boolean reset){
        if(session==null||tab!=2||ratingBoard==null||ratingInFlight&&!reset)return;
        final int run=version, request=++ratingSequence;
        final String token=session, category=RATING_KEYS[ratingCategory];
        final LocalDate first=from(), last=to();
        final String requestDay=today().toString();
        final JSONArray keys=new JSONArray(selected);
        final RatingBoard target=ratingBoard;
        if(reset||!requestDay.equals(ratingDay)){
            ratingLoaded=false;
            target.update(null,Collections.emptyList(),"Загружаем рейтинг…");
        }
        ratingInFlight=true;
        calls.execute(()->{
            if(run!=version||request!=ratingSequence)return;
            try{
                JSONObject response=SalesApi.post(SalesApi.Route.RATING,token,
                    SalesApi.body("category",category,"date_from",first.toString(),"date_to",last.toString(),"restaurant_keys",keys));
                final RatingBoard.Model model=RatingBoard.decode(response,category);
                runOnUiThread(()->{
                    if(run!=version||request!=ratingSequence||target!=ratingBoard)return;
                    ratingInFlight=false;ratingLoaded=true;ratingDay=requestDay;
                    target.update(model.goal,model.entries,model.message);
                    note(model.holes?"Данные за выбранный период ещё не полные.":"");
                });
            }catch(Exception e){
                runOnUiThread(()->{
                    if(run!=version||request!=ratingSequence||target!=ratingBoard)return;
                    ratingInFlight=false;
                    if(authFailed(e))return;
                    if(ratingLoaded)note("Не удалось обновить рейтинг. Показаны последние данные.");
                    else target.update(null,Collections.emptyList(),"Не удалось загрузить рейтинг. Повторим автоматически.");
                });
            }
        });
    }

    private void addBottomNav(){
        LinearLayout inset=col();
        inset.setBackgroundColor(PAPER);
        inset.setPadding(dp(12),dp(6),dp(12),dp(6));
        inset.setClipToPadding(false);inset.setClipChildren(false);
        LinearLayout nav=new LinearLayout(this);
        nav.setOrientation(LinearLayout.HORIZONTAL);nav.setGravity(Gravity.CENTER_VERTICAL);
        GradientDrawable surface=bg(WHITE,23,false);
        surface.setStroke(dp(1),0xffeae3e3);
        nav.setBackground(surface);nav.setElevation(dp(3));
        nav.setPadding(dp(4),dp(2),dp(4),dp(2));
        String[] small={"Сводка","Точки","Рейтинг","Ещё"};
        for(int i=0;i<TABS.length;i++){
            final int index=i;
            boolean selected=tab==i;
            int color=selected?0xff932435:0xff52525c;
            LinearLayout chip=col();chip.setGravity(Gravity.CENTER);chip.setMinimumHeight(dp(58));
            chip.setPadding(dp(1),dp(4),dp(1),dp(4));
            chip.setFocusable(true);chip.setClickable(true);chip.setContentDescription(TABS[i]);chip.setSelected(selected);
            chip.setBackground(new android.graphics.drawable.RippleDrawable(
                ColorStateList.valueOf(0x16932435),null,bg(WHITE,16,false)));
            LinearLayout mark=col();mark.setGravity(Gravity.CENTER);
            if(selected)mark.setBackground(bg(0xff932435,15,false));
            NavGlyph glyph=new NavGlyph(i,selected?WHITE:color);
            glyph.setTag("bottom-nav-glyph-"+index);
            mark.addView(glyph,new LinearLayout.LayoutParams(dp(19),dp(19)));
            chip.addView(mark,new LinearLayout.LayoutParams(dp(33),dp(29)));
            TextView word=label(spacious()?TABS[i]:small[i],11,color,selected);word.setGravity(Gravity.CENTER);
            word.setIncludeFontPadding(false);
            word.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            put(chip,word,3);
            chip.setAccessibilityDelegate(new View.AccessibilityDelegate(){
                @Override public void onInitializeAccessibilityNodeInfo(View view,android.view.accessibility.AccessibilityNodeInfo info){
                    super.onInitializeAccessibilityNodeInfo(view,info);info.setClassName("android.widget.Button");
                }
            });
            chip.setOnClickListener(v->{
                selectTab(index);
                NavGlyph active=shell.findViewWithTag("bottom-nav-glyph-"+index);
                if(active!=null)active.confirmTap();
            });
            nav.addView(chip,new LinearLayout.LayoutParams(0,-2,1));
        }
        inset.addView(nav,new LinearLayout.LayoutParams(-1,-2));
        shell.addView(inset,new LinearLayout.LayoutParams(-1,-2));
    }
    private final class NavGlyph extends View{
        final int index,color;final Paint brush=new Paint(Paint.ANTI_ALIAS_FLAG);
        private ObjectAnimator tap;
        void confirmTap(){
            if(tap!=null)tap.cancel();
            setScaleX(1f);setScaleY(1f);setTranslationY(0f);
            if(!ValueAnimator.areAnimatorsEnabled())return;
            tap=ObjectAnimator.ofPropertyValuesHolder(this,
                PropertyValuesHolder.ofFloat(View.SCALE_X,.85f,1.08f,1f),
                PropertyValuesHolder.ofFloat(View.SCALE_Y,.85f,1.08f,1f),
                PropertyValuesHolder.ofFloat(View.TRANSLATION_Y,0f,-dp(2),0f));
            tap.setDuration(220);
            tap.start();
        }
        @Override protected void onDetachedFromWindow(){
            if(tap!=null){tap.cancel();tap=null;}
            super.onDetachedFromWindow();
        }
        NavGlyph(int i,int c){super(MainActivity.this);index=i;color=c;setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
        @Override protected void onDraw(Canvas c){
            c.save();c.scale(getWidth()/24f,getHeight()/24f);brush.setColor(color);
            brush.setStrokeWidth(1.7f);brush.setStrokeCap(Paint.Cap.ROUND);brush.setStrokeJoin(Paint.Join.ROUND);
            brush.setStyle(Paint.Style.STROKE);
            if(index==0){
                c.drawRoundRect(3,3,21,21,3,3,brush);
                c.drawLine(7,16,7,12,brush);c.drawLine(12,16,12,8,brush);c.drawLine(17,16,17,10,brush);
            }else if(index==1){
                // Noodle bowl: the restaurant network, not a shop or a map.
                Path bowl=new Path();bowl.moveTo(3,10.5f);bowl.lineTo(21,10.5f);
                bowl.cubicTo(20.3f,15.1f,17.1f,18.3f,12,18.3f);
                bowl.cubicTo(6.9f,18.3f,3.7f,15.1f,3,10.5f);bowl.close();
                c.drawPath(bowl,brush);c.drawLine(8.7f,20.5f,15.3f,20.5f,brush);
                c.drawLine(10.2f,8,18,3.5f,brush);c.drawLine(14.5f,8,20.7f,5.6f,brush);
            }else if(index==2){
                Path cup=new Path();cup.moveTo(7.5f,4);cup.lineTo(16.5f,4);cup.lineTo(16.5f,9.5f);
                cup.cubicTo(16.5f,12.1f,14.7f,14.2f,12,14.2f);
                cup.cubicTo(9.3f,14.2f,7.5f,12.1f,7.5f,9.5f);cup.close();c.drawPath(cup,brush);
                Path handles=new Path();handles.moveTo(7.5f,6.4f);handles.lineTo(3.7f,6.4f);
                handles.cubicTo(3.7f,9.8f,5.1f,11.3f,7.9f,11.5f);
                handles.moveTo(16.5f,6.4f);handles.lineTo(20.3f,6.4f);
                handles.cubicTo(20.3f,9.8f,18.9f,11.3f,16.1f,11.5f);c.drawPath(handles,brush);
                c.drawLine(12,14.2f,12,19.5f,brush);c.drawLine(8.5f,19.5f,15.5f,19.5f,brush);
            }else{
                brush.setStyle(Paint.Style.FILL);for(int x=5;x<=19;x+=7)c.drawCircle(x,12,1.35f,brush);
            }c.restore();
        }
    }
    private static final int PERIOD_SELECTED=0xffa51e35, PERIOD_TINT=0xffffe8eb;
    private void periodDepth(Button button,boolean active,int radius){
        button.setOutlineProvider(new ViewOutlineProvider(){
            @Override public void getOutline(View view,Outline outline){
                outline.setRoundRect(0,0,view.getWidth(),view.getHeight(),dp(radius));
            }
        });
        if(Build.VERSION.SDK_INT>=28){
            button.setOutlineSpotShadowColor(0xff704550);
            button.setOutlineAmbientShadowColor(0xff8e6570);
        }
        button.setElevation(active?dp(3):0);
    }
    private void filterRow(Button filter,Button custom,Button refresh){
        LinearLayout scope=new LinearLayout(this);scope.setGravity(Gravity.CENTER_VERTICAL);
        scope.setClipChildren(false);scope.setClipToPadding(false);
        if(filter!=null)scope.addView(filter,new LinearLayout.LayoutParams(0,-2,1));
        LinearLayout.LayoutParams cp=new LinearLayout.LayoutParams(filter==null?0:-2,-2,filter==null?1:0);
        if(filter!=null)cp.setMarginStart(dp(6));
        scope.addView(custom,cp);
        if(refresh!=null){
            LinearLayout.LayoutParams rp=new LinearLayout.LayoutParams(dp(49),-2);rp.setMarginStart(dp(6));
            scope.addView(refresh,rp);
        }
        put(area,scope,4);
    }
    private Button calendarButton(){
        Button button=btn("Свои даты",false,this::chooseDates);
        boolean active=period==4;
        button.setSelected(active);button.setStateListAnimator(null);
        button.setTextSize(13);button.setTypeface(Typeface.DEFAULT,Typeface.BOLD);
        button.setGravity(Gravity.CENTER);
        button.setTextColor(active?PERIOD_SELECTED:INK);
        button.setBackground(new android.graphics.drawable.RippleDrawable(
            ColorStateList.valueOf(0x19a51e35),
            bg(active?PERIOD_TINT:WHITE,13,!active),null));
        periodDepth(button,active,13);
        int id=getResources().getIdentifier("sales_calendar","drawable",getPackageName());
        android.graphics.drawable.Drawable icon=getDrawable(id).mutate();
        icon.setTint(active?PERIOD_SELECTED:MUTED);icon.setBounds(0,0,dp(16),dp(16));
        button.setCompoundDrawablePadding(dp(6));button.setCompoundDrawablesRelative(icon,null,null,null);
        return button;
    }
    private void segments(LinearLayout parent,int gap,int first,int end){
        LinearLayout group=new LinearLayout(this);
        group.setPadding(0,dp(2),0,dp(4));
        group.setClipChildren(false);group.setClipToPadding(false);
        for(int p=first;p<end;p++){
            final int i=p;
            boolean active=i==period;
            Button b=btn(PERIODS[i],false,()->{if(period!=i){period=i;showAndLoad();}});
            b.setSelected(active);b.setStateListAnimator(null);
            b.setTextSize(14);b.setTextColor(active?PERIOD_SELECTED:MUTED);
            b.setTypeface(Typeface.DEFAULT,active?Typeface.BOLD:Typeface.NORMAL);
            b.setPadding(dp(4),dp(5),dp(4),dp(5));
            b.setBackground(new android.graphics.drawable.RippleDrawable(
                ColorStateList.valueOf(0x19a51e35),
                bg(active?PERIOD_TINT:android.graphics.Color.TRANSPARENT,24,false),bg(WHITE,24,false)));
            periodDepth(b,active,24);
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);
            if(p>first)lp.setMarginStart(dp(3));
            group.addView(b,lp);
        }
        put(parent,group,gap);
    }
    private void chooseDates(){
        LocalDate first=period==4?start:from(), last=period==4?end:to();
        askDate("Начало периода",first,a->askDate("Конец периода",last.isBefore(a)?a:last,b->{
            if(b.isBefore(a)||java.time.temporal.ChronoUnit.DAYS.between(a,b)>366||(tab==2&&a.isBefore(today().minusDays(29)))){
                new AlertDialog.Builder(this).setTitle("Проверь даты").setMessage(tab==2?"Для рейтинга доступны последние 30 дней.":"Конец не раньше начала. Максимум 367 дней.")
                    .setPositiveButton("Понятно",null).show();return;}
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
        if(tab==2){limit.add(Calendar.DAY_OF_YEAR,-29);picker.setMinDate(limit.getTimeInMillis());}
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
        String token=session;int p=period;boolean forRating=tab==2;LocalDate first=from(),last=to();
        status.setVisibility(View.VISIBLE);status.setText("Загружаем список ресторанов…");
        calls.execute(()->{
            try{
                JSONObject input=SalesApi.body("directory_only",true);
                if(p!=0&&!forRating){input.put("date_from",first.toString());input.put("date_to",last.toString());}
                JSONArray entries=SalesApi.post(SalesApi.Route.RESTAURANTS,token,input).getJSONArray("data");
                runOnUiThread(()->{if(run!=version)return;picking=false;directory=entries;if(current!=null||forRating)note("");openPicker();});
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
    private void note(String text){
        status.setText(text);status.setVisibility(text.isEmpty()?View.GONE:View.VISIBLE);
    }
    private void placeholders(){
        if(tab==0){
            LinearLayout hero=overviewTotal();
            put(hero,label("Товарооборот",13,MUTED,true),0);skeleton(hero,36,8,186);
            turnoverFooter(hero,label("Загружаем данные…",12,MUTED,false));
            LinearLayout comparison=card(pane,WHITE,8);
            put(comparison,label("Сравнение по ресторанам",14,INK,true),0);skeleton(comparison,24,7,160);
            put(pane,label("Показатели",16,INK,true),12);
            row(pane,6,metricPlaceholder("Чеки"),metricPlaceholder("Средний чек"));
            row(pane,7,metricPlaceholder("Скидки"),metricPlaceholder("Приложение"));
        }else for(int i=0;i<3;i++){
            LinearLayout tile=card(pane,WHITE,8);skeleton(tile,13,0,128);skeleton(tile,22,8,100);
        }
        pane.setContentDescription("Загружаем данные");
    }
    private LinearLayout metricPlaceholder(String title){
        LinearLayout tile=col();pad(tile,11);tile.setMinimumHeight(dp(83));
        tile.setBackground(bg(WHITE,13,true));
        put(tile,label(title,13,MUTED,true),0);skeleton(tile,20,6,94);return tile;
    }
    private void skeleton(LinearLayout parent,int height,int top,int width){
        View bar=new View(this);bar.setBackground(bg(0xffdce5ef,7,false));
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(dp(width),dp(height));p.topMargin=dp(top);
        parent.addView(bar,p);
    }
    private void refresh(){
        if(shown==null||session==null)return;
        if(!shown.equals(query())){showAndLoad();return;}
        load(true);
    }
    private void load(boolean force){
        final Query key=shown;final String token=session;
        if(key==null||token==null||pending.contains(key))return;
        if(!force){
            if(errors.contains(key))note(key.liveRestaurants()?"Нет связи с Sales. Повторим автоматически.":"Не удалось обновить данные. Нажми «Обновить».");
            if(errors.contains(key))return;
            Long at=fetchedAt.get(key);
            // Returning to a tab paints the snapshot immediately. Refresh aged
            // data in the background, without a loader or a duplicate request.
            if(current!=null&&at!=null&&SystemClock.elapsedRealtime()-at<(key.liveRestaurants()?30_000:60_000))return;
        }else if(current==null){
            note("Обновляем данные…");if(pane.getChildCount()==0)placeholders();
        }
        pending.add(key);errors.remove(key);
        calls.execute(()->{
            try{
                JSONObject data=key.restaurants?loadRestaurantTurnover(key,token):loadDashboard(key,token,true);
                runOnUiThread(()->{
                    if(!token.equals(session))return;
                    pending.remove(key);errors.remove(key);save(key,data);
                    if(!key.equals(shown))return;
                    if(!key.equals(query())){showAndLoad();return;}
                    current=data;if(!picking)note("");render(true);
                });
            }catch(Exception e){runOnUiThread(()->{
                if(!token.equals(session))return;
                pending.remove(key);
                if(authFailed(e))return;
                if(key.equals(shown)){if(errors.size()>=6)errors.clear();errors.add(key);failed(version,e);}
            });}
        });
    }
    private JSONObject loadDashboard(Query key,String token,boolean live) throws Exception{
        String preset=key.preset==0?"1d":key.preset==2?"7d":key.preset==3?"30d":"custom";
        JSONObject body=SalesApi.body("restaurant_keys",requestKeys(key),"channel","all","period",preset,
            "date_from",key.first.toString(),"date_to",key.last.toString());
        if(live&&key.preset==0)body.put("live_turnover","include");
        return SalesApi.post(SalesApi.Route.DASHBOARD,token,body).getJSONObject("data");
    }
    private JSONArray requestKeys(Query key){return key.keys.isEmpty()?null:new JSONArray(key.keys);}
    private JSONObject loadRestaurantHistory(Query key,String token) throws Exception{
        JSONObject dashboard=loadDashboard(key,token,false);
        JSONArray entries=dashboard.getJSONArray("executive_restaurants"),rows=new JSONArray();
        for(int i=0;i<entries.length();i++){
            JSONObject row=entries.getJSONObject(i);
            JSONObject fact=restaurantFact(key,row);
            if(fact!=null)rows.put(fact);
        }
        return SalesApi.body("live_rows",rows);
    }
    private JSONObject restaurantFact(Query key,JSONObject row) throws Exception{
        JSONObject metrics=row.optJSONObject("current");
        if(metrics==null||!includesRestaurant(key,row))return null;
        JSONObject channels=new JSONObject();
        for(String name:new String[]{"hall","delivery","app","kiosk","other"})channels.put(name,metrics.opt(name));
        return SalesApi.body("key",row.getString("key"),"name",row.getString("name"),
            "total",metrics.opt("sales"),"checks",metrics.opt("checks"),"channels",channels);
    }
    private boolean includesRestaurant(Query key,JSONObject row){
        return key.keys.isEmpty()||key.keys.contains(row.optString("key"));
    }
    private JSONObject loadRestaurantTurnover(Query key,String token) throws Exception{
        JSONObject data=key.liveRestaurants()?loadRestaurantSnapshot(key,token):loadRestaurantHistory(key,token);
        Map<String,Double> plans=new HashMap<>(), hallFacts=new HashMap<>();
        Map<String,Integer> hallDays=new HashMap<>();
        Map<String,JSONObject> hallPace=new HashMap<>();
        boolean available=false, hallConfigured=false;
        try{
            JSONObject response=SalesApi.post(SalesApi.Route.PLANS,token,SalesApi.body("action","get",
                "date_from",key.first.toString(),"date_to",key.last.toString(),"channel",key.channel,
                "restaurant_keys",requestKeys(key))).getJSONObject("data");
            JSONArray rows=response.getJSONArray("restaurants");
            int days=(int)java.time.temporal.ChronoUnit.DAYS.between(key.first,key.last)+1;
            if(response.optInt("days")!=days)throw new JSONException("Unexpected plan period");
            hallConfigured=response.optBoolean("hall_configured",false);
            for(int i=0;i<rows.length();i++){
                JSONObject row=rows.getJSONObject(i);
                String id=row.optString("key");
                if(row.optInt("plan_days")==days)plans.put(id,number(row,"plan"));
                if("hall".equals(key.channel)&&hallConfigured){
                    hallFacts.put(id,number(row,"actual"));hallDays.put(id,row.optInt("actual_days"));
                    if(response.optBoolean("intraday"))hallPace.put(id,row.optJSONObject("pace"));
                }
            }
            available=true;
        }catch(Exception e){
            if(e instanceof SalesApi.Failure&&(((SalesApi.Failure)e).code==401||((SalesApi.Failure)e).code==403))throw e;
        }
        data.put("plans_available",available);
        data.put("hall_configured",hallConfigured);
        int periodDays=(int)java.time.temporal.ChronoUnit.DAYS.between(key.first,key.last)+1;
        JSONArray rows=data.getJSONArray("live_rows");
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            Double plan=plans.get(row.optString("key"));
            row.put("plan",plan==null?JSONObject.NULL:plan);
            if("hall".equals(key.channel)){
                String id=row.optString("key");
                Double hall=hallFacts.get(id);
                row.put("plan_hall_fact",hall==null?JSONObject.NULL:hall);
                row.put("plan_hall_complete",hallDays.getOrDefault(id,0)==periodDays);
                row.put("hall_pace",hallPace.get(id));
            }
        }
        return data;
    }
    private JSONObject loadRestaurantSnapshot(Query key,String token) throws Exception{
        JSONObject response=SalesApi.post(SalesApi.Route.RESTAURANT_TURNOVER,token,
            SalesApi.body("date_from",key.first.toString(),"date_to",key.last.toString(),"detail","today","restaurant_keys",requestKeys(key)));
        String received=LocalTime.now(MSK).format(DateTimeFormatter.ofPattern("HH:mm:ss",RU));
        JSONArray amounts=response.getJSONArray("data");
        if(response.optBoolean("today_detail")){
            if(!key.first.toString().equals(response.getString("date")))throw new JSONException("Unexpected restaurant day");
            JSONArray result=new JSONArray();
            for(int i=0;i<amounts.length();i++){
                JSONObject row=amounts.getJSONObject(i);
                if(includesRestaurant(key,row))result.put(row);
            }
            return SalesApi.body("live_rows",result,"received_at",received,"loaded_at",response.optString("loaded_at",""));
        }
        // A server without per-restaurant live details can still furnish the
        // live fact. Attach only confirmed completed-hour checks/channel data.
        JSONArray active=SalesApi.post(SalesApi.Route.RESTAURANTS,token,
            SalesApi.body("directory_only",true)).getJSONArray("data");
        Map<String,String> names=new HashMap<>();
        for(int i=0;i<active.length();i++){
            JSONObject row=active.getJSONObject(i);
            names.put(row.getString("key"),row.getString("name"));
        }
        Map<String,JSONObject> details=new HashMap<>();
        int cutoff=-1;
        try{
            JSONObject dashboard=loadDashboard(key,token,false);
            cutoff=obj(dashboard,"overview").optInt("cutoff_hour",-1);
            JSONArray entries=dashboard.getJSONArray("executive_restaurants");
            if(cutoff>=0&&cutoff<=24)for(int i=0;i<entries.length();i++){
                JSONObject entry=entries.getJSONObject(i),fact=restaurantFact(key,entry);
                if(fact!=null)details.put(entry.getString("key"),fact);
            }
        }catch(Exception e){
            if(e instanceof SalesApi.Failure&&(((SalesApi.Failure)e).code==401||((SalesApi.Failure)e).code==403))throw e;
            details.clear();
        }
        JSONArray result=new JSONArray();
        for(int i=0;i<amounts.length();i++){
            JSONObject row=amounts.getJSONObject(i), turnover=obj(row,"turnover");
            String id=row.getString("key"),name=names.get(id);
            Double amount=number(turnover,"total");
            if(name==null||amount==null||!includesRestaurant(key,row))continue;
            JSONObject item=SalesApi.body("key",id,"name",name,"total",amount);
            JSONObject confirmed=details.get(id);
            if(confirmed!=null){
                item.put("detail_cutoff",cutoff);item.put("checks",confirmed.opt("checks"));item.put("channels",confirmed.opt("channels"));
            }
            result.put(item);
        }
        return SalesApi.body("live_rows",result,"received_at",received);
    }
    private boolean authFailed(Exception e){
        int n=e instanceof SalesApi.Failure?((SalesApi.Failure)e).code:0;
        if(n!=401&&n!=403)return false;
        vault.clear();login("Сессия завершена или доступ к Sales отозван.");return true;
    }
    private void failed(int generation,Exception e){
        if(generation!=version)return;busy=false;
        if(authFailed(e))return;
        if(current==null&&pane!=null){
            pane.removeAllViews();
            pane.setContentDescription(null);
            if(tab<=1){
                Button retry=btn("Обновить",false,this::refresh);
                retry.setMinimumHeight(dp(48));
                put(pane,retry,8);
            }
        }
        note(tab==1&&period==0?"Нет связи с Sales. Повторим автоматически.":
            "Не удалось обновить данные. Проверь интернет и нажми «Обновить».");
    }
    private void refreshLive(){
        if(busy||session==null||current==null||shown==null||pending.contains(shown))return;
        final int run=version;final String token=session;
        final Query key=shown;final JSONObject snapshot=current;
        if(!key.equals(query())){showAndLoad();return;}
        final JSONArray keys=selected.isEmpty()?null:new JSONArray(selected);busy=true;
        calls.execute(()->{
            try{
                JSONObject response=SalesApi.post(SalesApi.Route.DASHBOARD,token,SalesApi.body("period","1d","channel","all","restaurant_keys",keys,"live_turnover","only"));
                JSONObject live=response.getJSONObject("data").getJSONObject("live_today");
                runOnUiThread(()->{
                    if(run!=version||!token.equals(session))return;busy=false;
                    if(liveAmount==null||liveStamp==null||snapshot!=current||pending.contains(key))return;
                    JSONObject old=obj(obj(current,"overview"),"live_today");
                    if(!live.optString("date").equals(old.optString("date"))||!live.optString("closed_revision").equals(old.optString("closed_revision"))){load(true);return;}
                    liveAmount.setText(money(number(live,"turnover")));liveStamp.setText(updateText(live));if(!picking)note("");
                    try{current.getJSONObject("overview").put("live_today",live);}catch(JSONException ignored){}
                    if(channelPanel!=null){channelPanel.removeAllViews();renderChannels(channelPanel,array(live,"channels"),number(live,"turnover"),current);}
                });
            }catch(Exception e){runOnUiThread(()->{if(token.equals(session)&&!authFailed(e)&&run==version){busy=false;if(snapshot==current&&!pending.contains(key))failed(run,e);}});}
        });
    }
    private JSONObject obj(JSONObject source,String key){JSONObject o=source.optJSONObject(key);return o==null?new JSONObject():o;}
    private JSONArray array(JSONObject source,String key){JSONArray o=source.optJSONArray(key);return o==null?new JSONArray():o;}
    private Double number(JSONObject source,String key){double n=source==null?Double.NaN:source.optDouble(key);return Double.isNaN(n)||Double.isInfinite(n)?null:n;}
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
    private enum SalesMeasure {
        TURNOVER("Товарооборот","sales",true), CHECKS("Чеки","checks",false),
        AVERAGE("Средний чек","avg_check",true), DISCOUNTS("Скидки","discounts",true), APP("Приложение","app",true),
        CASH("Касса","hall",true), DELIVERY("Доставка","delivery",true), KIOSK("Киоск","kiosk",true),
        OTHER("Не распределено","other",true);
        final String title,key; final boolean currency;
        SalesMeasure(String title,String key,boolean currency){this.title=title;this.key=key;this.currency=currency;}
    }
    private LinearLayout metric(SalesMeasure measure,Double value,Double prior,JSONObject dataset,int cutoff){
        String title=measure.title;boolean currency=measure.currency;
        LinearLayout m=col();pad(m,11);m.setMinimumHeight(dp(83));m.setGravity(Gravity.CENTER_VERTICAL);
        m.setBackground(new android.graphics.drawable.RippleDrawable(ColorStateList.valueOf(0x20bc2335),bg(WHITE,13,true),null));
        put(m, overviewTitle(title,13,MUTED),0);put(m,label(displayMetric(value,currency),21,INK,true),3);
        String delta=deltaOnly(value,prior,currency);
        put(m,label(delta,12,trendColor(value,prior),true),3);
        m.setClickable(true);m.setFocusable(true);
        m.setContentDescription(title+", "+displayMetric(value,currency)+", "+delta);
        m.setOnClickListener(v->showComparison(dataset,comparisonTimeframe(cutoff),measure));
        return m;
    }
    private LinearLayout compareCell(String text,Double amount){
        LinearLayout cell=col();put(cell,label(text,11,MUTED,false),0);put(cell,label(money(amount),15,INK,true),3);return cell;
    }
    private LinearLayout overviewTitle(String title,int size,int color){
        LinearLayout header=new LinearLayout(this);header.setGravity(Gravity.CENTER_VERTICAL);
        header.addView(label(title,size,color,true),new LinearLayout.LayoutParams(0,-2,1));
        TextView chevron=label("›",18,0xff667c96,true);
        chevron.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        header.addView(chevron,new LinearLayout.LayoutParams(-2,-2));
        return header;
    }
    private void divider(LinearLayout parent,int gap){
        View line=new View(this);line.setBackgroundColor(LINE);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(1));p.topMargin=dp(gap);
        parent.addView(line,p);
    }
    private LinearLayout overviewTotal(){
        LinearLayout total=card(pane,0xfffff5f6,8);pad(total,16);
        GradientDrawable surface=bg(0xfffff5f6,18,false);
        surface.setStroke(dp(1),0xfff3e2e5);total.setBackground(surface);
        return total;
    }
    private void turnoverFooter(LinearLayout total,TextView stamp){
        Button update=btn("Обновить",false,this::refresh);
        update.setTextSize(12);update.setTextColor(PERIOD_SELECTED);
        update.setTypeface(Typeface.DEFAULT,Typeface.BOLD);update.setStateListAnimator(null);
        update.setBackground(new android.graphics.drawable.RippleDrawable(
            ColorStateList.valueOf(0x19a51e35),bg(Color.TRANSPARENT,12,false),bg(WHITE,12,false)));
        LinearLayout footer=col();footer.setGravity(Gravity.END|Gravity.CENTER_VERTICAL);
        if(stamp!=null&&spacious()){
            footer.setOrientation(LinearLayout.HORIZONTAL);
            footer.addView(stamp,new LinearLayout.LayoutParams(0,-2,1));
        }else if(stamp!=null){put(total,stamp,5);}
        footer.addView(update,new LinearLayout.LayoutParams(-2,-2));
        put(total,footer,0);
    }
    private String comparisonTimeframe(int cutoff){
        return cutoff>=0?String.format(RU,"Оба дня до %02d:00 МСК",cutoff):"За выбранный период";
    }
    private void comparisonCard(LinearLayout parent,Double now,Double prior,int cutoff,JSONObject dataset){
        LinearLayout box=card(parent,WHITE,8);pad(box,12);
        String timeframe=comparisonTimeframe(cutoff);
        LinearLayout caption=col();
        put(caption,label("Сравнение",15,INK,true),0);
        put(caption,label(timeframe,12,MUTED,false),2);
        Button detail=btn("По ресторанам ›",false,()->showComparison(dataset,timeframe,SalesMeasure.TURNOVER));
        detail.setContentDescription("Сравнение по ресторанам");
        detail.setTextColor(0xff3f536e);detail.setTextSize(13);detail.setTypeface(Typeface.DEFAULT,Typeface.BOLD);
        detail.setStateListAnimator(null);
        detail.setBackground(new android.graphics.drawable.RippleDrawable(
            ColorStateList.valueOf(0x16233855),bg(Color.TRANSPARENT,12,false),bg(WHITE,12,false)));
        if(spacious()){
            LinearLayout header=new LinearLayout(this);header.setGravity(Gravity.CENTER_VERTICAL);
            header.addView(caption,new LinearLayout.LayoutParams(0,-2,1));
            LinearLayout.LayoutParams action=new LinearLayout.LayoutParams(-2,-2);action.setMarginStart(dp(8));
            header.addView(detail,action);put(box,header,0);
        }else{
            put(box,caption,0);put(box,detail,8);
        }
        row(box,8,compareCell("Сейчас",now),compareCell("Было",prior));
        int tone=trendColor(now,prior);
        TextView change=label(deltaOnly(now,prior,true),12,tone,true);
        change.setBackground(bg(tone==GREEN?0xffeaf5ee:tone==RED?LIGHT:PAPER,8,false));
        change.setPadding(dp(8),dp(4),dp(8),dp(4));
        LinearLayout.LayoutParams pill=new LinearLayout.LayoutParams(-2,-2);pill.topMargin=dp(7);box.addView(change,pill);
    }
    private void tableCell(LinearLayout row,String value,float weight,int size,int color,boolean bold,boolean right){
        TextView cell=label(value,size,color,bold);
        cell.setGravity(right?Gravity.END:Gravity.START);
        cell.setPaddingRelative(dp(right?4:0),0,0,0);
        row.addView(cell,new LinearLayout.LayoutParams(0,-2,weight));
    }
    private LinearLayout comparisonRow(String name,String actual,String prior,String diff,int color,boolean headings){
        LinearLayout row=new LinearLayout(this);row.setGravity(Gravity.CENTER_VERTICAL);
        row.setMinimumHeight(dp(headings?34:39));row.setPadding(dp(9),dp(4),dp(9),dp(4));
        tableCell(row,name,1.52f,headings?11:12,headings?MUTED:INK,true,false);
        tableCell(row,actual,1f,headings?11:12,headings?MUTED:INK,true,true);
        tableCell(row,prior,1f,headings?11:12,MUTED,headings,true);
        tableCell(row,diff,1.06f,headings?11:12,color,true,true);
        return row;
    }
    private String compareAmount(Double amount){return amount==null?"—":fmt(amount,0);}
    private String compareDifference(Double actual,Double prior){
        if(actual==null||prior==null)return "—";
        double d=actual-prior;
        return (d>0?"+":d<0?"−":"")+fmt(Math.abs(d),0);
    }
    private void showComparison(JSONObject dataset,String timeframe,SalesMeasure measure){
        android.app.Dialog dialog=new android.app.Dialog(this,android.R.style.Theme_Material_Light_NoActionBar);
        Window window=dialog.getWindow();
        window.setStatusBarColor(0xfff8f7f6);window.setNavigationBarColor(0xfff8f7f6);
        window.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        if((getWindow().getAttributes().flags&WindowManager.LayoutParams.FLAG_SECURE)!=0)
            window.addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        LinearLayout frame=col();frame.setBackgroundColor(0xfff8f7f6);frame.setPadding(dp(12),dp(5),dp(12),dp(6));
        if(Build.VERSION.SDK_INT>=35){
            window.setDecorFitsSystemWindows(false);
            frame.setOnApplyWindowInsetsListener((view,insets)->{
                Insets safe=insets.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());
                view.setPadding(dp(12)+safe.left,dp(5)+safe.top,dp(12)+safe.right,dp(6)+safe.bottom);
                return insets;
            });
        }
        LinearLayout header=new LinearLayout(this);header.setGravity(Gravity.CENTER_VERTICAL);
        header.addView(label(measure==SalesMeasure.TURNOVER?"Сравнение по ресторанам":measure.title+" по ресторанам",18,INK,true),new LinearLayout.LayoutParams(0,-2,1));
        Button close=btn("Закрыть",false,dialog::dismiss);close.setStateListAnimator(null);
        close.setTextSize(12);close.setTextColor(MUTED);
        close.setBackground(new android.graphics.drawable.RippleDrawable(
            ColorStateList.valueOf(0x16233855),bg(Color.TRANSPARENT,12,false),bg(WHITE,12,false)));
        header.addView(close,new LinearLayout.LayoutParams(-2,-2));put(frame,header,0);
        JSONObject overview=obj(dataset,"overview"),prior=obj(overview,"previous_metrics");
        String before=prior.optString("date_from",""),after=prior.optString("date_to","");
        String baseline="";
        if(!before.isEmpty()&&!after.isEmpty()){
            try{
                baseline="Сравнение с "+date(LocalDate.parse(before));
                if(!before.equals(after))baseline+=" · "+date(LocalDate.parse(after));
            }catch(java.time.format.DateTimeParseException ignored){}
        }
        JSONArray entries=array(dataset,"executive_restaurants");
        ArrayList<JSONObject> ordered=new ArrayList<>();
        for(int i=0;i<entries.length();i++){JSONObject r=entries.optJSONObject(i);if(r!=null)ordered.add(r);}
        boolean table=spacious();
        boolean demo="demo".equals(dataset.optString("comparison_preview"));
        String meta=(demo?"ДЕМО · ":"")+ordered.size()+" точек · "+timeframe;
        put(frame,label(meta,12,demo?PERIOD_SELECTED:MUTED,demo),0);
        put(frame,label(span()+(baseline.isEmpty()?"":"  ·  "+baseline)+"  ·  "+(measure.currency?"₽":"шт."),11,MUTED,false),2);
        if(measure==SalesMeasure.DISCOUNTS){
            row(frame,6,compareCell("За выбранные даты",number(overview,"discounts")),
                compareCell("За период сравнения",number(prior,"discounts")));
        }
        LinearLayout titles=comparisonRow("Ресторан","Сейчас","Было","Разница",MUTED,true);
        titles.setMinimumHeight(dp(48));titles.setPadding(dp(9),0,dp(9),0);
        TextView turnover=(TextView)titles.getChildAt(1),decline=(TextView)titles.getChildAt(3);
        if(!ordered.isEmpty()){
            titles.setBackground(bg(0xffefeeed,9,false));put(frame,titles,8);
        }
        ScrollView details=new ScrollView(this);
        LinearLayout content=col();details.addView(content);
        LinearLayout.LayoutParams rows=new LinearLayout.LayoutParams(-1,0,1);rows.topMargin=dp(3);frame.addView(details,rows);
        // A newly selected column keeps its intended default; repeating the tap reverses it.
        final boolean[] byDelta={false}, ascending={false};
        Runnable applyOrder=()->{
            styleComparisonHeading(turnover,"Сейчас",!byDelta[0],ascending[0]);
            styleComparisonHeading(decline,"Разница",byDelta[0],ascending[0]);
            drawComparisonRows(content,ordered,table,byDelta[0],ascending[0],measure);
            details.scrollTo(0,0);
        };
        turnover.setOnClickListener(v->{
            ascending[0]=!byDelta[0]&&!ascending[0];byDelta[0]=false;applyOrder.run();
        });
        decline.setOnClickListener(v->{
            ascending[0]=!byDelta[0]||!ascending[0];byDelta[0]=true;applyOrder.run();
        });
        details.setVerticalScrollBarEnabled(false);
        applyOrder.run();
        dialog.setContentView(frame);dialog.show();
        window.setLayout(-1,-1);
    }
    private void styleComparisonHeading(TextView heading,String title,boolean selected,boolean ascending){
        String arrow=selected?(ascending?"↑":"↓"):"↕";
        android.text.SpannableString caption=new android.text.SpannableString(title+"\u00a0"+arrow);
        caption.setSpan(new android.text.style.ForegroundColorSpan(selected?PERIOD_SELECTED:MUTED),
            caption.length()-1,caption.length(),0);
        heading.setText(caption);
        heading.setContentDescription(title+", сортировка: "+(!selected?"не выбрана":ascending?"по возрастанию":"по убыванию"));
        heading.setSelected(selected);heading.setFocusable(true);
        heading.setTextColor(selected?INK:MUTED);
        heading.setGravity(Gravity.END|Gravity.CENTER_VERTICAL);
        heading.setMinimumHeight(dp(48));
        heading.setBackground(new android.graphics.drawable.RippleDrawable(
            ColorStateList.valueOf(0x10233855),null,bg(WHITE,8,false)));
        heading.setAccessibilityDelegate(new View.AccessibilityDelegate(){
            @Override public void onInitializeAccessibilityNodeInfo(View view,android.view.accessibility.AccessibilityNodeInfo info){
                super.onInitializeAccessibilityNodeInfo(view,info);info.setClassName("android.widget.Button");
            }
        });
    }
    private Double comparisonSortValue(JSONObject restaurant,SalesMeasure measure,boolean byDelta){
        Double now=number(obj(restaurant,"current"),measure.key);
        if(!byDelta)return now;
        Double before=number(obj(restaurant,"previous"),measure.key);
        return now==null||before==null?null:now-before;
    }
    private void drawComparisonRows(LinearLayout content,ArrayList<JSONObject> source,boolean table,boolean byDelta,boolean ascending,SalesMeasure measure){
        content.removeAllViews();
        ArrayList<JSONObject> ordered=new ArrayList<>(source);
        Comparator<Double> direction=ascending?Comparator.naturalOrder():Comparator.reverseOrder();
        Comparator<Double> nonMissingFirst=Comparator.nullsLast(direction);
        ordered.sort(Comparator.comparing((JSONObject item)->comparisonSortValue(item,measure,byDelta),nonMissingFirst)
            .thenComparing(item->comparisonSortValue(item,measure,false),Comparator.nullsLast(Comparator.reverseOrder())));
        if(ordered.isEmpty())put(content,label("Нет данных по ресторанам за выбранный период",14,MUTED,false),12);
        boolean missing=false;
        for(int i=0;i<ordered.size();i++){
            JSONObject item=ordered.get(i);
            Double now=number(obj(item,"current"),measure.key),old=number(obj(item,"previous"),measure.key);
            String name=item.optString("name");missing|=now==null||old==null;
            if(table){
                LinearLayout entry=comparisonRow(name,compareAmount(now),compareAmount(old),compareDifference(now,old),trendColor(now,old),false);
                entry.setBackgroundColor(WHITE);
                GradientDrawable separator=bg(0xffe8e7e5,0,false);
                if(i>0){View line=new View(this);line.setBackground(separator);content.addView(line,new LinearLayout.LayoutParams(-1,dp(1)));}
                entry.setContentDescription(name+". Сейчас: "+displayMetric(now,measure.currency)+". Было: "+displayMetric(old,measure.currency)+". Разница: "+deltaOnly(now,old,measure.currency));
                entry.setFocusable(true);put(content,entry,0);
            }else{
                LinearLayout tile=card(content,WHITE,6);put(tile,label(name,15,INK,true),0);
                put(tile,label("Сейчас: "+displayMetric(now,measure.currency)+" · Было: "+displayMetric(old,measure.currency),13,INK,false),4);
                put(tile,label("Разница: "+deltaOnly(now,old,measure.currency),13,trendColor(now,old),true),3);
            }
        }
        if(table&&missing)put(content,label("—  Нет данных для сравнения",11,MUTED,false),5);
    }
    private String updateText(JSONObject live){String stamped=live.optString("loaded_at","");return stamped.isEmpty()?"Нет отметки о загрузке":"Последнее обновление: "+stamped+" МСК";}
    private LinearLayout channelPanel;
    private void render(boolean keepPosition){
        int y=keepPosition?scroll.getScrollY():0;
        ScrollView viewport=scroll;
        pane.setContentDescription(null);
        pane.removeAllViews();channelPanel=null;
        if(y>0)viewport.post(()->{if(scroll==viewport)viewport.scrollTo(0,y);});
        JSONObject overview=obj(current,"overview"), prior=obj(overview,"previous_metrics"), live=obj(overview,"live_today");
        if(tab==1){restaurantRows(pane);return;}
        boolean hasLive=period==0&&live.has("date");
        LinearLayout total=overviewTotal();
        TextView headline=label("Товарооборот",13,MUTED,true);if(hasLive)headline.setContentDescription("Товарооборот сейчас");put(total,headline,0);
        liveAmount=label(money(hasLive?number(live,"turnover"):overview.optBoolean("has_data")?number(overview,"total_sales"):null),38,INK,true);put(total,liveAmount,4);
        liveStamp=label(hasLive?updateText(live):"",12,MUTED,false);
        turnoverFooter(total,hasLive?liveStamp:null);
        int cutoff=overview.optInt("cutoff_hour",-1);
        comparisonCard(pane,overview.optBoolean("has_data")?number(overview,"total_sales"):null,number(prior,"total_sales"),cutoff,current);
        put(pane,label("Показатели",17,INK,true),12);
        row(pane,6,metric(SalesMeasure.CHECKS,number(overview,"checks"),number(prior,"checks"),current,cutoff),metric(SalesMeasure.AVERAGE,number(overview,"avg_check"),number(prior,"avg_check"),current,cutoff));
        JSONArray channels=array(current,"by_order_type");Double app=null,prevApp=null;
        for(int j=0;j<channels.length();j++){JSONObject item=channels.optJSONObject(j);if(item!=null&&"Приложение".equals(item.optString("type"))){app=number(item,"sales");prevApp=number(item,"previous_sales");break;}}
        View discount=metric(SalesMeasure.DISCOUNTS,number(overview,"discounts"),number(prior,"discounts"),current,cutoff);
        if((app!=null&&app!=0)||(prevApp!=null&&prevApp!=0))row(pane,8,discount,metric(SalesMeasure.APP,app,prevApp,current,cutoff));else put(pane,discount,8);
        LinearLayout ch=card(pane,WHITE,12);pad(ch,12);put(ch,label("Структура продаж",16,INK,true),0);channelPanel=col();put(ch,channelPanel,0);
        renderChannels(channelPanel,hasLive?array(live,"channels"):channels,number(hasLive?live:overview,hasLive?"turnover":"total_sales"),current);
    }
    private int channelColor(String name){
        switch(name){
            case "Касса": return 0xff42648e;
            case "Доставка": return 0xff547c73;
            case "Приложение": return 0xff736b99;
            case "Киоск": return 0xff8a7047;
            default: return 0xff6e7c91;
        }
    }
    private static SalesMeasure measureForChannel(String name){
        switch(name){
            case "Касса": return SalesMeasure.CASH;
            case "Доставка": return SalesMeasure.DELIVERY;
            case "Приложение": return SalesMeasure.APP;
            case "Киоск": return SalesMeasure.KIOSK;
            case "Не распределено": return SalesMeasure.OTHER;
            default: return null;
        }
    }
    private void renderChannels(LinearLayout panel,JSONArray data,Double total,JSONObject dataset){
        ArrayList<String> names=new ArrayList<>();
        ArrayList<Double> amounts=new ArrayList<>();
        double sum=0;boolean nonnegative=true;
        for(int i=0;i<data.length();i++){
            JSONObject row=data.optJSONObject(i);if(row==null)continue;
            Double value=number(row,"sales");if(value==null||value==0)continue;
            String name=row.optString("type",row.optString("name"));if("Зал".equals(name))name="Касса";
            names.add(name);amounts.add(value);sum+=value;nonnegative&=value>=0;
        }
        if(names.isEmpty()){put(panel,label("Нет продаж в каналах за период",14,MUTED,false),8);return;}
        boolean hasShares=nonnegative&&total!=null&&sum>0&&Math.abs(sum-total)<=0.05;
        if(hasShares){
            final double base=sum;
            View mix=new View(this){
                private final Paint brush=new Paint(Paint.ANTI_ALIAS_FLAG);
                @Override protected void onDraw(Canvas canvas){
                    Path track=new Path();
                    track.addRoundRect(0,0,getWidth(),getHeight(),dp(4),dp(4),Path.Direction.CW);
                    canvas.save();canvas.clipPath(track);
                    float left=0;
                    for(int i=0;i<names.size();i++){
                        float end=i+1==names.size()?getWidth():left+(float)(getWidth()*amounts.get(i)/base);
                        brush.setColor(channelColor(names.get(i)));canvas.drawRect(left,0,end,getHeight(),brush);left=end;
                    }
                    canvas.restore();
                }
            };
            mix.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
            LinearLayout.LayoutParams track=new LinearLayout.LayoutParams(-1,dp(7));track.topMargin=dp(10);panel.addView(mix,track);
        }
        String timeframe=comparisonTimeframe(obj(dataset,"overview").optInt("cutoff_hour",-1));
        for(int i=0;i<names.size();i++){
            String name=names.get(i);double value=amounts.get(i);
            if(i>0)divider(panel,0);
            SalesMeasure measure=measureForChannel(name);
            LinearLayout entry=col();entry.setMinimumHeight(dp(48));entry.setPadding(0,dp(4),0,dp(4));
            entry.setGravity(Gravity.CENTER_VERTICAL);
            LinearLayout header=new LinearLayout(this);header.setGravity(Gravity.CENTER_VERTICAL);
            View dot=new View(this);dot.setBackground(bg(channelColor(name),4,false));
            LinearLayout.LayoutParams marker=new LinearLayout.LayoutParams(dp(7),dp(7));marker.setMarginEnd(dp(7));header.addView(dot,marker);
            header.addView(label(name,13,INK,true),new LinearLayout.LayoutParams(0,-2,1));
            String share=hasShares?fmt(100*value/sum,1)+"%":"";
            LinearLayout values=col();values.setGravity(Gravity.END);
            put(values,label(money(value),14,INK,true),0);
            if(!share.isEmpty())put(values,label(share,11,MUTED,false),0);
            if(spacious())header.addView(values,new LinearLayout.LayoutParams(-2,-2));
            if(measure!=null){
                TextView arrow=label("›",17,MUTED,false);
                LinearLayout.LayoutParams move=new LinearLayout.LayoutParams(-2,-2);move.setMarginStart(dp(8));header.addView(arrow,move);
                entry.setBackground(new android.graphics.drawable.RippleDrawable(
                    ColorStateList.valueOf(0x18a51e35),null,bg(WHITE,8,false)));
                entry.setContentDescription(name+", "+money(value)+(share.isEmpty()?"":", "+share)+", по ресторанам");
                entry.setFocusable(true);entry.setOnClickListener(v->showComparison(dataset,timeframe,measure));
            }
            put(entry,header,0);
            if(!spacious())put(entry,values,3);
            put(panel,entry,i==0?4:0);
        }
    }
    private Button restaurantFilter(String text,boolean active,boolean neutral,Runnable action){
        Button b=btn(text,false,action);
        b.setSelected(active);b.setStateListAnimator(null);
        b.setTextSize(getResources().getConfiguration().fontScale>1.3f?11:12);
        b.setTextColor(active?REST_RED:REST_INK);
        b.setTypeface(Typeface.DEFAULT,active?Typeface.BOLD:Typeface.NORMAL);
        b.setMinimumWidth(0);b.setMinWidth(0);
        b.setMinimumHeight(dp(44));b.setMinHeight(dp(44));
        b.setPadding(dp(3),0,dp(3),0);
        GradientDrawable fill=neutral?restaurantSurface(WHITE,9):bg(active?0xfff8eaed:Color.TRANSPARENT,13,false);
        b.setBackground(new android.graphics.drawable.RippleDrawable(ColorStateList.valueOf(0x16932435),
            new android.graphics.drawable.InsetDrawable(fill,0,dp(6),0,dp(6)),bg(WHITE,9,false)));
        return b;
    }
    private void restaurantFilters(){
        LinearLayout dates=new LinearLayout(this);
        dates.setBackground(bg(0xfff4f4f6,14,false));
        dates.setPadding(dp(3),0,dp(3),0);
        for(int i=0;i<4;i++){
            int next=i;
            Button b=restaurantFilter(PERIODS[i],period==i,false,()->{
                if(period!=next){period=next;showAndLoad();}
            });
            dates.addView(b,new LinearLayout.LayoutParams(0,-2,1));
        }
        put(area,dates,0);
        LinearLayout scope=new LinearLayout(this);
        Button filter=restaurantFilter(pickerLabel(),false,true,this::picker);
        filter.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);filter.setPadding(dp(10),0,dp(6),0);
        scope.addView(filter,new LinearLayout.LayoutParams(0,-2,1.3f));
        Button date=restaurantFilter("Свои даты",period==4,period!=4,this::chooseDates);
        LinearLayout.LayoutParams dateP=new LinearLayout.LayoutParams(0,-2,1);
        dateP.setMarginStart(dp(6));scope.addView(date,dateP);
        put(area,scope,1);
        if(period==4)put(area,label(span(),11,REST_SUB,false),0);
        LinearLayout channel=new LinearLayout(this);
        for(String key:new String[]{"all","hall"}){
            String name="all".equals(key)?"Все каналы":"Зал";
            Button b=restaurantFilter(name,key.equals(planChannel),false,()->{
                if(!key.equals(planChannel)){planChannel=key;showAndLoad();}
            });
            b.setPadding(dp(11),0,dp(11),0);
            channel.addView(b,new LinearLayout.LayoutParams(-2,-2));
        }
        put(area,channel,0);
    }
    private void restaurantRows(LinearLayout p){
        if("hall".equals(planChannel)&&current.optBoolean("plans_available")&&!current.optBoolean("hall_configured"))
            put(p,label("Состав зала ещё не задан в Sales",13,REST_SUB,false),8);
        if(isHallToday()){
            put(p,label("Темп дневного плана",17,REST_INK,true),8);
            put(p,label("Факт и план на одну и ту же минуту · МСК",12,REST_SUB,false),4);
        }
        JSONArray data=array(current,"live_rows");
        ArrayList<JSONObject> ordered=new ArrayList<>();
        for(int i=0;i<data.length();i++){JSONObject o=data.optJSONObject(i);if(o!=null)ordered.add(o);}
        if(ordered.isEmpty()){
            put(p,label("Нет данных по ресторанам за выбранный период",14,MUTED,false),14);return;
        }
        Collator alphabet=Collator.getInstance(RU);
        ordered.sort((a,b)->{
            Double pa=planPercent(a),pb=planPercent(b);
            int order=Double.compare(pb==null?Double.NEGATIVE_INFINITY:pb,pa==null?Double.NEGATIVE_INFINITY:pa);
            return order!=0?order:alphabet.compare(a.optString("name"),b.optString("name"));
        });
        if(!Objects.equals(meterQuery,shown)){
            meterQuery=shown;restaurantMeters.clear();
        }
        Set<String> seen=new HashSet<>();
        for(JSONObject item:ordered){
            String key=item.optString("key"),name=item.optString("name");
            Double percent=planPercent(item),plan=number(item,"plan");
            String progress=isHallToday()?paceText(item,percent):restaurantPlanLabel(percent,plan);
            String amount=restaurantMoney(restaurantActual(item));
            LinearLayout line=col();line.setPadding(dp(11),dp(8),dp(11),dp(8));
            line.setMinimumHeight(dp(54));
            line.setBackground(new android.graphics.drawable.RippleDrawable(
                ColorStateList.valueOf(0x12932435),restaurantSurface(WHITE,12),null));
            put(line,restaurantPair(label(name,14,REST_INK,true),label(amount,spacious()?17:14,REST_INK,true)),0);
            if(percent!=null){
                int value=meterLevel(percent),start=restaurantMeters.getOrDefault(key,0);
                addRestaurantLine(line,percent,start);
                restaurantMeters.put(key,value);seen.add(key);
            }
            TextView completion=label(progress,11,restaurantPlanColor(percent),percent!=null);
            String stamp=paceStamp(item);
            Double due=number(item.optJSONObject("hall_pace"),"plan_to_now");
            if(isHallToday()&&!stamp.isEmpty()){
                String basis=due==null?"на "+stamp:"План "+restaurantMoney(due)+" · "+stamp;
                if(spacious())put(line,restaurantPair(completion,label(basis,11,REST_SUB,false)),3);
                else {put(line,completion,3);put(line,label(basis,11,REST_SUB,false),2);}
            }else put(line,completion,3);
            line.setFocusable(true);
            line.setContentDescription(name+", "+amount+", "+progress+", подробнее");
            line.setAccessibilityDelegate(new View.AccessibilityDelegate(){
                @Override public void onInitializeAccessibilityNodeInfo(View view,android.view.accessibility.AccessibilityNodeInfo info){
                    super.onInitializeAccessibilityNodeInfo(view,info);info.setClassName("android.widget.Button");
                }
            });
            line.setOnClickListener(v->showRestaurantDetail(item));
            put(p,line,5);
        }
        restaurantMeters.keySet().retainAll(seen);
    }
    private GradientDrawable restaurantSurface(int background,int radius){
        GradientDrawable surface=bg(background,radius,false);
        surface.setStroke(dp(1),REST_LINE);return surface;
    }
    private LinearLayout restaurantPair(TextView first,TextView last){
        LinearLayout pair=new LinearLayout(this);pair.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams left=new LinearLayout.LayoutParams(0,-2,1);left.setMarginEnd(dp(6));
        pair.addView(first,left);
        last.setGravity(Gravity.END);pair.addView(last,new LinearLayout.LayoutParams(-2,-2));
        return pair;
    }
    private String restaurantPlanLabel(Double percent,Double plan){
        if(percent!=null)return fmt(percent>=99.95&&percent<100?99.9:percent,1)+"% от плана";
        if(!current.optBoolean("plans_available"))return "План недоступен";
        if(plan==null)return "План не задан";
        return plan<=0?"План равен нулю":"Нет данных по выручке";
    }
    private boolean isHallToday(){
        return "hall".equals(planChannel)&&from().equals(to())&&from().equals(LocalDate.now(MSK));
    }
    private String paceStamp(JSONObject item){
        JSONObject pace=item.optJSONObject("hall_pace");
        String stamp=pace==null?"":pace.optString("as_of","");
        return stamp.matches("(?:[01][0-9]|2[0-3]):[0-5][0-9]")?stamp:"";
    }
    private String paceText(JSONObject item,Double percent){
        Double dayPlan=number(item,"plan");
        JSONObject pace=item.optJSONObject("hall_pace");
        if(dayPlan!=null && dayPlan<=0)return "План равен нулю";
        if(dayPlan==null)return restaurantPlanLabel(null,null);
        if(pace==null)return "Темп плана недоступен";
        if(pace.optInt("history_days",0)<2)return "Недостаточно истории";
        if(paceStamp(item).isEmpty())return "Нет снимка iiko на сегодня";
        if(percent==null)return "План к этому времени равен нулю";
        double delta=number(pace,"actual")-number(pace,"plan_to_now");
        String diff=(delta>0?"+":delta<0?"−":"")+restaurantMoney(Math.abs(delta));
        return fmt(percent>=99.95&&percent<100?99.9:percent,1)+"% · "+diff;
    }
    private int restaurantPlanColor(Double percent){return percent==null?REST_SUB:percent>=100?REST_GREEN:isHallToday()?REST_AMBER:REST_RED;}
    private int meterLevel(double percent){return progressLevel(isHallToday()?percent*.85:percent);}
    private int progressLevel(double percentage){return (int)Math.round(Math.max(0,Math.min(100,percentage))*10);}
    private void addRestaurantLine(LinearLayout parent,double percent,int start){
        RestaurantMeter meter=new RestaurantMeter(start,meterLevel(percent),percent>=100,isHallToday());
        LinearLayout.LayoutParams track=new LinearLayout.LayoutParams(-1,dp(7));track.topMargin=dp(8);
        parent.addView(meter,track);
    }
    private final class RestaurantMeter extends View{
        private final Paint brush=new Paint(Paint.ANTI_ALIAS_FLAG);
        private final int target,color,background;
        private final boolean withTarget;
        private int displayed;
        private ValueAnimator animation;
        RestaurantMeter(int initial,int level,boolean done,boolean withTarget){
            super(MainActivity.this);displayed=initial;target=level;
            this.withTarget=withTarget;
            color=done?REST_GREEN:withTarget?REST_AMBER:REST_RED;background=done?0xffe8f1eb:0xfff1ecef;
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        }
        @Override protected void onAttachedToWindow(){
            super.onAttachedToWindow();
            if(displayed==target||!ValueAnimator.areAnimatorsEnabled()){displayed=target;invalidate();return;}
            animation=ValueAnimator.ofInt(displayed,target);
            animation.setDuration(520);
            animation.setInterpolator(new android.view.animation.DecelerateInterpolator());
            animation.addUpdateListener(value->{displayed=(Integer)value.getAnimatedValue();invalidate();});
            animation.start();
        }
        @Override protected void onDetachedFromWindow(){
            if(animation!=null){animation.cancel();animation=null;}
            super.onDetachedFromWindow();
        }
        @Override protected void onDraw(Canvas canvas){
            float radius=getHeight()/2f,width=getWidth();
            brush.setColor(background);canvas.drawRoundRect(0,0,width,getHeight(),radius,radius,brush);
            if(displayed>0){
                brush.setColor(color);
                float fill=width*displayed/1000f;
                canvas.drawRoundRect(0,0,fill,getHeight(),Math.min(radius,fill/2),radius,brush);
            }
            if(withTarget){brush.setColor(0xff656d77);canvas.drawRect(width*.85f-dp(1),0,width*.85f+dp(1),getHeight(),brush);}
        }
    }
    private Double restaurantActual(JSONObject item){
        if(!"hall".equals(planChannel))return number(item,"total");
        Double live=number(item.optJSONObject("hall_pace"),"actual");
        return isHallToday()&&live!=null?live:number(item,"plan_hall_fact");
    }
    private Double planPercent(JSONObject item){
        if(isHallToday()){
            JSONObject pace=item.optJSONObject("hall_pace");
            Double p=number(pace,"plan_to_now"),f=number(pace,"actual");
            return paceStamp(item).isEmpty()||p==null||p<=0||f==null?null:100*f/p;
        }
        if("hall".equals(planChannel)&&!item.optBoolean("plan_hall_complete"))return null;
        Double p=number(item,"plan"),f=restaurantActual(item);
        return p==null||p<=0||f==null?null:100*f/p;
    }
    private String restaurantMoney(Double value){return value==null?"—":fmt(value,2)+" ₽";}
    private LinearLayout restaurantNumber(String name,Double value){
        LinearLayout box=col();
        put(box,label(name,12,REST_SUB,true),0);
        put(box,label(restaurantMoney(value),spacious()?23:19,REST_INK,true),2);
        return box;
    }
    private void addHourlyPlan(LinearLayout body,JSONObject pace,String stamp,Double due){
        JSONArray values=pace.optJSONArray("hourly_plan");
        if(values==null||values.length()!=24)return;
        final double[] amounts=new double[24];
        int first=24,last=-1;double high=0;
        for(int h=0;h<24;h++){
            double v=values.optDouble(h,0);
            if(!Double.isFinite(v)||v<0)return;
            amounts[h]=v;high=Math.max(high,v);
            if(v>0){first=Math.min(first,h);last=h;}
        }
        if(high<=0)return;
        final int hour=stamp.isEmpty()?-1:Integer.parseInt(stamp.substring(0,2));
        final int from=first,to=last;
        final double max=high;
        LinearLayout card=col();pad(card,13);card.setBackground(restaurantSurface(WHITE,16));
        put(card,label("План по часам",16,REST_INK,true),0);
        put(card,label("Тот же день недели · "+pace.optInt("history_days")+" из 3 недель",12,REST_SUB,false),4);
        View graph=new View(this){
            final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
            @Override protected void onDraw(Canvas canvas){
                float axis=getHeight()-dp(18), step=getWidth()/(float)(to-from+1);
                paint.setColor(REST_LINE);canvas.drawLine(0,axis,getWidth(),axis,paint);
                for(int h=from;h<=to;h++){
                    float center=(h-from+.5f)*step, bar=Math.min(dp(17),step*.60f);
                    float top=axis-(float)(amounts[h]/max)*(axis-dp(4));
                    paint.setColor(h==hour?0xff9b233a:hour>=0&&h<hour?0xffdcaeb9:0xffe7e9ed);
                    canvas.drawRoundRect(center-bar/2,top,center+bar/2,axis,dp(3),dp(3),paint);
                    if(h==from||h==to||h==hour&&h>from+1&&h<to-1){
                        paint.setColor(REST_SUB);paint.setTextSize(dp(10));paint.setTextAlign(Paint.Align.CENTER);
                        String text=String.format(RU,"%02d:00",h);
                        float half=paint.measureText(text)/2;
                        canvas.drawText(text,Math.max(half,Math.min(getWidth()-half,center)),axis+dp(14),paint);
                    }
                }
            }
        };
        graph.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        LinearLayout.LayoutParams gp=new LinearLayout.LayoutParams(-1,dp(112));gp.topMargin=dp(8);
        card.addView(graph,gp);
        if(hour>=0&&due!=null){
            double previous=0;for(int h=0;h<hour;h++)previous+=amounts[h];
            divider(card,5);
            put(card,restaurantPair(label(String.format(RU,"До %02d:00 · накопительно",hour),12,REST_SUB,false),label(restaurantMoney(previous),12,REST_INK,true)),6);
            put(card,restaurantPair(label(String.format(RU,"%02d:00–%02d:00 · весь час",hour,hour+1),12,REST_RED,true),label(restaurantMoney(amounts[hour]),12,REST_RED,true)),4);
            put(card,restaurantPair(label("Из них к "+stamp,12,REST_SUB,false),label(restaurantMoney(Math.max(0,due-previous)),12,REST_INK,true)),4);
        }
        put(body,card,10);
    }

    private void showRestaurantDetail(JSONObject item){
        if(restaurantDetail!=null)return;
        android.app.Dialog dialog=new android.app.Dialog(this,android.R.style.Theme_Material_Light_NoActionBar);
        restaurantDetail=dialog;
        dialog.setOnDismissListener(d->{if(restaurantDetail==dialog)restaurantDetail=null;});
        Window window=dialog.getWindow();
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        window.setStatusBarColor(WHITE);window.setNavigationBarColor(WHITE);
        window.getDecorView().setSystemUiVisibility(View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR);
        LinearLayout screen=col();screen.setBackgroundColor(WHITE);
        if(Build.VERSION.SDK_INT>=30){
            window.setDecorFitsSystemWindows(false);
            screen.setOnApplyWindowInsetsListener((view,insets)->{
                Insets bounds=insets.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());
                view.setPadding(bounds.left,bounds.top,bounds.right,bounds.bottom);return insets;
            });
        }
        LinearLayout heading=new LinearLayout(this);heading.setGravity(Gravity.CENTER_VERTICAL);
        heading.setPadding(dp(14),0,dp(14),0);
        Button close=btn("‹",false,dialog::dismiss);close.setContentDescription("Закрыть");
        close.setTextSize(24);close.setStateListAnimator(null);
        heading.addView(close,new LinearLayout.LayoutParams(dp(48),dp(48)));
        TextView breadcrumb=label("Рестораны",13,REST_SUB,false);
        LinearLayout.LayoutParams link=new LinearLayout.LayoutParams(-2,-2);link.setMarginStart(dp(8));
        heading.addView(breadcrumb,link);
        put(screen,heading,4);
        ScrollView viewport=new ScrollView(this);
        viewport.setFillViewport(true);
        screen.addView(viewport,new LinearLayout.LayoutParams(-1,0,1));
        LinearLayout body=col();body.setPadding(dp(17),dp(12),dp(17),dp(20));viewport.addView(body);

        boolean hall="hall".equals(planChannel);
        put(body,label(item.optString("name"),30,REST_INK,true),0);
        put(body,label(span()+" · "+(hall?"Зал":"Все каналы"),13,REST_SUB,false),4);
        Double actual=restaurantActual(item),plan=number(item,"plan"),percent=planPercent(item);
        LinearLayout summary=col();pad(summary,13);summary.setBackground(restaurantSurface(WHITE,16));
        boolean paceToday=isHallToday();
        JSONObject pace=item.optJSONObject("hall_pace");
        Double due=number(pace,"plan_to_now");
        String stamp=paceStamp(item);
        if(paceToday&&!stamp.isEmpty())put(summary,label("На "+stamp+" МСК",16,REST_INK,true),0);
        row(summary,paceToday?8:0,restaurantNumber("Факт",actual),
            restaurantNumber(paceToday?"План к этому времени":"План",paceToday?due:plan));
        TextView completion=label(paceToday?paceText(item,percent):restaurantPlanLabel(percent,plan),12,restaurantPlanColor(percent),true);
        if(percent!=null){
            addRestaurantLine(summary,percent,0);
            double delta=actual-(paceToday?due:plan);
            String detail=delta==0?"План выполнен":(delta<0?"До плана ":"Сверх плана ")+restaurantMoney(Math.abs(delta));
            if(paceToday)put(summary,restaurantPair(completion,label(delta<0?"Отстаёт":delta>0?"Опережает":"По плану",12,restaurantPlanColor(percent),true)),6);
            else if(spacious())put(summary,restaurantPair(completion,label(detail,12,REST_SUB,true)),6);
            else {put(summary,completion,5);put(summary,label(detail,12,REST_SUB,true),2);}
        }else put(summary,completion,8);
        if(paceToday){
            divider(summary,10);
            put(summary,restaurantPair(label("План на день",12,REST_SUB,false),
                label(restaurantMoney(plan),13,REST_INK,true)),7);
        }
        put(body,summary,14);
        if(paceToday&&pace!=null)addHourlyPlan(body,pace,stamp,due);
        Double checks=number(item,"checks");
        int cutoff=item.optInt("detail_cutoff",-1);
        if(cutoff>=0)put(body,label(String.format(RU,"Чеки и каналы до %02d:00 МСК",cutoff),12,REST_SUB,false),11);
        String checkLabel=hall?"Чеки по всем каналам: ":"Чеки: ";
        put(body,label(checkLabel+(checks==null?"нет данных":fmt(checks,0)),15,REST_INK,true),16);
        divider(body,10);
        put(body,label(hall?"Каналы продаж · все":"Каналы продаж",18,REST_INK,true),12);
        JSONObject channels=item.optJSONObject("channels");
        if(channels==null){
            put(body,label("Разбивка пока недоступна",14,REST_SUB,false),7);
        }else{
            String[] keys={"hall","delivery","app","kiosk","other"};
            String[] names={"Касса","Доставка","Приложение","Киоск","Не распределено"};
            int[] colors={REST_RED,0xff527763,0xff926538,0xff77798e,0xff5d6069};
            double total=0;boolean shares=true;
            for(String key:keys){
                Double value=number(channels,key);
                if(value==null&&!"other".equals(key)||value!=null&&value<0)shares=false;
                if(value!=null)total+=value;
            }
            if(shares&&total>0){
                LinearLayout distribution=new LinearLayout(this);
                for(int i=0;i<keys.length;i++){
                    Double value=number(channels,keys[i]);if(value==null||value<=0)continue;
                    View part=new View(this);part.setBackground(bg(colors[i],4,false));
                    LinearLayout.LayoutParams partP=new LinearLayout.LayoutParams(0,dp(6),(float)(value/total));
                    if(distribution.getChildCount()>0)partP.setMarginStart(dp(2));
                    distribution.addView(part,partP);
                }
                put(body,distribution,7);
            }
            for(int i=0;i<keys.length;i++){
                Double value=number(channels,keys[i]);
                if(i==4&&(value==null||value==0))continue;
                if(i>0)divider(body,3);
                LinearLayout channel=new LinearLayout(this);channel.setGravity(Gravity.CENTER_VERTICAL);
                channel.setMinimumHeight(dp(38));
                View dot=new View(this);dot.setBackground(bg(colors[i],4,false));
                LinearLayout.LayoutParams dotP=new LinearLayout.LayoutParams(dp(7),dp(7));dotP.setMarginEnd(dp(7));
                channel.addView(dot,dotP);
                channel.addView(label(names[i],13,REST_INK,true),new LinearLayout.LayoutParams(0,-2,1));
                LinearLayout numbers=col();
                TextView amount=label(restaurantMoney(value),14,REST_INK,true);amount.setGravity(Gravity.END);
                put(numbers,amount,0);
                if(shares&&total>0&&value!=null){
                    TextView share=label(fmt(100*value/total,1)+"%",11,REST_SUB,false);share.setGravity(Gravity.END);
                    put(numbers,share,0);
                }
                channel.addView(numbers,new LinearLayout.LayoutParams(-2,-2));
                put(body,channel,3);
            }
        }
        dialog.setContentView(screen);dialog.show();window.setLayout(-1,-1);screen.requestApplyInsets();
    }
}

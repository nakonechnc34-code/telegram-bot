package ru.wokker.nativepilot;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.widget.FrameLayout;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.OffsetDateTime;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeParseException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.function.IntConsumer;
import java.util.stream.Collectors;

/** Journal layout for the native completed-audit projection. No task, draft or PDF access. */
final class ControlScreen {
    interface Result { void accept(JSONObject data) throws Exception; }
    interface Request { void fetch(NativeHttp.Route route, JSONObject args, Result result, IntConsumer error); }

    private static final int PAPER=0xfff4f5f8, INK=0xff191c2a, RED=0xffcf1832, MUTED=0xff515e76;
    private static final int WHITE=Color.WHITE, BORDER=0xffe6e9f1, GREEN=0xff167452;
    private static final int OVERVIEW=0, AUDITS=1, PROFILE=2;
    private static final ZoneId MSK=ZoneId.of("Europe/Moscow");
    private static final DateTimeFormatter DATE=DateTimeFormatter.ofPattern("dd.MM.uuuu",Locale.ROOT);
    private static final DateTimeFormatter STAMP=DateTimeFormatter.ofPattern("dd.MM, HH:mm",Locale.ROOT);

    private final Activity host;
    private final Request request;
    private final IntConsumer exit;
    private final String name, position;
    private final SalesControls controls;
    private final int landingTab;
    private int requestRevision;
    private int tab, offset, days=30;
    private boolean filters, chooseRestaurant, loading, more;
    private String selectedId, error, restaurant="";
    private List<JSONObject> checks=new ArrayList<>();
    private JSONObject report;
    private LinearLayout body;
    private ScrollView scroll;
    private PortalDock dock;

    ControlScreen(Activity host,Request request,IntConsumer exit,String name,String position,boolean territoryPresentation){
        this.host=host;this.request=request;this.exit=exit;
        this.name=name;this.position=position;controls=new SalesControls(host);
        landingTab=territoryPresentation?AUDITS:OVERVIEW;
        tab=landingTab;
    }
    void start(){
        LinearLayout root=column();root.setBackgroundColor(PAPER);
        LinearLayout header=row();header.setBackgroundColor(WHITE);
        header.setPadding(dp(16),dp(10),dp(16),dp(10));
        if(landingTab==AUDITS){
            WorkspaceStyle style=new WorkspaceStyle(host);
            header.addView(style.circle(R.drawable.ws_back,"Назад",this::back));
        }
        ImageView mark=new ImageView(host);mark.setImageResource(R.drawable.wokker_login_mark);
        header.addView(mark,new LinearLayout.LayoutParams(dp(37),dp(37)));
        LinearLayout brand=column();brand.setPadding(dp(9),0,0,0);
        add(brand,text("Wokker",20,INK,800),0);
        add(brand,text("Control",12,RED,750),0);
        header.addView(brand);
        add(root,header,0);line(root,0);
        scroll=new ScrollView(host);
        root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        dock=new PortalDock(host,landingTab,new String[]{"Обзор","Аудиты","Профиль"},
            new int[]{R.drawable.control_overview,R.drawable.control_audits,R.drawable.home_profile},this::select);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);
        p.setMargins(dp(12),dp(3),dp(12),dp(4));root.addView(dock,p);
        host.setContentView(root);list(0);
    }
    void back(){
        if(selectedId!=null)list(offset);
        else if(tab!=landingTab)select(landingTab);
        else exit.accept(0);
    }
    private void select(int next){
        if(next==tab&&selectedId==null)return;
        tab=next;dock.setActive(tab);
        if(next==PROFILE){
            requestRevision++;selectedId=null;report=null;checks.clear();error=null;render();
        }else list(next==OVERVIEW?0:offset);
    }
    private void list(int next){
        offset=next;selectedId=null;checks.clear();report=null;more=false;
        fetch(NativeHttp.Route.CONTROL_LIST,"offset",next,data->{
            JSONArray items=data.getJSONArray("checks");
            List<JSONObject> loaded=new ArrayList<>();
            for(int i=0;i<items.length();i++)loaded.add(items.getJSONObject(i));
            checks=loaded;more=data.optBoolean("more");
            if(tab==OVERVIEW&&checks.stream().noneMatch(c->restaurant.equals(c.optString("restaurant"))))restaurant="";
        });
    }
    private void showReport(String id){
        if(!id.matches("[0-9]{1,19}"))return;
        selectedId=id;checks.clear();report=null;
        fetch(NativeHttp.Route.CONTROL_REPORT,"id",id,data->{
            data.getJSONObject("check");data.getJSONArray("sections");report=data;
        });
    }
    private void fetch(NativeHttp.Route route,String key,Object value,Result result){
        final int revision=++requestRevision;
        loading=true;error=null;render();
        JSONObject args=new JSONObject();
        try{args.put(key,value);}catch(org.json.JSONException impossible){throw new IllegalStateException(impossible);}
        request.fetch(route,args,data->{
            if(revision!=requestRevision||tab==PROFILE)return;
            result.accept(data);loading=false;render();
        },status->{
            if(revision!=requestRevision||tab==PROFILE)return;
            loading=false;error=status==404?"Отчёт не найден.":"Не удалось загрузить данные.";render();
        });
    }

    private int dp(int px){return controls.dp(px);}
    private GradientDrawable shape(int color,int radius){
        GradientDrawable shape=new GradientDrawable();shape.setColor(color);shape.setCornerRadius(dp(radius));return shape;
    }
    private LinearLayout row(){
        LinearLayout line=new LinearLayout(host);line.setGravity(Gravity.CENTER_VERTICAL);line.setBaselineAligned(false);return line;
    }
    private LinearLayout column(){LinearLayout line=new LinearLayout(host);line.setOrientation(LinearLayout.VERTICAL);return line;}
    private TextView text(String value,int sp,int color,int weight){
        TextView t=new TextView(host);t.setText(value);t.setTextSize(sp);t.setTextColor(color);
        t.setTypeface(SalesControls.weight(weight));t.setIncludeFontPadding(false);return t;
    }
    private void add(LinearLayout block,View view,int top){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(top);block.addView(view,p);
    }
    private void grow(LinearLayout block,View view){block.addView(view,new LinearLayout.LayoutParams(0,-2,1));}
    private void line(LinearLayout block,int top){
        View separator=new View(host);separator.setBackgroundColor(BORDER);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(1));p.topMargin=dp(top);block.addView(separator,p);
    }
    private TextView action(String label,Runnable click){
        TextView b=controls.action(label,15,INK,WHITE,BORDER,11,click);
        b.setGravity(Gravity.CENTER);b.setMinimumHeight(dp(48));return b;
    }
    private LinearLayout card(){
        LinearLayout c=column();c.setBackground(shape(WHITE,17));c.setPadding(dp(14),dp(12),dp(14),dp(14));
        add(body,c,10);return c;
    }
    private void render(){
        scroll.removeAllViews();
        body=column();body.setPadding(dp(16),dp(16),dp(16),dp(16));
        scroll.addView(body);scroll.scrollTo(0,0);
        String title=tab==PROFILE?"Профиль":tab==OVERVIEW?"Обзор":selectedId!=null?"Итоговый отчёт":landingTab==AUDITS?"Проведённые проверки":"Аудиты";
        add(body,text(title,26,INK,800),0);
        if(tab==PROFILE)renderProfile();
        else if(loading){
            LinearLayout pending=card();pending.setContentDescription("Загрузка");
            for(int i=0;i<3;i++){
                View bar=new View(host);bar.setBackground(shape(BORDER,7));
                LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(14));
                p.setMargins(0,dp(9),dp(i*35),dp(8));pending.addView(bar,p);
            }
        }else if(error!=null){
            LinearLayout box=card();add(box,text(error,15,INK,650),0);
            add(box,action("Повторить",()->{if(selectedId!=null)showReport(selectedId);else list(offset);}),9);
        }else if(report!=null)renderReport();
        else if(tab==OVERVIEW)renderOverview();
        else renderChecks();
        if(!loading&&SalesControls.motionEnabled()){
            body.setAlpha(.75f);body.setTranslationY(dp(4));
            body.animate().alpha(1).translationY(0).setDuration(175).setInterpolator(SalesControls.motionCurve()).start();
        }
    }

    private static double score(JSONObject item){return item.optDouble("score",Double.NaN);}
    private static String percent(double value){
        return Double.isFinite(value)?String.format(Locale.forLanguageTag("ru-RU"),"%.1f%%",value):"—";
    }
    private static ZonedDateTime completed(JSONObject item){
        try{return OffsetDateTime.parse(item.optString("completed_at","")).atZoneSameInstant(MSK);}
        catch(DateTimeParseException invalid){return null;}
    }
    private static String date(JSONObject item){
        ZonedDateTime stamp=completed(item);return stamp==null?"Дата не указана":stamp.format(DATE);
    }
    private View scoreRing(double mean){
        FrameLayout ring=new FrameLayout(host);
        final int stroke=dp(7);
        View track=new View(host){
            private final Paint paint=new Paint(Paint.ANTI_ALIAS_FLAG);
            @Override protected void onDraw(Canvas canvas){
                super.onDraw(canvas);
                float mid=stroke*.5f,w=getWidth()-mid,h=getHeight()-mid;
                paint.setStyle(Paint.Style.STROKE);paint.setStrokeWidth(stroke);paint.setColor(0xffeceef3);
                canvas.drawOval(mid,mid,w,h,paint);
                if(Double.isFinite(mean)){
                    paint.setColor(RED);
                    canvas.drawArc(mid,mid,w,h,-90,(float)(3.6*Math.min(100,Math.max(0,mean))),false,paint);
                }
            }
        };
        track.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        ring.addView(track,new FrameLayout.LayoutParams(-1,-1));
        TextView value=text(Double.isFinite(mean)?Long.toString(Math.round(mean))+"%":"—",22,INK,800);
        value.setGravity(Gravity.CENTER);
        ring.addView(value,new FrameLayout.LayoutParams(-1,-1));
        ring.setContentDescription("Средняя оценка: "+percent(mean));
        value.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        ring.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_YES);
        return ring;
    }
    private void renderOverview(){
        LinearLayout box=card(),heading=row();
        grow(heading,text("Результаты",18,INK,750));
        heading.addView(controls.action(filters?"−  Фильтры":"+  Фильтры",12,MUTED,WHITE,0,9,()->{
            filters=!filters;render();
        }));add(box,heading,0);
        if(filters)renderFilters(box);
        if(more)add(box,text("Обзор по последним 50 проверкам. Остальные в «Аудитах».",13,MUTED,500),4);
        ZonedDateTime cutoff=ZonedDateTime.now(MSK).minusDays(days);
        List<JSONObject> done=checks.stream().filter(c->restaurant.isEmpty()||restaurant.equals(c.optString("restaurant")))
            .filter(c->{ZonedDateTime stamp=completed(c);return stamp!=null&&!stamp.isBefore(cutoff);}).collect(Collectors.toList());
        List<JSONObject> rated=done.stream().filter(c->Double.isFinite(score(c))).collect(Collectors.toList());
        LinearLayout stats=row(),right=column();
        double overall=rated.stream().mapToDouble(ControlScreen::score).average().orElse(Double.NaN);
        int size=host.getResources().getConfiguration().fontScale>1.3f?108:96;
        stats.addView(scoreRing(overall),new LinearLayout.LayoutParams(dp(size),dp(size)));
        right.setPadding(dp(13),0,0,0);
        add(right,text("Средняя оценка",14,INK,700),0);
        add(right,text("Завершено: "+done.size(),13,MUTED,450),5);
        grow(stats,right);add(box,stats,8);
        String scope=days+" дней · "+(restaurant.isEmpty()?"Все рестораны":restaurant);
        add(box,text(scope,12,MUTED,450),8);line(box,9);
        if(rated.isEmpty())add(box,text("За период нет оценок.",13,MUTED,450),8);
        else{
            add(box,text("Последние проверки",14,INK,700),8);
            Map<String,List<Double>> groups=new LinkedHashMap<>();
            for(JSONObject c:rated)groups.computeIfAbsent(c.optString("restaurant"),k->new ArrayList<>()).add(score(c));
            // Registry is sorted newest first; show the same five oldest-to-newest as in the PWA.
            for(int i=Math.min(5,rated.size())-1;i>=0;i--){
                JSONObject c=rated.get(i);LinearLayout trend=row();
                grow(trend,text(completed(c).format(STAMP)+" МСК · "+c.optString("restaurant"),12,MUTED,450));
                LinearLayout meter=row();meter.setBackground(shape(0xffe1e3e7,3));
                View fill=new View(host);fill.setBackground(shape(0xffb797a1,3));
                meter.addView(fill,new LinearLayout.LayoutParams(dp((int)Math.round(.55*Math.max(0,Math.min(100,score(c))))),-1));
                trend.addView(meter,new LinearLayout.LayoutParams(dp(55),dp(6)));
                TextView result=text(percent(score(c)),12,INK,700);result.setPadding(dp(6),0,0,0);
                trend.addView(result);add(box,trend,6);
            }
            line(box,8);add(box,text("Результаты ресторанов",14,INK,700),7);
            for(Map.Entry<String,List<Double>> entry:groups.entrySet()){
                LinearLayout item=row();grow(item,text(entry.getKey(),13,MUTED,450));
                double mean=entry.getValue().stream().mapToDouble(Double::doubleValue).average().orElse(Double.NaN);
                item.addView(text(percent(mean),13,INK,750));add(box,item,8);
            }
        }
        LinearLayout history=card();
        add(history,text("Проведённые проверки",16,INK,700),0);
        add(history,action("История аудитов",()->select(AUDITS)),10);
    }
    private void renderFilters(LinearLayout block){
        LinearLayout periods=row();
        for(int period:new int[]{7,30,90}){
            boolean active=days==period;
            TextView t=controls.action(period+" дней",13,active?RED:MUTED,active?0xfffbeef1:WHITE,0,10,()->{
                days=period;render();
            });
            t.setSelected(active);t.setGravity(Gravity.CENTER);grow(periods,t);
        }
        add(block,periods,0);
        List<String> names=checks.stream().map(c->c.optString("restaurant")).filter(n->!n.isEmpty()).distinct().sorted().collect(Collectors.toList());
        names.add(0,"Все рестораны");
        add(block,action(restaurant.isEmpty()?names.get(0):restaurant,()->{
            chooseRestaurant=!chooseRestaurant;render();
        }),6);
        if(chooseRestaurant)for(int i=0;i<names.size();i++){
            String label=names.get(i),value=i==0?"":label;
            add(block,action(label,()->{restaurant=value;chooseRestaurant=false;render();}),4);
        }
    }
    private void renderChecks(){
        if(checks.isEmpty())add(card(),text("Проведённых проверок нет",14,MUTED,450),0);
        String group=null;LinearLayout rows=null;
        for(JSONObject item:checks){
            String day=date(item);
            if(!day.equals(group)){
                group=day;add(body,text(day,13,MUTED,650),12);rows=card();
            }else line(rows,3);
            String id=item.optString("id","");
            LinearLayout check=row(),copy=column();
            check.setPadding(0,dp(7),0,dp(7));check.setMinimumHeight(dp(54));
            TextView value=text(percent(score(item)),14,INK,750);value.setPadding(0,0,dp(9),0);check.addView(value);
            add(copy,text(item.optString("title","Проверка"),14,INK,700),0);
            add(copy,text(item.optString("restaurant","Ресторан"),12,MUTED,450),4);
            grow(check,copy);
            if(id.matches("[0-9]{1,19}")){
                check.setFocusable(true);check.setOnClickListener(v->showReport(id));SalesControls.press(check);
                TextView hint=text("Итог",12,GREEN,650);hint.setPadding(dp(6),0,0,0);check.addView(hint);
            }
            add(rows,check,0);
        }
        if(offset>0)add(body,action("Предыдущие",()->list(Math.max(0,offset-50))),10);
        if(more&&offset<10000)add(body,action("Следующие",()->list(offset+50)),9);
    }
    private void renderReport(){
        JSONObject check=report.optJSONObject("check");
        add(body,text(check.optString("restaurant","Ресторан")+" · "+date(check),13,MUTED,450),8);
        LinearLayout headline=card();
        headline.setBackground(shape(0xff202532,20));
        headline.setPadding(dp(18),dp(15),dp(18),dp(17));
        add(headline,text(check.optString("title","Проверка"),16,WHITE,700),0);
        double value=score(check);
        add(headline,text(Double.isFinite(value)?percent(value):"Без оценки",Double.isFinite(value)?40:18,WHITE,800),5);
        JSONArray sections=report.optJSONArray("sections");
        if(sections.length()==0)add(body,text("Нет разбивки по разделам",14,MUTED,450),12);
        for(int i=0;i<sections.length();i++){
            JSONObject item=sections.optJSONObject(i);if(item==null)continue;
            LinearLayout box=card(),line=row();
            grow(line,text(item.optString("title","Раздел"),15,INK,700));
            if(Double.isFinite(score(item)))line.addView(text(percent(score(item)),15,INK,700));
            add(box,line,0);add(box,text("Баллы: "+item.optInt("earned")+" / "+item.optInt("possible"),14,MUTED,500),5);
            add(box,text("Выполнено: "+item.optInt("passed")+" · Не выполнено: "+item.optInt("failed"),13,MUTED,450),4);
        }
        add(body,action("К отчётам",()->list(offset)),10);
    }
    private void renderProfile(){
        add(body,text("Учётная запись",13,MUTED,450),8);
        LinearLayout identity=card(),top=row(),copy=column();
        TextView avatar=text(name.isEmpty()?"W":name.substring(0,name.offsetByCodePoints(0,1)).toUpperCase(Locale.ROOT),16,INK,750);
        avatar.setBackground(shape(PAPER,22));avatar.setGravity(Gravity.CENTER);
        top.addView(avatar,new LinearLayout.LayoutParams(dp(44),dp(44)));
        copy.setPadding(dp(12),0,0,0);add(copy,text(name,16,INK,700),0);
        if(!position.isEmpty())add(copy,text(position,13,MUTED,450),4);
        grow(top,copy);add(identity,top,0);
        add(identity,action("На портал",()->exit.accept(0)),12);
        LinearLayout access=card();add(access,text("Рабочие функции",16,INK,700),0);
        add(access,text("Обычные проверки сети · Только просмотр",13,MUTED,450),6);
        add(access,action("История аудитов",()->select(AUDITS)),10);
        add(access,action("Профиль Wokker",()->exit.accept(2)),6);
    }
}

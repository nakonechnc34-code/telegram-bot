package ru.wokker.nativepilot;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.Locale;
import java.util.function.IntConsumer;

/** Native, read-only view of the same completed-audit projection as the web portal. */
final class ClassicControlScreen {

    private static final int PAPER=0xfff5f6fa, INK=0xff1a2030, RED=0xffd50920, MUTED=0xff596176;
    private static final int WHITE=Color.WHITE, BORDER=0xffe6e9f1, BRAND_BG=0xffffe8ed;
    private final Activity host;
    private final ControlScreen.Request request;
    private final IntConsumer exit;
    private final Runnable overview;
    private int offset, requestRevision;
    private boolean detail, loading, more;
    private String selectedId, error;
    private JSONArray checks;
    private JSONObject report;
    private LinearLayout body;

    ClassicControlScreen(Activity host,ControlScreen.Request request,IntConsumer exit,Runnable overview){
        this.host=host;this.request=request;this.exit=exit;this.overview=overview;
    }
    void start(){list(0);}
    void back(){if(detail)list(offset);else exit.accept(0);}

    private void list(int next){
        offset=next;detail=false;selectedId=null;checks=null;report=null;more=false;
        fetch(NativeHttp.Route.CONTROL_LIST,"offset",next,data->{
            checks=data.getJSONArray("checks");more=data.optBoolean("more")&&offset<10000;
        });
    }
    private void showReport(String id){
        if(!id.matches("[0-9]{1,19}"))return;
        detail=true;selectedId=id;checks=null;report=null;
        fetch(NativeHttp.Route.CONTROL_REPORT,"id",id,data->{
            data.getJSONObject("check");data.getJSONArray("sections");report=data;
        });
    }
    private void fetch(NativeHttp.Route route,String key,Object value,ControlScreen.Result result){
        final int revision=++requestRevision;
        loading=true;error=null;render();
        JSONObject body=new JSONObject();
        try{body.put(key,value);}catch(org.json.JSONException impossible){throw new IllegalStateException(impossible);}
        request.fetch(route,body,data->{if(revision==requestRevision){result.accept(data);loading=false;render();}},status->{
            if(revision!=requestRevision)return;
            loading=false;error=status==404?"Отчёт не найден.":"Не удалось загрузить данные.";render();
        });
    }

    private int dp(int px){return Math.round(px*host.getResources().getDisplayMetrics().density);}
    private GradientDrawable shape(int color,int stroke,int radius){
        GradientDrawable shape=new GradientDrawable();shape.setColor(color);shape.setCornerRadius(dp(radius));
        if(stroke!=0)shape.setStroke(dp(1),stroke);
        return shape;
    }
    private LinearLayout row(){LinearLayout line=new LinearLayout(host);line.setGravity(Gravity.CENTER_VERTICAL);return line;}
    private LinearLayout column(){LinearLayout line=new LinearLayout(host);line.setOrientation(LinearLayout.VERTICAL);return line;}
    private TextView text(String value,int sp,int color,boolean bold){
        TextView t=new TextView(host);t.setText(value);t.setTextSize(sp);t.setTextColor(color);
        if(bold)t.setTypeface(Typeface.DEFAULT,Typeface.BOLD);
        return t;
    }
    private void add(LinearLayout block,View view,int top){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(top);block.addView(view,p);
    }
    private void actionStyle(View view,int bg,int stroke,int radius,Runnable onClick){
        view.setBackground(new RippleDrawable(ColorStateList.valueOf(0x24d50920),shape(bg,stroke,radius),null));
        view.setFocusable(true);view.setOnClickListener(v->onClick.run());
    }
    private TextView action(String label,Runnable click){
        TextView t=text(label,14,RED,true);t.setGravity(Gravity.CENTER);t.setMinHeight(dp(48));t.setPadding(dp(9),0,dp(9),0);
        actionStyle(t,WHITE,BORDER,14,click);return t;
    }
    private LinearLayout card(){
        LinearLayout c=column();c.setBackground(shape(WHITE,BORDER,18));c.setPadding(dp(14),dp(13),dp(14),dp(13));return c;
    }
    private void render(){
        ScrollView scroll=new ScrollView(host);scroll.setFillViewport(true);scroll.setBackgroundColor(PAPER);
        body=column();body.setPadding(dp(16),dp(12),dp(16),dp(24));scroll.addView(body);
        LinearLayout nav=row();
        nav.addView(action("Назад",this::back),new LinearLayout.LayoutParams(-2,-2));
        nav.addView(new View(host),new LinearLayout.LayoutParams(0,1,1));
        nav.addView(action("Профиль",()->exit.accept(2)),new LinearLayout.LayoutParams(-2,-2));
        add(body,nav,0);
        add(body,text("Wokker Control",25,INK,true),14);
        add(body,text("Журнал смены",15,RED,true),3);
        add(body,text(detail?"Итог проверки":"Проведённые проверки",19,INK,true),18);
        if(loading){
            ProgressBar p=new ProgressBar(host,null,android.R.attr.progressBarStyleHorizontal);
            p.setIndeterminate(true);p.setIndeterminateTintList(ColorStateList.valueOf(RED));
            add(body,p,9);add(body,text("Загружаем…",14,MUTED,false),5);
        }else if(error!=null){
            add(body,text(error,15,INK,true),11);
            add(body,action("Повторить",()->{if(detail)showReport(selectedId);else list(offset);}),9);
        }else if(detail&&report!=null)renderReport();
        else if(checks!=null){
            add(body,action("Обзор",overview),8);
            renderChecks();
        }
        host.setContentView(scroll);
    }
    private static String score(JSONObject value){
        double score=value.optDouble("score",Double.NaN);
        return Double.isNaN(score)?"Без оценки":String.format(Locale.forLanguageTag("ru-RU"),"%.1f%%",score);
    }
    private static String date(JSONObject item){
        try{
            return java.time.OffsetDateTime.parse(item.optString("completed_at",""))
                .atZoneSameInstant(java.time.ZoneId.of("Europe/Moscow"))
                .format(java.time.format.DateTimeFormatter.ofPattern("dd.MM.uuuu",Locale.ROOT));
        }catch(java.time.format.DateTimeParseException invalid){return "";}
    }
    private void summary(LinearLayout card,JSONObject item){
        TextView value=text(score(item),15,RED,true);value.setBackground(shape(BRAND_BG,0,10));
        value.setPadding(dp(9),dp(4),dp(9),dp(4));
        LinearLayout top=row();
        top.addView(text(item.optString("restaurant","Ресторан"),15,INK,true),new LinearLayout.LayoutParams(0,-2,1));
        top.addView(value,new LinearLayout.LayoutParams(-2,-2));add(card,top,0);
        add(card,text(item.optString("title","Проверка"),16,INK,true),7);
        String date=date(item);if(!date.isEmpty())add(card,text(date,13,MUTED,false),4);
    }
    private void renderChecks(){
        if(checks.length()==0){
            LinearLayout empty=card();add(empty,text("Проведённых проверок нет",14,MUTED,false),0);add(body,empty,10);
        }
        for(int i=0;i<checks.length();i++){
            JSONObject item=checks.optJSONObject(i);if(item==null)continue;
            String id=item.optString("id","");
            LinearLayout card=card();summary(card,item);
            if(id.matches("[0-9]{1,19}")){
                TextView open=action("Открыть итог",()->showReport(id));
                open.setContentDescription("Открыть итог: "+item.optString("title","Проверка"));
                add(card,open,8);
            }
            add(body,card,9);
        }
        if(offset>0)add(body,action("Предыдущие",()->list(Math.max(0,offset-50))),10);
        if(more)add(body,action("Следующие",()->list(offset+50)),9);
    }
    private void renderReport(){
        LinearLayout headline=card();summary(headline,report.optJSONObject("check"));add(body,headline,10);
        JSONArray sections=report.optJSONArray("sections");
        if(sections.length()==0)add(body,text("Нет разбивки по разделам",14,MUTED,false),12);
        for(int i=0;i<sections.length();i++){
            JSONObject item=sections.optJSONObject(i);if(item==null)continue;
            LinearLayout card=card();
            add(card,text(item.optString("title","Раздел"),15,INK,true),0);
            add(card,text("Баллы: "+item.optInt("earned")+" / "+item.optInt("possible"),14,MUTED,false),5);
            add(card,text("Выполнено: "+item.optInt("passed")+" · Не выполнено: "+item.optInt("failed"),13,MUTED,false),3);
            add(body,card,9);
        }
    }
}

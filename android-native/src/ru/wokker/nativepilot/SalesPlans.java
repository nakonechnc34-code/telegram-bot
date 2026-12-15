package ru.wokker.nativepilot;

import android.app.AlertDialog;
import android.graphics.drawable.ClipDrawable;
import android.graphics.drawable.LayerDrawable;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import java.text.Collator;
import java.text.NumberFormat;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.*;
import org.json.JSONArray;
import org.json.JSONObject;

/** Displays server-provided plan/pace evidence using the same presentation rules as the mobile PWA. */
final class SalesPlans {
    private static final int WHITE=0xffffffff, INK=0xff172338, MUTED=0xff52647a,
        LINE=0xffdfe6f0, RED=0xffa62339, GREEN=0xff14663f, AMBER=0xff795300;
    private static final int PROGRESS_TRACK=0xffede8e9, PROGRESS_AMBER=0xffbd8800;
    private static final Locale RU=new Locale("ru");
    private static final DateTimeFormatter DATE=DateTimeFormatter.ofPattern("dd.MM.yyyy",RU);
    private final MainActivity ui;
    private final PilotFilters.Selection range;
    private final boolean selected,hall,configured,today;
    private final int days;
    private final List<PlanRow> points=new ArrayList<>();

    private static Double n(JSONObject o,String key){return PilotData.value(o,key);}
    SalesPlans(MainActivity ui,JSONObject report,PilotFilters.Selection range,boolean selected,boolean hall){
        this.ui=ui;this.range=range;this.selected=selected;this.hall=hall;
        days=report.optInt("days",-1);
        today=report.optBoolean("intraday");configured=!hall||report.optBoolean("hall_configured");
        JSONArray directory=PilotData.array(report,"restaurants");
        for(int i=0;i<directory.length();i++){JSONObject source=directory.optJSONObject(i);if(source!=null)points.add(new PlanRow(source));}
        Collator order=Collator.getInstance(RU);
        points.sort((a,b)->{
            int compared=Comparator.nullsLast(Comparator.<Double>reverseOrder()).compare(a.ratio,b.ratio);
            return compared!=0?compared:order.compare(a.name,b.name);
        });
    }
    private final class PlanRow {
        final String name,key,asOf;
        final Double fact,plan,daily,shown,ratio;
        final boolean comparable;
        final int history;
        final JSONObject pace;
        PlanRow(JSONObject raw){
            name=raw.optString("name","Ресторан");key=raw.optString("key");
            pace=PilotData.obj(raw,"pace");
            asOf=pace.optString("as_of","");history=pace.optInt("history_days",0);
            daily=n(raw,"plan");
            Double close=n(raw,"actual"), live=n(pace,"actual");
            plan=today?n(pace,"plan_to_now"):daily;
            fact=today?live:close;
            shown=!configured?null:today&&live!=null?live:close;
            boolean full=days>0&&raw.optInt("plan_days")==days&&raw.optInt("actual_days")==days;
            comparable=configured&&fact!=null&&plan!=null&&plan>=0&&
                (today?asOf.matches("([01][0-9]|2[0-3]):[0-5][0-9]")&&(daily!=null&&daily==0||history>=2):full);
            ratio=configured&&fact!=null&&plan!=null&&plan>0&&(today||full)?fact/plan:null;
        }
        String note(){
            if(!configured)return "Канал «Зал» не настроен";
            if(daily==null)return "План не задан";
            if(daily==0)return "План равен нулю";
            if(today&&history<2)return "История: "+history+" из 3 · нужно 2";
            if(today&&asOf.isEmpty())return "Нет снимка iiko на сегодня";
            return "Нет данных по выручке";
        }
    }
    private int dp(int value){return Math.round(value*ui.getResources().getDisplayMetrics().density);}
    private LinearLayout col(){LinearLayout box=new LinearLayout(ui);box.setOrientation(LinearLayout.VERTICAL);return box;}
    private void add(LinearLayout box,View v,int gap){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(gap);box.addView(v,p);
    }
    private TextView text(String label,int size,int color,boolean bold){
        TextView t=new TextView(ui);t.setText(label);t.setTextSize(size);t.setTextColor(color);
        if(bold)t.setTypeface(android.graphics.Typeface.create("sans-serif-medium",0));return t;
    }
    private GradientDrawable rounded(int fill,int radius){
        GradientDrawable shape=new GradientDrawable();shape.setColor(fill);shape.setCornerRadius(dp(radius));return shape;
    }
    private LinearLayout card(boolean company){
        LinearLayout box=col();box.setPadding(dp(13),dp(10),dp(13),dp(10));
        GradientDrawable surface=company
            ?new GradientDrawable(GradientDrawable.Orientation.TL_BR,new int[]{0xfff9fcff,0xffedf4fa})
            :rounded(WHITE,14);
        surface.setCornerRadius(dp(14));surface.setStroke(dp(1),company?0xffdae5f0:LINE);
        box.setBackground(surface);
        return box;
    }
    private String number(Double val){
        if(val==null)return "—";
        NumberFormat f=NumberFormat.getNumberInstance(RU);f.setMaximumFractionDigits(1);return f.format(val);
    }
    private String money(Double val){return val==null?"—":number(val)+" ₽";}
    private String percent(Double ratio){
        if(ratio==null)return "—";
        if(ratio<1&&ratio>=.9995)ratio=.999;
        if(ratio<.98&&ratio>=.9795)ratio=.979;
        return number(ratio*100)+"%";
    }
    private int tone(Double ratio){return ratio==null?MUTED:ratio>=1?GREEN:ratio>=.98?AMBER:RED;}
    private String signed(double delta){return (delta>0?"+":"")+money(delta);}
    private void line(LinearLayout box,String title,String value,int color){
        LinearLayout line=new LinearLayout(ui);line.setGravity(Gravity.CENTER_VERTICAL);line.setPadding(0,dp(5),0,dp(5));
        line.addView(text(title,13,MUTED,false),new LinearLayout.LayoutParams(0,-2,1.3f));
        TextView amount=text(value,14,color,true);amount.setGravity(Gravity.END);
        line.addView(amount,new LinearLayout.LayoutParams(0,-2,1));add(box,line,1);
    }
    private void summaryRow(LinearLayout card,String name,Double amount,boolean company){
        LinearLayout row=new LinearLayout(ui);
        row.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout label=col();
        add(label,text(name,company?14:13,INK,true),0);
        if(company)add(label,text("Подробнее",12,0xff5d7087,true),2);
        row.addView(label,new LinearLayout.LayoutParams(0,-2,1.1f));
        TextView metric=text(money(amount),company?22:16,INK,true);
        metric.setGravity(Gravity.END);metric.setPadding(dp(6),0,0,0);
        row.addView(metric,new LinearLayout.LayoutParams(0,-2,1));
        add(card,row,0);
    }
    private void progress(LinearLayout card,Double ratio,String note,Double difference){
        if(ratio==null){add(card,text(note,13,MUTED,false),4);return;}
        ProgressBar progress=new ProgressBar(ui,null,android.R.attr.progressBarStyleHorizontal);
        ClipDrawable fill=new ClipDrawable(rounded(tone(ratio)==AMBER?PROGRESS_AMBER:tone(ratio),9),
            Gravity.START,ClipDrawable.HORIZONTAL);
        LayerDrawable layers=new LayerDrawable(new android.graphics.drawable.Drawable[]{rounded(PROGRESS_TRACK,9),fill});
        layers.setId(0,android.R.id.background);layers.setId(1,android.R.id.progress);
        progress.setProgressDrawable(layers);
        progress.setMax(10000);progress.setProgress((int)Math.round(Math.max(0,Math.min(1,ratio))*10000));
        progress.setContentDescription("Выполнение плана: "+percent(ratio));
        LinearLayout.LayoutParams barSize=new LinearLayout.LayoutParams(-1,dp(7));
        barSize.topMargin=dp(6);card.addView(progress,barSize);
        LinearLayout summary=new LinearLayout(ui);summary.setGravity(Gravity.CENTER_VERTICAL);
        summary.addView(text(percent(ratio)+" плана",13,tone(ratio),true),new LinearLayout.LayoutParams(0,-2,1));
        TextView delta=text(difference==null?"":signed(difference),13,tone(ratio),true);delta.setGravity(Gravity.END);
        summary.addView(delta,new LinearLayout.LayoutParams(0,-2,1));add(card,summary,4);
    }
    private void tappable(LinearLayout panel,String label,Runnable open){
        panel.setContentDescription(label);panel.setFocusable(true);SalesControls.press(panel);panel.setOnClickListener(v->open.run());
    }
    void draw(LinearLayout body){
        if(points.isEmpty()){add(body,text("Нет данных по ресторанам за выбранный период.",14,MUTED,false),9);return;}
        double plan=0,fact=0,actual=0;int matched=0,observed=0;
        for(PlanRow point:points){
            if(point.comparable){plan+=point.plan;fact+=point.fact;matched++;}
            if(point.shown!=null){observed++;actual+=point.shown;}
        }
        boolean pair=matched>0&&plan>0;
        Double total=pair?Double.valueOf(fact):observed>0?Double.valueOf(actual):null;
        Double target=pair?Double.valueOf(plan):null,ratio=pair?Double.valueOf(fact/plan):null;
        Double change=pair?Double.valueOf(fact-plan):null;
        String coverage="Сравнение: "+matched+" из "+points.size()+" ресторанов";
        String noPlan=configured?"Нет сопоставимого плана":"Канал «Зал» не настроен";
        String company=selected?"По выбранным ресторанам":"По компании";
        LinearLayout totalCard=card(true);
        summaryRow(totalCard,company,total,true);
        progress(totalCard,ratio,noPlan,change);
        if(pair&&matched<points.size())add(totalCard,text(coverage,12,MUTED,false),4);
        tappable(totalCard,company,()->company(company,total,target,ratio,change,noPlan,coverage));add(body,totalCard,8);
        for(PlanRow item:points){
            LinearLayout box=card(false);summaryRow(box,item.name,item.shown,false);
            progress(box,item.ratio,item.note(),item.ratio==null?null:item.fact-item.plan);
            tappable(box,item.name,()->restaurant(item));add(body,box,8);
        }
    }
    private AlertDialog detailDialog(String name,LinearLayout content){
        ScrollView scroll=SalesDialog.scrollBody(ui);scroll.setFillViewport(false);scroll.addView(content);
        content.setPadding(dp(14),dp(6),dp(14),dp(14));
        AlertDialog dialog=new AlertDialog.Builder(ui).setTitle(name).setView(scroll).setPositiveButton("Закрыть",null).create();
        ui.showSalesDialog(dialog);return dialog;
    }
    private String date(LocalDate from,LocalDate to){return from.format(DATE)+(from.equals(to)?"":" — "+to.format(DATE))+" · "+(hall?"Зал":"Все каналы");}
    private String planLabel(){return today?"План к этому времени":"План";}
    private void company(String name,Double total,Double target,Double ratio,Double change,String empty,String coverage){
        LinearLayout details=col();LocalDate now=LocalDate.now(PilotFilters.MSK);
        add(details,text(date(range.start(now),range.end(now)),12,MUTED,false),0);
        line(details,"Факт",money(total),INK);line(details,planLabel(),money(target),INK);
        if(ratio!=null){line(details,"Выполнение",percent(ratio),tone(ratio));line(details,"Разница",signed(change),tone(ratio));}
        else add(details,text(empty,13,MUTED,false),4);
        add(details,text(coverage,12,MUTED,false),5);add(details,text("Рестораны",14,INK,true),10);
        for(PlanRow point:points)line(details,point.name,percent(point.ratio),tone(point.ratio));
        detailDialog(name,details);
    }
    private void restaurant(PlanRow item){
        LinearLayout details=col(), breakdown=col();
        LocalDate now=LocalDate.now(PilotFilters.MSK), from=range.start(now), to=range.end(now);
        add(details,text(date(from,to),12,MUTED,false),0);
        if(today&&!item.asOf.isEmpty())add(details,text("На "+item.asOf+" МСК",14,INK,true),7);
        line(details,"Факт",money(item.shown),INK);line(details,planLabel(),money(item.plan),INK);
        if(item.ratio!=null)line(details,"Выполнение",percent(item.ratio),tone(item.ratio));
        else add(details,text(item.note(),13,MUTED,false),3);
        if(today){line(details,"План на день",money(item.daily),INK);hourly(details,item);}
        add(breakdown,text("Загружаем чеки и каналы…",13,MUTED,false),0);add(details,breakdown,8);
        AlertDialog dialog=detailDialog(item.name,details);
        if(!configured){
            breakdown.removeAllViews();add(breakdown,text(item.note(),13,MUTED,false),0);return;
        }
        ui.loadPlanBreakdown(dialog,item.key,from,to,body->paintBreakdown(breakdown,body),()->{
            breakdown.removeAllViews();add(breakdown,text("Не удалось загрузить чеки и каналы.",13,MUTED,false),0);
        });
    }
    private void paintBreakdown(LinearLayout body,JSONObject result){
        body.removeAllViews();int cutoff=result.optInt("cutoff_hour",-1);
        if(cutoff>=0&&cutoff<=24)add(body,text(String.format(Locale.ROOT,"Чеки и каналы до %02d:00 МСК",cutoff),12,MUTED,false),0);
        Double check=n(PilotData.obj(result,"metrics"),"checks");
        line(body,hall?"Чеки по всем каналам":"Чеки",check==null?"Нет данных":number(check),INK);
        add(body,text(hall?"Каналы продаж · все":"Каналы продаж",15,INK,true),6);
        JSONObject row=PilotData.array(result,"comparisons").optJSONObject(0);
        JSONObject channels=row==null?null:row.optJSONObject("current");
        if(channels==null){add(body,text("Разбивка пока недоступна",13,MUTED,false),4);return;}
        String[] keys={"hall","delivery","app","kiosk","other"}, names={"Касса","Доставка","Приложение","Киоск","Не распределено"};
        for(int i=0;i<keys.length;i++){
            Double value=n(channels,keys[i]);if(i==4&&(value==null||value==0))continue;
            line(body,names[i],money(value),INK);
        }
    }
    private void hourly(LinearLayout details,PlanRow row){
        JSONArray series=row.pace.optJSONArray("hourly_plan");
        if(series==null||series.length()!=24)return;
        final double[] bars=new double[24];int lo=24,hi=-1;double mx=0;
        for(int i=0;i<bars.length;i++){double v=series.optDouble(i,Double.NaN);if(!Double.isFinite(v)||v<0)return;
            bars[i]=v;if(v>0){lo=Math.min(lo,i);hi=i;mx=Math.max(mx,v);}}
        if(hi<lo)return;
        int active=-1;
        if(row.asOf.matches("([01][0-9]|2[0-3]):[0-5][0-9]"))active=Integer.parseInt(row.asOf.substring(0,2));
        final int first=lo,last=hi,hour=active;final double ceiling=mx;
        add(details,text("План по часам",14,INK,true),9);
        add(details,text("Тот же день недели · "+row.history+" из 3 недель",12,MUTED,false),3);
        View graph=new View(ui){private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
            @Override protected void onDraw(Canvas c){
                float step=(float)getWidth()/(last-first+1), bottom=getHeight()-dp(20);
                for(int i=first;i<=last;i++){
                    p.setColor(i==hour?RED:i<hour?0xffdcaeb9:0xffe3eaf1);float x=step*(i-first+.18f);
                    c.drawRoundRect(x,bottom-(float)(bars[i]/ceiling)*bottom,x+step*.64f,bottom,dp(3),dp(3),p);
                    if(i==first||i==last||i==hour&&i>first+1&&i<last-1){
                        p.setColor(MUTED);p.setTextSize(dp(10));
                        String mark=String.format(Locale.ROOT,"%02d:00",i);
                        c.drawText(mark,Math.max(0,Math.min(getWidth()-p.measureText(mark),x)),getHeight()-dp(4),p);
                    }
                }
            }
        };
        graph.setContentDescription("Распределение плана по часам");
        details.addView(graph,new LinearLayout.LayoutParams(-1,dp(94)));
        if(hour>=0&&row.plan!=null){
            double preceding=0;for(int i=0;i<hour;i++)preceding+=bars[i];
            line(details,String.format(Locale.ROOT,"До %02d:00 · накопительно",hour),money(preceding),INK);
            line(details,"Текущий час целиком",money(bars[hour]),INK);
            line(details,"Из них к "+row.asOf,money(Math.max(0,row.plan-preceding)),INK);
        }
    }
}

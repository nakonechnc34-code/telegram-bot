package ru.wokker.nativepilot;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Canvas;
import android.graphics.DashPathEffect;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import java.text.NumberFormat;
import java.time.LocalDate;
import java.time.temporal.ChronoUnit;
import java.util.*;
import org.json.JSONObject;

/** Native rendering of the authorized Sales overview read model, not a second source of business data. */
final class SalesOverview {
    private static final int PAPER=0xffeff5fb, WHITE=0xffffffff, INK=0xff172338, MUTED=0xff52647a,
        LINE=0xffdfe6f0, RED=0xff932435, TINT=0xfff8e9ed, GREEN=0xff16704b;
    private static final String[] KEYS={"hall","delivery","app","kiosk","other"};
    private static final String[] NAMES={"Касса","Доставка","Приложение","Киоск","Не распределено"};
    private static final int[] COLORS={0xffb73256,0xff597fb4,0xff5e947b,0xffdba355,0xff948da1};
    private final MainActivity ui;
    private final JSONObject report;
    private final PilotFilters.Selection range;
    private final boolean selected;
    private boolean checks;

    SalesOverview(MainActivity ui,JSONObject report,PilotFilters.Selection range,boolean selected,boolean checks){
        this.ui=ui;this.report=report;this.range=range;this.selected=selected;this.checks=checks;
    }
    private int dp(float v){return Math.round(v*ui.getResources().getDisplayMetrics().density);}
    private static Double val(JSONObject o,String key){return PilotData.value(o,key);}
    private static JSONObject obj(JSONObject o,String key){return PilotData.obj(o,key);}
    private static List<JSONObject> rows(JSONObject o,String key){
        ArrayList<JSONObject> values=new ArrayList<>();org.json.JSONArray all=PilotData.array(o,key);
        for(int i=0;i<all.length();i++){JSONObject row=all.optJSONObject(i);if(row!=null)values.add(row);}return values;
    }
    private String number(Double value){
        if(value==null)return "—";
        NumberFormat f=NumberFormat.getNumberInstance(new Locale("ru"));f.setMaximumFractionDigits(1);return f.format(value);
    }
    private String format(Double val,String type){
        if(val==null)return "—";
        if(type.equals("%"))return number(val*100)+"%";
        return number(val)+type;
    }
    private String delta(Double now,Double prior,String type){
        if(now==null||prior==null)return "—";
        double d=now-prior;
        return (d>0?"+":"")+(type.equals("%")?number(d*100)+" п. п.":format(d,type));
    }
    private LinearLayout col(){LinearLayout view=new LinearLayout(ui);view.setOrientation(LinearLayout.VERTICAL);return view;}
    private LinearLayout row(){LinearLayout view=new LinearLayout(ui);view.setGravity(Gravity.CENTER_VERTICAL);return view;}
    private void add(LinearLayout a,View child,int gap){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(gap);a.addView(child,p);
    }
    private void side(LinearLayout a,View child,int gap){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-2,1);p.leftMargin=dp(gap);a.addView(child,p);
    }
    private GradientDrawable shape(int color,int radius){
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));d.setStroke(dp(1),LINE);return d;
    }
    private LinearLayout card(int fill){
        LinearLayout out=col();out.setPadding(dp(12),dp(10),dp(12),dp(11));out.setBackground(shape(fill,14));return out;
    }
    private TextView text(String value,int sp,int color,boolean bold){
        TextView t=new TextView(ui);t.setText(value);t.setTextSize(sp);t.setTextColor(color);
        if(bold)t.setTypeface(android.graphics.Typeface.create("sans-serif-medium",0));return t;
    }
    private Button btn(String copy,boolean active,Runnable onClick){
        Button b=new Button(ui);b.setText(copy);b.setAllCaps(false);b.setTextSize(13);b.setTextColor(active?RED:INK);
        b.setMinWidth(0);b.setMinimumWidth(0);b.setMinHeight(dp(44));b.setMinimumHeight(dp(44));
        b.setPadding(dp(6),dp(4),dp(6),dp(4));b.setBackground(shape(active?TINT:WHITE,10));b.setOnClickListener(v->onClick.run());return b;
    }
    private void touch(LinearLayout view,String caption,Runnable action){
        view.setMinimumHeight(dp(44));view.setClickable(true);view.setFocusable(true);
        view.setContentDescription(caption);view.setOnClickListener(v->action.run());
    }
    private boolean sameDay(){
        LocalDate now=LocalDate.now(PilotFilters.MSK);return range.start(now).equals(range.end(now));
    }
    private String cutoff(){
        int hour=report.optInt("cutoff_hour",-1);
        return hour>=0&&hour<=24?String.format(Locale.ROOT,"до %02d:00 МСК",hour):"";
    }
    void draw(LinearLayout body){
        JSONObject live=obj(report,"live_today");
        Double latest=range.period==0?val(live,"turnover"):null;
        Double actual=report.optBoolean("has_data")?val(report,"turnover"):null;
        Double prior=val(report,"previous_turnover");
        LinearLayout hero=card(PAPER);
        add(hero,text(latest!=null?"Товарооборот сейчас":"Товарооборот",13,MUTED,true),0);
        add(hero,text(format(latest!=null?latest:actual," ₽"),32,INK,true),0);
        String time=live.optString("loaded_at","");
        if(latest!=null&&time.matches("([01][0-9]|2[0-3]):[0-5][0-9]"))
            add(hero,text("Последнее обновление: "+time+" МСК",12,MUTED,false),1);
        else if(!cutoff().isEmpty())add(hero,text("Завершённые часы "+cutoff(),12,MUTED,false),1);
        else if(actual==null&&latest==null)add(hero,text("За этот период данных нет.",13,MUTED,false),1);
        List<Point> chart=points(actual,prior);
        if(!chart.isEmpty()){
            TurnoverGraph picture=new TurnoverGraph(chart);
            picture.setContentDescription("Открыть график товарооборота");
            picture.setOnClickListener(v->graphDialog(chart));picture.setFocusable(true);
            LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(100));p.topMargin=dp(8);hero.addView(picture,p);
        }
        add(body,hero,9);
        LinearLayout previous=card(WHITE);
        String title=sameDay()?"К прошлой неделе":"Сравнение периодов";
        LinearLayout header=row();
        side(header,text(title,14,INK,true),0);
        TextView change=text(relative(actual,prior," ₽"),13,actual!=null&&prior!=null?(actual<prior?RED:GREEN):MUTED,true);
        change.setGravity(Gravity.END);side(header,change,4);add(previous,header,0);
        add(previous,text((prior==null?"Нет базы сравнения":format(prior," ₽"))+(cutoff().isEmpty()?"":" · "+cutoff()),12,MUTED,false),1);
        touch(previous,title,()->compare("Сравнение по ресторанам","sales",rows(report,"comparisons"),actual,prior," ₽",""));
        add(body,previous,8);
        JSONObject monthly=obj(report,"discount_month"), metrics=obj(report,"metrics"), old=obj(report,"previous_metrics");
        LinearLayout kpis=row();
        kpi(kpis,"Чеки","checks",val(metrics,"checks"),val(old,"checks"),"",rows(report,"comparisons"),"");
        kpi(kpis,"Средний чек","avg_check",val(metrics,"avg_check"),val(old,"avg_check")," ₽",rows(report,"comparisons"),"");
        String coverage=monthly.length()==0?"Нет завершённых дней для сравнения":
            "Сравнение: "+monthly.optInt("matched")+" из "+monthly.optInt("total")+" ресторанов";
        kpi(kpis,"Скидки","discount_share",val(monthly,"current"),val(monthly,"previous"),"%",rows(monthly,"restaurants"),coverage);
        add(body,kpis,8);
        LinearLayout mix=card(WHITE);add(body,mix,8);paintMix(mix);
    }
    private void kpi(LinearLayout host,String label,String key,Double now,Double before,String kind,List<JSONObject> all,String subtitle){
        LinearLayout card=card(WHITE);card.setPadding(dp(7),dp(7),dp(7),dp(8));
        add(card,text(label,12,MUTED,true),0);add(card,text(format(now,kind),15,INK,true),2);
        String caption=now==null||before==null?"Нет сравнения":now.doubleValue()==before.doubleValue()?"Без изменений":delta(now,before,kind);
        int color=now==null||before==null||kind.equals("%")?MUTED:now>before?GREEN:now<before?RED:MUTED;
        add(card,text(caption,10,color,false),3);
        touch(card,label,()->compare(label+" по ресторанам",key,all,now,before,kind,subtitle));side(host,card,host.getChildCount()==0?0:5);
    }
    private String relative(Double now,Double old,String kind){
        if(now==null||old==null)return "—";
        return delta(now,old,kind)+(old>0&&!kind.equals("%")?" · "+(now>=old?"+":"")+number((now-old)*100/old)+"%":"");
    }
    private void contentDialog(String name,LinearLayout content){
        ScrollView scroll=new ScrollView(ui);scroll.setFillViewport(false);scroll.addView(content);
        content.setPadding(dp(14),dp(8),dp(14),dp(14));
        AlertDialog d=new AlertDialog.Builder(ui).setTitle(name).setView(scroll).setPositiveButton("Закрыть",null).create();
        ui.showSalesDialog(d);
    }
    private void compare(String title,String key,List<JSONObject> all,Double now,Double prior,String kind,String subtitle){
        LinearLayout content=col();if(!subtitle.isEmpty())add(content,text(subtitle,12,MUTED,false),0);
        LinearLayout summary=card(PAPER);
        add(summary,text(selected?"По выбранным ресторанам":"По компании",14,INK,true),0);
        add(summary,text("Сейчас "+format(now,kind)+"  ·  Было "+format(prior,kind),13,INK,false),3);
        add(summary,text("Разница: "+relative(now,prior,kind),13,INK,true),3);add(content,summary,7);
        LinearLayout controls=row(), listing=col();
        boolean[] sort={false,true};
        Runnable paint=()->{
            ArrayList<JSONObject> entries=new ArrayList<>(all);
            Comparator<Double> order=sort[1]?Comparator.reverseOrder():Comparator.naturalOrder();
            entries.sort((a,b)->{
                int c=Comparator.nullsLast(order).compare(sortValue(a,key,sort[0]),sortValue(b,key,sort[0]));
                return c!=0?c:a.optString("name").compareToIgnoreCase(b.optString("name"));
            });
            listing.removeAllViews();
            for(JSONObject restaurant:entries){
                Double current=val(obj(restaurant,"current"),key), old=val(obj(restaurant,"previous"),key);LinearLayout item=card(WHITE);
                add(item,text(restaurant.optString("name","Ресторан"),14,INK,true),0);
                add(item,text("Сейчас "+format(current,kind)+"  ·  Было "+format(old,kind),12,MUTED,false),2);
                add(item,text(relative(current,old,kind),12,INK,true),2);add(listing,item,5);
            }
            if(entries.isEmpty())add(listing,text("Нет данных по ресторанам.",13,MUTED,false),5);
        };
        side(controls,btn("Сейчас",false,()->{sort[1]=sort[0]||!sort[1];sort[0]=false;paint.run();}),0);
        side(controls,btn("Разница",false,()->{sort[1]=sort[0]&&!sort[1];sort[0]=true;paint.run();}),5);
        add(content,controls,7);add(content,listing,5);paint.run();contentDialog(title,content);
    }
    private Double sortValue(JSONObject row,String key,boolean difference){
        Double now=val(obj(row,"current"),key), old=val(obj(row,"previous"),key);
        if(!difference)return now;return now==null||old==null?null:now-old;
    }
    private void paintMix(LinearLayout host){
        host.removeAllViews();LinearLayout bar=row();
        side(bar,btn("Структура продаж",false,this::chooseChannel),0);
        Button turnover=btn("ТО",!checks,()->switchBasis(host,false)), count=btn("Чеки",checks,()->switchBasis(host,true));
        turnover.setContentDescription("Показать товарооборот по каналам");count.setContentDescription("Показать чеки по каналам");
        side(bar,turnover,4);side(bar,count,4);add(host,bar,0);
        Double[] values=new Double[KEYS.length];boolean[] present=new boolean[KEYS.length];
        JSONObject live=obj(report,"live_today");
        boolean useLive=!checks&&range.period==0&&live.optJSONArray("channels")!=null;
        List<JSONObject> incoming=useLive?rows(live,"channels"):rows(report,"channels");
        for(JSONObject record:incoming){
            if(checks&&val(record,"turnover")==null&&val(record,"checks")==null)continue;
            int k=-1;
            for(int i=0;i<KEYS.length;i++)if(useLive?(NAMES[i].equals(record.optString("type"))||i==0&&"Зал".equals(record.optString("type"))):KEYS[i].equals(record.optString("key")))k=i;
            if(k<0&&useLive)k=4;
            if(k<0)continue;
            Double n=val(record,useLive?"sales":checks?"checks":"turnover");
            if(present[k]&&values[k]!=null&&n!=null)values[k]+=n;else values[k]=n;
            present[k]=true;
        }
        Double total=checks?val(obj(report,"metrics"),"checks"):val(useLive?live:report,"turnover");
        double sum=0;boolean valid=total!=null, visible=false;int missing=0;int known=0;
        if(checks&&total!=null)valid=exactCount(total);
        for(int i=0;i<values.length;i++){
            Double n=values[i];
            if(!present[i]||(n==null&&!checks)||(n!=null&&n==0)){present[i]=false;continue;}
            visible=true;
            if(n!=null){sum+=n;known++;}
            boolean ok=n!=null&&n>=0&&(!checks||exactCount(n));valid&=ok;
            if(!ok)missing++;
        }
        boolean shares=valid&&sum>0&&(checks?sum==total:Math.abs(sum-total)<=.05);
        if(shares){final double denom=sum;View meter=new View(ui){
            private final Paint p=new Paint();
            @Override protected void onDraw(Canvas c){
                float x=0;for(int i=0;i<values.length;i++)if(present[i]){
                    float w=(float)(getWidth()*values[i]/denom);p.setColor(COLORS[i]);c.drawRect(x,0,x+w,getHeight(),p);x+=w;
                }
            }
        };LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,dp(6));p.topMargin=dp(7);host.addView(meter,p);}
        if(!visible)add(host,text(checks?"Нет данных о чеках по каналам":"Нет продаж в каналах за период",12,MUTED,false),8);
        else{
            if(checks&&!shares&&total!=null){
                String hint=known==0?"Нет данных о числе чеков по каналам.":missing>0?
                    "Доли скрыты: не по всем каналам есть число чеков.":"Доли скрыты: чеки по каналам не сходятся с общим итогом.";
                add(host,text(hint,11,MUTED,false),7);
            }
            add(host,triple("Канал",checks?"Чеки":"Сумма","Доля",MUTED),7);
            for(int i=0;i<KEYS.length;i++)if(present[i]){
                final int channel=i;
                LinearLayout item=triple("● "+NAMES[i],format(values[i],checks?" шт.":" ₽"),shares?format(values[i]/sum,"%"):"",COLORS[i]);
                touch(item,NAMES[i],()->channel(channel));add(host,item,2);
            }
        }
        if(total!=null&&(!checks||exactCount(total)))add(host,triple("Итого"+(checks&&!cutoff().isEmpty()?" · "+cutoff():""),format(total,checks?" шт.":" ₽"),shares?"100%":"",INK),4);
        else if(checks)add(host,text("Общее число чеков не подтверждено",12,MUTED,false),5);
    }
    private boolean exactCount(Double n){return n!=null&&n>=0&&n<=9007199254740991d&&n==Math.rint(n);}
    private LinearLayout triple(String a,String b,String c,int color){
        LinearLayout row=row();row.setPadding(0,dp(3),0,dp(3));
        row.addView(text(a,12,color,true),new LinearLayout.LayoutParams(0,-2,1.3f));
        TextView value=text(b,12,INK,true);value.setGravity(Gravity.END);
        row.addView(value,new LinearLayout.LayoutParams(0,-2,1));
        TextView share=text(c,11,MUTED,false);share.setGravity(Gravity.END);
        row.addView(share,new LinearLayout.LayoutParams(0,-2,.55f));return row;
    }
    private void switchBasis(LinearLayout host,boolean value){if(checks!=value){checks=value;ui.salesMixChanged(value);paintMix(host);}}
    private void chooseChannel(){
        AlertDialog picker=new AlertDialog.Builder(ui).setTitle("Структура продаж")
            .setItems(NAMES,(dialog,which)->channel(which)).setNegativeButton("Отмена",null).create();ui.showSalesDialog(picker);
    }
    private void channel(int i){
        JSONObject item=new JSONObject();
        for(JSONObject record:rows(report,"channels"))if(KEYS[i].equals(record.optString("key"))){item=record;break;}
        compare(NAMES[i]+" по ресторанам",KEYS[i]+(checks?"_checks":""),rows(report,"comparisons"),
            val(item,checks?"checks":"turnover"),val(item,checks?"previous_checks":"previous"),checks?" шт.":" ₽",cutoff());
    }
    private static final class Point{
        final String text;final long slot;final double current,past;
        Point(String text,long slot,double current,double past){this.text=text;this.slot=slot;this.current=current;this.past=past;}
    }
    private List<Point> points(Double actual,Double previous){
        ArrayList<Point> out=new ArrayList<>();
        if(actual==null||previous==null)return out;
        double now=0,old=0;boolean joined=false;
        List<JSONObject> source=rows(report,"timeline");
        if(source.size()>367)return out;
        for(JSONObject item:source){
            Double a=val(item,"actual"),p=val(item,"previous");
            if(a==null&&!item.isNull("actual")||p==null&&!item.isNull("previous"))return Collections.emptyList();
            now+=a==null?0:a;old+=p==null?0:p;
            if(a==null||p==null)continue;
            String name=item.optString("label");long slot;
            if(name.matches("(0[0-9]|1[0-9]|2[0-3]):00")){
                slot=Integer.parseInt(name.substring(0,2));name=(slot<9?"0":"")+(slot+1)+":00";
            }else try{LocalDate date=LocalDate.parse(name);slot=ChronoUnit.DAYS.between(LocalDate.parse(report.optString("date_from")),date);name=name.substring(8)+"."+name.substring(5,7);}
            catch(RuntimeException e){return Collections.emptyList();}
            if(!out.isEmpty()&&slot==out.get(out.size()-1).slot+1)joined=true;
            out.add(new Point(name,slot,a,p));
        }
        return joined&&Math.abs(now-actual)<=.05&&Math.abs(old-previous)<=.05?out:Collections.emptyList();
    }
    private void graphDialog(List<Point> points){
        LinearLayout body=col();TurnoverGraph chart=new TurnoverGraph(points);
        body.addView(chart,new LinearLayout.LayoutParams(-1,dp(150)));
        add(body,text("Выбранный период / прошлый период",12,MUTED,true),5);
        for(Point p:points)add(body,triple(p.text,format(p.current," ₽"),format(p.past," ₽"),INK),1);
        contentDialog("График товарооборота",body);
    }
    private final class TurnoverGraph extends View{
        private final List<Point> rows;private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
        TurnoverGraph(List<Point> points){super(ui);rows=points;}
        @Override protected void onDraw(Canvas c){
            float left=dp(4), right=getWidth()-dp(4), top=dp(4), bottom=getHeight()-dp(21);
            double low=0,high=0;for(Point a:rows){low=Math.min(low,Math.min(a.current,a.past));high=Math.max(high,Math.max(a.current,a.past));}
            double spread=Math.max(1,high-low), span=Math.max(1,rows.get(rows.size()-1).slot-rows.get(0).slot);
            p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(dp(1));p.setColor(LINE);
            for(int i=0;i<3;i++){float y=top+(bottom-top)*i/2;c.drawLine(left,y,right,y,p);}
            for(int series=0;series<2;series++){
                p.setColor(series==0?RED:0xff7c91ad);p.setStrokeWidth(dp(2));
                p.setPathEffect(series==0?null:new DashPathEffect(new float[]{dp(4),dp(3)},0));
                Path path=new Path();long previous=Long.MIN_VALUE;
                for(Point row:rows){
                    float x=left+(float)((row.slot-rows.get(0).slot)/span)*(right-left);
                    float y=bottom-(float)(((series==0?row.current:row.past)-low)/spread)*(bottom-top);
                    if(row.slot==previous+1)path.lineTo(x,y);else path.moveTo(x,y);previous=row.slot;
                }c.drawPath(path,p);
            }
            p.setPathEffect(null);p.setStyle(Paint.Style.FILL);p.setColor(MUTED);p.setTextSize(dp(10));
            Point first=rows.get(0),last=rows.get(rows.size()-1);c.drawText(first.text,left,getHeight()-dp(3),p);
            c.drawText(last.text,right-p.measureText(last.text),getHeight()-dp(3),p);
        }
    }
}

package ru.wokker.nativepilot;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Canvas;
import android.graphics.Color;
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
    private static final int[] COLORS={0xffe54461,0xff237cfa,0xff169a73,0xff9a57dc,0xff60749b};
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
        b.setPadding(dp(6),dp(4),dp(6),dp(4));b.setStateListAnimator(null);
        new SalesControls(ui).actionStyle(b,active?TINT:WHITE,0,10);b.setOnClickListener(v->onClick.run());return b;
    }
    private void touch(LinearLayout view,String caption,Runnable action){
        view.setMinimumHeight(dp(44));view.setClickable(true);view.setFocusable(true);
        view.setContentDescription(caption);view.setOnClickListener(v->action.run());SalesControls.press(view);
        view.setAccessibilityDelegate(new View.AccessibilityDelegate(){
            @Override public void onInitializeAccessibilityNodeInfo(View host,android.view.accessibility.AccessibilityNodeInfo info){
                super.onInitializeAccessibilityNodeInfo(host,info);info.setClassName("android.widget.Button");
            }
        });
    }
    private boolean sameDay(){
        LocalDate now=LocalDate.now(PilotFilters.MSK);return range.start(now).equals(range.end(now));
    }
    private String cutoff(){
        int hour=report.optInt("cutoff_hour",-1);
        return hour>=0&&hour<=24?String.format(Locale.ROOT,"до %02d:00 МСК",hour):"";
    }
    void draw(LinearLayout body,LocalDate today){
        JSONObject live=obj(report,"live_today");
        Double latest=range.period==0?val(live,"turnover"):null;
        Double actual=report.optBoolean("has_data")?val(report,"turnover"):null;
        Double prior=val(report,"previous_turnover");
        // Today's closed snapshot, live header and KPI must describe the same Moscow date.
        boolean daily=range.period==0;
        if(daily){
            String day=today.toString();
            boolean sameDate=day.equals(report.optString("date_from"))&&day.equals(report.optString("date_to"))
                    &&(live.length()==0||day.equals(live.optString("date")));
            if(!sameDate||(actual==null&&(latest==null||latest==0))){
                add(body,text("Нет данных",18,MUTED,true),18);
                return;
            }
        }
        LinearLayout hero=card(WHITE);
        GradientDrawable turnoverFill=new GradientDrawable(GradientDrawable.Orientation.TL_BR,
            new int[]{WHITE,WHITE,0xfffdf6f6});
        turnoverFill.setCornerRadius(dp(17));turnoverFill.setStroke(dp(1),0xffeadde1);
        hero.setBackground(turnoverFill);
        add(hero,text(daily&&live.optBoolean("confirmed_empty")&&latest!=null&&latest==0?"0,00 ₽":format(latest!=null?latest:actual," ₽"),32,INK,true),0);
        String time=live.optString("loaded_at","");
        if(latest!=null&&time.matches("([01][0-9]|2[0-3]):[0-5][0-9]"))
            add(hero,text("Последнее обновление: "+time+" МСК",12,MUTED,false),1);
        else if(!cutoff().isEmpty())add(hero,text("Завершённые часы "+cutoff(),12,MUTED,false),1);
        else if(actual==null&&latest==null)add(hero,text("За этот период данных нет.",13,MUTED,false),1);
        List<Point> chart=points(report,actual,prior);
        if(!chart.isEmpty()){
            TurnoverGraph picture=new TurnoverGraph(chart);
            picture.setContentDescription("Открыть график товарооборота");
            picture.setOnClickListener(v->graphDialog(chart,actual,prior));picture.setFocusable(true);SalesControls.press(picture);
            LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(8);hero.addView(picture,p);
            if(chart.size()==1)add(hero,text("Сравнение до "+chart.get(0).text+" МСК · одна часовая точка",11,MUTED,false),2);
            else if(latest!=null&&!cutoff().isEmpty())
                add(hero,text("График по завершённым часам "+cutoff(),11,MUTED,false),2);
        }else if(daily&&actual!=null&&!cutoff().isEmpty())add(hero,text("Почасовой график пока недоступен: не хватает сопоставимых данных.",11,MUTED,false),2);
        add(body,hero,9);
        LinearLayout previous=card(WHITE);
        String title=sameDay()?"К прошлой неделе":"Сравнение периодов";
        LinearLayout header=row();
        side(header,text(title,14,INK,true),0);
        TextView change=text(relative(actual,prior," ₽"),13,actual!=null&&prior!=null?(actual<prior?RED:GREEN):MUTED,true);
        change.setGravity(Gravity.END);side(header,change,4);add(previous,header,0);
        add(previous,text((prior==null?"Нет базы сравнения":format(prior," ₽"))+(cutoff().isEmpty()?"":" · "+cutoff()),12,MUTED,false),1);
        touch(previous,title,()->compare("Сравнение по ресторанам","sales",rows(report,"comparisons"),actual,prior," ₽",comparisonPeriod()));
        add(body,previous,8);
        JSONObject monthly=obj(report,"discount_month"), metrics=obj(report,"metrics"), old=obj(report,"previous_metrics");
        LinearLayout kpis=row();kpis.setBaselineAligned(false);kpis.setPadding(dp(1),dp(10),dp(1),dp(10));kpis.setBackground(shape(WHITE,16));
        kpi(kpis,"Чеки","checks",val(metrics,"checks"),val(old,"checks"),"",rows(report,"comparisons"),comparisonPeriod());
        kpi(kpis,"Средний чек","avg_check",val(metrics,"avg_check"),val(old,"avg_check")," ₽",rows(report,"comparisons"),comparisonPeriod());
        if(daily){
            // The monthly report is historical; missing daily values must never fall back to it.
            kpi(kpis,"Скидки","discount_share",val(metrics,"discount_share"),val(old,"discount_share"),"%",rows(report,"comparisons"),comparisonPeriod());
        }else{
            String coverage=monthly.length()==0?"Нет завершённых дней для сравнения":
            periodText(monthly.optString("start"),monthly.optString("end"))+" / "+
            periodText(monthly.optString("previous_start"),monthly.optString("previous_end"))+" · Сравнение: "+monthly.optInt("matched")+" из "+monthly.optInt("total")+" ресторанов";
        kpi(kpis,"Скидки","discount_share",val(monthly,"current"),val(monthly,"previous"),"%",rows(monthly,"restaurants"),coverage);
        }
        add(body,kpis,8);
        LinearLayout mix=card(WHITE);add(body,mix,8);paintMix(mix);
    }
    private void kpi(LinearLayout host,String label,String key,Double now,Double before,String kind,List<JSONObject> all,String subtitle){
        LinearLayout card=col();card.setGravity(Gravity.TOP|Gravity.CENTER_HORIZONTAL);
        card.setPadding(dp(3),0,dp(3),0);card.setMinimumHeight(dp(53));
        new SalesControls(ui).actionStyle(card,Color.TRANSPARENT,0,6);
        TextView title=kpiLine(label,12,MUTED,false);
        String displayed=range.period==0&&now==null&&!"avg_check".equals(key)?"Нет данных":format(now,kind);
        TextView value=kpiLine(displayed,Math.max(15,Math.min(20,Math.round(ui.getResources().getConfiguration().screenWidthDp*.046f))),INK,true);
        add(card,title,0);add(card,value,3);
        String caption=now==null||before==null?"Нет сравнения":now.doubleValue()==before.doubleValue()?"Без изменений":delta(now,before,kind);
        int color=now==null||before==null||kind.equals("%")?MUTED:now>before?GREEN:now<before?RED:MUTED;
        add(card,kpiLine(caption,12,color,true),3);
        if(android.os.Build.VERSION.SDK_INT>=30)card.setStateDescription(displayed+", "+caption);
        touch(card,label,()->compare(label+" по ресторанам",key,all,now,before,kind,subtitle,key.equals("checks")?card:null));
        if(host.getChildCount()>0){View divider=new View(ui);divider.setBackgroundColor(LINE);
            host.addView(divider,new LinearLayout.LayoutParams(dp(1),-1));}
        host.addView(card,new LinearLayout.LayoutParams(0,-1,1));
    }
    private TextView kpiLine(String label,int size,int color,boolean bold){
        TextView line=text(label,size,color,bold);line.setGravity(Gravity.CENTER);
        if(bold)line.setTypeface(SalesControls.weight(750));
        android.graphics.Paint.FontMetricsInt fm=line.getPaint().getFontMetricsInt();
        line.setMinHeight(fm.bottom-fm.top+dp(2));
        SalesControls.fitSingleLine(line,size);return line;
    }
    private String relative(Double now,Double old,String kind){
        if(now==null||old==null)return "—";
        return delta(now,old,kind)+(old>0&&!kind.equals("%")?" · "+(now>=old?"+":"")+number((now-old)*100/old)+"%":"");
    }
    private void contentDialog(String name,LinearLayout content){contentDialog(name,content,null);}
    private void contentDialog(String name,LinearLayout content,View source){
        LinearLayout frame=col();
        LinearLayout header=row();header.setPadding(dp(14),dp(9),dp(12),dp(5));
        TextView heading=text(name,17,INK,true);
        if(android.os.Build.VERSION.SDK_INT>=28)heading.setAccessibilityHeading(true);
        header.addView(heading,new LinearLayout.LayoutParams(0,-2,1));
        AlertDialog d=source==null?new AlertDialog.Builder(ui).create():new SalesDetailDialog(ui,source);
        Button close=btn("Закрыть",false,source==null?d::dismiss:d::cancel);
        close.setTextColor(RED);
        new SalesControls(ui).actionStyle(close,Color.TRANSPARENT,0,10);
        header.addView(close,new LinearLayout.LayoutParams(-2,-2));
        add(frame,header,0);
        View rule=new View(ui);rule.setBackgroundColor(LINE);frame.addView(rule,new LinearLayout.LayoutParams(-1,dp(1)));
        ScrollView scroll=SalesDialog.scrollBody(ui);scroll.setFillViewport(false);scroll.addView(content);
        content.setPadding(dp(12),dp(8),dp(12),dp(14));
        frame.addView(scroll,new LinearLayout.LayoutParams(-1,-2));
        d.setView(frame,0,0,0,0);
        ui.showSalesDialog(d);
    }
    private void compare(String title,String key,List<JSONObject> all,Double now,Double prior,String kind,String subtitle){
        compare(title,key,all,now,prior,kind,subtitle,null);
    }
    private void compare(String title,String key,List<JSONObject> all,Double now,Double prior,String kind,String subtitle,
                         View source){
        LinearLayout content=col();if(!subtitle.isEmpty())add(content,text(subtitle,12,MUTED,false),0);
        SalesComparisonTable table=new SalesComparisonTable(ui,key,all,
            value->format(value,kind),value->kind.equals("%")?number(value*100)+" п. п.":format(value,key.equals("checks")?" шт.":kind),kind.equals("%"));
        table.addTo(content,selected?"По выбранным ресторанам":"По компании",now,prior);
        contentDialog(title,content,source);
    }
    private String comparisonPeriod(){
        String active=periodText(report.optString("date_from"),report.optString("date_to"));
        String before=periodText(report.optString("previous_date_from"),report.optString("previous_date_to"));
        return active+(before.isEmpty()?"":" / "+before);
    }
    private void paintMix(LinearLayout host){
        host.removeAllViews();LinearLayout bar=row();
        TextView heading=text("Структура продаж",ui.getResources().getConfiguration().screenWidthDp<351?14:16,INK,true);
        heading.setTypeface(SalesControls.weight(750));if(android.os.Build.VERSION.SDK_INT>=28)heading.setAccessibilityHeading(true);
        bar.addView(heading,new LinearLayout.LayoutParams(0,-2,1));
        LinearLayout toggle=new SalesControls(ui).switching(new String[]{"По ТО","По чекам"},checks?1:0,true,ui.salesMixMotion(),i->switchBasis(host,i==1));
        toggle.getChildAt(0).setContentDescription("Показать товарооборот по каналам");
        toggle.getChildAt(1).setContentDescription("Показать чеки по каналам");
        LinearLayout.LayoutParams mode=new LinearLayout.LayoutParams(dp(140),-2);mode.leftMargin=dp(6);
        bar.addView(toggle,mode);add(host,bar,0);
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
                LinearLayout item=triple(NAMES[i],format(values[i],checks?" шт.":" ₽"),shares?format(values[i]/sum,"%"):"",COLORS[i]);
                touch(item,NAMES[i],()->channel(channel));add(host,item,2);
            }
        }
        if(total!=null&&(!checks||exactCount(total)))add(host,triple("Итого"+(checks&&!cutoff().isEmpty()?" · "+cutoff():""),format(total,checks?" шт.":" ₽"),shares?"100%":"",INK),4);
        else if(checks)add(host,text("Общее число чеков не подтверждено",12,MUTED,false),5);
    }
    private boolean exactCount(Double n){return n!=null&&n>=0&&n<=9007199254740991d&&n==Math.rint(n);}
    private LinearLayout triple(String a,String b,String c,int color){
        LinearLayout row=row();row.setPadding(0,dp(3),0,dp(3));
        boolean channel=color!=MUTED&&color!=INK;
        LinearLayout label=row();label.setBaselineAligned(false);
        if(channel){
            View dot=new View(ui);GradientDrawable fill=new GradientDrawable();
            fill.setShape(GradientDrawable.OVAL);fill.setColor(color);dot.setBackground(fill);
            LinearLayout.LayoutParams mark=new LinearLayout.LayoutParams(dp(8),dp(8));mark.rightMargin=dp(7);
            label.addView(dot,mark);
        }
        label.addView(text(a,color==MUTED?11:13,channel?INK:color,color==INK));
        row.addView(label,new LinearLayout.LayoutParams(0,-2,1));
        TextView value=text(b,color==MUTED?11:13,color==MUTED?MUTED:INK,color!=MUTED);
        value.setGravity(Gravity.END);value.setMaxWidth(dp(112));
        row.addView(value,new LinearLayout.LayoutParams(-2,-2));
        TextView share=text(c,11,color==INK?INK:MUTED,color==INK);share.setGravity(Gravity.END);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(dp(50),-2);p.leftMargin=dp(6);
        row.addView(share,p);return row;
    }
    private void switchBasis(LinearLayout host,boolean value){if(checks!=value){checks=value;ui.salesMixChanged(value);paintMix(host);}}
    private void channel(int i){channel(i,checks);}
    private void channel(int i,boolean basis){
        JSONObject available=new JSONObject();
        for(JSONObject record:rows(report,"channels"))if(KEYS[i].equals(record.optString("key"))){available=record;break;}
        JSONObject item=available;
        LinearLayout content=col(), detail=col();
        String subtitle=(cutoff().isEmpty()?"":"Оба дня "+cutoff()+" · ")+comparisonPeriod();
        if(!subtitle.isEmpty())add(content,text(subtitle,12,MUTED,false),0);
        LinearLayout headlines=row();
        channelHeadline(headlines,"Товарооборот",val(item,"turnover"),val(item,"previous")," ₽");
        channelHeadline(headlines,"Чеки",val(item,"checks"),val(item,"previous_checks")," шт.");
        add(content,headlines,8);
        SalesControls.SwitchMotion motion=new SalesControls.SwitchMotion();
        Runnable[] repaint=new Runnable[1];boolean[] state={basis};
        repaint[0]=()->{
            boolean count=state[0];detail.removeAllViews();
            LinearLayout controls=new SalesControls(ui).switching(new String[]{"По ТО","По чекам"},count?1:0,true,motion,value->{
                if(state[0]!=(value==1)){state[0]=value==1;repaint[0].run();}
            });
            controls.getChildAt(0).setContentDescription("Сравнить товарооборот канала");
            controls.getChildAt(1).setContentDescription("Сравнить чеки канала");
            LinearLayout.LayoutParams measures=new LinearLayout.LayoutParams(dp(140),-2);
            measures.topMargin=dp(8);detail.addView(controls,measures);
            String kind=count?" шт.":" ₽";
            SalesComparisonTable table=new SalesComparisonTable(ui,KEYS[i]+(count?"_checks":""),rows(report,"comparisons"),
                value->format(value,kind),value->format(value,kind),false);
            table.addTo(detail,selected?"По выбранным ресторанам":"По компании",
                val(item,count?"checks":"turnover"),val(item,count?"previous_checks":"previous"));
        };
        add(content,detail,0);repaint[0].run();contentDialog(NAMES[i]+" по ресторанам",content);
    }
    private void channelHeadline(LinearLayout row,String title,Double now,Double before,String kind){
        LinearLayout item=card(PAPER);
        add(item,text(title,12,MUTED,true),0);add(item,text(format(now,kind),15,INK,true),3);
        if(now!=null&&before!=null)add(item,text(relative(now,before,kind),11,now<before?RED:GREEN,true),4);
        side(row,item,row.getChildCount()==0?0:4);
    }
    static final class Point{
        final String text,priorText;final long slot;final double current,past;
        Point(String text,String pastLabel,long slot,double current,double past){this.text=text;priorText=pastLabel;this.slot=slot;this.current=current;this.past=past;}
    }
    static List<Point> points(JSONObject report,Double actual,Double previous){
        ArrayList<Point> out=new ArrayList<>();
        if(actual==null||previous==null)return out;
        double now=0,old=0;boolean joined=false, unpaired=false;
        List<JSONObject> source=rows(report,"timeline");
        if(source.size()>367)return out;
        for(JSONObject item:source){
            Double a=val(item,"actual"),p=val(item,"previous");
            if(a==null&&!item.isNull("actual")||p==null&&!item.isNull("previous"))return Collections.emptyList();
            now+=a==null?0:a;old+=p==null?0:p;
            String name=item.optString("label");
            // Night sales still reconcile into the report total, but do not produce plotted points.
            if(!SalesChartWindow.visibleBucket(name))continue;
            if(a==null||p==null){unpaired=true;continue;}
            long slot;
            if(name.matches("(0[0-9]|1[0-9]|2[0-3]):00")){
                slot=Integer.parseInt(name.substring(0,2));name=(slot<9?"0":"")+(slot+1)+":00";
            }else try{LocalDate date=LocalDate.parse(name);slot=ChronoUnit.DAYS.between(LocalDate.parse(report.optString("date_from")),date);name=name.substring(8)+"."+name.substring(5,7);}
            catch(RuntimeException e){return Collections.emptyList();}
            if(!out.isEmpty()&&slot==out.get(out.size()-1).slot+1)joined=true;
            String priorName=item.optString("previous_label");
            if(priorName.matches("[0-9]{4}-[0-9]{2}-[0-9]{2}"))priorName=priorName.substring(8)+"."+priorName.substring(5,7);
            else priorName="";
            // The API sends per-hour/day buckets; the curve and its dialog show running totals.
            // A missing side has no dot, but its counterpart still contributes to later totals.
            out.add(new Point(name,priorName,slot,now,old));
        }
        Object cutoff=report.opt("cutoff_hour");
        boolean single=!out.isEmpty()&&SalesChartWindow.single(out.size(),unpaired,cutoff,out.get(0).slot,out.get(0).text.endsWith(":00"));
        return (joined||single)&&Math.abs(now-actual)<=.05&&Math.abs(old-previous)<=.05?out:Collections.emptyList();
    }
    private void graphDialog(List<Point> points,Double actual,Double previous){
        LinearLayout body=col(), summary=card(PAPER);
        String current=periodText(report.optString("date_from"),report.optString("date_to"));
        String prior=periodText(report.optString("previous_date_from"),report.optString("previous_date_to"));
        String dateTitle=current+(prior.isEmpty()?"":" / "+prior)+(cutoff().isEmpty()?"":" · "+cutoff());
        if(!dateTitle.trim().isEmpty())add(body,text(dateTitle,12,MUTED,false),0);
        add(body,text("Оборот нарастающим итогом",15,INK,true),8);
        TurnoverGraph chart=new TurnoverGraph(points,true);
        body.addView(chart,new LinearLayout.LayoutParams(-1,-2));
        add(body,text("Сплошная: сейчас · пунктир: прошлый период",11,MUTED,false),0);
        Point last=points.get(points.size()-1);
        if(Math.abs(last.current-actual)>.05||Math.abs(last.past-previous)>.05)
            add(body,text("Последняя общая точка: "+last.text+". В карточке сравнения учитывается весь период.",11,MUTED,false),5);
        SalesControls polished=new SalesControls(ui);List<TextView> actions=new ArrayList<>();
        java.util.function.IntConsumer render=which->{
            Point value=points.get(which);chart.select(which);
            for(int i=0;i<actions.size();i++)polished.hourSelection(actions.get(i),i==which,chart.isLaidOut());
            summary.removeAllViews();
            add(summary,text("К "+value.text+(value.text.contains(":")?" МСК":value.priorText.isEmpty()?"":" / "+value.priorText),15,INK,true),0);
            metricLine(summary,"Сейчас",format(value.current," ₽"),INK);
            metricLine(summary,"Было",format(value.past," ₽"),INK);
            metricLine(summary,"Разница",relative(value.current,value.past," ₽"),value.current<value.past?RED:GREEN);
        };
        boolean hours=points.size()<=24&&points.stream().allMatch(p->p.text.contains(":"));
        if(hours){
            HorizontalScrollView strip=new HorizontalScrollView(ui);
            strip.setFillViewport(true);strip.setHorizontalScrollBarEnabled(false);
            LinearLayout choices=row();choices.setPadding(dp(2),dp(2),dp(2),dp(2));
            for(int i=0;i<points.size();i++){
                final int choice=i;TextView b=polished.hour(points.get(i).text,()->render.accept(choice));
                actions.add(b);
                LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(dp(42),-2,1);
                if(i>0)p.leftMargin=dp(3);choices.addView(b,p);
            }
            strip.addView(choices);add(body,strip,8);strip.post(()->strip.scrollTo(Math.max(0,choices.getWidth()-strip.getWidth()),0));
        }else{
            Spinner options=new Spinner(ui);options.setContentDescription("Время или дата");
            ArrayList<String> labels=new ArrayList<>();for(Point p:points)labels.add(p.text);
            ArrayAdapter<String> adapter=new ArrayAdapter<>(ui,android.R.layout.simple_spinner_dropdown_item,labels);
            options.setAdapter(adapter);options.setSelection(points.size()-1);
            options.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){
                public void onItemSelected(AdapterView<?> list,View view,int index,long id){render.accept(index);}
                public void onNothingSelected(AdapterView<?> list){}
            });
            add(body,options,6);
        }
        add(body,summary,8);render.accept(points.size()-1);contentDialog("Товарооборот",body);
    }
    private void metricLine(LinearLayout view,String caption,String value,int color){
        LinearLayout row=row();side(row,text(caption,13,MUTED,false),0);
        TextView amount=text(value,13,color,true);amount.setGravity(Gravity.END);side(row,amount,5);add(view,row,4);
    }
    private String periodText(String from,String to){
        try {
            java.time.format.DateTimeFormatter f=java.time.format.DateTimeFormatter.ofPattern("dd.MM.yyyy");
            LocalDate a=LocalDate.parse(from),b=LocalDate.parse(to);
            return a.format(f)+(a.equals(b)?"":" — "+b.format(f));
        }catch(RuntimeException invalid){return "";}
    }
    private final class TurnoverGraph extends View{
        private final List<Point> rows;private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
        private final boolean detail;
        private int selectedPoint;
        TurnoverGraph(List<Point> points){this(points,false);}
        TurnoverGraph(List<Point> points,boolean detail){super(ui);rows=points;this.detail=detail;selectedPoint=rows.size()-1;}
        void select(int point){selectedPoint=point;invalidate();}
        private String compact(double value){
            if(Math.abs(value)>=1_000_000)return number(value/1_000_000)+" млн";
            if(Math.abs(value)>=1_000)return number(value/1_000)+" тыс";
            return number(value);
        }
        @Override protected void onMeasure(int widthSpec,int heightSpec){
            int width=MeasureSpec.getSize(widthSpec), height=Math.round(width*(detail?172f:110f)/330f);
            setMeasuredDimension(width,resolveSize(Math.max(dp(72),height),heightSpec));
        }
        @Override protected void onDraw(Canvas c){
            float scale=getWidth()/330f;
            float left=(detail?57:4)*scale,right=getWidth()-9*scale,top=9*scale,bottom=getHeight()-22*scale;
            double low=0,high=0;for(Point a:rows){low=Math.min(low,Math.min(a.current,a.past));high=Math.max(high,Math.max(a.current,a.past));}
            boolean hourly=rows.stream().allMatch(row->row.text.endsWith(":00"));
            long firstSlot=hourly?SalesChartWindow.FIRST_SLOT:rows.get(0).slot;
            double spread=Math.max(1,high-low), span=hourly?SalesChartWindow.LAST_SLOT-SalesChartWindow.FIRST_SLOT:Math.max(1,rows.get(rows.size()-1).slot-firstSlot);
            p.setStyle(Paint.Style.STROKE);p.setStrokeWidth(Math.max(1,scale));p.setColor(detail?0xffdbe4ef:0xffe6dce2);
            for(int i=0;i<3;i++){float y=top+(bottom-top)*i/2;c.drawLine(left,y,right,y,p);}
            Point point=rows.get(selectedPoint);
            float focus=left+(float)((point.slot-firstSlot)/span)*(right-left);
            if(detail){
                p.setStyle(Paint.Style.FILL);p.setTextSize(dp(10));p.setColor(MUTED);
                c.drawText(compact(high),dp(1),top+dp(3),p);
                if(high!=low){c.drawText(compact((high+low)/2),dp(1),(top+bottom)/2+dp(3),p);c.drawText(compact(low),dp(1),bottom,p);}
                p.setStyle(Paint.Style.STROKE);p.setColor(0xff9db1c9);
                p.setPathEffect(new DashPathEffect(new float[]{3*scale,3*scale},0));c.drawLine(focus,top,focus,bottom,p);
                p.setPathEffect(null);
            }else{
                p.setStyle(Paint.Style.FILL);p.setShader(new android.graphics.LinearGradient(0,top,0,bottom,
                    0x339b3047,0x009b3047,android.graphics.Shader.TileMode.CLAMP));
                Path area=new Path();float priorX=0;long last=Long.MIN_VALUE;
                for(Point row:rows){
                    float x=left+(float)((row.slot-firstSlot)/span)*(right-left);
                    if(row.slot!=last+1){
                        if(last!=Long.MIN_VALUE){area.lineTo(priorX,bottom);area.close();}
                        area.moveTo(x,bottom);
                    }
                    float y=bottom-(float)((row.current-low)/spread)*(bottom-top);
                    area.lineTo(x,y);priorX=x;last=row.slot;
                }
                area.lineTo(priorX,bottom);area.close();c.drawPath(area,p);p.setShader(null);p.setStyle(Paint.Style.STROKE);
            }
            for(int series=1;series>=0;series--){
                int ink=series==0?(detail?0xff3069ae:0xff9b3047):0xff667890;
                p.setColor(ink);p.setStrokeWidth((series==0&&!detail?3f:2.5f)*scale);
                p.setPathEffect(series==0?null:new DashPathEffect(new float[]{3*scale,4*scale},0));
                Path path=new Path();long previous=Long.MIN_VALUE;
                for(Point row:rows){
                    float x=left+(float)((row.slot-firstSlot)/span)*(right-left);
                    float y=bottom-(float)(((series==0?row.current:row.past)-low)/spread)*(bottom-top);
                    if(row.slot==previous+1)path.lineTo(x,y);else path.moveTo(x,y);previous=row.slot;
                }c.drawPath(path,p);
                if(detail||series==0||rows.size()==1){
                    p.setPathEffect(null);p.setStyle(Paint.Style.FILL);
                    float dot=bottom-(float)(((series==0?point.current:point.past)-low)/spread)*(bottom-top);
                    p.setColor(series==1?WHITE:ink);c.drawCircle(focus,dot,4*scale,p);
                    p.setStyle(Paint.Style.STROKE);p.setColor(series==1?ink:WHITE);p.setStrokeWidth(1.3f*scale);
                    c.drawCircle(focus,dot,4*scale,p);
                }
            }
            p.setPathEffect(null);p.setStyle(Paint.Style.FILL);p.setColor(MUTED);p.setTextSize(dp(10));
            if(hourly){
                for(int hour=9;hour<=24;hour+=3){
                    String tick=String.format(Locale.ROOT,"%02d:00",hour);
                    float x=left+(hour-9)*(right-left)/15f, width=p.measureText(tick);
                    c.drawText(tick,x-(hour==9?0:hour==24?width:width/2),getHeight()-dp(3),p);
                }
                return;
            }
            Point first=rows.get(0),last=rows.get(rows.size()-1);c.drawText(first.text,left,getHeight()-dp(3),p);
            Point middle=rows.get(rows.size()/2);
            if(middle!=first&&middle!=last){
                float x=left+(float)((middle.slot-first.slot)/span)*(right-left),half=p.measureText(middle.text)/2;
                if(x-half>left+p.measureText(first.text)+dp(4)&&x+half<right-p.measureText(last.text)-dp(4))
                    c.drawText(middle.text,x-half,getHeight()-dp(3),p);
            }
            c.drawText(last.text,right-p.measureText(last.text),getHeight()-dp(3),p);
        }
    }
}

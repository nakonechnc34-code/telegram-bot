package ru.wokker.nativepilot;

import android.app.Activity;
import android.app.DatePickerDialog;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;
import java.time.LocalDate;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Locale;
import static ru.wokker.nativepilot.WorkspaceStyle.*;

/** Native V7, read-only; each explicit date/restaurant selection uses one snapshot request. */
final class ManagerScheduleV7 {
    interface Load { void run(String date,String restaurant,boolean planOnly,int request); }
    static final class Selection {
        final LocalDate date; final String restaurant;
        Selection(LocalDate date,String restaurant){this.date=date;this.restaurant=restaurant;}
    }
    private static final ZoneId MSK=ZoneId.of("Europe/Moscow");
    private static final DateTimeFormatter DATE=DateTimeFormatter.ofPattern("EEEE, d MMMM",Locale.forLanguageTag("ru"));
    private final Activity host;
    private final WorkspaceStyle style;
    private final Runnable leave;
    private final boolean own,factPermit;
    private final Load load;
    private final LinearLayout body, content;
    private final TextView dateLabel,prev,next,back;
    private final ScrollView scroll;
    private LocalDate today,date;
    private String restaurant;
    private boolean explicit,closed;
    private int revision;
    private DatePickerDialog picker;
    private android.app.AlertDialog pointPicker;
    ManagerScheduleV7(Activity host,Runnable leave,Load load,Selection resume,boolean own,boolean factPermit){
        this.host=host;this.style=new WorkspaceStyle(host);this.leave=leave;this.load=load;this.own=own;this.factPermit=!own&&factPermit;
        today=LocalDate.now(MSK); date=resume==null?today:resume.date;
        if(!inRange(date))date=today;
        restaurant=own||resume==null?null:resume.restaurant;
        scroll=new ScrollView(host);scroll.setFillViewport(true);scroll.setBackgroundColor(0xfff2f2f0);
        body=style.group();body.setPadding(style.dp(16),style.dp(12),style.dp(16),style.dp(24));scroll.addView(body);
        LinearLayout header=style.row();
        back=style.action("‹",RED,WHITE,this::back);back.setContentDescription("Назад");back.setMinimumWidth(style.dp(48));header.addView(back);
        TextView title=style.heading("Wokker расписание",20);title.setPadding(style.dp(12),0,0,0);style.weighted(header,title);style.add(body,header,0);
        LinearLayout row=style.row();
        prev=style.action("‹",INK,WHITE,()->change(date.minusDays(1)));prev.setContentDescription("Предыдущий день");
        next=style.action("›",INK,WHITE,()->change(date.plusDays(1)));next.setContentDescription("Следующий день");
        dateLabel=style.action("",INK,WHITE,R.drawable.home_calendar,this::chooseDate);
        row.addView(prev,new LinearLayout.LayoutParams(style.dp(48),-2));style.weighted(row,dateLabel);row.addView(next,new LinearLayout.LayoutParams(style.dp(48),-2));
        style.add(body,row,14);
        content=style.group();style.add(body,content,12);
        host.setContentView(scroll);
    }
    Selection selection(){return new Selection(date,restaurant);}
    void clear(){closed=true;revision++;if(picker!=null){picker.dismiss();picker=null;}if(pointPicker!=null){pointPicker.dismiss();pointPicker=null;}content.removeAllViews();}
    boolean accepts(int id){return !closed&&id==revision;}
    void open(){request();}
    void back(){if(closed)return;if(!own&&restaurant!=null){restaurant=null;request();}else leave.run();}
    private LocalDate latest(){return today.plusDays(14-today.getDayOfWeek().getValue());}
    private boolean inRange(LocalDate day){return !day.isBefore(today.minusDays(7))&&!day.isAfter(latest());}
    private void updateControls(){
        String label=DATE.format(date);dateLabel.setText(label.substring(0,1).toUpperCase(Locale.forLanguageTag("ru"))+label.substring(1));
        dateLabel.setContentDescription("Выбрать дату: "+DATE.format(date));
        prev.setEnabled(inRange(date.minusDays(1)));next.setEnabled(inRange(date.plusDays(1)));
    }
    private void change(LocalDate selected){
        if(closed||!inRange(selected))return;
        if(!date.equals(selected)||!explicit){date=selected;explicit=true;request();}
    }
    private void chooseDate(){
        if(closed||picker!=null)return;
        picker=new DatePickerDialog(host,(p,y,m,d)->change(LocalDate.of(y,m+1,d)),date.getYear(),date.getMonthValue()-1,date.getDayOfMonth());
        ZoneId zone=ZoneId.systemDefault();
        picker.getDatePicker().setMinDate(today.minusDays(7).atStartOfDay(zone).toInstant().toEpochMilli());
        picker.getDatePicker().setMaxDate(latest().plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli()-1);
        picker.setOnDismissListener(ignored->picker=null);picker.show();
        if(picker.getWindow()!=null)picker.getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
    }
    private void request(){
        if(closed)return;
        updateControls();content.removeAllViews();scroll.scrollTo(0,0);
        style.add(content,style.text("Загружаем расписание…",15,SUB,500),4);
        load.run(date.toString(),own?null:restaurant,!factPermit||!explicit||date.isAfter(today),++revision);
    }
    void failed(){
        if(closed)return;content.removeAllViews();
        style.add(content,style.text("Не удалось загрузить расписание.",15,SUB,500),4);
        style.add(content,style.action("Повторить",RED,WHITE,this::request),8);
    }
    void render(JSONObject data)throws Exception {
        if(closed)return;
        if(!date.toString().equals(required(data,"date")))throw new IllegalArgumentException("Date mismatch");
        LinearLayout staged=style.group();
        if(own){if(!"own".equals(required(data,"scope")))throw new IllegalArgumentException("Scope mismatch");detail(staged,data);}
        else if(restaurant==null)territory(staged,data);else detail(staged,data);
        content.removeAllViews();style.add(content,staged,0);
    }
    // WorkspaceStyle.add uses WRAP_CONTENT. Plain Views otherwise consume the available
    // height under ScrollView.fillViewport's AT_MOST pass, hiding later rows.
    private void addFixed(LinearLayout parent,View child,int margin,int height){
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,Math.max(1,height));
        lp.topMargin=style.dp(margin);parent.addView(child,lp);
    }
    private void addGraphic(LinearLayout parent,View child,int margin){
        addFixed(parent,child,margin,child.getMinimumHeight());
    }
    private void territory(LinearLayout layout,JSONObject value)throws Exception{
        JSONArray rows=value.getJSONArray("restaurants");
        if(rows.length()>200)throw new IllegalArgumentException("Too many restaurants");
        String scope=value.optString("scope","");
        String scopeTitle="territory".equals(scope)?"Моя территория":"network".equals(scope)?"Все рестораны":"Рестораны";
        style.add(layout,style.action(scopeTitle+" · "+rows.length(),INK,WHITE,R.drawable.ws_store,()->choosePoint(rows)),0);
        style.add(layout,style.heading("Рестораны",17),14);
        if(factPermit&&explicit&&!date.isAfter(today))style.add(layout,style.text("Есть факт / в плане",12,SUB,500),3);
        LinearLayout group=style.card(13);
        HashSet<String> seen=new HashSet<>();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            String key=required(row,"key"),name=required(row,"name");
            if(!seen.add(key))throw new IllegalArgumentException("Duplicate restaurant");
            if(i>0)addFixed(group,style.divider(),10,style.dp(1));
            LinearLayout card=pointRow(row,name);
            style.bind(card,name,()->{restaurant=key;request();});
            style.add(group,card,i==0?0:10);
        }
        if(rows.length()==0)style.add(layout,style.text("Нет доступных ресторанов.",14,SUB,500),10);
        else style.add(layout,group,9);
        if(factPermit&&!explicit&&!date.isAfter(today))style.add(layout,style.action("Показать явки за эту дату",RED,WHITE,()->change(date)),12);
    }
    private void choosePoint(JSONArray rows){
        if(closed||pointPicker!=null||rows.length()==0)return;
        try{
            String[] labels=new String[rows.length()],keys=new String[rows.length()];
            for(int i=0;i<rows.length();i++){labels[i]=required(rows.getJSONObject(i),"name");keys[i]=required(rows.getJSONObject(i),"key");}
            pointPicker=new android.app.AlertDialog.Builder(host).setTitle("Выбрать ресторан")
                .setItems(labels,(d,i)->{if(!closed){restaurant=keys[i];request();}})
                .setNegativeButton("Отмена",null).create();
            pointPicker.setOnDismissListener(ignored->pointPicker=null);pointPicker.show();if(pointPicker!=null&&pointPicker.getWindow()!=null)pointPicker.getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        }catch(Exception invalid){failed();}
    }
    private LinearLayout pointRow(JSONObject row,String name)throws Exception{
        LinearLayout card=style.group();
        Integer plan=count(row,"planned_count"),fact=count(row,"confirmed_count");
        String state=required(row,"attendance_state");
        verifySummary(plan,fact,state);
        String ratio=plan==null?"—":fact==null?"—/"+plan:("partial".equals(state)?"≥":"")+fact+"/"+plan;
        LinearLayout title=style.row();
        style.weighted(title,style.heading(name,16));
        TextView amount=style.heading(ratio+"  ›",15);amount.setGravity(Gravity.END);title.addView(amount);style.add(card,title,0);
        if(plan!=null&&plan>0&&fact!=null){
            boolean complete="ready".equals(state)||"empty".equals(state);
            addGraphic(card,new Progress(host,fact,plan,complete),8);
        }
        style.add(card,style.text(statusLine(row),13,statusTone(plan,fact,state),650),7);
        return card;
    }
    private void verifySummary(Integer plan,Integer fact,String state){
        if((!factPermit||!explicit||date.isAfter(today))&&(!"plan_only".equals(state)||fact!=null))throw new IllegalArgumentException("Unexpected fact summary");
        if(fact!=null&&(plan==null||fact>plan))throw new IllegalArgumentException("Invalid count");
        if(("ready".equals(state)||"empty".equals(state))&&(fact==null||plan==null))
            throw new IllegalArgumentException("Invalid attendance state");
        if("partial".equals(state)&&fact!=null&&fact==0)throw new IllegalArgumentException("Unknown zero");
        if(("waiting".equals(state)||"unavailable".equals(state)||"plan_only".equals(state))&&fact!=null)
            throw new IllegalArgumentException("Unexpected fact count");
    }
    private static int statusTone(Integer plan,Integer fact,String state){
        if(fact==null)return SUB;
        return ("ready".equals(state)||"empty".equals(state))&&fact.equals(plan)?GREEN:AMBER;
    }
    private LinearLayout summary(JSONObject row,String name)throws Exception{
        LinearLayout card=style.card(13);
        Integer plan=count(row,"planned_count"),fact=count(row,"confirmed_count");
        String state=required(row,"attendance_state");verifySummary(plan,fact,state);
        LinearLayout total=style.row();
        LinearLayout planBox=style.group(),factBox=style.group();
        style.add(planBox,style.text("По расписанию",12,SUB,500),0);
        style.add(planBox,style.heading(plan==null?"—":plan+" сотрудников",19),5);
        style.weighted(total,planBox);
        if(!"plan_only".equals(state)){
            style.add(factBox,style.text("Факт",12,SUB,500),0);
            style.add(factBox,style.heading(fact==null?"—":("partial".equals(state)?"≥ ":"")+fact+" явок",19),5);
            factBox.setPadding(style.dp(8),0,0,0);style.weighted(total,factBox);
        }
        style.add(card,total,0);
        if(plan!=null&&plan>0&&fact!=null)addGraphic(card,new Progress(host,fact,plan,"ready".equals(state)||"empty".equals(state)),8);
        style.add(card,style.text(statusLine(row),13,statusTone(plan,fact,state),650),7);
        String observed=observation(row);if(!observed.isEmpty())style.add(card,style.text(observed,11,SUB,500),4);
        return card;
    }
    private static String statusLine(JSONObject r)throws Exception{
        Integer p=count(r,"planned_count"),f=count(r,"confirmed_count");
        String state=required(r,"attendance_state");
        String plan=p==null?"План не опубликован":"План: "+p;
        if("plan_only".equals(state))return plan;
        if(("ready".equals(state)||"empty".equals(state))&&f!=null)return p==0?"Нет смен в плане":f.equals(p)?"Все отметки получены":(p-f)+" не подтверждено";
        if("partial".equals(state))return f==null?"Неполные данные · "+plan:"Подтверждено ≥ "+f+" · покрытие неполное";
        return "Явки пока недоступны · "+plan;
    }
    private void detail(LinearLayout layout,JSONObject data)throws Exception{
        String resultKey=required(data,"restaurant_key");
        if(!own&&!resultKey.equals(restaurant))throw new IllegalArgumentException("Restaurant mismatch");
        JSONObject summary=data.getJSONObject("summary");
        if(!resultKey.equals(required(summary,"key")))throw new IllegalArgumentException("Summary mismatch");
        if(own){
            if(!"plan_only".equals(required(summary,"attendance_state"))||count(summary,"confirmed_count")!=null)
                throw new IllegalArgumentException("Unexpected facts for own restaurant");
            LinearLayout point=style.card(13);
            style.add(point,style.heading(required(summary,"name"),16),0);
            style.add(point,style.text("Мой ресторан",12,SUB,500),4);style.add(layout,point,0);
        }else{
            style.add(layout,style.action(required(summary,"name")+"  ▾",INK,WHITE,R.drawable.ws_store,()->{restaurant=null;request();}),0);
            style.add(layout,summary(summary,required(summary,"name")),10);
        }
        JSONArray shifts=data.isNull("shifts")?null:data.getJSONArray("shifts");
        if(shifts!=null&&shifts.length()>500)throw new IllegalArgumentException("Too many shifts");
        JSONObject facts=data.getJSONObject("attendance");
        String state=required(facts,"state");
        if((!factPermit||!explicit)&&(!"plan_only".equals(required(summary,"attendance_state"))||count(summary,"confirmed_count")!=null))throw new IllegalArgumentException("Unexpected fact summary");
        JSONArray events=facts.optJSONArray("events");
        HashMap<Integer,JSONObject> byShift=new HashMap<>();
        ArrayList<JSONObject> separate=new ArrayList<>();
        if(factPermit&&explicit&&!date.isAfter(today)&&Boolean.TRUE.equals(facts.opt("mapped_only"))&&"ready".equals(state)&&events!=null){
            if(events.length()>500)throw new IllegalArgumentException("Too many facts");
            for(int i=0;i<events.length();i++){
                JSONObject event=events.getJSONObject(i);String kind=required(event,"kind");
                int arrival=minute(event,"arrived_minute");if(arrival>=1440)throw new IllegalArgumentException();
                if(event.has("closed_minute")&&!event.isNull("closed_minute")&&minute(event,"closed_minute")<arrival)throw new IllegalArgumentException();
                if("planned".equals(kind)||"split_day".equals(kind)){
                    JSONArray indexes=event.getJSONArray("shift_indexes");
                    if(shifts==null||indexes.length()<1||("planned".equals(kind)&&indexes.length()!=1)||("split_day".equals(kind)&&indexes.length()<2))throw new IllegalArgumentException();
                    HashSet<Integer> unique=new HashSet<>();
                    for(int j=0;j<indexes.length();j++){
                        Object raw=indexes.get(j);if(!(raw instanceof Integer))throw new IllegalArgumentException();
                        int idx=(Integer)raw;if(idx<0||idx>=shifts.length()||!unique.add(idx))throw new IllegalArgumentException();
                        if("planned".equals(kind)&&byShift.put(idx,event)!=null)throw new IllegalArgumentException();
                    }
                    if("split_day".equals(kind))separate.add(event);
                }else if("outside".equals(kind)||"actual_only".equals(kind))separate.add(event);
                else throw new IllegalArgumentException("Unknown event");
            }
        }
        style.add(layout,style.heading("Смены",17),16);
        if(own){
            Integer employeeCount=count(summary,"planned_count");
            if(employeeCount!=null)style.add(layout,style.text("Сотрудников: "+employeeCount,13,SUB,500),4);
        }
        int axisStart=480;
        if(shifts!=null)for(int i=0;i<shifts.length();i++)axisStart=Math.min(axisStart,(minute(shifts.getJSONObject(i),"start")/240)*240);
        for(JSONObject e:byShift.values())axisStart=Math.min(axisStart,(minute(e,"arrived_minute")/240)*240);
        LinearLayout shiftsCard=style.card(13);
        addGraphic(shiftsCard,new Axis(host,axisStart),0);
        if(shifts==null)style.add(layout,style.text("План не опубликован.",14,SUB,500),8);
        else if(shifts.length()==0)style.add(layout,style.text("Нет запланированных смен.",14,SUB,500),8);
        else for(int i=0;i<shifts.length();i++){
            JSONObject item=shifts.getJSONObject(i);int start=minute(item,"start"),end=minute(item,"end");
            if(start>=end)throw new IllegalArgumentException("Invalid interval");
            LinearLayout card=style.group();
            if(i>0)addFixed(shiftsCard,style.divider(),10,style.dp(1));
            style.add(card,style.heading(required(item,"employee"),15),0);
            style.add(card,style.text(required(item,"position")+" · Смена "+clock(start)+"–"+clock(end),13,SUB,600),5);
            JSONObject event=byShift.get(i);
            Integer arrival=event==null?null:minute(event,"arrived_minute");
            Integer endFact=event==null||event.isNull("closed_minute")?null:minute(event,"closed_minute");
            // Shared axis; factual marks are points and a dashed interval, never guessed closure.
            int span=1440-axisStart;
            addGraphic(card,new Timeline(host,start-axisStart,end-axisStart,span,arrival==null?null:arrival-axisStart,endFact==null?null:endFact-axisStart),8);
            if(event!=null)marks(card,event);else if(factPermit&&explicit&&!"plan_only".equals(required(summary,"attendance_state"))){
                style.add(card,style.text("Факт не подтверждён",13,AMBER,700),6);
                style.add(card,style.text("Приход —       Уход —",13,SUB,500),5);
            }
            style.add(shiftsCard,card,12);
        }
        if(shifts!=null&&shifts.length()>0)style.add(layout,shiftsCard,8);
        if(!separate.isEmpty()){
            style.add(layout,style.heading("Явки без привязки к смене",17),16);
            for(JSONObject event:separate){
                String kind=required(event,"kind");
                LinearLayout card=style.card(13);String employee;
                if("split_day".equals(kind)){
                    int idx=event.getJSONArray("shift_indexes").getInt(0);
                    employee=required(shifts.getJSONObject(idx),"employee");
                    style.add(card,style.text("Несколько смен в этот день",12,AMBER,700),0);
                }else{
                    employee=required(event,"name");
                    style.add(card,style.text("outside".equals(kind)?"Вне расписания":"Явка без опубликованной смены",12,AMBER,700),0);
                    style.add(card,style.text(required(event,"position"),13,SUB,500),4);
                }
                style.add(card,style.heading(employee,15),5);marks(card,event);style.add(layout,card,8);
            }
        }
        if(factPermit&&!explicit)style.add(layout,style.action("Показать явки за эту дату",RED,WHITE,()->change(date)),10);
        if(own)style.add(layout,style.text("Только опубликованные смены",12,SUB,500),12);
    }
    private void marks(LinearLayout card,JSONObject event)throws Exception{
        style.add(card,style.text(event.has("closed_minute")&&!event.isNull("closed_minute")?"Явка закрыта":"Приход отмечен",13,GREEN,700),6);
        style.add(card,style.text("Приход "+clock(minute(event,"arrived_minute")),14,GREEN,700),4);
        String end=event.has("closed_minute")&&!event.isNull("closed_minute")?clock(minute(event,"closed_minute")):"—";
        style.add(card,style.text("Уход "+end,14,INK,600),5);
        if(!"—".equals(end))style.add(card,style.text("Способ закрытия не подтверждён",11,SUB,500),4);
    }
    private static String observation(JSONObject row){
        if(row.isNull("observed_at"))return "";
        try {
            java.time.OffsetDateTime t=java.time.OffsetDateTime.parse(row.getString("observed_at"));
            return "Факт на "+t.atZoneSameInstant(MSK).format(DateTimeFormatter.ofPattern("HH:mm"))+" МСК";
        }catch(Exception invalid){return "";}
    }
    private static Integer count(JSONObject obj,String key)throws Exception{
        if(!obj.has(key))throw new IllegalArgumentException("Missing count");
        if(obj.isNull(key))return null;
        Object n=obj.get(key);if(!(n instanceof Integer)||(Integer)n<0)throw new IllegalArgumentException("Invalid count");return (Integer)n;
    }
    private static int minute(JSONObject obj,String key)throws Exception{
        Integer n=count(obj,key);if(n==null||n>1440)throw new IllegalArgumentException("Invalid minute");return n;
    }
    private static String required(JSONObject obj,String key)throws Exception{
        Object value=obj.get(key);if(!(value instanceof String)||((String)value).trim().isEmpty()||((String)value).length()>300)throw new IllegalArgumentException("Invalid field");
        return ((String)value).trim();
    }
    private static String clock(int m){return String.format(Locale.ROOT,"%02d:%02d",m/60,m%60);}
    private static final class Axis extends View {
        private final Paint brush=new Paint(Paint.ANTI_ALIAS_FLAG);private final int start;
        Axis(Activity host,int start){super(host);this.start=start;
            brush.setColor(SUB);brush.setTextSize(host.getResources().getDisplayMetrics().scaledDensity*10);
            setMinimumHeight((int)Math.ceil(brush.getFontSpacing()+4));
            setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
        @Override protected void onDraw(Canvas c){
            super.onDraw(c);
            // At 320dp / 150% font scale omit intermediate labels rather than overlap.
            int step=(int)((float)getWidth()*240/(1440-start));
            if(step<brush.measureText("24:00")+6)step=480;else step=240;
            for(int t=start;t<=1440;t+=step){
                float at=(float)getWidth()*(t-start)/(1440-start);
                brush.setTextAlign(t==start?Paint.Align.LEFT:t==1440?Paint.Align.RIGHT:Paint.Align.CENTER);
                c.drawText(clock(t),at,-brush.ascent()+2,brush);
            }
            if((1440-start)%step!=0){brush.setTextAlign(Paint.Align.RIGHT);c.drawText("24:00",getWidth(),-brush.ascent()+2,brush);}
        }
    }
    private static final class Progress extends View {
        private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);private final float ratio;private final boolean complete;
        Progress(Activity host,int fact,int plan,boolean complete){super(host);this.ratio=(float)fact/plan;this.complete=complete;
            setMinimumHeight(Math.round(host.getResources().getDisplayMetrics().density*6));setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
        @Override protected void onDraw(Canvas c){super.onDraw(c);float h=getHeight(),w=getWidth();p.setColor(complete?0xffd69a4d:LINE);
            c.drawRoundRect(0,0,w,h,h/2,h/2,p);if(ratio>0){p.setColor(0xff7c9b8c);c.drawRoundRect(0,0,w*ratio,h,h/2,h/2,p);}}
    }
    private static final class Timeline extends View {
        private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);private final float start,end,span;private final Integer arrived,closed;
        Timeline(Activity host,int start,int end,int span,Integer arrived,Integer closed){super(host);this.start=start;this.end=end;this.span=span;this.arrived=arrived;this.closed=closed;
            setMinimumHeight(Math.round(host.getResources().getDisplayMetrics().density*17));setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
        @Override protected void onDraw(Canvas c){
            super.onDraw(c);float h=getHeight(),w=getWidth(),mid=h/2;
            p.setColor(0xffd8d8d5);p.setStrokeWidth(1);
            for(float tick=0;tick<=span;tick+=240)c.drawLine(w*tick/span,0,w*tick/span,h,p);
            p.setColor(0xffdcdcd9);float radius=h*.22f;c.drawRoundRect(w*start/span,mid-radius,w*end/span,mid+radius,radius,radius,p);
            if(arrived!=null){
                p.setColor(0xff7c9b8c);
                float from=w*arrived/span;
                if(closed!=null){
                    float to=w*closed/span;p.setStrokeWidth(Math.max(2,h*.11f));
                    p.setPathEffect(new android.graphics.DashPathEffect(new float[]{5,5},0));c.drawLine(from,mid,to,mid,p);p.setPathEffect(null);
                    c.drawCircle(to,mid,radius,p);p.setColor(WHITE);c.drawCircle(to,mid,radius*.55f,p);p.setColor(0xff7c9b8c);
                }
                c.drawCircle(from,mid,radius,p);
            }
        }
    }
}

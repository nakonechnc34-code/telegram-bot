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
    ManagerScheduleV7(Activity host,Runnable leave,Load load,Selection resume,boolean own,boolean factPermit){
        this.host=host;this.style=new WorkspaceStyle(host);this.leave=leave;this.load=load;this.own=own;this.factPermit=!own&&factPermit;
        today=LocalDate.now(MSK); date=resume==null?today:resume.date;
        if(!inRange(date))date=today;
        restaurant=own||resume==null?null:resume.restaurant;
        scroll=new ScrollView(host);scroll.setFillViewport(true);scroll.setBackgroundColor(PAPER);
        body=style.group();body.setPadding(style.dp(16),style.dp(12),style.dp(16),style.dp(24));scroll.addView(body);
        LinearLayout header=style.row();
        back=style.action("‹",RED,WHITE,this::back);back.setContentDescription("Назад");back.setMinimumWidth(style.dp(48));header.addView(back);
        TextView title=style.heading("Wokker расписание",20);title.setPadding(style.dp(12),0,0,0);style.weighted(header,title);style.add(body,header,0);
        LinearLayout row=style.row();
        prev=style.action("‹",INK,WHITE,()->change(date.minusDays(1)));prev.setContentDescription("Предыдущий день");
        next=style.action("›",INK,WHITE,()->change(date.plusDays(1)));next.setContentDescription("Следующий день");
        dateLabel=style.action("",INK,WHITE,this::chooseDate);
        row.addView(prev,new LinearLayout.LayoutParams(style.dp(48),-2));style.weighted(row,dateLabel);row.addView(next,new LinearLayout.LayoutParams(style.dp(48),-2));
        style.add(body,row,14);
        content=style.group();style.add(body,content,12);
        host.setContentView(scroll);
    }
    Selection selection(){return new Selection(date,restaurant);}
    void clear(){closed=true;revision++;if(picker!=null){picker.dismiss();picker=null;}content.removeAllViews();}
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
    private void territory(LinearLayout layout,JSONObject value)throws Exception{
        JSONArray rows=value.getJSONArray("restaurants");
        if(rows.length()>200)throw new IllegalArgumentException("Too many restaurants");
        style.add(layout,style.heading("Рестораны",17),0);
        HashSet<String> seen=new HashSet<>();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            String key=required(row,"key"),name=required(row,"name");
            if(!seen.add(key))throw new IllegalArgumentException("Duplicate restaurant");
            LinearLayout card=summary(row,name);
            style.bind(card,name,()->{restaurant=key;request();});
            style.add(layout,card,9);
        }
        if(rows.length()==0)style.add(layout,style.text("Нет доступных ресторанов.",14,SUB,500),10);
        if(factPermit&&!explicit&&!date.isAfter(today))style.add(layout,style.action("Показать явки за эту дату",RED,WHITE,()->change(date)),12);
    }
    private LinearLayout summary(JSONObject row,String name)throws Exception{
        LinearLayout card=style.card(13);
        style.add(card,style.heading(name,16),0);
        style.add(card,style.text(statusLine(row),14,SUB,600),7);
        Integer plan=count(row,"planned_count"),fact=count(row,"confirmed_count");
        String state=required(row,"attendance_state");
        if((!factPermit||!explicit||date.isAfter(today))&&(!"plan_only".equals(state)||fact!=null))throw new IllegalArgumentException("Unexpected fact summary");
        if(plan!=null&&plan>0&&fact!=null&&("ready".equals(state)||"empty".equals(state)||"partial".equals(state)))
            style.add(card,new Bar(host,0,Math.min(fact,plan),plan),8);
        return card;
    }
    private static String statusLine(JSONObject r)throws Exception{
        Integer p=count(r,"planned_count"),f=count(r,"confirmed_count");
        String state=required(r,"attendance_state");
        String plan=p==null?"План не опубликован":"План: "+p;
        if("plan_only".equals(state))return plan;
        if(("ready".equals(state)||"empty".equals(state))&&f!=null)return "Явки: "+f+" · "+plan;
        if("partial".equals(state)&&f!=null)return "Подтверждено ≥ "+f+" · "+plan;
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
            style.add(layout,summary(summary,required(summary,"name")),0);
            style.add(layout,style.action("Все рестораны",INK,WHITE,()->{restaurant=null;request();}),8);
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
        LinearLayout shiftsCard=style.card(13);
        style.add(shiftsCard,new Axis(host,axisStart),0);
        if(shifts==null)style.add(layout,style.text("План не опубликован.",14,SUB,500),8);
        else if(shifts.length()==0)style.add(layout,style.text("Нет запланированных смен.",14,SUB,500),8);
        else for(int i=0;i<shifts.length();i++){
            JSONObject item=shifts.getJSONObject(i);int start=minute(item,"start"),end=minute(item,"end");
            if(start>=end)throw new IllegalArgumentException("Invalid interval");
            LinearLayout card=style.group();
            if(i>0)style.add(shiftsCard,style.divider(),10);
            style.add(card,style.heading(required(item,"employee"),15),0);
            style.add(card,style.text(required(item,"position")+" · План "+clock(start)+"–"+clock(end),13,SUB,500),5);
            // A common time axis, with overnight end supported to 24:00.
            style.add(card,new Bar(host,start-axisStart,end-axisStart,1440-axisStart,0xffacadb1),8);
            JSONObject event=byShift.get(i);
            if(event!=null)marks(card,event);else if(factPermit&&explicit&&!"plan_only".equals(required(summary,"attendance_state")))
                style.add(card,style.text("Подтверждённых отметок нет",13,SUB,500),8);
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
        style.add(card,style.text("Приход "+clock(minute(event,"arrived_minute")),14,GREEN,700),8);
        String end=event.has("closed_minute")&&!event.isNull("closed_minute")?clock(minute(event,"closed_minute")):"—";
        style.add(card,style.text("Уход "+end,14,INK,600),5);
        if(!"—".equals(end))style.add(card,style.text("Способ закрытия не подтверждён",11,SUB,500),4);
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
    private static final class Bar extends View {
        private final Paint brush=new Paint(Paint.ANTI_ALIAS_FLAG);private final float start,end;private final int color;
        Bar(Activity host,int start,int end,int span){this(host,start,end,span,GREEN);}
        Bar(Activity host,int start,int end,int span,int color){super(host);this.color=color;this.start=(float)start/span;this.end=(float)end/span;
            setMinimumHeight(Math.round(host.getResources().getDisplayMetrics().density*8));setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);}
        @Override protected void onDraw(Canvas c){super.onDraw(c);float h=getHeight(),w=getWidth();brush.setColor(LINE);c.drawRoundRect(0,0,w,h,h/2,h/2,brush);
            brush.setColor(color);c.drawRoundRect(w*start,0,w*end,h,h/2,h/2,brush);}
    }
}

package ru.wokker.nativepilot;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;
import java.time.LocalDate;
import java.time.DayOfWeek;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.Locale;
import static ru.wokker.nativepilot.WorkspaceStyle.*;

/** Native, read-only view of the current/next published team week. No cached staff data. */
final class TeamScheduleScreen {
    interface Load { void run(String restaurant, String week, int revision); }
    interface FactLoad { void run(String restaurant, String week, String date, int requestId); }
    private final FactLoad factLoad;
    private LinearLayout factBox;
    private TextView factButton;
    private DatePickerDialog factPicker;
    private int factRevision;
    private boolean factAllowed;
    private static final Locale RU=Locale.forLanguageTag("ru");
    private static final DateTimeFormatter DATE=DateTimeFormatter.ofPattern("d MMMM",RU);
    private static final String[] SHORT={"Пн","Вт","Ср","Чт","Пт","Сб","Вс"};
    private static final int CREAM_BG=0xfff8f6f5, BRAND=0xff8e1e35, SELECT=0xfff8e9eb;
    private static final int LIMIT=200;
    private final Activity host;
    private final WorkspaceStyle style;
    private final Load load;
    private final LinearLayout calendar, heading, content;
    private final TextView restaurantButton, weekTitle;
    private final ArrayList<String> keys=new ArrayList<>(), names=new ArrayList<>();
    private final TextView[] dayButtons=new TextView[7];
    private AlertDialog picker;
    private LocalDate first,today;
    private JSONArray days;
    private String key, week="current";
    private int day=-1, revision;
    private boolean closed;

    TeamScheduleScreen(Activity activity,Runnable back,Load load,FactLoad factLoad){
        this.host=activity;this.style=new WorkspaceStyle(activity);this.load=load;this.factLoad=factLoad;
        ScrollView root=new ScrollView(activity);
        root.setBackgroundColor(CREAM_BG);
        root.setFillViewport(true);
        LinearLayout body=style.group();
        style.pad(body,16,14);
        root.addView(body);
        LinearLayout header=style.row();
        style.weighted(header,style.heading("Wokker Расписание",20));
        header.addView(style.action("На портал",BRAND,WHITE,back));
        style.add(body,header,0);

        LinearLayout weekRow=style.row();
        weekTitle=style.heading("Эта неделя",16);
        style.weighted(weekRow,weekTitle);
        heading=weekRow;
        style.add(body,weekRow,8);
        calendar=style.row();
        for(int i=0;i<7;i++){
            int index=i;
            TextView target=style.action(SHORT[i],INK,WHITE,()->select(index));
            target.setPadding(0,0,0,0);
            target.setTextSize(12);
            dayButtons[i]=target;
            style.weighted(calendar,target);
        }
        style.add(body,calendar,4);
        restaurantButton=style.action("Ресторан",BRAND,WHITE,this::chooseRestaurant);
        restaurantButton.setGravity(Gravity.START|Gravity.CENTER_VERTICAL);
        restaurantButton.setEnabled(false);
        style.add(body,restaurantButton,10);
        factButton=style.action("Явки iiko · выбрать дату",BRAND,WHITE,this::chooseFactDate);
        style.add(body,factButton,8);factButton.setVisibility(View.GONE);
        content=style.group();
        style.add(body,content,12);
        factBox=style.group();style.add(body,factBox,8);factBox.setVisibility(View.GONE);
        updateDateControls();
        host.setContentView(root);
    }

    void open(){request();}
    boolean accepts(int id){return !closed&&id==revision;}
    void clear(){
        closed=true; revision++; days=null;factAllowed=false;clearFact();
        keys.clear(); names.clear();
        if(picker!=null){picker.dismiss();picker=null;}
        content.removeAllViews();
        restaurantButton.setText("Ресторан");
        restaurantButton.setEnabled(false);
        heading.setVisibility(View.GONE);
        calendar.setVisibility(View.GONE);
    }

    private void state(String label, boolean retry){
        content.removeAllViews();
        style.add(content,style.text(label,15,SUB,500),0);
        if(retry)style.add(content,style.action("Повторить",BRAND,WHITE,this::request),8);
    }

    private void request(){
        if(closed)return;
        days=null;
        clearFact();
        updateDateControls();
        state(key==null?"Загружаем рестораны…":"Загружаем смены…",false);
        load.run(key,week,++revision);
    }

    void failed(){
        days=null;
        updateDateControls();
        state("Не удалось загрузить расписание.",true);
    }

    void restaurants(JSONObject value)throws Exception{
        factAllowed=Boolean.TRUE.equals(value.opt("explicit_iiko_day"));
        JSONArray rows=value.getJSONArray("restaurants");
        if(rows.length()>LIMIT)throw new IllegalArgumentException("Invalid restaurants");
        ArrayList<String> newKeys=new ArrayList<>(),newNames=new ArrayList<>();
        HashSet<String> seen=new HashSet<>();
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            String candidate=text(row,"key",200),name=text(row,"name",200);
            if(!seen.add(candidate))throw new IllegalArgumentException("Duplicate restaurant");
            newKeys.add(candidate);newNames.add(name);
        }
        keys.clear();keys.addAll(newKeys);names.clear();names.addAll(newNames);
        if(keys.isEmpty()){state("Нет доступных ресторанов.",false);return;}
        setRestaurant(0);
    }

    private void chooseRestaurant(){
        if(closed||keys.isEmpty()||picker!=null)return;
        picker=new AlertDialog.Builder(host).setTitle("Выбрать ресторан")
            .setSingleChoiceItems(names.toArray(new String[0]),keys.indexOf(key),(dialog,index)->{
                dialog.dismiss();
                if(!closed&&!keys.get(index).equals(key))setRestaurant(index);
            }).setNegativeButton("Отмена",null).create();
        picker.setOnDismissListener(dialog->picker=null);
        if(picker.getWindow()!=null)picker.getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        picker.show();
    }

    private void setRestaurant(int index){
        key=keys.get(index);
        restaurantButton.setText(names.get(index)+"  ▾");
        restaurantButton.setContentDescription("Ресторан: "+names.get(index));
        restaurantButton.setEnabled(true);
        request();
    }

    private void switchWeek(String next){
        if(closed||key==null||week.equals(next))return;
        week=next;day=-1;request();
    }

    private void updateDateControls(){
        factButton.setVisibility(!closed&&factAllowed&&days!=null&&key!=null?View.VISIBLE:View.GONE);
        heading.setVisibility(key==null?View.GONE:View.VISIBLE);
        calendar.setVisibility(key==null?View.GONE:View.VISIBLE);
        if(heading.getChildCount()==1){
            heading.addView(style.action("‹",BRAND,WHITE,()->switchWeek("current")));
            heading.addView(style.action("›",BRAND,WHITE,()->switchWeek("next")));
            heading.getChildAt(1).setMinimumWidth(style.dp(44));
            heading.getChildAt(2).setMinimumWidth(style.dp(44));
            heading.getChildAt(1).setContentDescription("Эта неделя");
            heading.getChildAt(2).setContentDescription("Следующая неделя");
        }
        heading.getChildAt(1).setEnabled("next".equals(week));
        heading.getChildAt(2).setEnabled("current".equals(week));
        weekTitle.setText(days==null?("next".equals(week)?"Следующая неделя":"Эта неделя"):
            DATE.format(first)+" – "+DATE.format(first.plusDays(6)));
        for(int i=0;i<7;i++){
            TextView button=dayButtons[i];
            LocalDate date=first==null?null:first.plusDays(i);
            button.setEnabled(days!=null);
            button.setSelected(days!=null&&i==day);
            button.setBackground(style.shape(button.isSelected()?SELECT:WHITE,12));
            button.setText(days==null?SHORT[i]:SHORT[i]+"\n"+date.getDayOfMonth());
            button.setContentDescription(days==null?SHORT[i]:SHORT[i]+", "+DATE.format(date));
            button.setTextColor(button.isSelected()?BRAND:INK);
        }
    }

    private void select(int index){
        if(closed||days==null||day==index)return;
        clearFact();day=index;updateDateControls();
        try { renderDay(); } catch(Exception error){failed();}
    }

    void week(JSONObject value)throws Exception{
        String expected=names.get(keys.indexOf(key));
        if(!expected.equals(text(value,"restaurant",200)))throw new IllegalArgumentException("Unexpected restaurant");
        LocalDate newToday=LocalDate.parse(text(value,"today",10));
        LocalDate start=newToday.minusDays(newToday.getDayOfWeek().getValue()-DayOfWeek.MONDAY.getValue());
        if("next".equals(week))start=start.plusWeeks(1);
        JSONArray result=value.getJSONArray("days");
        if(result.length()!=7)throw new IllegalArgumentException("Unexpected schedule length");
        for(int i=0;i<7;i++){
            JSONObject entry=result.getJSONObject(i);
            if(!start.plusDays(i).equals(LocalDate.parse(text(entry,"date",10)))||!entry.has("shifts"))
                throw new IllegalArgumentException("Unexpected work date");
            if(entry.isNull("shifts"))continue;
            JSONArray shifts=entry.getJSONArray("shifts");
            if(shifts.length()>LIMIT)throw new IllegalArgumentException("Too many shifts");
            for(int j=0;j<shifts.length();j++) {
                JSONObject shift=shifts.getJSONObject(j);
                text(shift,"employee",250);text(shift,"position",250);
                int from=minutes(shift,"start"),until=minutes(shift,"end");
                if(from>=until)throw new IllegalArgumentException("Invalid shift interval");
            }
        }
        first=start;today=newToday;days=result;
        if(day<0)day="current".equals(week)?today.getDayOfWeek().getValue()-1:0;
        updateDateControls();
        renderDay();
    }

    private static String text(JSONObject value,String field,int limit)throws Exception{
        Object raw=value.get(field);
        if(!(raw instanceof String))throw new IllegalArgumentException("Invalid text");
        String str=((String)raw).trim();
        if(str.isEmpty()||str.length()>limit)throw new IllegalArgumentException("Invalid text length");
        return str;
    }
    private static int minutes(JSONObject shift,String field)throws Exception{
        Object value=shift.get(field);
        if(!(value instanceof Integer))throw new IllegalArgumentException("Invalid shift time");
        int out=(Integer)value;
        if(out<0||out>1440)throw new IllegalArgumentException("Out-of-range shift time");
        return out;
    }
    private static String clock(int minutes){
        return String.format(Locale.ROOT,"%02d:%02d",minutes/60,minutes%60);
    }

    boolean acceptsFact(int id){return !closed&&factAllowed&&factRevision==id;}
    private void clearFact(){
        ++factRevision;
        if(factPicker!=null){factPicker.dismiss();factPicker=null;}
        factBox.removeAllViews();factBox.setVisibility(View.GONE);content.setVisibility(View.VISIBLE);
    }
    private void chooseFactDate(){
        if(closed||!factAllowed||today==null||days==null||key==null||factPicker!=null)return;
        LocalDate min=today.minusDays(7);
        LocalDate candidate=first.plusDays(day);
        LocalDate initial=candidate.isBefore(min)||candidate.isAfter(today)?today:candidate;
        factPicker=new DatePickerDialog(host,(picker,y,m,d)->{
            LocalDate selected=LocalDate.of(y,m+1,d);
            if(closed||!factAllowed||key==null||selected.isBefore(min)||selected.isAfter(today))return;
            LocalDate monday=today.minusDays(today.getDayOfWeek().getValue()-1);
            factBox.removeAllViews();factBox.setVisibility(View.VISIBLE);content.setVisibility(View.GONE);
            style.add(factBox,style.text("Сверяем явки на "+DATE.format(selected)+"…",15,SUB,500),0);
            factLoad.run(key,selected.isBefore(monday)?"previous":"current",selected.toString(),++factRevision);
        },initial.getYear(),initial.getMonthValue()-1,initial.getDayOfMonth());
        ZoneId zone=ZoneId.systemDefault();
        factPicker.getDatePicker().setMinDate(min.atStartOfDay(zone).toInstant().toEpochMilli());
        factPicker.getDatePicker().setMaxDate(today.plusDays(1).atStartOfDay(zone).toInstant().toEpochMilli()-1);
        factPicker.setOnDismissListener(ignored->factPicker=null);
        if(factPicker.getWindow()!=null)factPicker.getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        factPicker.show();
    }
    void factFailed(int status){
        clearFact();
        if(status==403||status==404){factAllowed=false;updateDateControls();}
        style.add(factBox,style.text(status==403||status==404?"Просмотр явок недоступен.":"Не удалось получить подтверждённые явки.",14,SUB,500),0);
        factBox.setVisibility(View.VISIBLE);
    }
    void factResult(String restaurant,String day,JSONObject result){
        if(!factAllowed||!restaurant.equals(key))return;
        try{
            if(!restaurant.equals(text(result,"restaurant_key",200))||!day.equals(text(result,"date",10)))throw new IllegalArgumentException();
            LinearLayout card=style.card(13);
            style.add(card,style.heading("План и явки · "+DATE.format(LocalDate.parse(day)),17),0);
            JSONObject fact=result.getJSONObject("attendance");
            String state=text(fact,"state",15);
            JSONArray shifts=result.isNull("shifts")?null:result.getJSONArray("shifts");
            if(shifts!=null&&shifts.length()>LIMIT)throw new IllegalArgumentException();
            if(shifts==null)style.add(card,style.text("План не опубликован.",14,SUB,500),8);
            else{
                for(int i=0;i<shifts.length();i++){
                    JSONObject shift=shifts.getJSONObject(i);
                    int start=minutes(shift,"start"),end=minutes(shift,"end");
                    if(start>=end)throw new IllegalArgumentException();
                    style.add(card,style.text(text(shift,"employee",250)+" · "+text(shift,"position",250),15,INK,650),8);
                    style.add(card,style.text("План "+clock(start)+"–"+clock(end),13,SUB,500),2);
                }
                if(shifts.length()==0)style.add(card,style.text("В плане нет смен.",14,SUB,500),8);
            }
            if("ready".equals(state)&&Boolean.TRUE.equals(fact.opt("mapped_only"))){
                JSONArray rows=fact.getJSONArray("events");
                if(rows.length()<1||rows.length()>100)throw new IllegalArgumentException();
                style.add(card,style.heading("Подтверждённые отметки iiko",15),14);
                for(int i=0;i<rows.length();i++){
                    JSONObject event=rows.getJSONObject(i);
                    String kind=text(event,"kind",16),name;
                    if("planned".equals(kind)||"split_day".equals(kind)){
                        JSONArray indexes=event.getJSONArray("shift_indexes");
                        if(shifts==null||indexes.length()<("split_day".equals(kind)?2:1)||indexes.length()>shifts.length()
                                ||("planned".equals(kind)&&indexes.length()!=1))throw new IllegalArgumentException();
                        HashSet<Integer> seen=new HashSet<>();
                        for(int j=0;j<indexes.length();j++){
                            Object idx=indexes.get(j);
                            if(!(idx instanceof Integer)||(Integer)idx<0||(Integer)idx>=shifts.length()||!seen.add((Integer)idx))throw new IllegalArgumentException();
                        }
                        name=text(shifts.getJSONObject(indexes.getInt(0)),"employee",250);
                        if("split_day".equals(kind))name+=" · отметка за день, несколько смен";
                    }else if("outside".equals(kind)||"actual_only".equals(kind)){
                        name=text(event,"name",250)+" · "+text(event,"position",250);
                        if("outside".equals(kind))name+=" · вне графика";
                    }else throw new IllegalArgumentException();
                    int start=minutes(event,"arrived_minute");
                    if(start==1440)throw new IllegalArgumentException();
                    String mark="Приход "+clock(start);
                    if(event.has("closed_minute")){
                        int end=minutes(event,"closed_minute");if(end<start||end>=1440)throw new IllegalArgumentException();
                        mark+=" · явка закрыта "+clock(end);
                    }
                    style.add(card,style.text(name,14,INK,650),9);
                    style.add(card,style.text(mark,14,BRAND,600),3);
                }
                style.add(card,style.text("Только подтверждённые совпадения. Отсутствие отметки не означает неявку.",12,SUB,500),12);
            }else if("empty".equals(state)&&Boolean.TRUE.equals(fact.opt("mapped_only"))){
                style.add(card,style.text("Подтверждённых отметок у сопоставленных сотрудников нет.",14,SUB,500),12);
            }else{
                style.add(card,style.text("waiting".equals(state)?"iiko обновляет данные. Попробуйте позже.":"Свежие явки за эту дату пока недоступны.",14,SUB,500),12);
            }
            style.add(card,style.action("Вернуться к плану",BRAND,WHITE,this::clearFact),12);
            factBox.removeAllViews();style.add(factBox,card,0);factBox.setVisibility(View.VISIBLE);content.setVisibility(View.GONE);
        }catch(Exception invalid){factFailed(503);}
    }

    private void renderDay()throws Exception{
        content.removeAllViews();
        LinearLayout card=style.card(13);
        LocalDate date=first.plusDays(day);
        style.add(card,style.heading((date.equals(today)?"Сегодня, ":"")+DATE.format(date),17),0);
        JSONObject entry=days.getJSONObject(day);
        if(entry.isNull("shifts")){
            style.add(card,style.text("Расписание на этот день недоступно.",14,SUB,500),11);
        }else{
            JSONArray shifts=entry.getJSONArray("shifts");
            if(shifts.length()==0)style.add(card,style.text("Нет смен",14,SUB,500),11);
            for(int i=0;i<shifts.length();i++){
                JSONObject shift=shifts.getJSONObject(i);
                View divider=style.divider();
                ((LinearLayout.LayoutParams)divider.getLayoutParams()).topMargin=style.dp(10);
                card.addView(divider);
                LinearLayout line=style.row(),copy=style.group();
                style.add(copy,style.text(text(shift,"employee",250),15,INK,700),0);
                style.add(copy,style.text(text(shift,"position",250),13,SUB,500),4);
                String hours=clock(minutes(shift,"start"))+"–"+clock(minutes(shift,"end"));
                TextView time=style.text(hours,13,INK,700);
                if(host.getResources().getConfiguration().fontScale>1.15f
                        || host.getResources().getConfiguration().screenWidthDp<360){
                    style.add(copy,time,5);
                    style.add(card,copy,10);
                }else{
                    style.weighted(line,copy);
                    time.setPadding(style.dp(8),0,0,0);
                    line.addView(time);
                    style.add(card,line,10);
                }
            }
        }
        style.add(content,card,0);
    }
}

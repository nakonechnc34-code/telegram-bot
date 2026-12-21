package ru.wokker.nativepilot;

import android.app.Activity;
import android.app.AlertDialog;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;
import java.time.LocalDate;
import java.time.DayOfWeek;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.Locale;
import static ru.wokker.nativepilot.WorkspaceStyle.*;

/** Native, read-only view of the current/next published team week. No cached staff data. */
final class TeamScheduleScreen {
    interface Load { void run(String restaurant, String week, int revision); }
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

    TeamScheduleScreen(Activity activity,Runnable back,Load load){
        this.host=activity;this.style=new WorkspaceStyle(activity);this.load=load;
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
        content=style.group();
        style.add(body,content,12);
        updateDateControls();
        host.setContentView(root);
    }

    void open(){request();}
    boolean accepts(int id){return !closed&&id==revision;}
    void clear(){
        closed=true; revision++; days=null;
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
        day=index;updateDateControls();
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

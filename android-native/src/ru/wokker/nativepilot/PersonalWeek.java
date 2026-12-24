package ru.wokker.nativepilot;

import android.app.Activity;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;
import java.time.LocalDate;
import java.time.ZonedDateTime;
import java.time.ZoneId;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.function.Consumer;
import static ru.wokker.nativepilot.WorkspaceStyle.*;

/** A disposable native view. Never persist an employee's schedule. */
final class PersonalWeek {
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("d MMMM",new Locale("ru"));
    private static final String[] SHORT = {"Пн","Вт","Ср","Чт","Пт","Сб","Вс"};
    private static final int OUTLINE=0xffdedfdf, ACCENT_OUTLINE=0xffdf8b9b;
    private final WorkspaceStyle style;
    private final ScrollView root;
    private final LinearLayout content;
    private final Runnable retry;
    private List<Day> days;
    private LocalDate today, first;
    private final LocalDate requestedDay;
    private int nearest=-1, expanded=-1;

    private static final class Shift {
        final int start,end;
        final String restaurant,position;
        Shift(int start,int end,String restaurant,String position) {
            if(start<0 || start>=end || end>1440 || restaurant.trim().isEmpty())
                throw new IllegalArgumentException("Invalid published shift");
            this.start=start;this.end=end;this.restaurant=restaurant;this.position=position;
        }
    }
    private static final class Day {
        final LocalDate date;
        final boolean published;
        final List<Shift> shifts;
        Day(LocalDate date,boolean published,List<Shift> shifts) {
            this.date=date;this.published=published;this.shifts=shifts;
        }
    }

    PersonalWeek(Activity host, boolean next, Runnable back, Consumer<Boolean> load) {
        this(host,next,back,load,null);
    }
    PersonalWeek(Activity host, boolean next, Runnable back, Consumer<Boolean> load,LocalDate requestedDay) {
        this.requestedDay=requestedDay;
        style = new WorkspaceStyle(host);
        retry = () -> load.accept(next);
        root = new ScrollView(host);
        root.setBackgroundColor(0xfff3f3f2);
        root.setFillViewport(true);
        LinearLayout body = style.group();
        style.pad(body,16,16);
        root.addView(body);
        LinearLayout header = style.row();
        View goBack=style.circle(R.drawable.ws_back,"Назад",back);
        goBack.setBackground(border(WHITE,16,OUTLINE));
        header.addView(goBack);
        TextView heading = style.heading("Wokker расписание",20);
        style.pad(heading,12,0);
        style.weighted(header,heading);
        style.add(body,header,0);
        LinearLayout switches = style.row();
        switches.setBackground(style.shape(0xffe7e6e5,14));
        style.pad(switches,3,3);
        for (boolean following : new boolean[]{false,true}) {
            boolean selected = next == following;
            TextView target = style.action(following?"Следующая":"Эта неделя",selected?INK:SUB,
                selected?WHITE:0x00000000,selected?null:()->load.accept(following));
            style.pad(target,5,8);
            target.setSelected(selected);
            if(selected)target.setEnabled(true);
            style.weighted(switches,target);
        }
        style.add(body,switches,12);
        content = style.group();
        style.add(body,content,14);
        style.add(content,style.text("Загружаем смены…",15,SUB,500),0);
        host.setContentView(root);
    }

    private GradientDrawable border(int fill,float radius,int line){
        GradientDrawable bg=style.shape(fill,radius);bg.setStroke(style.dp(1),line);return bg;
    }
    void clear(){content.removeAllViews();}
    void failed(){
        days=null;clear();
        style.add(content,style.text("Не удалось загрузить расписание.",15,SUB,500),0);
        style.add(content,style.action("Повторить",RED,WHITE,retry),12);
    }
    private static String time(int minutes) {
        return String.format(Locale.ROOT,"%02d:%02d",minutes/60,minutes%60);
    }
    private static String range(LocalDate first){
        LocalDate last=first.plusDays(6);
        if(first.getYear()!=last.getYear())
            return DATE.format(first)+" "+first.getYear()+" – "+DATE.format(last)+" "+last.getYear();
        return first.getMonth()==last.getMonth() ? first.getDayOfMonth()+"–"+DATE.format(last)
               : DATE.format(first)+" – "+DATE.format(last);
    }
    void render(JSONObject data) throws Exception {
        JSONArray source = data.getJSONArray("days");
        if (source.length()!=7) throw new IllegalArgumentException();
        LocalDate startDate = LocalDate.parse(source.getJSONObject(0).getString("date"));
        LocalDate serverToday = LocalDate.parse(data.getString("today"));
        String home = data.getString("restaurant");
        String homePosition=WorkspaceStyle.value(data,"position");
        List<Day> parsed=new ArrayList<>(7);
        ZonedDateTime now=ZonedDateTime.now(ZoneId.of("Europe/Moscow"));
        int minutes=now.toLocalDate().equals(serverToday)?now.getHour()*60+now.getMinute():0;
        int closest=-1;
        for(int i=0;i<7;i++){
            JSONObject day=source.getJSONObject(i);
            LocalDate date=LocalDate.parse(day.getString("date"));
            if(!date.equals(startDate.plusDays(i)))throw new IllegalArgumentException();
            JSONArray homeShifts=day.optJSONArray("shifts");
            JSONArray assignments=day.optJSONArray("assignments");
            List<Shift> shifts=new ArrayList<>();
            if(homeShifts!=null){
                for(int j=0;j<homeShifts.length();j++){
                    JSONArray pair=homeShifts.getJSONArray(j);
                    if(pair.length()!=2)throw new IllegalArgumentException();
                    shifts.add(new Shift(pair.getInt(0),pair.getInt(1),home,homePosition));
                }
            }
            if(assignments!=null){
                for(int j=0;j<assignments.length();j++){
                    JSONObject assignment=assignments.getJSONObject(j);
                    shifts.add(new Shift(assignment.getInt("start"),assignment.getInt("end"),
                        assignment.getString("restaurant"),assignment.getString("position")));
                }
            }
            // Stable ordering without using a map: same-start shifts must not overwrite one another.
            shifts.sort(Comparator.comparingInt((Shift shift)->shift.start).thenComparingInt(shift->shift.end)
                  .thenComparing(shift->shift.restaurant).thenComparing(shift->shift.position));
            if(closest<0 && shifts.stream().anyMatch(shift->date.isAfter(serverToday) ||
                date.equals(serverToday) && shift.start>=minutes)) closest=i;
            parsed.add(new Day(date,homeShifts!=null || !shifts.isEmpty(),shifts));
        }
        days=parsed;first=startDate;today=serverToday;nearest=closest;expanded=nearest;
        if(requestedDay!=null){
            for(int i=0;i<parsed.size();i++)if(parsed.get(i).date.equals(requestedDay)){expanded=i;break;}
        }
        draw();
        if(requestedDay!=null&&expanded>=0&&parsed.get(expanded).date.equals(requestedDay)){
            View card=content.getChildAt(expanded+1);
            if(card!=null)root.post(()->{root.scrollTo(0,card.getTop());card.announceForAccessibility(requestedDay.toString());});
        }
    }

    private void draw(){
        clear();
        boolean narrow=content.getResources().getDisplayMetrics().widthPixels<style.dp(365)
            || content.getResources().getConfiguration().fontScale>1.12f;
        LinearLayout period=narrow?style.group():style.row();
        TextView title=style.heading(range(first),19);
        TextView timezone=style.text("Московское время",11,SUB,500);
        if(narrow){style.add(period,title,0);style.add(period,timezone,4);}
        else {style.weighted(period,title);period.addView(timezone);}
        style.add(content,period,0);
        for(int i=0;i<days.size();i++)drawDay(days.get(i),i,narrow);
        style.add(content,style.text("Только опубликованные личные смены",12,SUB,500),13);
    }
    private void drawDay(Day day,int index,boolean narrow){
        boolean working=!day.shifts.isEmpty(), open=working&&expanded==index;
        boolean current=day.date.equals(today);
        LinearLayout card=style.row();
        card.setGravity(Gravity.TOP);
        style.pad(card,12,10);
        card.setBackground(border(WHITE,14,open?ACCENT_OUTLINE:OUTLINE));
        card.setMinimumHeight(style.dp(working?68:50));
        LinearLayout date=style.group();
        style.add(date,style.text(SHORT[day.date.getDayOfWeek().getValue()-1],12,open?RED:SUB,700),0);
        style.add(date,style.text(Integer.toString(day.date.getDayOfMonth()),22,open?RED:INK,700),1);
        LinearLayout.LayoutParams dateParams=new LinearLayout.LayoutParams(style.dp(narrow?44:42),-2);
        card.addView(date,dateParams);
        View rule=new View(content.getContext());rule.setBackgroundColor(OUTLINE);
        LinearLayout.LayoutParams ruleParams=new LinearLayout.LayoutParams(style.dp(1),-1);
        ruleParams.rightMargin=style.dp(12);card.addView(rule,ruleParams);
        LinearLayout detail=style.group();
        style.weighted(card,detail);
        if(current)style.add(detail,style.text("Сегодня",11,RED,700),0);
        if(!working){
            style.add(detail,style.text(day.published?"Нет смены":"Не опубликовано",14,SUB,500),current?3:6);
        }else{
            if(open)style.add(detail,style.text(index==nearest?"Ближайшая смена":"Смена",12,index==nearest?RED:SUB,700),current?4:0);
            for(int j=0;j<day.shifts.size();j++){
                Shift shift=day.shifts.get(j);
                if(j>0){style.gap(detail,5);detail.addView(style.divider());style.gap(detail,5);}
                style.add(detail,style.text(time(shift.start)+"–"+time(shift.end),open?18:15,INK,700),
                    j==0&&(open||current)?3:0);
                style.add(detail,style.text(shift.restaurant,open?15:13,open?INK:SUB,open?700:500),3);
                // Home role is displayed only when explicitly supplied by the API.
                if((open||day.shifts.size()>1)&&!shift.position.isEmpty())
                    style.add(detail,style.text(shift.position,12,SUB,500),3);
            }
            if(!open){
                TextView arrow=style.text("›",22,SUB,500);style.pad(arrow,3,8);
                arrow.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
                card.addView(arrow);
            }
            style.bind(card,null,()->{
                int offset=root.getScrollY();
                expanded=expanded==index?-1:index;draw();
                root.post(()->root.scrollTo(0,offset));
            });
            card.setMinimumHeight(style.dp(working?68:50));
        }
        style.add(content,card,index==0?14:7);
    }
}

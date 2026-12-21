package ru.wokker.nativepilot;

import android.app.Activity;
import android.view.Gravity;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;
import java.util.function.Consumer;
import static ru.wokker.nativepilot.WorkspaceStyle.*;

/** A disposable native view. Never persist an employee's schedule. */
final class PersonalWeek {
    private static final DateTimeFormatter DATE = DateTimeFormatter.ofPattern("d MMMM",new Locale("ru"));
    private static final String[] SHORT = {"Пн","Вт","Ср","Чт","Пт","Сб","Вс"};
    private final WorkspaceStyle style;
    private final LinearLayout content;
    private final Runnable retry;

    PersonalWeek(Activity host, boolean next, Runnable back, Consumer<Boolean> load) {
        style = new WorkspaceStyle(host);
        retry = () -> load.accept(next);
        ScrollView root = new ScrollView(host);
        root.setBackgroundColor(PAPER);
        LinearLayout body = style.group();
        style.pad(body,16,20);
        root.addView(body);
        LinearLayout header = style.row();
        header.addView(style.circle(R.drawable.ws_back,"Назад",back));
        TextView heading = style.heading("Моё расписание",21);
        style.pad(heading,12,0);
        style.weighted(header,heading);
        style.add(body,header,0);
        LinearLayout switches = style.row();
        switches.setBackground(style.shape(0xffe6e9ef,16));
        style.pad(switches,4,4);
        for (boolean following : new boolean[]{false,true}) {
            boolean selected = next == following;
            TextView target = style.action(following?"Следующая":"Эта неделя",selected?INK:SUB,
                selected?WHITE:0x00000000,()->load.accept(following));
            style.pad(target,4,6);
            target.setSelected(selected);
            style.weighted(switches,target);
        }
        style.add(body,switches,16);
        content = style.group();
        style.add(body,content,20);
        style.add(content,style.text("Загружаем смены…",15,SUB,500),0);
        host.setContentView(root);
    }
    void clear(){content.removeAllViews();}
    void failed(){
        clear();
        style.add(content,style.text("Не удалось загрузить расписание.",15,SUB,500),0);
        style.add(content,style.action("Повторить",RED,WHITE,retry),12);
    }
    private static String time(int minutes) {
        return String.format(Locale.ROOT,"%02d:%02d",minutes/60,minutes%60);
    }
    void render(JSONObject data) throws Exception {
        JSONArray days = data.getJSONArray("days");
        if (days.length()!=7) throw new IllegalArgumentException();
        LocalDate first = LocalDate.parse(days.getJSONObject(0).getString("date"));
        LocalDate today = LocalDate.parse(data.getString("today"));
        LinearLayout list = style.card(5);
        boolean published = false;
        for (int i=0; i<7; i++) {
            JSONObject day = days.getJSONObject(i);
            LocalDate date = LocalDate.parse(day.getString("date"));
            if(!date.equals(first.plusDays(i))) throw new IllegalArgumentException();
            boolean current = today.equals(date);
            String title = (current?"Сегодня":SHORT[i])+", "+DATE.format(date);
            String label = "Не опубликовано";
            boolean working = false;
            JSONArray shifts = day.optJSONArray("shifts");
            JSONArray assignments = day.optJSONArray("assignments");
            Map<Integer,String> ranges = new TreeMap<>();
            if (shifts != null) {
                for (int j=0;j<shifts.length();j++) {
                    JSONArray pair = shifts.getJSONArray(j);
                    int start = pair.getInt(0), end = pair.getInt(1);
                    ranges.put(start,time(start)+"–"+time(end));
                }
            }
            if (assignments != null) {
                for (int j=0;j<assignments.length();j++) {
                    JSONObject shift = assignments.getJSONObject(j);
                    int start = shift.getInt("start"), end = shift.getInt("end");
                    String text = time(start)+"–"+time(end)+" · "+
                                  shift.getString("restaurant")+" · "+shift.getString("position");
                    ranges.merge(start,text,(a,b)->a+"\n"+b);
                }
            }
            if (shifts != null || !ranges.isEmpty()) {
                published = true;
                working = !ranges.isEmpty();
                label = working ? android.text.TextUtils.join("\n",ranges.values()) : "Нет смены";
            }
            boolean stack = style.dp(360)>content.getResources().getDisplayMetrics().widthPixels
                || content.getResources().getConfiguration().fontScale>1.12f;
            LinearLayout row = stack?style.group():style.row();
            row.setMinimumHeight(style.dp(62));
            if (current) row.setBackground(style.shape(PINK,15));
            style.pad(row,11,12);
            TextView dayTitle = style.text(title,15,current?RED:INK,current?700:500);
            TextView value = style.text(label,working?16:14,working?INK:SUB,working?700:500);
            if (stack) {
                style.add(row,dayTitle,0);
                style.add(row,value,4);
            } else {
                value.setGravity(Gravity.END);
                style.weighted(row,dayTitle);
                row.addView(value);
            }
            style.add(list,row,0);
        }
        clear();
        style.add(content,style.heading(DATE.format(first)+" – "+DATE.format(first.plusDays(6)),21),0);
        style.add(content,style.text(data.getString("restaurant")+" · Время московское",15,SUB,500),8);
        if (published) style.add(content,list,17);
        else {
            style.add(content,style.heading("Расписание ещё не опубликовано",18),28);
            style.add(content,style.text("Здесь появятся твои смены на выбранную неделю.",15,SUB,500),8);
        }
    }
}

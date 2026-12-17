package ru.wokker.nativepilot;

import android.app.Activity;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;

/** Native owner directory. No employee IDs, persisted lists or detail links. */
final class TeamScreen {
    private final Activity host;
    private final Runnable back;
    private LinearLayout body;
    private TerritoryTeam territory;
    private final java.util.function.IntConsumer territorialTabs;
    private final boolean showDirectory, territoryPresentation;
    private TerritoryTeam territory(){
        if(territorialTabs==null)return null;
        territory=new TerritoryTeam(host,territorialTabs,showDirectory,territoryPresentation);return territory;
    }

    TeamScreen(Activity host,Runnable back,java.util.function.IntConsumer territorialTabs,boolean showDirectory,boolean territoryPresentation){
        this.host=host;this.back=back;this.territorialTabs=territorialTabs;this.showDirectory=showDirectory;this.territoryPresentation=territoryPresentation;
    }
    private int dp(int value){return Math.round(value*host.getResources().getDisplayMetrics().density);}
    private TextView text(String value,int sp,int color,boolean bold){
        TextView view=new TextView(host);view.setText(value);view.setTextSize(sp);view.setTextColor(color);
        if(bold)view.setTypeface(Typeface.DEFAULT,Typeface.BOLD);
        return view;
    }
    private void screen(){
        ScrollView scroll=new ScrollView(host);scroll.setFillViewport(true);scroll.setBackgroundColor(WokkerHome.PAPER);
        body=new LinearLayout(host);body.setOrientation(LinearLayout.VERTICAL);body.setPadding(dp(16),dp(10),dp(16),dp(20));
        scroll.addView(body);host.setContentView(scroll);
        button("На главную",back);
        TextView heading=text("Моя команда",24,0xff261e29,true);if(android.os.Build.VERSION.SDK_INT>=28)heading.setAccessibilityHeading(true);
        body.addView(heading);
    }
    private void button(String label,Runnable action){
        Button button=new Button(host);button.setText(label);button.setAllCaps(false);
        button.setMinimumHeight(dp(48));button.setOnClickListener(v->action.run());
        body.addView(button,new LinearLayout.LayoutParams(-2,-2));
    }
    void clear(){if(territory!=null)territory.clear();if(body!=null)body.removeAllViews();}
    void loading(){if(territory()!=null){territory.loading();return;}screen();body.addView(text("Загружаем сотрудников…",15,0xff635a66,false));}
    void failed(Runnable retry){
        if(territory()!=null){territory.failed(retry);return;}
        screen();body.addView(text("Не удалось загрузить список.",15,0xff635a66,false));button("Повторить",retry);
    }
    void render(JSONObject data){
        if(territory()!=null){territory.render(data);return;}
        screen();JSONArray rows=data.optJSONArray("items");
        if(rows==null||rows.length()==0){
            body.addView(text("Список сотрудников пока пуст.",15,0xff635a66,false));return;
        }
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.optJSONObject(i);if(row==null)continue;
            LinearLayout card=new LinearLayout(host);card.setOrientation(LinearLayout.VERTICAL);
            card.setPadding(dp(12),dp(10),dp(12),dp(10));
            GradientDrawable fill=new GradientDrawable();fill.setColor(0xffffffff);fill.setCornerRadius(dp(14));card.setBackground(fill);
            card.addView(text(value(row,"full_name","Сотрудник"),16,0xff261e29,true));
            card.addView(text(value(row,"position","Должность не указана")+" · "+value(row,"restaurant_name","Без ресторана"),14,0xff635a66,false));
            LinearLayout.LayoutParams params=new LinearLayout.LayoutParams(-1,-2);params.topMargin=dp(8);body.addView(card,params);
        }
        if(data.optBoolean("has_more"))body.addView(text("Показаны первые 300 сотрудников.",14,0xff635a66,false));
    }
    private static String value(JSONObject item,String key,String fallback){
        if(item.isNull(key))return fallback;
        String value=item.optString(key,"").trim();return value.isEmpty()?fallback:value;
    }
}

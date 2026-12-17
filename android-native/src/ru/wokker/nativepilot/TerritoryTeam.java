package ru.wokker.nativepilot;

import android.app.Activity;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.function.IntConsumer;
import static ru.wokker.nativepilot.WorkspaceStyle.*;

final class TerritoryTeam {
    private final Activity host;
    private final WorkspaceStyle style;
    private final LinearLayout body, items;
    private final LinkedHashMap<String,ArrayList<JSONObject>> bySite=new LinkedHashMap<>();
    private String selected="", query="";
    private TextView selection;

    private final String allRestaurants;
    TerritoryTeam(Activity host,IntConsumer tabs,boolean directory,boolean territoryPresentation){
        allRestaurants=territoryPresentation?"Мои рестораны":"Доступные рестораны";
        this.host=host;style=new WorkspaceStyle(host);
        FrameLayout root=new FrameLayout(host);root.setBackgroundColor(PAPER);
        ScrollView scroll=new ScrollView(host);scroll.setFillViewport(true);scroll.setVerticalScrollBarEnabled(false);
        body=style.group();body.setFocusableInTouchMode(true);body.setPadding(style.dp(15),style.dp(13),style.dp(15),style.dp(12));
        scroll.addView(body);root.addView(scroll,new FrameLayout.LayoutParams(-1,-1));
        String[] labels=directory?new String[]{"Главная","Рестораны","Профиль"}:new String[]{"Главная","Профиль"};
        int[] icons=directory?new int[]{R.drawable.home_home,R.drawable.home_pin,R.drawable.home_profile}:
            new int[]{R.drawable.home_home,R.drawable.home_profile};
        PortalDock dock=new PortalDock(host,0,labels,icons,index->tabs.accept(!directory&&index==1?2:index));
        FrameLayout.LayoutParams bottom=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM);
        bottom.setMargins(style.dp(13),0,style.dp(13),style.dp(4));root.addView(dock,bottom);
        dock.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->{
            FrameLayout.LayoutParams p=(FrameLayout.LayoutParams)scroll.getLayoutParams();
            int safe=dock.getHeight()+style.dp(8);if(p.bottomMargin!=safe){p.bottomMargin=safe;scroll.setLayoutParams(p);}
        });
        host.setContentView(root);body.requestFocus();
        style.add(body,style.heading("Моя команда",26),0);items=style.group();
    }
    void loading(){style.add(body,style.text("Загружаем сотрудников…",14,SUB,550),12);}
    void failed(Runnable retry){
        style.add(body,style.text("Не удалось загрузить список.",14,SUB,550),12);
        style.add(body,style.action("Повторить",RED,PINK,retry),10);
    }
    void clear(){bySite.clear();items.removeAllViews();body.removeAllViews();}
    void render(JSONObject data){
        JSONArray rows=data.optJSONArray("items");
        if(rows!=null)for(int i=0;i<rows.length();i++){
            JSONObject row=rows.optJSONObject(i);if(row==null)continue;
            String restaurant=value(row,"restaurant_name");if(restaurant.isEmpty())restaurant="Без ресторана";
            bySite.computeIfAbsent(restaurant,r->new ArrayList<>()).add(row);
        }
        if(bySite.isEmpty()){style.add(body,style.text("Список сотрудников пока пуст.",14,SUB,550),12);return;}
        LinearLayout filters=style.row();
        selection=style.action(allRestaurants+"  ⌄",INK,PAPER,R.drawable.ws_store,this::choose);selection.setGravity(Gravity.CENTER_VERTICAL);
        selection.setPadding(0,0,style.dp(5),0);style.weighted(filters,selection);
        filters.addView(style.text("Только просмотр",12,SUB,500));
        style.add(body,filters,5);
        style.add(body,style.search("Имя или должность",q->{query=q;show();}),8);
        style.add(body,items,5);if(data.optBoolean("has_more"))
            style.add(body,style.text("Показаны загруженные сотрудники (до 300).",12,SUB,500),10);
        show();
    }
    private void choose(){
        LinearLayout options=style.group();
        ArrayList<String> sites=new ArrayList<>(bySite.keySet());sites.add(0,"");
        for(String site:sites){
            boolean checked=selected.equals(site);String caption=site.isEmpty()?allRestaurants:site;
            TextView t=style.action((checked?"✓  ":"")+caption,checked?RED:INK,WHITE,()->{
                selected=site;selection.setText(caption+"  ⌄");show();
                if(host instanceof MainActivity)((MainActivity)host).dismissWorkspaceSheet();
            });t.setGravity(Gravity.CENTER_VERTICAL);t.setSelected(checked);style.add(options,t,0);options.addView(style.divider());
        }
        style.sheet("Ресторан",options);
    }
    private void show(){
        items.removeAllViews();int palette=0;
        for(String site:bySite.keySet()){
            if(!selected.isEmpty()&&!site.equals(selected))continue;
            LinearLayout list=style.card(0);style.pad(list,14,0);int count=0;
            for(JSONObject person:bySite.get(site)){
                String name=value(person,"full_name"),role=value(person,"position");
                if(!(name+" "+role).toLowerCase(Locale.ROOT).contains(query))continue;
                if(count>0)list.addView(style.divider());count++;style.add(list,person(name,role,palette++),0);
            }
            if(count==0)continue;
            LinearLayout caption=style.row();style.weighted(caption,style.heading(site,15));
            caption.addView(style.text(count+" чел.",12,SUB,500));style.add(items,caption,14);style.add(items,list,8);
        }
        if(items.getChildCount()==0)style.add(items,style.text("Сотрудники не найдены",14,SUB,550),11);
    }
    private View person(String name,String role,int palette){
        LinearLayout row=style.row();style.pad(row,0,13);row.setMinimumHeight(style.dp(63));
        int[] ink={RED,BLUE,GREEN,PURPLE}, bg={PINK,SKY,MINT,LAV};int i=palette%ink.length;
        StringBuilder initials=new StringBuilder();for(String part:name.split("\\s+")){
            if(!part.isEmpty())initials.appendCodePoint(part.codePointAt(0));
            if(initials.codePointCount(0,initials.length())==2)break;
        }
        TextView av=style.text(initials.toString().toUpperCase(Locale.ROOT),13,ink[i],700);av.setGravity(Gravity.CENTER);
        av.setImportantForAccessibility(android.view.View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        av.setBackground(style.shape(bg[i],38));row.addView(av,new LinearLayout.LayoutParams(style.dp(38),style.dp(38)));
        LinearLayout text=style.group();text.setPadding(style.dp(10),0,0,0);
        style.add(text,style.heading(name.isEmpty()?"Сотрудник":name,15),0);
        style.add(text,style.text(role.isEmpty()?"Должность не указана":role,12,SUB,500),4);style.weighted(row,text);return row;
    }
}

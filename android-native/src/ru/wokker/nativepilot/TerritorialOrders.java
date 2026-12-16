package ru.wokker.nativepilot;

import android.app.Activity;
import android.app.Dialog;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import org.json.JSONArray;
import org.json.JSONObject;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.Locale;
import static ru.wokker.nativepilot.WorkspaceStyle.*;

/** Presentation for the existing read-only territorial queue. Never loads a writable order form. */
final class TerritorialOrders {
    private static final DateTimeFormatter DATE=DateTimeFormatter.ofPattern("d MMMM",new Locale("ru"));
    private static final String[] FILTERS={"Все статусы","На согласовании","Согласованы или переданы","Отменённые"};
    private final Activity host;
    private final WorkspaceStyle style;
    private final Runnable back, refresh;
    private final FrameLayout root;
    private final LinearLayout list, content, segment, caption;
    private final ScrollView scroller;
    private View detail, source;
    private Dialog settings;
    private boolean closing, dates, busy, initialized, assigned;
    private int filter;
    private JSONArray rows;
    private Integer next;
    private String error;
    private Runnable more;

    TerritorialOrders(Activity host,Runnable back,Runnable refresh){
        this.host=host;this.back=back;this.refresh=refresh;style=new WorkspaceStyle(host);
        root=new FrameLayout(host);root.setBackgroundColor(PAPER);
        list=style.group();style.pad(list,15,12);root.addView(list,new FrameLayout.LayoutParams(-1,-1));
        style.add(list,title(false),0);
        segment=style.row();style.pad(segment,3,3);segment.setBackground(style.shape(0xffe6e9ef,15));style.add(list,segment,11);
        caption=style.row();caption.setMinimumHeight(style.dp(44));style.add(list,caption,4);
        scroller=new ScrollView(host);scroller.setFillViewport(true);scroller.setVerticalScrollBarEnabled(false);
        content=style.group();content.setPadding(style.dp(1),style.dp(2),style.dp(1),style.dp(4));
        scroller.addView(content);list.addView(scroller,new LinearLayout.LayoutParams(-1,0,1));
    }
    void render(JSONArray rows,boolean busy,boolean initialized,boolean assigned,String error,Integer next,Runnable more){
        this.rows=rows;this.busy=busy;this.initialized=initialized;this.assigned=assigned;
        this.error=error;this.next=next;this.more=more;
        if(!root.isAttachedToWindow())host.setContentView(root);
        repaint(false);
    }
    private LinearLayout title(boolean isDetail){
        LinearLayout bar=style.row();
        bar.addView(style.circle(R.drawable.ws_back,isDetail?"Назад к заказам":"На портал",back));
        LinearLayout text=style.row();text.setPadding(style.dp(8),0,0,0);
        if(!isDetail){
            text.addView(style.heading("W",23));((TextView)text.getChildAt(0)).setTextColor(RED);
            View sep=new View(host);sep.setBackgroundColor(RED);
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(style.dp(1.5f),style.dp(20));lp.setMargins(style.dp(6),0,style.dp(6),0);text.addView(sep,lp);
        }
        style.weighted(text,style.heading(isDetail?"Заказ":"Заказы",23));style.weighted(bar,text);
        if(!isDetail)bar.addView(style.circle(R.drawable.ws_filter,"Настройки вида",this::settings));return bar;
    }
    private void settings(){
        if(detail!=null||settings!=null&&settings.isShowing())return;
        LinearLayout options=style.group();
        style.add(options,style.text("Фильтр по статусу для моих ресторанов",13,SUB,500),0);style.gap(options,8);
        for(int i=0;i<FILTERS.length;i++){
            int index=i;
            TextView t=style.action((filter==i?"✓  ":"")+FILTERS[i],filter==i?RED:INK,WHITE,()->{
                filter=index;settings.dismiss();scroller.scrollTo(0,0);repaint(true);
            });t.setGravity(Gravity.CENTER_VERTICAL);style.add(options,t,0);
            t.setSelected(filter==i);
            if(i+1<FILTERS.length)options.addView(style.divider());
        }
        settings=style.sheet("Настройки вида",options);
    }
    private void repaint(boolean animate){
        int y=scroller.getScrollY();
        segment.removeAllViews();
        for(int i=0;i<2;i++){
            boolean next=i==1,active=dates==next;
            TextView tab=style.action(next?"Сводные по датам":"Заказы",active?INK:SUB,active?WHITE:0xffe6e9ef,()->{
                if(dates==next)return;dates=next;scroller.scrollTo(0,0);repaint(true);
            });tab.setTextSize(13);tab.setSelected(active);
            segment.addView(tab,new LinearLayout.LayoutParams(0,-2,next?1.58f:1));
        }
        caption.removeAllViews();style.weighted(caption,style.text("Мои рестораны",13,SUB,700));
        caption.addView(style.text(filter==2?"Согласованы и переданы":FILTERS[filter],12,SUB,500));
        content.removeAllViews();
        if(!error.isEmpty())style.add(content,style.text(error,14,RED,620),9);
        if(busy)style.add(content,style.text("Загружаем заказы…",14,SUB,570),10);
        if(initialized&&rows.length()==0){
            style.add(content,style.text(assigned?"Заказов пока нет":"Нет закреплённых ресторанов для заказов.",14,SUB,570),10);
        }
        LinkedHashMap<String,ArrayList<JSONObject>> byDate=new LinkedHashMap<>();
        boolean hasRows=false;
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.optJSONObject(i);if(row==null||!include(row))continue;
            hasRows=true;
            if(dates)byDate.computeIfAbsent(value(row,"date"),d->new ArrayList<>()).add(row);
            else style.add(content,card(row),i==0?1:10);
        }
        for(String day:byDate.keySet()){
            style.add(content,style.heading(labelDate(day),15),10);
            LinearLayout g=style.card(13);
            ArrayList<JSONObject> days=byDate.get(day);
            for(int i=0;i<days.size();i++){if(i>0)g.addView(style.divider());style.add(g,dateRow(days.get(i)),0);}
            style.add(content,g,8);
        }
        if(!hasRows&&rows.length()>0)style.add(content,style.text(next==null?"Заказов с таким статусом нет":"На загруженных страницах таких заказов нет",14,SUB,550),9);
        if(next!=null){style.add(content,style.text("Показаны загруженные заказы",12,SUB,530),12);
            style.add(content,style.action("Показать ещё",RED,PINK,busy?null:more),7);}
        TextView foot=style.text("Только просмотр",12,SUB,520);foot.setGravity(Gravity.CENTER);style.add(content,foot,14);
        if(!busy)style.add(content,style.action(error.isEmpty()?"Обновить":"Повторить",SUB,WHITE,refresh),8);
        scroller.post(()->scroller.scrollTo(0,y));
        if(animate&&SalesControls.motionEnabled()){content.setTranslationY(style.dp(5));content.setAlpha(.65f);
            content.animate().translationY(0).alpha(1).setInterpolator(SalesControls.motionCurve()).setDuration(155).start();}
        else {content.animate().cancel();content.setTranslationY(0);content.setAlpha(1);}
    }
    private boolean include(JSONObject row){
        String status=value(row,"status");
        if(filter==1)return "submitted".equals(status);
        if(filter==2)return "approved".equals(status)||"sent".equals(status)||"shared".equals(status);
        return filter!=3||"cancelled".equals(status);
    }
    private String labelDate(String date){try{return LocalDate.parse(date).format(DATE);}catch(RuntimeException invalid){return "Дата не указана";}}
    private String supplier(JSONObject item){String s=value(item,"name");return s.isEmpty()?"Поставщик не указан":s;}
    private String status(JSONObject row){
        switch(value(row,"status")){
            case "submitted":return "На согласовании";
            case "approved":return "Согласован";
            case "sent":case "shared":return "Передан поставщику";
            case "cancelled":return "Отменён";
            default:return "Статус не указан";
        }
    }
    private TextView statusChip(JSONObject row){
        switch(value(row,"status")){
            case "submitted":return style.chip(status(row),AMBER,CREAM);
            case "approved":return style.chip(status(row),BLUE,SKY);
            case "sent":case "shared":return style.chip(status(row),GREEN,MINT);
            default:return style.chip(status(row),SUB,PAPER);
        }
    }
    private boolean narrow(){return host.getResources().getConfiguration().screenWidthDp<360||
        host.getResources().getConfiguration().fontScale>1.17f;}
    private void statusRow(LinearLayout card,TextView main,JSONObject row){
        if(narrow()){style.add(card,main,0);LinearLayout line=style.row();line.addView(statusChip(row));style.add(card,line,6);}
        else{LinearLayout line=style.row();style.weighted(line,main);line.addView(statusChip(row));style.add(card,line,0);}
    }
    private int count(JSONObject row,String field){return Math.max(0,row.optInt(field));}
    private String received(JSONObject row){return "cancelled".equals(value(row,"status"))?"Записей":"Получено";}
    private View card(JSONObject row){
        LinearLayout v=style.card(14);statusRow(v,style.heading(supplier(row),17),row);
        LinearLayout when=style.row();style.weighted(when,style.text("Доставка · "+labelDate(value(row,"date")),12,SUB,520));
        when.addView(style.mark(R.drawable.ws_right,SUB),new LinearLayout.LayoutParams(style.dp(16),style.dp(16)));
        style.add(v,when,7);
        String metrics=received(row)+" "+count(row,"received");
        if(!"cancelled".equals(value(row,"status")))metrics+="   ·   Ожидается "+count(row,"missing_count");
        style.add(v,style.text(metrics,13,INK,600),10);
        style.bind(v,null,()->open(v,row));return v;
    }
    private View dateRow(JSONObject row){
        LinearLayout v=style.group();style.pad(v,0,11);v.setMinimumHeight(style.dp(48));
        statusRow(v,style.heading(supplier(row),15),row);
        style.add(v,style.text(received(row)+" "+count(row,"received"),12,SUB,500),4);
        style.bind(v,null,()->open(v,row));return v;
    }
    private void open(View from,JSONObject item){
        if(detail!=null)return;
        source=from;list.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        ScrollView scroll=new ScrollView(host);scroll.setFillViewport(true);scroll.setVerticalScrollBarEnabled(false);
        scroll.setBackgroundColor(PAPER);scroll.setClickable(true);
        LinearLayout body=style.group();style.pad(body,15,12);scroll.addView(body);detail=scroll;
        style.add(body,title(true),0);
        TextView supplier=style.heading(supplier(item),26);style.add(body,supplier,19);
        style.add(body,style.text("Доставка · "+labelDate(value(item,"date")),13,SUB,520),7);
        LinearLayout stat=style.card(15);statusRow(stat,style.text("Статус",13,SUB,540),item);
        style.gap(stat,13);stat.addView(style.divider());style.gap(stat,13);
        LinearLayout cells=style.row();style.weighted(cells,metric(received(item),count(item,"received")));
        if(!"cancelled".equals(value(item,"status")))style.weighted(cells,metric("Ожидается",count(item,"missing_count")));
        style.add(stat,cells,0);style.add(body,stat,14);
        TextView note=style.text("Моя территория · Только просмотр",12,SUB,520);note.setGravity(Gravity.CENTER);style.add(body,note,15);
        root.addView(scroll,new FrameLayout.LayoutParams(-1,-1));
        if(SalesControls.motionEnabled()){
            scroll.setTranslationX(style.dp(58));scroll.setAlpha(.35f);
            scroll.animate().translationX(0).alpha(1).setDuration(235).setInterpolator(SalesControls.motionCurve()).start();
        }
        supplier.sendAccessibilityEvent(android.view.accessibility.AccessibilityEvent.TYPE_VIEW_FOCUSED);
    }
    private LinearLayout metric(String name,int total){
        LinearLayout value=style.group();style.add(value,style.text(name,13,SUB,510),0);
        style.add(value,style.heading(String.valueOf(total),24),4);return value;
    }
    boolean closeDetail(){
        if(settings!=null&&settings.isShowing()){settings.dismiss();return true;}
        if(detail==null)return false;if(closing)return true;
        closing=true;View old=detail;old.animate().cancel();
        Runnable end=()->{root.removeView(old);detail=null;closing=false;
            list.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_AUTO);
            if(source!=null&&source.isAttachedToWindow())source.requestFocus();source=null;};
        if(SalesControls.motionEnabled())old.animate().translationX(style.dp(58)).alpha(0).setDuration(175)
            .setInterpolator(SalesControls.motionCurve()).withEndAction(end).start();else end.run();
        return true;
    }
}

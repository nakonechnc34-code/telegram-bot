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
    private static final String[] FILTERS={"Все статусы","На согласовании","Согласован или передан"};
    private final Activity host;
    private final WorkspaceStyle style;
    private final Runnable back, refresh;
    private final boolean territory;
    private final FrameLayout root;
    private final LinearLayout list, content, segment, caption;
    private final FrameLayout tabs;
    private final View segmentMark;
    private final TextView[] tabViews=new TextView[2];
    private android.animation.ValueAnimator segmentMotion;
    private final ScrollView scroller;
    private View detail, source;
    private Dialog settings;
    private boolean closing, dates, busy, initialized, assigned;
    private int filter, detailScrollY;
    private JSONArray rows;
    private Integer next;
    private String error;
    private Runnable more;

    TerritorialOrders(Activity host,Runnable back,Runnable refresh,boolean territory){
        this.territory=territory;
        this.host=host;this.back=back;this.refresh=refresh;style=new WorkspaceStyle(host);
        root=new FrameLayout(host);root.setBackgroundColor(PAPER);
        list=style.group();style.pad(list,15,12);root.addView(list,new FrameLayout.LayoutParams(-1,-1));
        style.add(list,title(false),0);
        tabs=new FrameLayout(host);style.pad(tabs,3,3);tabs.setBackground(style.shape(0xffe6e9ef,15));
        segment=style.row();segment.setBaselineAligned(false);
        segmentMark=new View(host);segmentMark.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        segmentMark.setBackground(style.shape(WHITE,12));tabs.addView(segmentMark,new FrameLayout.LayoutParams(0,0));
        tabs.addView(segment,new FrameLayout.LayoutParams(-1,-2));style.add(list,tabs,11);
        scroller=new ScrollView(host);scroller.setFillViewport(true);scroller.setVerticalScrollBarEnabled(false);
        for(int i=0;i<2;i++){
            boolean next=i==1;
            TextView select=style.action(next?"Сводные по датам":"Заказы",SUB,android.graphics.Color.TRANSPARENT,()->{
                if(detail!=null||dates==next)return;dates=next;scroller.scrollTo(0,0);repaint(true);
            });
            select.setTextSize(13);tabViews[i]=select;segment.addView(select,new LinearLayout.LayoutParams(0,-2,next?1.7f:1f));
        }
        segment.addOnLayoutChangeListener((v,l,t,r,b,ol,ot,or,ob)->{if(r-l!=or-ol||b-t!=ob-ot)paintTabs(false);});
        caption=style.row();caption.setMinimumHeight(style.dp(44));style.add(list,caption,4);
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
            LinearLayout option=style.row();option.setMinimumHeight(style.dp(50));option.setSelected(filter==i);
            style.weighted(option,style.text(FILTERS[i],15,filter==i?RED:INK,540));
            if(filter==i)option.addView(style.mark(R.drawable.ws_check,RED),new LinearLayout.LayoutParams(style.dp(19),style.dp(19)));
            style.bind(option,FILTERS[i],()->{filter=index;settings.dismiss();scroller.scrollTo(0,0);repaint(true);});
            style.add(options,option,0);
            if(i+1<FILTERS.length)options.addView(style.divider());
        }
        settings=style.sheet("Настройки вида",options);
    }
    private void repaint(boolean animate){
        int y=scroller.getScrollY();
        paintTabs(animate);
        caption.removeAllViews();
        caption.addView(style.mark(R.drawable.ws_store,SUB),new LinearLayout.LayoutParams(style.dp(16),style.dp(16)));
        TextView where=style.text(territory?"Мои рестораны":"Доступные рестораны",13,SUB,700);where.setPadding(style.dp(6),0,0,0);style.weighted(caption,where);
        caption.addView(style.text(filter==2?"Согласован или передан":FILTERS[filter],12,SUB,500));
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
        if(!busy){LinearLayout utility=style.row();utility.setGravity(Gravity.CENTER);
            utility.addView(style.action(error.isEmpty()?"Обновить":"Повторить",SUB,PAPER,R.drawable.ws_refresh,refresh));style.add(content,utility,0);}
        scroller.post(()->scroller.scrollTo(0,y));
        if(animate&&SalesControls.motionEnabled()){content.setTranslationY(style.dp(5));content.setAlpha(.65f);
            content.animate().translationY(0).alpha(1).setInterpolator(SalesControls.motionCurve()).setDuration(155).start();}
        else {content.animate().cancel();content.setTranslationY(0);content.setAlpha(1);}
    }
    private void paintTabs(boolean animate){
        int next=dates?1:0;
        for(int i=0;i<tabViews.length;i++){tabViews[i].setSelected(i==next);tabViews[i].setTextColor(i==next?INK:SUB);}
        View v=tabViews[next];int w=v.getWidth(),x=v.getLeft();
        if(w<=0)return;
        if(segmentMotion!=null)segmentMotion.cancel();
        if(!animate||!SalesControls.motionEnabled()){positionMark(x,w);return;}
        FrameLayout.LayoutParams start=(FrameLayout.LayoutParams)segmentMark.getLayoutParams();
        int oldX=start.leftMargin,oldW=start.width;
        segmentMotion=android.animation.ValueAnimator.ofFloat(0f,1f);
        segmentMotion.setDuration(190);segmentMotion.setInterpolator(SalesControls.motionCurve());
        segmentMotion.addUpdateListener(t->{float f=(float)t.getAnimatedValue();
            positionMark(Math.round(oldX+(x-oldX)*f),Math.round(oldW+(w-oldW)*f));
        });
        segmentMotion.start();
    }
    private void positionMark(int x,int width){
        FrameLayout.LayoutParams p=(FrameLayout.LayoutParams)segmentMark.getLayoutParams();
        int height=segment.getHeight();
        if(p.leftMargin!=x||p.width!=width||p.height!=height){
            p.leftMargin=x;p.width=width;p.height=height;segmentMark.setLayoutParams(p);
        }
    }
    private boolean include(JSONObject row){
        String status=value(row,"status");
        if(filter==1)return "submitted".equals(status);
        if(filter==2)return "approved".equals(status)||"sent".equals(status)||"shared".equals(status);
        return true;
    }
    private String labelDate(String date){try{return LocalDate.parse(date).format(DATE);}catch(RuntimeException invalid){return "Дата не указана";}}
    private String supplier(JSONObject item){String s=value(item,"name");return s.isEmpty()?"Поставщик не указан":s;}
    private String status(JSONObject row){
        switch(value(row,"status")){
            case "submitted":return "На согласовании";
            case "approved":return "Согласован";
            case "sent":case "shared":return "У поставщика";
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
        LinearLayout v=style.card(14);v.setMinimumHeight(style.dp(114));
        statusRow(v,style.heading(supplier(row),17),row);
        LinearLayout when=style.row();style.weighted(when,style.text("Доставка · "+labelDate(value(row,"date")),12,SUB,520));
        when.addView(style.mark(R.drawable.ws_right,SUB),new LinearLayout.LayoutParams(style.dp(16),style.dp(16)));
        style.add(v,when,7);
        style.gap(v,9);v.addView(style.divider());
        LinearLayout metrics=style.row();String n=received(row)+" "+count(row,"received");
        style.weighted(metrics,style.text(n,12,INK,700));
        if(!"cancelled".equals(value(row,"status"))){
            int missing=count(row,"missing_count");
            metrics.addView(style.text(missing>0?"Ожидается "+missing:"Ожидаемых нет",12,SUB,550));
        }
        style.add(v,metrics,9);
        style.bind(v,null,()->open(v,row));return v;
    }
    private View dateRow(JSONObject row){
        LinearLayout v=style.group();style.pad(v,0,11);v.setMinimumHeight(style.dp(48));
        statusRow(v,style.heading(supplier(row),15),row);
        LinearLayout rowDetails=style.row();style.weighted(rowDetails,style.text(received(row)+" "+count(row,"received"),12,SUB,500));
        rowDetails.addView(style.mark(R.drawable.ws_right,SUB),new LinearLayout.LayoutParams(style.dp(16),style.dp(16)));
        style.add(v,rowDetails,4);
        style.bind(v,null,()->open(v,row));return v;
    }
    private void open(View from,JSONObject item){
        if(detail!=null)return;
        source=from;detailScrollY=scroller.getScrollY();list.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        list.setDescendantFocusability(android.view.ViewGroup.FOCUS_BLOCK_DESCENDANTS);
        ScrollView scroll=new ScrollView(host);scroll.setFillViewport(true);scroll.setVerticalScrollBarEnabled(false);
        scroll.setBackgroundColor(PAPER);scroll.setClickable(true);
        LinearLayout body=style.group();style.pad(body,15,12);scroll.addView(body);detail=scroll;
        style.add(body,title(true),0);
        TextView supplier=style.heading(supplier(item),26);style.add(body,supplier,19);
        style.add(body,style.text("Доставка · "+labelDate(value(item,"date")),13,SUB,520),7);
        LinearLayout stat=style.card(15);stat.setMinimumHeight(style.dp(146));statusRow(stat,style.text("Статус",13,SUB,540),item);
        style.gap(stat,13);stat.addView(style.divider());style.gap(stat,13);
        LinearLayout cells=style.row();style.weighted(cells,metric(received(item),count(item,"received")));
        if(!"cancelled".equals(value(item,"status"))){
            View separator=new View(host);separator.setBackgroundColor(LINE);
            LinearLayout.LayoutParams gutter=new LinearLayout.LayoutParams(style.dp(1),style.dp(41));
            gutter.rightMargin=style.dp(17);cells.addView(separator,gutter);
            style.weighted(cells,metric("Ожидается",count(item,"missing_count")));
        }
        style.add(stat,cells,0);style.add(body,stat,14);
        TextView note=style.text(territory?"Моя территория · Только просмотр":"Только просмотр",12,SUB,520);note.setGravity(Gravity.CENTER);style.add(body,note,15);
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
            list.setDescendantFocusability(android.view.ViewGroup.FOCUS_AFTER_DESCENDANTS);
            if(source!=null&&source.isAttachedToWindow())source.requestFocus();source=null;
            scroller.scrollTo(0,detailScrollY);};
        if(SalesControls.motionEnabled())old.animate().translationX(style.dp(58)).alpha(0).setDuration(175)
            .setInterpolator(SalesControls.motionCurve()).withEndAction(end).start();else end.run();
        return true;
    }
}

package ru.wokker.nativepilot;

import android.content.Context;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.*;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import org.json.JSONArray;
import org.json.JSONObject;

/** Native portal presentation. A placeholder tile is never a route or an authorization decision. */
final class WokkerHome {
    static final int PAPER=0xfff8f6f8, WHITE=Color.WHITE, INK=0xff211e26, MUTED=0xff5d5666;
    private static final int LINE=0xffe9e1ea, RED=0xff8c2943, PINK=0xfff3e5eb;
    private final Context ui;
    private final SalesControls controls;

    WokkerHome(Context ui){
        this.ui=ui;
        controls=new SalesControls(ui);
    }

    static boolean has(JSONObject permit,String capability){return permit!=null&&Boolean.TRUE.equals(permit.opt(capability));}

    private static boolean includes(JSONObject permit,String field,String key){
        JSONArray keys=permit==null?null:permit.optJSONArray(field);
        if(keys!=null)for(int i=0;i<keys.length();i++)if(key.equals(keys.opt(i)))return true;
        return false;
    }

    private int dp(float v){return Math.round(v*ui.getResources().getDisplayMetrics().density);}
    private LinearLayout group(){LinearLayout box=new LinearLayout(ui);box.setOrientation(LinearLayout.VERTICAL);return box;}
    private LinearLayout row(){LinearLayout box=new LinearLayout(ui);box.setGravity(Gravity.CENTER_VERTICAL);return box;}
    private void add(LinearLayout parent,View child,int top){
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(top);parent.addView(child,lp);
    }
    private TextView text(String copy,float size,int ink,int weight){
        TextView t=new TextView(ui);t.setText(copy);t.setTextSize(size);t.setTextColor(ink);
        t.setTypeface(SalesControls.weight(weight));return t;
    }
    private TextView heading(String copy,float size){
        TextView t=text(copy,size,INK,760);if(android.os.Build.VERSION.SDK_INT>=28)t.setAccessibilityHeading(true);return t;
    }
    private GradientDrawable shape(int color,int edge,int border,int radius){
        GradientDrawable draw=color==edge?new GradientDrawable():new GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM,new int[]{color,edge});
        if(color==edge)draw.setColor(color);
        if(border!=0)draw.setStroke(dp(1),border);
        draw.setCornerRadius(dp(radius));return draw;
    }
    private TextView action(String label,Runnable click){
        return controls.action(label,14,RED,0xfffcf6f8,0xffe9d8e0,12,click);
    }
    private ImageView mark(int resource,int tone){
        ImageView icon=new ImageView(ui);icon.setImageResource(resource);
        if(tone!=0)icon.setColorFilter(tone);
        icon.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);return icon;
    }
    private View glyph(int resource,int tone,int fill,int size){
        FrameLayout square=new FrameLayout(ui);
        square.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        square.setBackground(shape(fill,fill,0,11));
        square.addView(mark(resource,tone),new FrameLayout.LayoutParams(dp(size*.55f),dp(size*.55f),Gravity.CENTER));
        square.setLayoutParams(new LinearLayout.LayoutParams(dp(size),dp(size)));return square;
    }
    private LinearLayout card(){
        LinearLayout card=group();card.setPadding(dp(13),dp(11),dp(13),dp(12));
        card.setBackground(shape(WHITE,WHITE,LINE,16));return card;
    }
    private void click(View view,String label,Runnable run){
        view.setContentDescription(label);view.setFocusable(true);
        view.setOnClickListener(v->run.run());SalesControls.press(view);
        view.setAccessibilityDelegate(new View.AccessibilityDelegate(){
            @Override public void onInitializeAccessibilityNodeInfo(View host,AccessibilityNodeInfo info){
                super.onInitializeAccessibilityNodeInfo(host,info);info.setClassName("android.widget.Button");
            }
        });
    }
    private void header(LinearLayout host,boolean corporateCaption){
        LinearLayout top=row();
        top.addView(mark(R.drawable.wokker_login_mark,0),new LinearLayout.LayoutParams(dp(37),dp(37)));
        LinearLayout name=group();name.setPadding(dp(9),0,0,0);
        add(name,text("Wokker",26,INK,810),0);
        if(corporateCaption)add(name,text("Корпоративная система сети ресторанов",12,MUTED,510),0);
        top.addView(name,new LinearLayout.LayoutParams(0,-2,1));
        add(host,top,0);
        View divider=new View(ui);divider.setBackgroundColor(LINE);
        LinearLayout.LayoutParams rule=new LinearLayout.LayoutParams(-1,dp(1));rule.topMargin=dp(12);host.addView(divider,rule);
    }

    private static final class Tile {
        final String key,label; final int icon,ink,iconFill;
        Tile(String key,String label,int icon,int ink,int iconFill){
            this.key=key;this.label=label;this.icon=icon;this.ink=ink;this.iconFill=iconFill;
        }
    }

    private static final Tile[] TILES={
        new Tile("sales","Sales",R.drawable.sales_dock_overview,RED,0xfff2dbe5),
        new Tile("orders","Заказы",R.drawable.home_orders,0xff405980,0xffe4e9f6),
        new Tile("control","Wokker Control",R.drawable.home_control,0xff654b77,0xffefe7f3),
        new Tile("schedule","Расписание",R.drawable.sales_dock_plans,0xff425885,0xffe8edf8),
        new Tile("standards","Библиотека стандартов",R.drawable.home_standards,0xff765427,0xfff6eee1),
        new Tile("team","Моя команда",R.drawable.home_team,0xff335b4a,0xffe8f0ec),
        new Tile("time","Табель",R.drawable.sales_dock_plans,0xff526282,0xffeef1f7),
        new Tile("academy","Академия",R.drawable.home_standards,0xff526282,0xffeef1f7),
    };

    private View tile(Tile item,Runnable opening){
        LinearLayout box=group();
        box.setPadding(dp(11),dp(10),dp(11),dp(11));
        boolean available=opening!=null;
        TextView title=text(item.label,14,available?INK:0xff595562,730);
        title.setIncludeFontPadding(false);title.setMaxLines(2);title.setEllipsize(android.text.TextUtils.TruncateAt.END);
        TextView notice=text("Скоро в приложении",10,MUTED,560);
        notice.setIncludeFontPadding(false);notice.setHeight(notice.getLineHeight());
        SalesControls.fitSingleLine(notice,10);
        // All rows reserve two title lines at the current system font scale.
        box.setMinimumHeight(dp(60)+2*title.getLineHeight()+notice.getLineHeight());
        box.setBackground(available?shape(WHITE,0xfffcfbfd,LINE,16):shape(0xfff0eef2,0xfff0eef2,0xffdedbe1,16));
        box.setElevation(available?dp(2):0);
        box.addView(glyph(item.icon,available?item.ink:0xff625d6b,available?item.iconFill:0xffe2dfe6,32));
        add(box,title,6);
        if(opening==null)add(box,notice,1);
        if(opening!=null)click(box,item.label,opening);
        return box;
    }

    private void grid(LinearLayout host,List<Tile> items,Runnable sales,Runnable orders){
        for(int i=0;i<items.size();i+=2){
            LinearLayout lane=row();lane.setBaselineAligned(false);
            for(int j=0;j<2;j++){
                final int k=i+j;
                View cell=k<items.size()?tile(items.get(k),"sales".equals(items.get(k).key)?sales:"orders".equals(items.get(k).key)?orders:null):new Space(ui);
                LinearLayout.LayoutParams width=new LinearLayout.LayoutParams(0,-1,1);
                if(j>0)width.leftMargin=dp(10);
                lane.addView(cell,width);
            }
            add(host,lane,i==0?8:9);
        }
    }

    void main(LinearLayout body,JSONObject permit,boolean sales,JSONObject news,Runnable openSales,Runnable openOrders){
        header(body,true);
        add(body,heading("Разделы",13),13);
        ArrayList<Tile> visible=new ArrayList<>();
        for(Tile item:TILES)if(("sales".equals(item.key)?sales:includes(permit,"tiles",item.key))
                ||includes(permit,"preview_tiles",item.key))visible.add(item);
        if(visible.isEmpty())add(body,text("Для этой учётной записи нет подключённых разделов.",13,MUTED,530),8);
        else grid(body,visible,sales?openSales:null,openOrders);
        String title=value(news,"title");
        if(has(permit,"news")&&!title.isEmpty()){
            add(body,heading("Новости Wokker",13),15);
            LinearLayout tile=row();tile.setPadding(dp(10),dp(9),dp(10),dp(9));
            tile.setBackground(shape(0xfff0eef2,0xfff0eef2,0xffdedbe1,15));
            tile.addView(glyph(R.drawable.home_news,0xff625d6b,0xffe2dfe6,33));
            LinearLayout story=group();story.setPadding(dp(10),0,0,0);
            add(story,text(title,13,0xff595562,690),0);
            try{
                String date=java.time.OffsetDateTime.parse(value(news,"published_at"))
                    .atZoneSameInstant(PilotFilters.MSK).format(java.time.format.DateTimeFormatter.ofPattern("d MMMM",new Locale("ru")));
                add(story,text(date,11,MUTED,510),2);
            }catch(java.time.format.DateTimeParseException invalid){}
            tile.addView(story,new LinearLayout.LayoutParams(0,-2,1));add(body,tile,7);
        }
    }

    void locked(LinearLayout body){
        header(body,false);add(body,heading("Разделы",22),14);
        ProgressBar loading=new ProgressBar(ui);loading.setContentDescription("Проверяем доступ");
        add(body,loading,10);
    }

    void directory(LinearLayout body,JSONArray restaurants,boolean loading,boolean failed,Runnable retry){
        header(body,false);add(body,heading("Рестораны",24),13);
        if(loading){add(body,text("Загружаем рестораны…",13,MUTED,520),8);return;}
        if(failed){
            add(body,text("Не удалось загрузить рестораны.",13,MUTED,530),8);add(body,action("Повторить",retry),8);return;
        }
        if(restaurants==null||restaurants.length()==0){
            add(body,text("Нет доступных ресторанов.",13,MUTED,530),8);return;
        }
        for(int i=0;i<restaurants.length();i++){
            JSONObject item=restaurants.optJSONObject(i);
            String name=value(item,"name");if(name.isEmpty())continue;
            LinearLayout box=card();add(box,text(name,15,INK,740),0);
            for(String key:new String[]{"address","hours","phone"}){
                String field=value(item,key);if(!field.isEmpty())add(box,text(field,13,MUTED,510),3);
            }
            add(body,box,8);
        }
    }

    void profile(LinearLayout body,String name,JSONObject permit,Runnable logout){
        header(body,false);add(body,heading("Профиль",25),13);
        LinearLayout details=card();
        add(details,text(name==null||name.isEmpty()?"Сотрудник":name,16,INK,740),0);
        String position=value(permit,"position");
        if(!position.isEmpty())add(details,text(position,13,MUTED,510),4);
        add(body,details,8);add(body,action("Выйти из Wokker",logout),12);
    }

    private String value(JSONObject obj,String key){
        Object raw=obj==null?null:obj.opt(key);
        return raw instanceof String?((String)raw).trim():"";
    }
}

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
    static final int PAPER=0xfff3f4f7, WHITE=Color.WHITE, INK=0xff191b28, MUTED=0xff505869;
    private static final int LINE=0xffe3e6ee, RED=0xffb30f31, PINK=0xffffe8ed;
    private final Context ui;
    private final SalesControls controls;

    WokkerHome(Context ui){
        this.ui=ui;
        controls=new SalesControls(ui);
    }

    static boolean has(JSONObject permit,String capability){return permit!=null&&Boolean.TRUE.equals(permit.opt(capability));}

    static boolean includes(JSONObject permit,String field,String key){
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
        if(corporateCaption)top.setId(R.id.vitrine_home_brand);
        top.addView(mark(R.drawable.wokker_login_mark,0),new LinearLayout.LayoutParams(dp(37),dp(37)));
        LinearLayout name=group();name.setPadding(dp(9),0,0,0);
        add(name,text("Wokker",26,INK,810),0);
        if(corporateCaption)add(name,text("Корпоративная система сети ресторанов",12,MUTED,510),0);
        top.addView(name,new LinearLayout.LayoutParams(0,-2,1));
        add(host,top,0);
    }

    private static final class Tile {
        final String key,label; final int icon,ink,iconFill;
        Tile(String key,String label,int icon,int ink,int iconFill){
            this.key=key;this.label=label;this.icon=icon;this.ink=ink;this.iconFill=iconFill;
        }
    }

    private static final Tile[] TILES={
        new Tile("sales","Sales",R.drawable.sales_dock_overview,RED,0xffffe8ed),
        new Tile("orders","Заказы",R.drawable.home_orders,0xff1a52b8,0xffe9f0ff),
        new Tile("control","Wokker Control",R.drawable.home_control,0xff087c61,0xffddf2eb),
        new Tile("medbooks","Медкнижки",R.drawable.home_medbooks,RED,0xffffe8ed),
        new Tile("schedule","Расписание",R.drawable.home_schedule,0xff425885,0xffe8edf8),
        new Tile("team_schedule","Wokker Расписание",R.drawable.home_schedule,0xff87500a,0xfffff1d9),
        new Tile("team","Моя команда",R.drawable.home_team,0xff6345a7,0xffece6fa),
        new Tile("time","Табель",R.drawable.sales_dock_plans,0xff526282,0xffeef1f7),
        new Tile("academy","Академия",R.drawable.home_standards,0xff526282,0xffeef1f7),
        new Tile("standards","Библиотека стандартов",R.drawable.home_standards,0xff765427,0xfff6eee1),
    };

    private View active(Tile item,Runnable action,boolean ownerOrders,boolean homeOverview,
                        JSONObject overview,boolean loading,boolean failed,boolean stale){
        LinearLayout box=group();
        String key=item.key;
        boolean primary="sales".equals(key), paired=pairedSection(key);
        box.setPadding(dp(paired?12:15),dp(12),dp(paired?12:15),dp(12));
        box.setBackground(shape(WHITE,WHITE,0,21));box.setElevation(dp(1));
        boolean narrowPair=paired&&(ui.getResources().getConfiguration().screenWidthDp<350
                ||ui.getResources().getConfiguration().fontScale>1.25f);
        LinearLayout head=narrowPair?group():row();
        head.addView(glyph(item.icon,item.ink,item.iconFill,paired?32:36));
        TextView title=text("control".equals(key)?"Control":item.label,primary?18:16,INK,760);
        title.setPadding(narrowPair?0:dp(paired?7:9),0,0,0);title.setIncludeFontPadding(false);
        if(narrowPair)add(head,title,5);
        else head.addView(title,new LinearLayout.LayoutParams(0,-2,1));
        add(box,head,0);
        // No made-up amounts, counts, staff or charts. Only the module can request its report.
        String hint;
        switch(item.key){
            case "sales": hint="Сводка · План · Рейтинг"; break;
            case "orders": hint=ownerOrders?"Сводка заказов":"Мои заказы и новая заявка"; break;
            case "control": hint=narrowPair?"Журнал смены":"Журнал смены · Итоги проверок"; break;
            case "schedule": hint="Мои смены на неделю"; break;
            case "team_schedule": hint="Смены сотрудников"; break;
            case "team": hint="Сотрудники и рестораны"; break;
            case "medbooks": hint="Сроки и статусы"; break;
            default: hint=null;
        }
        if(primary&&homeOverview)new HomeSales(ui).draw(box,head,overview,loading,failed,stale);
        else if(hint!=null)add(box,text(hint,paired?13:14,"orders".equals(key)?item.ink:MUTED,paired?640:530),8);
        click(box,item.label,action);return box;
    }
    private boolean pairedSection(String key){
        return "orders".equals(key)||"control".equals(key)||"medbooks".equals(key)
                ||"schedule".equals(key)||"team_schedule".equals(key);
    }

    private void placePaired(LinearLayout host,List<View> tiles){
        if(tiles.isEmpty())return;
        if(tiles.size()==1){add(host,tiles.get(0),9);tiles.clear();return;}
        LinearLayout pair=row();pair.setBaselineAligned(false);
        pair.addView(tiles.get(0),new LinearLayout.LayoutParams(0,-1,1));
        LinearLayout.LayoutParams other=new LinearLayout.LayoutParams(0,-1,1);other.leftMargin=dp(9);
        pair.addView(tiles.get(1),other);add(host,pair,9);tiles.clear();
    }

    private View preview(Tile item){
        LinearLayout cell=row();cell.setPadding(dp(11),dp(10),dp(9),dp(10));
        cell.setBackground(shape(0xffe7e9ef,0xffe7e9ef,0,14));cell.setMinimumHeight(dp(46));
        cell.addView(mark(item.icon,MUTED),new LinearLayout.LayoutParams(dp(19),dp(19)));
        TextView name=text(item.label,13,MUTED,630);name.setPadding(dp(7),0,0,0);
        cell.addView(name,new LinearLayout.LayoutParams(0,-2,1));
        cell.setEnabled(false);cell.setFocusable(false);cell.setClickable(false);
        return cell;
    }

    private void previews(LinearLayout host,List<Tile> items){
        if(items.isEmpty())return;
        add(host,heading("Скоро",14),15);
        boolean single=ui.getResources().getConfiguration().screenWidthDp<350
                ||ui.getResources().getConfiguration().fontScale>1.18f;
        for(int i=0;i<items.size();){
            LinearLayout lane=row();lane.setBaselineAligned(false);
            lane.addView(preview(items.get(i++)),new LinearLayout.LayoutParams(0,-1,1));
            if(!single&&i<items.size()&&!"standards".equals(items.get(i).key)){
                LinearLayout.LayoutParams width=new LinearLayout.LayoutParams(0,-1,1);
                width.leftMargin=dp(9);lane.addView(preview(items.get(i++)),width);
            }
            add(host,lane,8);
        }
    }

    void main(LinearLayout body,JSONObject permit,boolean sales,JSONObject news,JSONObject overview,
              boolean loading,boolean failed,boolean stale,Runnable openSales,Runnable openOrders,
              Runnable openMedbooks,Runnable openTeam,Runnable openControl,Runnable openWeek,Runnable openTeamSchedule,boolean ownerOrders){
        header(body,true);
        add(body,heading("Разделы",14),14);
        if(permit==null)add(body,text("Сервер пока не передал полный список разделов.",13,MUTED,540),6);
        ArrayList<Tile> pending=new ArrayList<>();
        ArrayList<View> paired=new ArrayList<>(2);
        boolean opened=false;
        for(Tile item:TILES){
            if("team_schedule".equals(item.key)&&openTeamSchedule==null)continue;
            boolean granted="medbooks".equals(item.key)?openMedbooks!=null:"sales".equals(item.key)?sales:includes(permit,"tiles",item.key);
            if(!granted&&!includes(permit,"preview_tiles",item.key))continue;
            Runnable action=!granted?null:"sales".equals(item.key)?openSales:"orders".equals(item.key)?openOrders:"medbooks".equals(item.key)?openMedbooks:
                "schedule".equals(item.key)?openWeek:"team_schedule".equals(item.key)?openTeamSchedule:"team".equals(item.key)?openTeam:"control".equals(item.key)?openControl:null;
            if(action==null){pending.add(item);continue;}
            View tile=active(item,action,ownerOrders,permit!=null,overview,loading,failed,stale);
            if("team_schedule".equals(item.key))tile.setTag("wokker_team_schedule_tile");
            if(pairedSection(item.key)){
                paired.add(tile);
                if(paired.size()==2)placePaired(body,paired);
            }
            else {placePaired(body,paired);add(body,tile,9);}
            opened=true;
        }
        placePaired(body,paired);
        if(!opened&&pending.isEmpty())add(body,text("Для этой учётной записи нет подключённых разделов.",13,MUTED,530),8);
        previews(body,pending);
        String title=value(news,"title");
        if(has(permit,"news")&&!title.isEmpty()){
            add(body,heading("Новости Wokker",13),15);
            LinearLayout tile=row();tile.setPadding(dp(10),dp(9),dp(10),dp(9));
            tile.setBackground(shape(WHITE,WHITE,0,16));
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
        TextView loading=text("Проверяем доступ",14,MUTED,560);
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

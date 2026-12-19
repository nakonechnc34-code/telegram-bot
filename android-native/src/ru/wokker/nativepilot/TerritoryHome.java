package ru.wokker.nativepilot;

import android.content.Context;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import org.json.JSONObject;
import static ru.wokker.nativepilot.WorkspaceStyle.*;

final class TerritoryHome {
    private final Context host;
    private final WorkspaceStyle style;
    TerritoryHome(Context host){this.host=host;style=new WorkspaceStyle(host);}
    void draw(LinearLayout body,JSONObject permit,JSONObject news,JSONObject overview,
              boolean loading,boolean failed,boolean stale,Runnable sales,Runnable orders,
              Runnable medbooks,Runnable team,Runnable control,Runnable week,boolean ownerOrders,Runnable update){
        LinearLayout brand=style.row();
        brand.addView(style.mark(R.drawable.wokker_login_mark,0),new LinearLayout.LayoutParams(style.dp(38),style.dp(38)));
        LinearLayout lockup=style.group();lockup.setPadding(style.dp(8),0,0,0);
        style.add(lockup,style.heading("Wokker",26),0);
        style.add(lockup,style.text("Корпоративная система сети ресторанов",12,SUB,520),3);
        style.weighted(brand,lockup);brand.setMinimumHeight(style.dp(46));style.add(body,brand,1);
        if(update!=null)style.add(body,line(R.drawable.ws_download,"Доступно обновление Wokker",
            "Проверить и скачать",RED,PINK,update),10);
        if(permit==null)style.add(body,style.text("Сервер пока не передал полный список разделов.",13,SUB,540),8);
        if(sales!=null){
            LinearLayout card=style.card(15);LinearLayout header=style.row();
            header.addView(style.glyph(R.drawable.sales_dock_overview,RED,PINK,34,19));
            TextView title=style.heading("Sales",17);title.setPadding(style.dp(9),0,style.dp(5),0);
            style.weighted(header,title);style.add(card,header,0);
            new HomeSales(host,style).draw(card,header,overview,loading,failed,stale);
            style.bind(card,"Sales",sales);style.add(body,card,17);
        }
        pair(body,orders==null?null:tile(R.drawable.home_orders,"Заказы",ownerOrders?"Сводка заказов":"Мои заказы и новая заявка",BLUE,SKY,orders),
            control==null?null:tile(R.drawable.home_control,"Control","Итоги проверок",GREEN,MINT,control));
        if(team!=null)style.add(body,line(R.drawable.home_team,"Моя команда","Сотрудники и рестораны",PURPLE,LAV,team),10);
        if(medbooks!=null)style.add(body,line(R.drawable.home_medbooks,"Медкнижки","Сроки и статусы",RED,PINK,medbooks),10);
        if(week!=null)style.add(body,line(R.drawable.sales_dock_plans,"Расписание","Мои смены на неделю",BLUE,SKY,week),10);
        boolean schedule=week==null&&present(permit,"schedule"),time=present(permit,"time"),academy=present(permit,"academy"),
            standards=present(permit,"standards"),salesPreview=sales==null&&present(permit,"sales"),
            orderPreview=orders==null&&present(permit,"orders"),controlPreview=control==null&&present(permit,"control"),
            teamPreview=team==null&&present(permit,"team");
        boolean pending=schedule||time||academy||standards||salesPreview||orderPreview||controlPreview||teamPreview;
        if(!pending&&sales==null&&orders==null&&control==null&&team==null&&medbooks==null&&week==null&&permit!=null){
            style.add(body,style.text("Для этой учётной записи нет подключённых разделов.",13,SUB,530),14);
        }
        if(pending){
            style.add(body,style.heading("Скоро",15),18);
            if(salesPreview)style.add(body,placeholder("Sales",R.drawable.sales_dock_overview),8);
            pair(body,orderPreview?placeholder("Заказы",R.drawable.home_orders):null,
                controlPreview?placeholder("Wokker Control",R.drawable.home_control):null);
            if(teamPreview)style.add(body,placeholder("Моя команда",R.drawable.home_team),8);
            pair(body,schedule?placeholder("Расписание",R.drawable.sales_dock_plans):null,
                time?placeholder("Табель",R.drawable.ws_clock):null);
            if(academy)style.add(body,placeholder("Академия",R.drawable.home_standards),8);
            if(standards)style.add(body,placeholder("Библиотека стандартов",R.drawable.home_standards),8);
        }
        String title=value(news,"title");
        if(WokkerHome.has(permit,"news")&&!title.isEmpty()){
            style.add(body,style.heading("Новости Wokker",15),17);
            LinearLayout card=style.card(12);style.add(card,style.text(title,14,INK,600),0);style.add(body,card,8);
        }
    }
    private boolean present(JSONObject p,String key){
        return WokkerHome.includes(p,"tiles",key)||WokkerHome.includes(p,"preview_tiles",key);
    }
    private void pair(LinearLayout body,View first,View second){
        if(first==null&&second==null)return;
        if(first==null||second==null){style.add(body,first==null?second:first,10);return;}
        LinearLayout row=style.row();row.setBaselineAligned(false);
        row.addView(first,new LinearLayout.LayoutParams(0,-1,1));
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-1,1);p.leftMargin=style.dp(10);row.addView(second,p);
        style.add(body,row,10);
    }
    private View tile(int icon,String title,String desc,int color,int fill,Runnable action){
        LinearLayout box=style.card(13);box.setMinimumHeight(style.dp(113));LinearLayout head=style.row();
        head.addView(style.glyph(icon,color,fill,34,19));
        View spacer=new View(host);head.addView(spacer,new LinearLayout.LayoutParams(0,0,1));
        head.addView(style.mark(R.drawable.ws_right,SUB),new LinearLayout.LayoutParams(style.dp(17),style.dp(17)));
        style.add(box,head,0);style.add(box,style.heading(title,17),9);style.add(box,style.text(desc,12,SUB,550),4);
        style.bind(box,"Control".equals(title)?"Wokker Control":title,action);return box;
    }
    private View line(int icon,String title,String desc,int color,int fill,Runnable action){
        LinearLayout box=style.card(13);box.setMinimumHeight(style.dp(70));LinearLayout row=style.row();row.addView(style.glyph(icon,color,fill,34,19));
        LinearLayout copy=style.group();copy.setPadding(style.dp(10),0,style.dp(9),0);
        style.add(copy,style.heading(title,16),0);style.add(copy,style.text(desc,12,SUB,520),5);
        style.weighted(row,copy);row.addView(style.mark(R.drawable.ws_right,SUB),new LinearLayout.LayoutParams(style.dp(17),style.dp(17)));
        style.add(box,row,0);style.bind(box,title,action);return box;
    }
    private View placeholder(String title,int res){
        LinearLayout row=style.row();style.pad(row,11,12);row.setMinimumHeight(style.dp(46));
        row.setBackground(style.shape(0xffe8ebf0,14));row.addView(style.mark(res,SUB),
            new LinearLayout.LayoutParams(style.dp(17),style.dp(17)));
        TextView label=style.text(title,13,SUB,680);label.setPadding(style.dp(9),0,0,0);style.weighted(row,label);
        row.setEnabled(false);row.setClickable(false);return row;
    }
}

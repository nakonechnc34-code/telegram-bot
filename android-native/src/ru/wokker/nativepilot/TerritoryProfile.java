package ru.wokker.nativepilot;

import android.content.pm.PackageManager;
import android.view.Gravity;
import android.widget.*;
import java.util.Locale;
import java.util.function.BooleanSupplier;
import static ru.wokker.nativepilot.WorkspaceStyle.*;

final class TerritoryProfile {
    private final MainActivity host;
    private final WorkspaceStyle style;
    TerritoryProfile(MainActivity host){this.host=host;style=new WorkspaceStyle(host);}
    void draw(LinearLayout body,String name,String position,boolean territory,Runnable directory,Runnable team,Runnable logout,
              String token,BooleanSupplier visible){
        style.add(body,style.heading("Профиль",26),9);
        LinearLayout identity=style.card(15);LinearLayout row=style.row();
        row.addView(initials(name,50,RED,PINK));
        LinearLayout user=style.group();user.setPadding(style.dp(11),0,0,0);
        style.add(user,style.heading(name==null||name.isEmpty()?"Сотрудник":name,17),0);
        if(!position.isEmpty())style.add(user,style.text(position,12,SUB,520),5);
        style.weighted(row,user);style.add(identity,row,0);style.add(body,identity,15);
        if(directory!=null||team!=null){
            style.add(body,style.heading(territory?"Моя территория":"Моя работа",15),18);LinearLayout links=style.card(0);style.pad(links,14,0);
            if(directory!=null)link(links,R.drawable.ws_store,"Рестораны",directory);
            if(team!=null){if(directory!=null)links.addView(style.divider());link(links,R.drawable.home_team,"Моя команда",team);}
            style.add(body,links,10);
        }
        style.add(body,style.heading("Приложение",15),18);
        LinearLayout release=style.card(15);renderUpdate(release,token,visible,null,null);
        style.add(body,release,10);
        LinearLayout leave=style.row();leave.setGravity(Gravity.CENTER);
        leave.addView(style.action("Выйти из Wokker",SUB,PAPER,R.drawable.ws_exit,logout));style.add(body,leave,15);
    }
    private TextView initials(String name,int size,int tint,int fill){
        StringBuilder initials=new StringBuilder();if(name!=null)for(String w:name.trim().split("\\s+")){
            if(w.isEmpty())continue;initials.appendCodePoint(w.codePointAt(0));if(initials.codePointCount(0,initials.length())==2)break;
        }
        TextView v=style.text(initials.toString().toUpperCase(Locale.ROOT),16,tint,730);
        v.setLayoutParams(new LinearLayout.LayoutParams(style.dp(size),style.dp(size)));
        v.setBackground(style.shape(fill,size));v.setGravity(Gravity.CENTER);v.setImportantForAccessibility(android.view.View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        return v;
    }
    private String installedVersion(){
        try{
            String v=host.getPackageManager().getPackageInfo(host.getPackageName(),0).versionName;
            return v==null?"Установленная версия":"Версия "+v;
        }catch(PackageManager.NameNotFoundException absent){return "Установленная версия";}
    }
    private void renderUpdate(LinearLayout release,String token,BooleanSupplier visible,Integer code,Runnable offer){
        release.removeAllViews();LinearLayout row=style.row();
        row.addView(style.glyph(code==null?R.drawable.wokker_login_mark:R.drawable.ws_download,code==null?0:RED,code==null?PAPER:PINK,40,25));
        LinearLayout label=style.group();label.setPadding(style.dp(10),0,0,0);
        style.add(label,style.heading(code==null?"Wokker":"Доступно обновление",16),0);
        style.add(label,style.text(code==null?installedVersion():installedVersion()+" · новая сборка "+code,12,SUB,530),5);
        style.weighted(row,label);style.add(release,row,0);
        if(DirectUpdate.origin(host).isEmpty())return;
        style.gap(release,13);release.addView(style.divider());style.gap(release,4);
        BooleanSupplier current=()->release.isAttachedToWindow()&&visible.getAsBoolean();
        link(release,R.drawable.ws_refresh,"Проверить обновления",()->{
            // A retry invalidates the displayed offer before fetching fresh metadata.
            if(offer!=null)renderUpdate(release,token,visible,null,null);
            DirectUpdate.check(host,token,current,
                (newCode,transfer)->renderUpdate(release,token,visible,newCode,transfer));
        });
        if(offer!=null){
            LinearLayout next=style.row();style.weighted(next,style.text("Установка после подтверждения",12,SUB,520));
            next.addView(style.action("Обновить",WHITE,RED,R.drawable.ws_download,offer));style.add(release,next,7);
            if(SalesControls.motionEnabled()){release.setAlpha(.7f);release.animate().alpha(1).setDuration(150).start();}
        }
    }
    private void link(LinearLayout parent,int icon,String label,Runnable run){
        LinearLayout row=style.row();row.setMinimumHeight(style.dp(48));
        row.addView(style.mark(icon,SUB),new LinearLayout.LayoutParams(style.dp(19),style.dp(19)));
        TextView t=style.text(label,14,icon==R.drawable.ws_refresh?RED:INK,700);t.setPadding(style.dp(10),0,0,0);style.weighted(row,t);
        row.addView(style.mark(R.drawable.ws_right,SUB),new LinearLayout.LayoutParams(style.dp(16),style.dp(16)));
        style.bind(row,label,run);style.add(parent,row,0);
    }
}

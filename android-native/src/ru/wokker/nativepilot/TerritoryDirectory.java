package ru.wokker.nativepilot;

import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.net.Uri;
import android.app.Dialog;
import android.widget.*;
import android.view.Gravity;
import android.text.TextWatcher;
import android.text.Editable;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.ArrayList;
import java.util.Locale;
import static ru.wokker.nativepilot.WorkspaceStyle.*;

final class TerritoryDirectory {
    private final MainActivity host;
    private final WorkspaceStyle style;
    TerritoryDirectory(MainActivity host){this.host=host;style=new WorkspaceStyle(host);}
    void draw(LinearLayout body,JSONArray restaurants,boolean loading,boolean failed,Runnable retry){
        style.add(body,style.heading("Рестораны",26),3);
        if(loading){style.add(body,style.text("Загружаем рестораны…",14,SUB,550),9);return;}
        if(failed){
            style.add(body,style.text("Не удалось загрузить рестораны.",14,SUB,550),9);
            style.add(body,style.action("Повторить",RED,PINK,retry),10);return;
        }
        ArrayList<JSONObject> valid=new ArrayList<>();
        if(restaurants!=null)for(int i=0;i<restaurants.length();i++){
            JSONObject row=restaurants.optJSONObject(i);if(!value(row,"name").isEmpty())valid.add(row);
        }
        String caption="Все рестораны · "+valid.size()+" "+plural(valid.size());
        style.add(body,style.text(caption,13,SUB,520),7);
        if(valid.isEmpty()){style.add(body,style.text("Нет доступных ресторанов.",14,SUB,550),11);return;}
        LinearLayout items=style.card(0);style.pad(items,14,0);
        style.add(body,style.search("Название или адрес",query->rows(items,valid,query)),14);
        style.add(body,items,12);rows(items,valid,"");
    }
    private static String plural(int n){
        if(n%100>=11&&n%100<=14)return "ресторанов";
        switch(n%10){case 1:return "ресторан";case 2:case 3:case 4:return "ресторана";default:return "ресторанов";}
    }
    private void rows(LinearLayout items,ArrayList<JSONObject> valid,String query){
        items.removeAllViews();
        for(JSONObject data:valid){
            String name=value(data,"name"),address=value(data,"address"),hours=value(data,"hours");
            if(!(name+" "+address).toLowerCase(Locale.ROOT).contains(query))continue;
            if(items.getChildCount()>0)items.addView(style.divider());
            LinearLayout row=style.row();style.pad(row,0,16);row.setMinimumHeight(style.dp(hours.isEmpty()?72:91));
            row.addView(style.glyph(R.drawable.ws_store,SUB,PAPER,39,20));
            LinearLayout words=style.group();words.setPadding(style.dp(10),0,style.dp(9),0);
            style.add(words,style.heading(name,15),0);
            if(!address.isEmpty())style.add(words,style.text(address,12,SUB,500),4);
            if(!hours.isEmpty()){
                LinearLayout when=style.row();
                when.addView(style.mark(R.drawable.ws_clock,SUB),new LinearLayout.LayoutParams(style.dp(13),style.dp(13)));
                TextView time=style.text(hours,12,SUB,500);time.setPadding(style.dp(4),0,0,0);style.weighted(when,time);
                style.add(words,when,5);
            }
            style.weighted(row,words);
            row.addView(style.mark(R.drawable.ws_right,SUB),new LinearLayout.LayoutParams(style.dp(16),style.dp(16)));
            style.bind(row,null,()->detail(data));style.add(items,row,0);
        }
        if(items.getChildCount()==0)style.add(items,style.text("Ресторан не найден",14,SUB,550),3);
    }
    static Uri mapUri(String org){
        if(!org.matches("(?:[a-zA-Z0-9_-]{1,120}/)?[0-9]{3,24}"))return null;
        Uri.Builder uri=new Uri.Builder().scheme("https").authority("yandex.ru").appendPath("maps").appendPath("org");
        for(String segment:org.split("/"))uri.appendPath(segment);
        return uri.build();
    }
    static Uri addressMapUri(String address){
        String query=address.trim();
        if(query.isEmpty()||query.length()>300)return null;
        return new Uri.Builder().scheme("https").authority("yandex.ru").appendPath("maps")
            .appendQueryParameter("text",query).build();
    }
    static Uri phoneUri(String raw){
        if(!raw.matches("\\+?[0-9().\\-\\s]+"))return null;
        String cleaned=raw.replaceAll("[^+0-9]","");
        return cleaned.matches("\\+?[0-9]{6,16}")?Uri.fromParts("tel",cleaned,null):null;
    }
    private void detail(JSONObject data){
        if(!host.directoryPresentationActive())return;
        String org=value(data,"map_org"),phone=value(data,"phone");
        Uri savedMap=mapUri(org),tel=phoneUri(phone);
        Uri map=savedMap!=null?savedMap:addressMapUri(value(data,"address"));
        LinearLayout content=style.group();
        if(map!=null){
            FrameLayout panel=new FrameLayout(host);panel.setBackground(style.shape(PAPER,20));panel.setClipToOutline(true);
            ImageView preview=style.mark(R.drawable.ws_map_art,0);preview.setScaleType(ImageView.ScaleType.CENTER_CROP);
            panel.addView(preview,new FrameLayout.LayoutParams(-1,-1));
            ImageView brand=style.mark(R.drawable.wokker_login_mark,0);
            FrameLayout.LayoutParams mark=new FrameLayout.LayoutParams(style.dp(30),style.dp(30),Gravity.TOP|Gravity.CENTER_HORIZONTAL);
            mark.topMargin=style.dp(32);panel.addView(brand,mark);
            TextView note=style.text("Иллюстрация",11,SUB,540);style.pad(note,7,3);note.setBackground(style.shape(WHITE,9));
            FrameLayout.LayoutParams badge=new FrameLayout.LayoutParams(-2,-2,Gravity.BOTTOM|Gravity.END);
            badge.setMargins(0,0,style.dp(7),style.dp(7));panel.addView(note,badge);
            content.addView(panel,new LinearLayout.LayoutParams(-1,style.dp(138)));style.gap(content,4);
        }
        field(content,R.drawable.home_pin,"Адрес",value(data,"address"),null);
        field(content,R.drawable.ws_clock,"Часы работы",value(data,"hours"),null);
        field(content,R.drawable.ws_call,"Телефон",phone,tel==null?null:()->launch(Intent.ACTION_DIAL,tel));
        LinearLayout actions=style.row();boolean stack=host.getResources().getConfiguration().fontScale>1.17f;
        if(stack)actions.setOrientation(LinearLayout.VERTICAL);
        TextView open=style.action("В Яндекс Картах",map==null?SUB:WHITE,map==null?PAPER:RED,R.drawable.ws_map,map==null?null:()->launch(Intent.ACTION_VIEW,map));
        TextView call=style.action("Позвонить",tel==null?SUB:RED,tel==null?PAPER:PINK,R.drawable.ws_call,tel==null?null:()->launch(Intent.ACTION_DIAL,tel));
        if(stack){style.add(actions,open,0);style.add(actions,call,8);}
        else{
            actions.addView(open,new LinearLayout.LayoutParams(0,-2,1.35f));LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-2,1f);
            p.leftMargin=style.dp(8);actions.addView(call,p);
        }
        style.add(content,actions,14);
        style.sheet(value(data,"name"),content);
    }
    private void field(LinearLayout content,int icon,String key,String value,Runnable run){
        if(value.isEmpty())return;
        if(content.getChildCount()>0)content.addView(style.divider());
        LinearLayout row=style.row();style.pad(row,0,13);row.setMinimumHeight(style.dp(65));
        row.addView(style.glyph(icon,SUB,PAPER,36,19));
        LinearLayout text=style.group();text.setPadding(style.dp(10),0,0,0);
        style.add(text,style.text(key,12,SUB,500),0);style.add(text,style.text(value,15,run==null?INK:RED,700),4);
        style.weighted(row,text);if(run!=null)style.bind(row,"Позвонить: "+value,run);style.add(content,row,0);
    }
    private void launch(String action,Uri uri){
        if(!host.directoryPresentationActive())return;
        host.dismissWorkspaceSheet();
        try{host.startActivity(new Intent(action,uri));}
        catch(ActivityNotFoundException | SecurityException unavailable){
            Toast.makeText(host,Intent.ACTION_DIAL.equals(action)?"Не найдено приложение для звонка":"Не найдено приложение для карт",Toast.LENGTH_SHORT).show();
        }
    }
}

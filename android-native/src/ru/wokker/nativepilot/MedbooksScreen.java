package ru.wokker.nativepilot;

import android.app.Activity;
import android.app.DatePickerDialog;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.function.IntConsumer;

/** Native, volatile medical view. No API content survives closing the view. */
final class MedbooksScreen {
    interface Result { void accept(JSONObject data) throws Exception; }
    interface Endpoint { void request(NativeHttp.Route route, JSONObject input, Result okay, IntConsumer error); }
    private static final DateTimeFormatter RUSSIAN_DATE=DateTimeFormatter.ofPattern("dd.MM.uuuu");
    private final Activity host;
    private final Endpoint endpoint;
    private final Runnable leave;
    private final SalesControls controls;
    private LinearLayout body;
    private TextView status;
    private boolean looking;
    private DatePickerDialog editor;
    private int offset, epoch;

    MedbooksScreen(Activity host,Endpoint endpoint,Runnable leave) {
        this.host=host;this.endpoint=endpoint;this.leave=leave;this.controls=new SalesControls(host);
    }
    void start(){list(0);}
    void suspend(){
        epoch++;
        if(editor!=null){editor.dismiss();editor=null;}
        if(body!=null)body.removeAllViews();
    }
    void back(){if(looking)list(offset);else leave.run();}
    private int dp(int n){return Math.round(n*host.getResources().getDisplayMetrics().density);}
    private JSONObject args(Object... pairs){
        JSONObject x=new JSONObject();
        try{for(int j=0;j<pairs.length;j+=2)x.put((String)pairs[j],pairs[j+1]);}
        catch(JSONException invalid){throw new IllegalArgumentException(invalid);}
        return x;
    }
    private void add(LinearLayout into,android.view.View item,int margin){
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(margin);into.addView(item,lp);
    }
    private TextView text(String value,int sp){
        TextView t=new TextView(host);t.setTextColor(0xff242333);t.setTextSize(sp);t.setText(value);return t;
    }
    private TextView btn(String label,Runnable action){
        return controls.action(label,14,0xff992643,Color.WHITE,0xffdfdbe2,12,action);
    }
    private LinearLayout column(){
        LinearLayout x=new LinearLayout(host);x.setOrientation(LinearLayout.VERTICAL);return x;
    }
    private LinearLayout card(){
        LinearLayout x=column();x.setPadding(dp(13),dp(10),dp(13),dp(10));
        GradientDrawable g=new GradientDrawable();g.setColor(Color.WHITE);g.setCornerRadius(dp(14));x.setBackground(g);
        add(body,x,9);return x;
    }
    private void page(String title){
        ScrollView scroll=new ScrollView(host);scroll.setBackgroundColor(0xfff1f2f5);scroll.setFillViewport(true);
        body=column();body.setPadding(dp(15),dp(12),dp(15),dp(24));scroll.addView(body);
        add(body,btn(looking?"‹ К списку":"‹ На главную",this::back),0);
        TextView header=text(title,24);header.setTypeface(SalesControls.weight(750));
        if(android.os.Build.VERSION.SDK_INT>=28)header.setAccessibilityHeading(true);
        add(body,header,14);status=text("Загружаем…",14);
        if(android.os.Build.VERSION.SDK_INT>=19)status.setAccessibilityLiveRegion(android.view.View.ACCESSIBILITY_LIVE_REGION_POLITE);
        add(body,status,8);host.setContentView(scroll);
    }
    private static String label(String key){
        switch(key){
            case "ok":return "Актуальна";
            case "expiring":return "Скоро истекает";
            case "missing":return "Не заполнена";
            case "expired":return "Истекла";
            case "invalid_date":return "Уточнить дату";
            default:return "Нужно обновить";
        }
    }
    private void failure(int ver,int error,Runnable retry){
        if(ver!=epoch)return;
        status.setText(error==404?"Запись больше недоступна.":"Не удалось загрузить данные.");
        if(error!=404)add(body,btn("Повторить",retry),8);
    }
    private void list(int from){
        int ver=++epoch;looking=false;offset=from;page("Медкнижки");
        endpoint.request(NativeHttp.Route.MEDBOOKS_LIST,args("offset",from),data->{
            if(ver!=epoch)return;
            JSONArray items=data.getJSONArray("items");status.setText(items.length()==0?"Нет доступных сотрудников.":"");
            for(int j=0;j<items.length();j++){
                JSONObject row=items.getJSONObject(j);
                long id=row.getLong("id");LinearLayout c=card();
                add(c,btn(row.getString("name"),()->detail(id)),0);
                add(c,text(row.getString("restaurant")+" · "+label(row.optString("status")),13),5);
            }
            if(from>0)add(body,btn("Предыдущая страница",()->list(Math.max(0,from-30))),9);
            if(!data.isNull("next_offset"))add(body,btn("Дальше",()->list(data.optInt("next_offset"))),9);
        },http->failure(ver,http,()->list(from)));
    }
    private static String section(String key){
        if("doctors".equals(key))return "Врачебный осмотр";
        if("vaccines".equals(key))return "Прививка";
        return "Анализ";
    }
    private void detail(long id){detail(id,false);}
    private void detail(long id,boolean saved){
        int ver=++epoch;looking=true;page("Медкнижки");
        endpoint.request(NativeHttp.Route.MEDBOOKS_GET,args("id",id),data->{
            if(ver!=epoch)return;
            status.setText(saved?"Дата сохранена.":"");
            add(body,text(data.getString("name"),19),8);add(body,text(data.getString("restaurant"),13),2);
            JSONArray entries=data.getJSONArray("entries");
            for(int j=0;j<entries.length();j++){
                JSONObject item=entries.getJSONObject(j);
                LinearLayout c=card();String key=item.optString("section");
                add(c,text(section(key)+": "+item.getString("label"),15),0);
                String date=item.isNull("date")?null:item.getString("date");
                add(c,text((date==null?"Дата не внесена":LocalDate.parse(date).format(RUSSIAN_DATE))+" · "+label(item.optString("status")),13),5);
                if(data.optBoolean("editable"))add(c,btn("Внести дату",()->choose(id,item,date,ver)),8);
            }
            add(body,text("Загрузка документов пока недоступна.",13),11);
        },http->failure(ver,http,()->detail(id)));
    }
    private void choose(long id,JSONObject item,String date,int ver){
        if(ver!=epoch||host.isFinishing())return;
        LocalDate when=date==null?LocalDate.now():LocalDate.parse(date);
        DatePickerDialog dialog=new DatePickerDialog(host,(v,y,m,d)->{
            if(ver!=epoch)return;
            JSONObject payload=args("id",id,"section",item.optString("section"),"reference",item.optInt("reference"),
                "date",LocalDate.of(y,m+1,d).toString(),"expected",date==null?JSONObject.NULL:date);
            endpoint.request(NativeHttp.Route.MEDBOOKS_DATE,payload,data->{
                if(ver==epoch&&data.optBoolean("ok"))detail(id,true);
            },error->{if(ver==epoch)status.setText(error==409?"Запись изменена. Откройте карточку заново.":"Не удалось сохранить дату.");});
        },when.getYear(),when.getMonthValue()-1,when.getDayOfMonth());
        editor=dialog;dialog.setOnDismissListener(ignored->{if(editor==dialog)editor=null;});
        if(dialog.getWindow()!=null)dialog.getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        dialog.setTitle("Дата прохождения");dialog.show();
    }
}

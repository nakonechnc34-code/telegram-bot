package ru.wokker.nativepilot;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.Dialog;
import android.app.DatePickerDialog;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.widget.LinearLayout;
import android.widget.EditText;
import android.view.Gravity;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.text.InputFilter;
import android.text.InputType;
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
    private Dialog editor;
    private String query="", restaurant="";
    private int offset, epoch;

    MedbooksScreen(Activity host,Endpoint endpoint,Runnable leave) {
        this.host=host;this.endpoint=endpoint;this.leave=leave;this.controls=new SalesControls(host);
    }
    void start(){list(0);}
    void suspend(){
        epoch++;query="";restaurant="";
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
        body.setFocusableInTouchMode(true);body.requestFocus();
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
    private GradientDrawable lineShape(int fill,int edge,int radius){
        GradientDrawable g=new GradientDrawable();g.setColor(fill);g.setCornerRadius(dp(radius));
        if(edge!=0)g.setStroke(dp(1),edge);return g;
    }
    private void showPrivateDialog(Dialog dialog){
        editor=dialog;
        dialog.setOnDismissListener(ignored->{if(editor==dialog)editor=null;});
        if(dialog.getWindow()!=null)dialog.getWindow().addFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE);
        dialog.show();
    }
    private void filters(JSONArray sites,int ver) throws JSONException {
        LinearLayout row=new LinearLayout(host);row.setGravity(Gravity.CENTER_VERTICAL);
        EditText search=new EditText(host);search.setMinHeight(dp(44));search.setPadding(dp(9),0,dp(9),0);
        search.setSingleLine(true);search.setTextSize(14);search.setTextColor(0xff242333);
        search.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_FILTER);
        search.setImeOptions(EditorInfo.IME_ACTION_SEARCH|EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        search.setSaveEnabled(false);search.setFilters(new InputFilter[]{new InputFilter.LengthFilter(80)});
        search.setHint("Имя или фамилия");search.setContentDescription("Поиск сотрудника");
        search.setBackground(lineShape(Color.WHITE,0xffdfdbe2,12));search.setText(query);
        Runnable submit=()->{
            if(ver!=epoch)return;
            InputMethodManager keyboard=host.getSystemService(InputMethodManager.class);
            if(keyboard!=null)keyboard.hideSoftInputFromWindow(search.getWindowToken(),0);
            query=search.getText().toString().trim();list(0);
        };
        search.setOnEditorActionListener((view,action,key)->{
            if(action!=EditorInfo.IME_ACTION_SEARCH)return false;
            submit.run();return true;
        });
        row.addView(search,new LinearLayout.LayoutParams(0,-2,1));
        LinearLayout.LayoutParams rc=new LinearLayout.LayoutParams(-2,-2);rc.leftMargin=dp(8);
        row.addView(btn("Найти",submit),rc);
        add(body,row,7);
        int n=sites==null?0:sites.length();
        String[] keys=new String[n+1], names=new String[n+1];
        keys[0]="";names[0]="Все доступные рестораны";int selected=0;
        for(int i=1;i<=n;i++){
            JSONObject src=sites.getJSONObject(i-1);keys[i]=src.getString("key");names[i]=src.getString("name");
            if(restaurant.equals(keys[i]))selected=i;
        }
        final int index=selected;
        add(body,btn("Ресторан: "+names[index],()->{
            if(ver!=epoch||host.isFinishing())return;
            AlertDialog dialog=new AlertDialog.Builder(host).setTitle("Ресторан")
                .setSingleChoiceItems(names,index,(d,which)->{
                    d.dismiss();
                    if(ver!=epoch)return;
                    restaurant=keys[which];submit.run();
                }).setNegativeButton("Отмена",null).create();
            showPrivateDialog(dialog);
        }),8);
        if(!query.isEmpty()||!restaurant.isEmpty())add(body,btn("Сбросить",()->{
            if(ver!=epoch)return;
            query="";restaurant="";list(0);
        }),8);
    }
    private void person(JSONObject item) throws JSONException {
        long id=item.getLong("id");String name=item.getString("name"), place=item.getString("restaurant");
        String state=item.optString("status"), display=label(state);
        LinearLayout row=new LinearLayout(host);row.setGravity(Gravity.CENTER_VERTICAL);
        row.setMinimumHeight(dp(62));row.setPadding(dp(12),dp(8),dp(12),dp(8));
        row.setBackground(lineShape(Color.WHITE,0xffdfdbe2,14));
        LinearLayout left=column();TextView title=text(name,14);title.setTypeface(SalesControls.weight(700));
        add(left,title,0);TextView subtitle=text(place,12);subtitle.setTextColor(0xff5d5866);add(left,subtitle,3);
        row.addView(left,new LinearLayout.LayoutParams(0,-2,1));
        TextView tag=text(display,11);
        boolean good="ok".equals(state), soon="expiring".equals(state);
        tag.setTextColor(good?0xff23593a:soon?0xff775111:0xff8f2840);
        tag.setBackground(lineShape(good?0xffe5f1e9:soon?0xfff9eedb:0xfff8e9ed,0,9));
        tag.setPadding(dp(7),dp(4),dp(7),dp(4));tag.setMaxWidth(dp(92));
        LinearLayout.LayoutParams right=new LinearLayout.LayoutParams(-2,-2);right.leftMargin=dp(6);
        row.addView(tag,right);
        left.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        tag.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        row.setContentDescription(name+", "+place+", "+display);
        row.setFocusable(true);row.setOnClickListener(v->detail(id));SalesControls.press(row);
        row.setAccessibilityDelegate(new View.AccessibilityDelegate(){
            @Override public void onInitializeAccessibilityNodeInfo(View view,android.view.accessibility.AccessibilityNodeInfo info){
                super.onInitializeAccessibilityNodeInfo(view,info);info.setClassName("android.widget.Button");
            }
        });
        add(body,row,8);
    }
    private void list(int from){
        int ver=++epoch;looking=false;offset=from;page("Медкнижки");
        endpoint.request(NativeHttp.Route.MEDBOOKS_LIST,args("offset",from,"query",query,"restaurant",restaurant),data->{
            if(ver!=epoch)return;
            JSONArray items=data.getJSONArray("items");status.setText(items.length()==0?"По выбранным условиям ничего не найдено.":"");
            filters(data.optJSONArray("restaurants"),ver);
            for(int j=0;j<items.length();j++)person(items.getJSONObject(j));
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
            add(body,text("Здесь только даты. Сканы не загружаются и не открываются.",13),11);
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
        dialog.setTitle("Дата прохождения");showPrivateDialog(dialog);
    }
}

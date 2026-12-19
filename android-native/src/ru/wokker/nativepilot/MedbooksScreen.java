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
    private static final int INK=0xff202026, MUTED=0xff615d68, RED=0xffcf143c,
        EDGE=0xffe6e2e5, SOFT=0xfff5f3f4;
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
        TextView t=new TextView(host);t.setTextColor(INK);t.setTextSize(sp);t.setText(value);return t;
    }
    private TextView btn(String label,Runnable action){
        return controls.action(label,14,0xff992643,Color.WHITE,0xffdfdbe2,12,action);
    }
    private TextView strong(String label,int size){TextView v=text(label,size);v.setTypeface(SalesControls.weight(700));return v;}
    private TextView muted(String label,int size){TextView v=text(label,size);v.setTextColor(MUTED);return v;}
    private TextView action(String label,int color,Runnable run){
        TextView v=strong(label,14);v.setTextColor(color);v.setMinHeight(dp(48));v.setGravity(Gravity.CENTER_VERTICAL);
        v.setFocusable(true);v.setOnClickListener(ignored->run.run());SalesControls.press(v);
        v.setAccessibilityDelegate(new View.AccessibilityDelegate(){
            @Override public void onInitializeAccessibilityNodeInfo(View view,android.view.accessibility.AccessibilityNodeInfo info){
                super.onInitializeAccessibilityNodeInfo(view,info);info.setClassName("android.widget.Button");
            }
        });
        return v;
    }
    private void heading(LinearLayout into,String label,int size,int margin){
        TextView v=strong(label,size);
        if(android.os.Build.VERSION.SDK_INT>=28)v.setAccessibilityHeading(true);
        add(into,v,margin);
    }
    private void announce(String value){
        status.setVisibility(value.isEmpty()?View.GONE:View.VISIBLE);
        status.setText(value);
    }
    private LinearLayout column(){
        LinearLayout x=new LinearLayout(host);x.setOrientation(LinearLayout.VERTICAL);return x;
    }
    private void page(String title){
        ScrollView scroll=new ScrollView(host);scroll.setBackgroundColor(Color.WHITE);scroll.setFillViewport(true);
        body=column();body.setPadding(dp(20),dp(6),dp(20),dp(24));scroll.addView(body);
        body.setFocusableInTouchMode(true);body.requestFocus();
        add(body,action(looking?"←  К списку":"←  На главную",RED,this::back),0);
        if(title!=null){
            heading(body,title,32,1);
            add(body,muted("Сотрудники и сроки медкнижек",15),3);
        }
        status=muted("Загружаем…",14);
        status.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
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
        announce(error==404?"Запись больше недоступна.":"Не удалось загрузить данные.");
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
        row.setBackground(lineShape(SOFT,EDGE,11));row.setPadding(dp(10),0,dp(9),0);
        TextView lens=muted("⌕",21);lens.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        row.addView(lens,new LinearLayout.LayoutParams(dp(23),-2));
        EditText search=new EditText(host);search.setMinHeight(dp(48));search.setPadding(0,0,dp(5),0);
        search.setSingleLine(true);search.setTextSize(14);search.setTextColor(0xff242333);
        search.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_FILTER);
        search.setImeOptions(EditorInfo.IME_ACTION_SEARCH|EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        search.setSaveEnabled(false);search.setFilters(new InputFilter[]{new InputFilter.LengthFilter(80)});
        search.setHint("Имя или фамилия");search.setContentDescription("Поиск сотрудника");
        search.setBackgroundColor(Color.TRANSPARENT);search.setText(query);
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
        row.addView(action("Найти",RED,submit),rc);
        add(body,row,13);
        int n=sites==null?0:sites.length();
        String[] keys=new String[n+1], names=new String[n+1];
        keys[0]="";names[0]="Все доступные";int selected=0;
        for(int i=1;i<=n;i++){
            JSONObject src=sites.getJSONObject(i-1);keys[i]=src.getString("key");names[i]=src.getString("name");
            if(restaurant.equals(keys[i]))selected=i;
        }
        final int index=selected;
        TextView filter=action("Ресторан: "+names[index]+"  ⌄",INK,()->{
            if(ver!=epoch||host.isFinishing())return;
            AlertDialog dialog=new AlertDialog.Builder(host).setTitle("Ресторан")
                .setSingleChoiceItems(names,index,(d,which)->{
                    d.dismiss();
                    if(ver!=epoch)return;
                    restaurant=keys[which];submit.run();
                }).setNegativeButton("Отмена",null).create();
            showPrivateDialog(dialog);
        });
        filter.setPadding(dp(12),0,dp(12),0);filter.setBackground(lineShape(Color.WHITE,EDGE,11));
        add(body,filter,8);
        if(!query.isEmpty()||!restaurant.isEmpty())add(body,btn("Сбросить",()->{
            if(ver!=epoch)return;
            query="";restaurant="";list(0);
        }),8);
    }
    private static int tint(String state){
        switch(state){
            case "ok":return 0xff236547;
            case "expiring":return 0xff795017;
            default:return 0xff9a1a39;
        }
    }
    private static int fill(String state){
        switch(state){
            case "ok":return 0xffe7f2eb;
            case "expiring":return 0xfff9efdf;
            default:return 0xfffaebef;
        }
    }
    private TextView chip(String state){
        TextView v=strong("• "+label(state),12);
        v.setTextColor(tint(state));v.setBackground(lineShape(fill(state),0,9));
        v.setPadding(dp(7),dp(4),dp(7),dp(4));v.setMaxWidth(dp(146));return v;
    }
    private void divider(){
        View v=new View(host);v.setBackgroundColor(EDGE);
        body.addView(v,new LinearLayout.LayoutParams(-1,dp(1)));
    }
    private void person(JSONObject item) throws JSONException {
        long id=item.getLong("id");String name=item.getString("name"), place=item.getString("restaurant");
        String state=item.optString("status");
        LinearLayout row=new LinearLayout(host);row.setGravity(Gravity.CENTER_VERTICAL);
        row.setMinimumHeight(dp(62));row.setPadding(dp(10),dp(7),dp(8),dp(7));
        if("invalid".equals(state)||"expired".equals(state))row.setBackground(lineShape(0xfffaf7f8,0,9));
        LinearLayout left=column();add(left,strong(name,15),0);add(left,muted(place,13),2);
        row.addView(left,new LinearLayout.LayoutParams(0,-2,1));
        TextView tag=chip(state);
        LinearLayout.LayoutParams right=new LinearLayout.LayoutParams(-2,-2);right.leftMargin=dp(6);
        row.addView(tag,right);
        TextView arrow=muted("›",24);arrow.setGravity(Gravity.CENTER);
        row.addView(arrow,new LinearLayout.LayoutParams(dp(24),-2));
        left.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        tag.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        arrow.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        row.setContentDescription(name+", "+place+", "+label(state));
        row.setFocusable(true);row.setOnClickListener(v->detail(id));SalesControls.press(row);
        row.setAccessibilityDelegate(new View.AccessibilityDelegate(){
            @Override public void onInitializeAccessibilityNodeInfo(View view,android.view.accessibility.AccessibilityNodeInfo info){
                super.onInitializeAccessibilityNodeInfo(view,info);info.setClassName("android.widget.Button");
            }
        });
        add(body,row,1);divider();
    }
    private void list(int from){
        int ver=++epoch;looking=false;offset=from;page("Медкнижки");
        endpoint.request(NativeHttp.Route.MEDBOOKS_LIST,args("offset",from,"query",query,"restaurant",restaurant),data->{
            if(ver!=epoch)return;
            JSONArray items=data.getJSONArray("items");announce("");
            filters(data.optJSONArray("restaurants"),ver);
            heading(body,"Сотрудники",18,16);
            LinearLayout.LayoutParams gap=new LinearLayout.LayoutParams(-1,dp(8));body.addView(new View(host),gap);
            divider();
            if(items.length()==0)add(body,muted("По выбранным условиям ничего не найдено.",14),10);
            for(int j=0;j<items.length();j++)person(items.getJSONObject(j));
            if(from>0)add(body,btn("Предыдущая страница",()->list(Math.max(0,from-30))),9);
            if(!data.isNull("next_offset"))add(body,btn("Дальше",()->list(data.optInt("next_offset"))),9);
            add(body,action("↻ Обновить список",MUTED,()->list(from)),10);
        },http->failure(ver,http,()->list(from)));
    }
    private static String section(String key){
        if("doctors".equals(key))return "Врачебный осмотр";
        if("vaccines".equals(key))return "Прививка";
        return "Анализ";
    }
    private static String summary(JSONArray entries) throws JSONException {
        String[] priority={"expired","invalid_date","missing","invalid","expiring","ok"};
        int rank=priority.length;
        boolean known=true;
        for(int i=0;i<entries.length();i++){
            String state=entries.getJSONObject(i).optString("status");
            int j=0;while(j<priority.length&&!priority[j].equals(state))j++;
            if(j==priority.length)known=false;
            rank=Math.min(rank,j);
        }
        if(!known&&rank>=4)return "invalid";
        return rank==priority.length?"":priority[rank];
    }
    private void detail(long id){detail(id,false);}
    private void detail(long id,boolean saved){
        int ver=++epoch;looking=true;page(null);
        endpoint.request(NativeHttp.Route.MEDBOOKS_GET,args("id",id),data->{
            if(ver!=epoch)return;
            announce(saved?"Дата сохранена.":"");
            heading(body,data.getString("name"),29,1);add(body,muted("Ресторан "+data.getString("restaurant"),15),4);
            JSONArray entries=data.getJSONArray("entries");
            String overall=summary(entries);
            if(!overall.isEmpty()){
                LinearLayout banner=column();banner.setPadding(dp(13),dp(11),dp(13),dp(11));
                banner.setBackground(lineShape(fill(overall),0,11));
                String title,help;
                switch(overall){
                    case "expired":title="Медкнижка истекла";help="Проверьте записи с красным статусом";break;
                    case "expiring":title="Скоро истекает";help="Проверьте ближайшие сроки";break;
                    case "ok":title="Медкнижка актуальна";help="Все показанные даты актуальны";break;
                    default:title="Нужно обновить медкнижку";help="Проверьте выделенные записи";break;
                }
                TextView main=strong("• "+title,16);main.setTextColor(tint(overall));add(banner,main,0);
                TextView hint=text(help,13);hint.setTextColor(tint(overall));add(banner,hint,3);
                add(body,banner,20);
            }
            heading(body,"Даты прохождения",18,21);
            boolean editable=data.optBoolean("editable");
            if(entries.length()==0)add(body,muted("Нет записей для просмотра.",14),9);
            for(int j=0;j<entries.length();j++){
                JSONObject item=entries.getJSONObject(j);
                LinearLayout c=column();c.setPadding(dp(12),dp(10),dp(12),dp(10));
                c.setBackground(lineShape(Color.WHITE,EDGE,11));add(body,c,9);
                TextView category=strong(section(item.optString("section")),12);category.setTextColor(MUTED);
                add(c,category,0);
                add(c,strong(item.getString("label"),16),2);
                String date=item.isNull("date")?null:item.getString("date");
                LinearLayout line=new LinearLayout(host);line.setGravity(Gravity.CENTER_VERTICAL);
                line.addView(muted(date==null?"Дата не внесена":LocalDate.parse(date).format(RUSSIAN_DATE),13),
                    new LinearLayout.LayoutParams(0,-2,1));
                line.addView(chip(item.optString("status")),new LinearLayout.LayoutParams(-2,-2));
                add(c,line,4);
                if(editable)add(c,btn("Внести дату",()->choose(id,item,date,ver)),8);
            }
            LinearLayout footer=column();footer.setPadding(dp(13),dp(10),dp(13),dp(10));
            footer.setBackground(lineShape(SOFT,0,11));
            if(!editable)add(footer,strong("Только просмотр",14),0);
            add(footer,muted("Здесь показываются даты, без сканов",13),editable?0:3);
            add(body,footer,24);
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
            },error->{if(ver==epoch)announce(error==409?"Запись изменена. Откройте карточку заново.":"Не удалось сохранить дату.");});
        },when.getYear(),when.getMonthValue()-1,when.getDayOfMonth());
        dialog.setTitle("Дата прохождения");showPrivateDialog(dialog);
    }
}

package ru.wokker.nativepilot;

import android.app.AlertDialog;
import android.app.DatePickerDialog;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import org.json.*;
import java.time.LocalDate;
import java.time.format.DateTimeFormatter;
import java.util.*;

final class OrdersScreen {
    interface Result { void accept(JSONObject data); }
    interface Connector { void call(NativeHttp.Route route, JSONObject input, Result ok, java.util.function.IntConsumer error); }

    private static final int PAPER=0xfff7f6f8, WHITE=Color.WHITE, INK=0xff201e26, MUTED=0xff595468,
        RED=0xffa32640, BORDER=0xffe6e2eb;
    private static final int SHIFT_FIELD=0xfff4f5f8, SHIFT_BORDER=0xffe4e7ef;
    private static final DateTimeFormatter RU_DATE=DateTimeFormatter.ofPattern("d MMMM",new Locale("ru"));
    private final MainActivity ui;
    private final Connector server;
    private final Runnable leave;
    private final boolean ownerView;
    private final TerritorialOrders territorial;
    private final WorkspaceStyle style;
    private TextView draftCount;
    private AlertDialog submitReview;
    private String viewedStatus="";
    private boolean assigned;
    private JSONArray restaurants=new JSONArray(), history=new JSONArray();
    private LocalDate today;
    private Integer next;
    private boolean busy, readOnly, initialized, needsCheck;
    private String error="", banner="", restaurant="", supply="", filter="";
    private long supplierId;
    private LocalDate date;
    private JSONObject form;
    private ScrollView scroll;
    private LinearLayout surface, entries;
    private final LinkedHashMap<String,String> amounts=new LinkedHashMap<>();
    private final HashMap<String,String> suffixes=new HashMap<>();
    private int visibleLimit=40;

    OrdersScreen(MainActivity ui,Connector server,Runnable leave,boolean ownerView,boolean classicPresentation,boolean territoryPresentation) {
        this.ui=ui;this.server=server;this.leave=leave;this.ownerView=ownerView;style=new WorkspaceStyle(ui);
        territorial=ownerView&&classicPresentation?new TerritorialOrders(ui,this::back,()->loadOwnerQueue(0),territoryPresentation):null;
    }
    void start(){
        display();
        if(ownerView){loadOwnerQueue(0);return;}
        request(NativeHttp.Route.ORDERS_SETUP,new JSONObject(),response->{
            JSONArray received=response.optJSONArray("restaurants");
            if(received==null||received.length()==0){
                failure("Нет доступных ресторанов для заказов.");return;
            }
            try{today=LocalDate.parse(response.getString("today"));}catch(Exception e){
                failure("Не удалось определить рабочую дату.");return;
            }
            restaurants=received;initialized=true;loadHistory(0);
        });
    }
    boolean back(){
        if(territorial!=null&&territorial.closeDetail())return true;
        if(busy&&territorial==null)return true;
        if(form!=null){
            if(!readOnly&&!amounts.isEmpty()){
                dialog("Выйти из бланка?", "Введённые количества не сохранены.",
                    "Выйти",()->{resetDraft();display();});
            }else{resetDraft();display();}
        }else leave.run();
        return true;
    }
    private void resetDraft(){
        form=null;amounts.clear();suffixes.clear();readOnly=false;needsCheck=false;restaurant="";date=null;
        supply="";supplierId=0;filter="";visibleLimit=40;error="";viewedStatus="";draftCount=null;
    }
    private static String value(JSONObject obj,String key){
        return obj==null||obj.isNull(key)?"":obj.optString(key,"");
    }
    private static JSONObject fields(Object... args){
        JSONObject out=new JSONObject();
        try{for(int j=0;j<args.length;j+=2)out.put((String)args[j],args[j+1]);}
        catch(JSONException impossible){throw new IllegalArgumentException(impossible);}
        return out;
    }
    private void failure(String message){error=message;display();}
    private void request(NativeHttp.Route route,JSONObject payload,Result result){
        if(busy)return;
        busy=true;error="";display();
        server.call(route,payload,data->{
            busy=false;result.accept(data);
        },code->{
            busy=false;
            if(route==NativeHttp.Route.ORDERS_SUBMIT&&(code==0||code==409))needsCheck=true;
            if(code==403||code==404)failure("Этот раздел или действие сейчас недоступно.");
            else if(code==409)failure("Заказ или бланк изменился. Вернись в список и обнови его перед повторной попыткой.");
            else if(route==NativeHttp.Route.ORDERS_SUBMIT&&code==0)
                failure("Не удалось подтвердить отправку. Проверь «Мои заказы» перед повторной попыткой.");
            else if(code==400||code==413)failure("Проверь заполнение заказа.");
            else failure("Не удалось загрузить данные. Попробуй ещё раз.");
        });
    }
    private void loadHistory(int offset){
        request(NativeHttp.Route.ORDERS_HISTORY,fields("offset",offset),data->{
            JSONArray rows=data.optJSONArray("orders");
            if(rows==null){failure("Не удалось открыть список заказов.");return;}
            if(offset==0)history=new JSONArray();
            for(int j=0;j<rows.length();j++)if(rows.optJSONObject(j)!=null)history.put(rows.optJSONObject(j));
            next=data.isNull("next_offset")?null:data.optInt("next_offset");
            display();
        });
    }
    private void create(){
        if(!initialized||busy)return;
        resetDraft();
        if(restaurants.length()==1){chooseRestaurant(restaurants.optJSONObject(0));return;}
        chooseRestaurantDialog();
    }
    private void chooseRestaurantDialog(){
        ArrayList<JSONObject> valid=new ArrayList<>();
        ArrayList<String> labels=new ArrayList<>();
        for(int i=0;i<restaurants.length();i++){
            JSONObject row=restaurants.optJSONObject(i);
            if(!value(row,"key").isEmpty()&&!value(row,"name").isEmpty()){valid.add(row);labels.add(value(row,"name"));}
        }
        AlertDialog view=new AlertDialog.Builder(ui).setTitle("Выбрать ресторан").setNegativeButton("Отмена",null)
            .setItems(labels.toArray(new String[0]),(d,n)->chooseRestaurant(valid.get(n))).create();
        ui.showSalesDialog(view);
    }
    private void chooseRestaurant(JSONObject row){
        String picked=value(row,"key");
        if(picked.isEmpty())return;
        if(!picked.equals(restaurant)||date==null){restaurant=picked;date=today;supply="";supplierId=0;}
        showSetup();
    }
    private void showSetup(){
        if(date==null||restaurant.isEmpty())return;
        LinearLayout content=box();
        content.setPadding(dp(18),dp(11),dp(18),dp(8));
        add(content,text("Закреплённый ресторан",12,MUTED,true),0);
        if(restaurants.length()>1){
            Button restaurantButton=button(restaurantName(restaurant)+"  ·  Изменить",this::chooseRestaurantDialog,false);
            restaurantButton.setContentDescription("Изменить ресторан");
            add(content,restaurantButton,4);
        }else add(content,text(restaurantName(restaurant),16,INK,true),5);
        add(content,text("Дата поставки",12,MUTED,true),12);
        Button dateButton=button(date.format(RU_DATE),()->picker(date),false);
        dateButton.setContentDescription("Изменить дату поставки");
        add(content,dateButton,4);
        add(content,text("Поставщик",12,MUTED,true),12);
        Button supplierButton=button(supply.isEmpty()?"Выбрать поставщика":supply,this::supplierChoices,false);
        supplierButton.setContentDescription(supply.isEmpty()?"Выбрать поставщика":"Изменить поставщика");
        add(content,supplierButton,4);
        ScrollView scroll=SalesDialog.scrollBody(ui);scroll.addView(content);
        // Keep the location and date visible before opening the draft.
        AlertDialog view=new AlertDialog.Builder(ui).setTitle("Новый заказ").setView(scroll)
            .setNegativeButton("Отмена",null).setPositiveButton("Открыть бланк",(d,w)->{
                if(supplierId>0)loadForm(null);
            }).create();
        supplierButton.setOnClickListener(v->{view.dismiss();supplierChoices();});
        ui.showSalesDialog(view);
        Button create=view.getButton(AlertDialog.BUTTON_POSITIVE);
        if(create!=null)create.setEnabled(supplierId>0);
    }
    private void picker(LocalDate seed){
        if(seed==null||restaurant.isEmpty())return;
        DatePickerDialog choose=new DatePickerDialog(ui,null,seed.getYear(),seed.getMonthValue()-1,seed.getDayOfMonth());
        choose.setButton(AlertDialog.BUTTON_POSITIVE,"Выбрать дату",(window,which)->{
            DatePicker p=choose.getDatePicker();
            LocalDate picked=LocalDate.of(p.getYear(),p.getMonth()+1,p.getDayOfMonth());
            if(picked.isBefore(today))return;
            if(!picked.equals(date)){date=picked;supply="";supplierId=0;}
            showSetup();
        });
        choose.setButton(AlertDialog.BUTTON_NEGATIVE,"Отмена",(window,which)->showSetup());
        choose.setOnCancelListener(window->showSetup());
        Calendar cal=Calendar.getInstance();
        cal.clear();cal.set(today.getYear(),today.getMonthValue()-1,today.getDayOfMonth(),0,0);
        choose.getDatePicker().setMinDate(cal.getTimeInMillis());
        choose.setTitle(restaurantName(restaurant)+" · Дата поставки");
        ui.showSalesDialog(choose);
    }
    private void supplierChoices(){
        request(NativeHttp.Route.ORDERS_SUPPLIERS,fields("restaurant",restaurant,"date",date.toString()),data->{
            display();
            JSONArray rows=data.optJSONArray("available");
            if(rows==null){failure("Ответ со списком поставщиков неполный.");return;}
            if(rows.length()==0){
                dialog("Нет доступных поставщиков","Проверь другую дату. Уже переданные заказы видны в списке.",
                    "Выбрать дату",()->picker(date));return;
            }
            ArrayList<JSONObject> choices=new ArrayList<>();
            ArrayList<String> names=new ArrayList<>();
            for(int i=0;i<rows.length();i++){
                JSONObject row=rows.optJSONObject(i);
                if(row!=null&&row.optLong("id",0)>0&&!value(row,"name").isEmpty()){choices.add(row);names.add(value(row,"name"));}
            }
            AlertDialog view=new AlertDialog.Builder(ui).setTitle("Поставщик · "+restaurantName(restaurant))
                .setItems(names.toArray(new String[0]),(d,n)->{
                    JSONObject row=choices.get(n);supplierId=row.optLong("id");supply=value(row,"name");showSetup();
                })
                .setNeutralButton("Изменить дату",(d,w)->picker(date)).setNegativeButton("Отмена",(d,w)->showSetup()).create();
            view.setOnCancelListener(window->showSetup());
            ui.showSalesDialog(view);
        });
    }
    private void openHistory(JSONObject row){
        resetDraft();restaurant=value(row,"restaurant");supplierId=row.optLong("supplier",0);supply=value(row,"supplier_name");
        viewedStatus=status(value(row,"status"));
        try{date=LocalDate.parse(value(row,"date"));}catch(Exception e){failure("Дата заказа недоступна.");return;}
        String batch=value(row,"batch");
        if(!batch.isEmpty())loadForm(batch);
    }
    private void loadForm(String batch){
        if(restaurant.isEmpty()||date==null||supplierId<=0)return;
        JSONObject args=fields("restaurant",restaurant,"date",date.toString(),"supplier",supplierId);
        if(batch!=null)try{args.put("batch",batch);}catch(JSONException impossible){return;}
        request(NativeHttp.Route.ORDERS_FORM,args,data->{
            if(data.optJSONArray("catalog")==null){failure("Бланк недоступен.");return;}
            form=data;readOnly=batch!=null||data.optBoolean("locked",true);
            display();
        });
    }
    private static String status(String key){
        switch(key){
            case "sent":return "Отправлен";
            case "shared":return "У поставщика";
            case "approved":return "Согласован";
            case "cancelled":return "Отменён";
            case "not_needed":return "Не требовался";
            case "adjusted_empty":return "Без позиций";
            default:return "На согласовании";
        }
    }
    private String restaurantName(String key){
        for(int i=0;i<restaurants.length();i++){
            JSONObject row=restaurants.optJSONObject(i);
            if(key.equals(value(row,"key")))return value(row,"name");
        }
        return "Ресторан";
    }
    private static String dateLabel(String iso){
        try{return LocalDate.parse(iso).format(RU_DATE);}catch(RuntimeException invalid){return "";}
    }
    private int dp(float x){return Math.round(x*ui.getResources().getDisplayMetrics().density);}
    private LinearLayout box(){LinearLayout v=new LinearLayout(ui);v.setOrientation(LinearLayout.VERTICAL);return v;}
    private LinearLayout horizontal(){
        LinearLayout v=new LinearLayout(ui);v.setGravity(Gravity.CENTER_VERTICAL);return v;
    }
    private void add(LinearLayout v,View child,int gap){
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(gap);v.addView(child,lp);
    }
    private TextView text(String copy,float size,int ink,boolean bold){
        TextView t=new TextView(ui);t.setText(copy);t.setTextSize(size);t.setTextColor(ink);
        t.setTypeface(ownerView?(bold?Typeface.DEFAULT_BOLD:Typeface.DEFAULT):(bold?style.bold:style.regular));
        if(!ownerView)t.setIncludeFontPadding(false);
        return t;
    }
    private GradientDrawable rounded(int fill,int outline,int radius){
        GradientDrawable bg=new GradientDrawable();bg.setColor(fill);bg.setCornerRadius(dp(radius));
        if(outline!=0)bg.setStroke(dp(1),outline);return bg;
    }
    private Button button(String label,Runnable onClick,boolean primary){
        Button b=new Button(ui);b.setAllCaps(false);b.setText(label);b.setTextSize(15);
        b.setMinHeight(dp(48));b.setTextColor(primary?WHITE:ownerView?RED:WorkspaceStyle.INK);
        if(!ownerView)b.setTypeface(style.bold);
        b.setBackground(new android.graphics.drawable.RippleDrawable(
            ColorStateList.valueOf(0x16912644),rounded(primary?(ownerView?RED:WorkspaceStyle.RED):WHITE,primary?0:(ownerView?BORDER:SHIFT_BORDER),13),null));
        if(label.startsWith("+"))b.setContentDescription(label.substring(1).trim());
        b.setOnClickListener(v->onClick.run());b.setEnabled(!busy);b.setAlpha(busy?.55f:1f);return b;
    }
    private void display(){
        if(territorial!=null){
            final Integer offset=next;
            territorial.render(history,busy,initialized,assigned,error,offset,()->{
                if(offset!=null)loadOwnerQueue(offset);
            });return;
        }
        LinearLayout root=box();root.setBackgroundColor(ownerView?PAPER:SHIFT_FIELD);
        LinearLayout brand=horizontal();brand.setPadding(dp(16),dp(6),dp(16),dp(5));
        if(ownerView){
            brand.addView(text("W | ",21,RED,true));TextView head=text("Заказы",21,INK,true);
            brand.addView(head,new LinearLayout.LayoutParams(0,-2,1));
            TextView out=text(form==null?"На портал":"Мои заказы",13,RED,true);
            out.setMinHeight(dp(44));out.setGravity(Gravity.CENTER);if(!busy)out.setOnClickListener(v->back());
            brand.addView(out);
        }else{
            View backButton=style.circle(R.drawable.ws_back,form==null?"Назад на главную":"Мои заказы",()->back());
            brand.addView(backButton);
            TextView heading=style.heading("Заказы",20);
            LinearLayout.LayoutParams headingSlot=new LinearLayout.LayoutParams(0,-2,1);
            headingSlot.leftMargin=dp(10);brand.addView(heading,headingSlot);
        }
        add(root,brand,0);
        scroll=new ScrollView(ui);scroll.setFillViewport(true);surface=box();
        surface.setPadding(dp(16),dp(5),dp(16),dp(17));scroll.addView(surface);
        root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        if(!error.isEmpty())add(surface,text(error,14,RED,true),8);
        if(ownerView)ownerLayout();else if(form==null)historyLayout();else{
            renderForm();
            if(!readOnly){
                LinearLayout footer=box();footer.setPadding(dp(15),dp(5),dp(15),dp(10));
                footer.setBackgroundColor(WHITE);
                LinearLayout tally=horizontal();
                tally.addView(text("Позиций в заказе",13,MUTED,true),new LinearLayout.LayoutParams(0,-2,1));
                draftCount=text("0",21,INK,true);tally.addView(draftCount);refreshDraftCount();
                add(footer,tally,0);
                add(footer,button(needsCheck?"Проверить «Мои заказы»":"Передать заказ",
                    needsCheck?()->{resetDraft();loadHistory(0);}:this::confirm,true),5);
                add(footer,text("Заказ уйдёт на согласование территориальному управляющему.",11,MUTED,false),5);
                add(root,footer,0);
            }
        }
        ui.setContentView(root);
    }
    private void loadOwnerQueue(int offset){
        request(NativeHttp.Route.ORDERS_OWNER_QUEUE,fields("offset",offset),data->{
            JSONArray rows=data.optJSONArray("orders");
            if(rows==null){failure("Не удалось открыть список заказов.");return;}
            if(offset==0)history=new JSONArray();
            for(int i=0;i<rows.length();i++)if(rows.optJSONObject(i)!=null)history.put(rows.optJSONObject(i));
            assigned=data.optBoolean("assigned");initialized=true;
            next=data.isNull("next_offset")?null:data.optInt("next_offset");
            display();
        });
    }
    private void ownerLayout(){
        add(surface,text("Сводка заказов",24,INK,true),7);
        add(surface,text("Только просмотр · закреплённые рестораны",13,MUTED,false),5);
        if(busy)add(surface,text("Загружаем заказы…",14,MUTED,false),10);
        if(initialized&&history.length()==0){
            add(surface,text(assigned?"Заказов пока нет":"Нет закреплённых ресторанов для заказов.",14,MUTED,false),10);
        }
        for(int i=0;i<history.length();i++){
            JSONObject row=history.optJSONObject(i);
            LinearLayout panel=box();panel.setPadding(dp(13),dp(10),dp(13),dp(10));
            panel.setBackground(rounded(WHITE,BORDER,14));
            add(panel,text(value(row,"name"),16,INK,true),0);
            String state=value(row,"status"),label;
            switch(state){
                case "submitted":label="На согласовании";break;
                case "approved":label="Согласован";break;
                case "sent":case "shared":label="Передан поставщику";break;
                case "cancelled":label="Отменён";break;
                default:label="Статус не указан";
            }
            add(panel,text(value(row,"date")+" · "+label,13,MUTED,false),5);
            add(panel,text("Заказов: "+row.optInt("received")+" · ожидается: "+row.optInt("missing_count"),13,MUTED,false),3);
            add(surface,panel,9);
        }
        if(!busy){
            if(next!=null){int offset=next;add(surface,button("Показать ещё",()->loadOwnerQueue(offset),false),12);}
            add(surface,button("Обновить",()->loadOwnerQueue(0),false),10);
        }
    }
    private void historyLayout(){
        add(surface,text("УПРАВЛЯЮЩИЙ СМЕНЫ",10,MUTED,true),4);
        add(surface,style.heading("Мои заказы",29),5);
        if(!banner.isEmpty()){
            TextView success=text(banner,13,WorkspaceStyle.GREEN,true);
            success.setPadding(dp(11),dp(9),dp(11),dp(9));success.setBackground(rounded(WorkspaceStyle.MINT,0,10));
            add(surface,success,8);
        }
        if(initialized){
            String where=restaurants.length()==1?value(restaurants.optJSONObject(0),"name"):"Закреплённые рестораны: "+restaurants.length();
            add(surface,text(where,13,MUTED,false),5);add(surface,button("+  Создать заказ",this::create,true),14);
        }
        add(surface,text("История заказов",16,INK,true),18);
        for(int i=0;i<history.length();i++){
            JSONObject row=history.optJSONObject(i);if(row==null)continue;
            LinearLayout panel=box();panel.setPadding(dp(12),dp(10),dp(12),dp(10));
            panel.setBackground(rounded(WHITE,SHIFT_BORDER,16));panel.setMinimumHeight(dp(64));
            LinearLayout first=horizontal();
            first.addView(text(value(row,"supplier_name"),15,INK,true),new LinearLayout.LayoutParams(0,-2,1));
            String key=value(row,"status");
            first.addView(statusChip(key));
            add(panel,first,0);String name=value(row,"restaurant_name");
            add(panel,text(name+" · "+dateLabel(value(row,"date")),13,MUTED,false),5);
            if(!busy){panel.setFocusable(true);panel.setOnClickListener(v->openHistory(row));}
            add(surface,panel,7);
        }
        if(busy)add(surface,text("Загружаем заказы…",13,MUTED,false),12);
        else if(history.length()==0&&error.isEmpty())add(surface,text("Пока нет заказов",14,MUTED,false),12);
        if(!busy&&next!=null&&next>0)add(surface,button("Показать ещё",()->loadHistory(next),false),9);
        if(!busy&&!error.isEmpty())add(surface,button("Обновить",()->{if(initialized)loadHistory(0);else start();},false),9);
    }
    private TextView statusChip(String key){
        boolean success="sent".equals(key)||"shared".equals(key), neutral="cancelled".equals(key)||"not_needed".equals(key)||"adjusted_empty".equals(key);
        boolean approved="approved".equals(key);
        return style.chip(status(key),success?WorkspaceStyle.GREEN:neutral?MUTED:approved?WorkspaceStyle.BLUE:WorkspaceStyle.AMBER,
            success?WorkspaceStyle.MINT:neutral?SHIFT_FIELD:approved?WorkspaceStyle.SKY:WorkspaceStyle.CREAM);
    }
    private void renderForm(){
        add(surface,text("УПРАВЛЯЮЩИЙ СМЕНЫ",10,MUTED,true),3);
        add(surface,style.heading(readOnly?"Заказ":"Новый заказ",29),5);
        LinearLayout ctx=horizontal();ctx.setPadding(dp(11),dp(9),dp(11),dp(9));
        ctx.setBackground(rounded(WHITE,SHIFT_BORDER,16));
        LinearLayout copy=box();
        add(copy,text(supply,16,INK,true),0);
        add(copy,text(restaurantName(restaurant)+" · "+date.format(RU_DATE),12,MUTED,false),4);
        ctx.addView(copy,new LinearLayout.LayoutParams(0,-2,1));
        if(!readOnly){
            Button change=button("Изменить выбор",()->{
                if(amounts.isEmpty())create();else dialog("Изменить выбор?","Введённые количества не будут перенесены в другой бланк.",
                    "Продолжить",this::create);
            },false);
            change.setTextSize(11);change.setPadding(dp(7),dp(3),dp(7),dp(3));change.setMinimumWidth(0);
            change.setBackground(rounded(SHIFT_FIELD,SHIFT_BORDER,11));ctx.addView(change);
        }
        add(surface,ctx,10);
        if(readOnly&& !viewedStatus.isEmpty())add(surface,text(viewedStatus+" · Только просмотр",12,MUTED,true),8);
        if(busy)add(surface,text("Передаём заказ…",13,MUTED,false),8);
        LinearLayout catalog=box();catalog.setBackground(rounded(WHITE,SHIFT_BORDER,17));
        add(surface,catalog,10);
        LinearLayout title=box();title.setPadding(dp(11),dp(11),dp(11),dp(8));
        add(title,style.heading("Позиции заказа",18),0);
        if(!readOnly)add(title,text("Пусто или 0: позиция не попадёт в заказ.",12,MUTED,false),4);
        EditText search=new EditText(ui);search.setSingleLine(true);search.setTextSize(16);search.setTypeface(style.regular);
        search.setHint("Название или код товара");search.setContentDescription("Поиск по названию или коду");
        search.setPadding(dp(12),0,dp(12),0);search.setMinHeight(dp(46));search.setBackground(rounded(SHIFT_FIELD,SHIFT_BORDER,11));
        search.setText(filter);add(title,search,8);add(catalog,title,0);
        LinearLayout captions=horizontal();captions.setPadding(dp(10),dp(6),dp(10),dp(6));captions.setBackgroundColor(SHIFT_FIELD);
        captions.addView(text("Товар",11,MUTED,true),new LinearLayout.LayoutParams(0,-2,1));
        captions.addView(text("Ед.",11,MUTED,true),new LinearLayout.LayoutParams(dp(57),-2));
        captions.addView(text("Кол-во",11,MUTED,true),new LinearLayout.LayoutParams(dp(56),-2));add(catalog,captions,0);
        entries=box();add(catalog,entries,0);
        search.addTextChangedListener(watch(v->{filter=v;visibleLimit=40;renderItems();}));
        renderItems();surface.setFocusableInTouchMode(true);surface.requestFocus();
    }
    private TextWatcher watch(java.util.function.Consumer<String> action){
        return new TextWatcher(){
            public void beforeTextChanged(CharSequence s,int start,int count,int after){}
            public void onTextChanged(CharSequence s,int start,int before,int count){}
            public void afterTextChanged(Editable e){action.accept(e.toString());}
        };
    }
    private void renderItems(){
        entries.removeAllViews();
        JSONArray catalog=form.optJSONArray("catalog");
        String q=filter.trim().toLowerCase(new Locale("ru"));int found=0;
        for(int i=0;i<catalog.length();i++){
            JSONObject item=catalog.optJSONObject(i);String sku=value(item,"sku"),label=value(item,"name");
            String article=value(item,"article");if(article.isEmpty())article=sku;
            if(sku.isEmpty()||!((label+" "+article+" "+sku).toLowerCase(new Locale("ru"))).contains(q))continue;
            if(++found<=visibleLimit){if(entries.getChildCount()>0)entries.addView(style.divider());add(entries,product(item,label,article,sku),0);}
        }
        if(found==0)add(entries,text("Ничего не найдено",13,MUTED,false),12);
        if(found>visibleLimit)add(entries,button("Показать ещё",()->{visibleLimit+=40;renderItems();},false),8);
    }
    private View product(JSONObject item,String label,String article,String sku){
        LinearLayout row=horizontal();row.setPadding(dp(10),dp(5),dp(10),dp(5));
        LinearLayout info=box();add(info,text(label,14,INK,true),0);
        String sub=article;String price=value(item,"price");if(!price.isEmpty())sub+=" · "+price+" ₽";
        add(info,text(sub,11,MUTED,false),3);
        row.addView(info,new LinearLayout.LayoutParams(0,-2,1));
        String unit=value(item,"unit");
        JSONArray suffix=item.optJSONArray("suffixes");
        boolean blocked=item.optBoolean("blocked")||unit.isEmpty()&&(suffix==null||suffix.length()==0);
        if(!readOnly&&blocked)add(info,text("Позиция недоступна",11,MUTED,false),3);
        String stored=readOnly?value(form.optJSONObject("quantities"),sku):amounts.getOrDefault(sku,"");
        String[] parts=stored.split(" ",2);
        String selected=readOnly&&parts.length>1?parts[1]:suffixes.getOrDefault(sku,"");
        if(!readOnly&&!blocked&&suffix!=null&&suffix.length()>0){
            ArrayList<String> values=new ArrayList<>();values.add("");
            for(int i=0;i<suffix.length();i++)values.add(suffix.optString(i));
            Button select=button(selected.isEmpty()?(unit.isEmpty()?"Ед.":unit):selected,()->{
                ArrayList<String> labels=new ArrayList<>(values);
                labels.set(0,unit.isEmpty()?"Выбрать единицу":unit);
                AlertDialog d=new AlertDialog.Builder(ui).setTitle("Единица · "+label)
                    .setItems(labels.toArray(new String[0]),(dialog,n)->{suffixes.put(sku,values.get(n));renderItems();})
                    .setNegativeButton("Отмена",null).create();
                ui.showSalesDialog(d);
            },false);select.setContentDescription("Единица заказа: "+label);
            select.setTextSize(12);select.setPadding(dp(3),0,dp(3),0);select.setMinimumWidth(0);
            row.addView(select,new LinearLayout.LayoutParams(dp(52),-2));
            View gap=new View(ui);row.addView(gap,new LinearLayout.LayoutParams(dp(5),1));
        }else{
            TextView u=text(selected.isEmpty()?unit:selected,12,MUTED,true);u.setGravity(Gravity.CENTER);
            row.addView(u,new LinearLayout.LayoutParams(dp(57),-2));
        }
        EditText amount=new EditText(ui);amount.setSingleLine(true);amount.setTextSize(16);amount.setTypeface(style.regular);amount.setGravity(Gravity.END|Gravity.CENTER_VERTICAL);
        amount.setInputType(InputType.TYPE_CLASS_NUMBER|InputType.TYPE_NUMBER_FLAG_DECIMAL);
        amount.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(10)});
        amount.setContentDescription("Количество: "+label);
        amount.setHint("0");amount.setText(parts[0]);amount.setPadding(dp(6),0,dp(6),0);amount.setMinHeight(dp(44));
        amountState(amount,parts[0],readOnly);
        amount.setEnabled(!readOnly&&!blocked&&!busy);
        amount.addTextChangedListener(watch(v->{
            String normalized=v.trim();if(normalized.isEmpty())amounts.remove(sku);else amounts.put(sku,normalized);
            amountState(amount,normalized,readOnly);refreshDraftCount();
        }));
        row.addView(amount,new LinearLayout.LayoutParams(dp(56),-2));return row;
    }
    private static boolean positive(String value){
        String n=value.replace(',','.');
        return n.matches("[0-9]{1,6}(\\.[0-9]{1,3})?")&&new java.math.BigDecimal(n).signum()>0;
    }
    private void amountState(EditText input,String value,boolean locked){
        boolean filled=!locked&&positive(value);
        input.setBackground(rounded(filled?0xfffff8f9:locked?SHIFT_FIELD:WHITE,filled?0xffe4a6b0:SHIFT_BORDER,9));
        input.setTextColor(filled?0xffad1432:INK);input.setTypeface(filled?style.bold:style.regular);
    }
    private void refreshDraftCount(){
        if(draftCount==null)return;
        int n=0;for(String value:amounts.values())if(positive(value))n++;
        draftCount.setText(String.valueOf(n));draftCount.setContentDescription("Позиций в заказе: "+n);
    }
    private void confirm(){
        if(readOnly||busy||needsCheck||form==null||submitReview!=null&&submitReview.isShowing())return;
        JSONObject quantity=new JSONObject();JSONArray catalog=form.optJSONArray("catalog");
        try{
            for(int i=0;i<catalog.length();i++){
                JSONObject item=catalog.optJSONObject(i);String key=value(item,"sku");
                if(item==null||!amounts.containsKey(key))continue;
                String raw=amounts.get(key).replace(',','.');
                if(!raw.matches("[0-9]{1,6}(\\.[0-9]{1,3})?")){
                    error="Проверь количество: "+value(item,"name");display();return;
                }
                if(new java.math.BigDecimal(raw).signum()==0)continue;
                String suffix=suffixes.getOrDefault(key,"");
                if(suffix.isEmpty()&&value(item,"unit").isEmpty()){
                    error="Выбери единицу для позиции: "+value(item,"name");display();return;
                }
                quantity.put(key,raw+(suffix.isEmpty()?"":" "+suffix));
            }
        }catch(JSONException impossible){return;}
        if(quantity.length()==0){failure("Укажи количество хотя бы в одной позиции.");return;}
        JSONObject requestBody=fields("restaurant",restaurant,"supplier",supplierId,"date",date.toString(),
            "version",value(form,"version"),"replacement_of",form.opt("replacement_of")==null?JSONObject.NULL:form.opt("replacement_of"),
            "quantities",quantity);
        LinearLayout preview=box();preview.setPadding(dp(18),0,dp(18),dp(4));
        add(preview,text(restaurantName(restaurant)+" · "+supply+" · "+date.format(RU_DATE),13,MUTED,false),3);
        for(int i=0;i<catalog.length();i++){
            JSONObject item=catalog.optJSONObject(i);String sku=value(item,"sku");
            if(!quantity.has(sku))continue;
            String[] parts=value(quantity,sku).split(" ",2);
            LinearLayout line=horizontal();line.setPadding(0,dp(8),0,dp(8));
            line.addView(text(value(item,"name"),14,INK,false),new LinearLayout.LayoutParams(0,-2,1));
            line.addView(text(parts[0]+" "+(parts.length>1?parts[1]:value(item,"unit")),14,INK,true));
            add(preview,line,0);preview.addView(style.divider());
        }
        add(preview,text("После передачи изменить заказ нельзя. Поставщику он напрямую не отправляется.",12,MUTED,false),9);
        ScrollView body=SalesDialog.scrollBody(ui);body.addView(preview);
        submitReview=new AlertDialog.Builder(ui).setTitle("Передать заказ ТУ?").setView(body)
            .setNegativeButton("Вернуться к бланку",null).setPositiveButton("Передать заказ",(v,w)->{
                if(busy||readOnly||needsCheck||form==null)return;
                request(NativeHttp.Route.ORDERS_SUBMIT,requestBody,data->{
                    if(!data.optBoolean("submitted")){needsCheck=true;failure("Проверь статус заказа в списке.");return;}
                    resetDraft();banner="Заказ передан на согласование";loadHistory(0);
                });
            }).create();
        ui.showSalesDialog(submitReview);
    }
    private void dialog(String title,String message,String action,Runnable confirmed){
        AlertDialog d=new AlertDialog.Builder(ui).setTitle(title).setMessage(message).setNegativeButton("Отмена",null)
            .setPositiveButton(action,(v,w)->confirmed.run()).create();
        ui.showSalesDialog(d);
    }
}

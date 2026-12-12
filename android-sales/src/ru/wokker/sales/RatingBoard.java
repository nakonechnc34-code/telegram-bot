package ru.wokker.sales;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.Button;
import android.widget.HorizontalScrollView;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.text.Collator;
import java.text.NumberFormat;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;
import java.util.HashSet;
import org.json.JSONArray;
import org.json.JSONObject;
import java.util.Locale;

/** Native rating layout. It accepts actual server values; never creates demo facts. */
final class RatingBoard extends LinearLayout {
    private static final String[] TABS = {"Закуски", "Допы", "Топпинг", "Лимонады"};
    private static final int PAPER=0xffefebea, INK=0xff201e1e, MUTED=0xff656160, RED=0xff9c2636,
        LINE=0xffe8e4e2, LIGHT=0xfff9f1ef, GREEN=0xff216147, WHITE=Color.WHITE;
    private static final Locale RU = new Locale("ru", "RU");
    private final OnCategory categoryChange;
    private int category;
    private Integer goal;
    private List<Entry> facts = Collections.emptyList();
    private boolean descending = true;
    private String empty = "Рейтинг ещё не подключён.";

    interface OnCategory { void select(int category); }

    static final class Entry {
        final String name;
        final Integer quantity;
        Entry(String name, Integer quantity) { this.name = name; this.quantity = quantity; }
    }

    static final class Model {
        final Integer goal;
        final List<Entry> entries;
        final String message;
        final boolean holes;
        Model(Integer goal,List<Entry> entries,String message,boolean holes){
            this.goal=goal;this.entries=entries;this.message=message;this.holes=holes;
        }
    }

    private static Integer quantity(JSONObject row,String field,int limit) throws Exception {
        Object value=row.get(field);
        if(value==JSONObject.NULL)return null;
        if(!(value instanceof Integer)&&!(value instanceof Long))throw new java.io.IOException("Invalid rating quantity");
        long n=((Number)value).longValue();
        if(n < -limit || n > limit)throw new java.io.IOException("Invalid rating quantity");
        return (int)n;
    }

    static Model decode(JSONObject data,String category) throws Exception {
        if(!data.optBoolean("success") || !category.equals(data.getString("category"))
                || !(data.get("configured") instanceof Boolean))
            throw new java.io.IOException("Unexpected rating reply");
        boolean configured=data.getBoolean("configured");
        Integer goal=quantity(data,"period_goal",3_000_000);
        if(goal!=null&&goal<1)throw new java.io.IOException("Invalid rating goal");
        JSONArray rows=data.getJSONArray("rows");
        if(rows.length()>500)throw new java.io.IOException("Too many restaurants");
        List<Entry> entries=new ArrayList<>();
        HashSet<String> keys=new HashSet<>();
        boolean missing=false;
        for(int i=0;i<rows.length();i++){
            JSONObject row=rows.getJSONObject(i);
            String key=row.getString("key"),name=row.getString("name");
            if(key.isEmpty()||key.length()>150||name.trim().isEmpty()||name.length()>250||!keys.add(key))
                throw new java.io.IOException("Invalid restaurant");
            Integer count=quantity(row,"quantity",300_000_000);
            if(!configured&&count!=null)throw new java.io.IOException("Unexpected rating quantity");
            missing|=count==null;
            entries.add(new Entry(name,count));
        }
        String message=configured?"Нет доступных ресторанов.":"Товары категории или кассовый канал ещё не настроены.";
        return new Model(goal,entries,message,missing&&configured);
    }

    RatingBoard(Context c, int category, OnCategory onCategory) {
        super(c);
        this.category = Math.max(0, Math.min(category, TABS.length-1));
        this.categoryChange = onCategory;
        setOrientation(VERTICAL);
        paint();
    }

    void update(Integer goal, List<Entry> entries, String empty) {
        this.goal = goal;
        this.facts = new ArrayList<>(entries);
        this.empty = empty;
        paint();
    }

    private int dp(float px) { return Math.round(px*getResources().getDisplayMetrics().density); }
    private GradientDrawable surface(int fill, int radius, boolean stroke) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(fill); d.setCornerRadius(dp(radius)); if(stroke)d.setStroke(dp(1),LINE);
        return d;
    }
    private TextView label(String t, int size, int color, boolean bold) {
        TextView v=new TextView(getContext());
        v.setText(t); v.setTextSize(size); v.setTextColor(color);
        if(bold)v.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        return v;
    }
    private LinearLayout row() {
        LinearLayout row = new LinearLayout(getContext());
        row.setOrientation(HORIZONTAL); row.setGravity(Gravity.CENTER_VERTICAL); return row;
    }
    private LinearLayout.LayoutParams stretched() { return new LayoutParams(0,-2,1); }
    private void block(View view,int gap) {
        LinearLayout.LayoutParams lp=new LayoutParams(-1,-2);lp.topMargin=dp(gap);addView(view,lp);
    }
    private void line(LinearLayout parent){
        View line = new View(getContext()); line.setBackgroundColor(LINE);
        parent.addView(line,new LayoutParams(-1, dp(1)));
    }
    private String number(int n) { return NumberFormat.getIntegerInstance(RU).format(n); }
    private int tone(int n){
        if(goal==null || goal<1)return INK;
        if(n>=goal)return GREEN;
        double t=Math.max(0, (double)n/goal);
        double[] limit={0,.42,.67,.85,1};
        int[] colors={0xff9c2636,0xff8f4825,0xff805713,0xff596524,GREEN};
        int i=0;while(i<3&&t>=limit[i+1])i++;
        double f=(t-limit[i])/(limit[i+1]-limit[i]);
        int a=colors[i],b=colors[i+1];
        return Color.rgb((int)Math.round(Color.red(a)+(Color.red(b)-Color.red(a))*f),
                         (int)Math.round(Color.green(a)+(Color.green(b)-Color.green(a))*f),
                         (int)Math.round(Color.blue(a)+(Color.blue(b)-Color.blue(a))*f));
    }

    private void paint() {
        removeAllViews();
        HorizontalScrollView bar = new HorizontalScrollView(getContext());
        bar.setHorizontalScrollBarEnabled(false);
        bar.setFillViewport(true);
        bar.setBackground(surface(PAPER, 11, false));
        LinearLayout choices=row();choices.setPadding(dp(3),0,dp(3),0);bar.addView(choices);
        for(int i=0;i<TABS.length;i++){
            int next=i; boolean selected=category==i;
            Button b=new Button(getContext());
            b.setText(TABS[i]);b.setAllCaps(false);b.setTextSize(12);b.setSelected(selected);
            b.setTextColor(selected?RED:MUTED);b.setTypeface(Typeface.DEFAULT,Typeface.BOLD);
            b.setGravity(Gravity.CENTER);b.setMinWidth(0);b.setMinimumWidth(0);b.setSingleLine(true);
            b.setPadding(dp(9),0,dp(9),0);b.setStateListAnimator(null);
            b.setBackground(new RippleDrawable(ColorStateList.valueOf(0x169c2636),
                selected?surface(WHITE,9,true):null,surface(WHITE,9,false)));
            LinearLayout.LayoutParams lp=new LayoutParams(-2,dp(46),1);
            lp.setMargins(dp(2),dp(3),dp(2),dp(3));choices.addView(b,lp);
            b.setOnClickListener(v->{
                if(category==next)return;
                category=next;
                update(null,Collections.emptyList(),"Данные категории ещё не получены.");
                if(categoryChange!=null)categoryChange.select(next);
            });
        }
        block(bar,8);
        LinearLayout target=row();target.setPadding(dp(14),dp(13),dp(14),dp(13));target.setBackground(surface(LIGHT,12,false));
        target.addView(label("Цель на ресторан",14,INK,true),stretched());
        target.addView(label(goal==null?"—":number(goal)+" шт.",23,INK,true));block(target,12);
        LinearLayout table=new LinearLayout(getContext());table.setOrientation(VERTICAL);
        table.setBackground(surface(WHITE,14,true));table.setPadding(dp(14),dp(5),dp(14),dp(4));block(table,12);
        LinearLayout header=row();header.setMinimumHeight(dp(44));header.addView(label("Ресторан",12,MUTED,true),stretched());
        Button sort=new Button(getContext());sort.setAllCaps(false);sort.setTextSize(12);
        sort.setText(descending?"Продано ↓":"Продано ↑");sort.setTextColor(INK);sort.setStateListAnimator(null);
        sort.setContentDescription(descending?"Продано, от большего к меньшему":"Продано, от меньшего к большему");
        sort.setBackground(surface(WHITE,9,false));sort.setPadding(dp(8),0,0,0);sort.setMinimumHeight(dp(44));
        sort.setEnabled(!facts.isEmpty());sort.setOnClickListener(v->{descending=!descending;paint();});
        header.addView(sort,new LayoutParams(-2,dp(44)));table.addView(header);
        line(table);
        if(facts.isEmpty()){
            TextView note=label(empty,13,MUTED,false);note.setPadding(0,dp(14),0,dp(14));table.addView(note);return;
        }
        List<Entry> sorted=new ArrayList<>(facts);Collator names=Collator.getInstance(RU);
        sorted.sort((a,b)->{
            if(a.quantity==null || b.quantity==null) {
                if(a.quantity!=b.quantity)return a.quantity==null?1:-1;
            }else{
                int order=descending?Integer.compare(b.quantity,a.quantity):Integer.compare(a.quantity,b.quantity);
                if(order!=0)return order;
            }
            return names.compare(a.name,b.name);
        });
        for(int i=0;i<sorted.size();i++){
            Entry e=sorted.get(i);LinearLayout item=row();item.setMinimumHeight(dp(48));
            item.addView(label(e.name,14,INK,true),stretched());
            TextView value=label(e.quantity==null?"Нет данных":number(e.quantity),
                 e.quantity==null?11:21,e.quantity==null?MUTED:tone(e.quantity),e.quantity!=null);
            item.addView(value);
            if(e.quantity!=null){
                TextView unit=label("шт.",11,MUTED,false);unit.setPadding(dp(5),0,0,0);item.addView(unit);
            }
            table.addView(item);if(i+1<sorted.size())line(table);
        }
        if(!empty.equals("Нет доступных ресторанов.")&&!empty.isEmpty()){
            TextView note=label(empty,12,MUTED,false);note.setPadding(0,dp(9),0,dp(9));table.addView(note);
        }
    }
}

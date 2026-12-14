package ru.wokker.nativepilot;

import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.text.Collator;
import java.text.NumberFormat;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.function.Function;
import org.json.JSONObject;

/** Native counterpart of the approved mobile Sales comparison table. */
final class SalesComparisonTable {
    private static final int INK=0xff172338, MUTED=0xff4f6077, LINE=0xffdce7f1,
        PANEL=0xffedf4fb, RED=0xff932435, GREEN=0xff16704b;
    private static final Locale RU=new Locale("ru");
    private static final float[] WIDTHS={.29f,.2367f,.2367f,.2366f};
    private final Context ui;
    private final Function<Double,String> format;
    private final Function<Double,String> formatDelta;
    private final boolean percentPoints;
    private final String key;
    private final List<JSONObject> source;
    private final Collator alphabet=Collator.getInstance(RU);
    private boolean byDifference,descending=true;
    private LinearLayout rows;
    private TextView sortCurrent,sortDifference;

    SalesComparisonTable(Context ui,String key,List<JSONObject> source,Function<Double,String> format,
        Function<Double,String> formatDelta,boolean percentPoints){
        this.ui=ui;this.key=key;this.source=source;this.format=format;this.formatDelta=formatDelta;this.percentPoints=percentPoints;
    }
    private int dp(float v){return Math.round(v*ui.getResources().getDisplayMetrics().density);}
    private LinearLayout bar(){LinearLayout b=new LinearLayout(ui);b.setGravity(Gravity.CENTER_VERTICAL);b.setBaselineAligned(false);return b;}
    private LinearLayout col(){LinearLayout b=new LinearLayout(ui);b.setOrientation(LinearLayout.VERTICAL);return b;}
    private void add(LinearLayout p,View v,int gap){
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(gap);p.addView(v,lp);
    }
    private TextView txt(String value,float size,int color,int weight,int gravity){
        TextView t=new TextView(ui);t.setText(value);t.setTextSize(size);t.setTextColor(color);t.setGravity(gravity);
        t.setTypeface(SalesControls.weight(weight));t.setIncludeFontPadding(false);
        t.setBreakStrategy(android.text.Layout.BREAK_STRATEGY_SIMPLE);
        t.setHyphenationFrequency(android.text.Layout.HYPHENATION_FREQUENCY_NONE);return t;
    }
    private void cell(LinearLayout line,View child,int i){
        child.setPadding(dp(3),dp(5),dp(3),dp(5));
        line.addView(child,new LinearLayout.LayoutParams(0,-2,WIDTHS[i]));
    }
    private int tone(Double difference){return difference==null||difference==0?INK:difference>0?GREEN:RED;}
    private Double val(JSONObject item,String side){return PilotData.value(PilotData.obj(item,side),key);}
    private static Double difference(Double now,Double prior){return now==null||prior==null?null:now-prior;}
    private String signed(Double value){return value==null?"—":(value>0?"+":"")+formatDelta.apply(value);}
    private String relative(Double now,Double prior){
        Double d=difference(now,prior);
        if(percentPoints||d==null||prior<=0)return null;
        NumberFormat f=NumberFormat.getNumberInstance(RU);f.setMaximumFractionDigits(1);
        return (d>0?"+":"")+f.format(d*100/prior)+"%";
    }
    private void divider(LinearLayout group){
        View line=new View(ui);line.setBackgroundColor(LINE);group.addView(line,new LinearLayout.LayoutParams(-1,dp(1)));
    }
    private LinearLayout deltaCell(Double now,Double prior,float size,int gravity){
        LinearLayout content=col();Double d=difference(now,prior);
        add(content,txt(signed(d),size,tone(d),650,gravity),0);
        String ratio=relative(now,prior);
        if(ratio!=null)add(content,txt(ratio,11,MUTED,500,gravity),2);
        return content;
    }
    void addTo(LinearLayout content,String title,Double now,Double prior){
        LinearLayout card=col();
        GradientDrawable bg=new GradientDrawable();bg.setColor(PANEL);bg.setStroke(dp(1),LINE);bg.setCornerRadius(dp(13));
        card.setBackground(bg);card.setPadding(dp(10),dp(9),dp(10),dp(9));
        add(card,txt(title,13,INK,700,Gravity.START),0);
        LinearLayout summary=bar();
        String[] parts={"Сейчас","Было","Разница"};
        for(int i=0;i<3;i++){
            LinearLayout section=col();
            add(section,txt(parts[i],11,MUTED,550,Gravity.START),0);
            if(i==2)add(section,deltaCell(now,prior,13,Gravity.START),3);
            else add(section,txt(format.apply(i==0?now:prior),13,INK,650,Gravity.START),3);
            LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(0,-2,1);if(i>0)lp.leftMargin=dp(7);
            summary.addView(section,lp);
        }
        add(card,summary,7);add(content,card,6);
        LinearLayout head=bar();
        TextView restaurant=txt("Ресторан",12,MUTED,650,Gravity.START);
        SalesControls.fitSingleLine(restaurant,12);cell(head,restaurant,0);
        sortCurrent=sortControl("Сейчас",false);cell(head,sortCurrent,1);
        cell(head,txt("Было",12,MUTED,650,Gravity.END),2);
        sortDifference=sortControl("Разница",true);cell(head,sortDifference,3);
        add(content,head,0);rows=col();add(content,rows,0);paint();
    }
    private TextView sortControl(String label,boolean difference){
        TextView v=txt(label,12,MUTED,650,Gravity.END|Gravity.CENTER_VERTICAL);v.setMinimumHeight(dp(44));SalesControls.fitSingleLine(v,12);v.setFocusable(true);SalesControls.press(v);
        v.setOnClickListener(clicked->{
            if(byDifference==difference)descending=!descending;
            else{byDifference=difference;descending=!difference;}
            paint();
        });
        v.setAccessibilityDelegate(new View.AccessibilityDelegate(){
            @Override public void onInitializeAccessibilityNodeInfo(View host,AccessibilityNodeInfo info){
                super.onInitializeAccessibilityNodeInfo(host,info);info.setClassName("android.widget.Button");info.setSelected(byDifference==difference);
            }
        });
        return v;
    }
    private void sortState(TextView view,boolean active,String label){
        view.setSelected(active);view.setTextColor(active?RED:MUTED);
        int flags=view.getPaintFlags();
        view.setPaintFlags(active?flags|android.graphics.Paint.UNDERLINE_TEXT_FLAG:flags&~android.graphics.Paint.UNDERLINE_TEXT_FLAG);
        view.setContentDescription(active?label+", "+(descending?"по убыванию":"по возрастанию"):label+", сортировать");
    }
    private void paint(){
        sortState(sortCurrent,!byDifference,"Сейчас");sortState(sortDifference,byDifference,"Разница");
        Comparator<Double> order=descending?Comparator.reverseOrder():Comparator.naturalOrder();
        List<JSONObject> entries=new ArrayList<>(source);
        entries.sort((a,b)->{
            Double av=val(a,"current"),bv=val(b,"current");
            if(byDifference){av=difference(av,val(a,"previous"));bv=difference(bv,val(b,"previous"));}
            int d=Comparator.nullsLast(order).compare(av,bv);
            return d!=0?d:alphabet.compare(a.optString("name"),b.optString("name"));
        });
        rows.removeAllViews();
        if(entries.isEmpty()){add(rows,txt("Нет данных по ресторанам.",13,MUTED,500,Gravity.START),8);return;}
        float font=Math.max(11.5f,Math.min(13.75f,ui.getResources().getConfiguration().screenWidthDp*.0335f));
        for(JSONObject restaurant:entries){
            divider(rows);LinearLayout item=bar();
            Double now=val(restaurant,"current"),prior=val(restaurant,"previous");
            cell(item,txt(restaurant.optString("name","Ресторан"),font,INK,650,Gravity.START),0);
            cell(item,txt(format.apply(now),font,INK,500,Gravity.END),1);
            cell(item,txt(format.apply(prior),font,INK,500,Gravity.END),2);
            cell(item,deltaCell(now,prior,font,Gravity.END),3);add(rows,item,0);
        }
    }
}

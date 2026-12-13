package ru.wokker.nativepilot;

import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.graphics.drawable.InsetDrawable;
import android.graphics.drawable.Drawable;
import android.os.Build;
import android.text.TextUtils;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.*;
import java.util.function.IntConsumer;

/** Native equivalents of the iPhone Sales controls, without the Android Button theme/insets. */
final class SalesControls {
    static final int PAPER=Color.WHITE, INK=0xff172338, MUTED=0xff4f6077, BRAND=0xff932435,
        LINE=0xffdce5ef, SOFT=0xfff8e9ed;
    private final Context context;
    SalesControls(Context context){this.context=context;}
    int dp(float d){return Math.round(d*context.getResources().getDisplayMetrics().density);}
    static Typeface weight(int value){
        return Build.VERSION.SDK_INT>=28?Typeface.create(Typeface.create("sans-serif",0),value,false):
            Typeface.create(value>=700?"sans-serif-medium":"sans-serif",0);
    }
    private GradientDrawable fill(int color,int edge,int radius){
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));if(edge!=0)d.setStroke(dp(1),edge);return d;
    }
    private void state(View v,int background,int border,int radius){state(v,background,border,radius,0);}
    private Drawable inset(Drawable content,int vertical){
        return vertical==0?content:new InsetDrawable(content,0,dp(vertical),0,dp(vertical));
    }
    private void state(View v,int background,int border,int radius,int vertical){
        StateListDrawable list=new StateListDrawable();
        list.addState(new int[]{android.R.attr.state_focused},inset(fill(background,BRAND,radius),vertical));
        list.addState(new int[]{},inset(fill(background,border,radius),vertical));v.setBackground(list);
    }
    private void button(View view,boolean selected,Runnable callback){
        view.setSelected(selected);view.setFocusable(true);view.setOnClickListener(v->callback.run());
        view.setAccessibilityDelegate(new View.AccessibilityDelegate(){
            @Override public void onInitializeAccessibilityNodeInfo(View host,AccessibilityNodeInfo info){
                super.onInitializeAccessibilityNodeInfo(host,info);info.setClassName("android.widget.Button");info.setSelected(host.isSelected());
            }
        });
    }
    static void fitSingleLine(TextView text,float max){
        text.setMaxLines(1);
        text.setHorizontallyScrolling(false);
        android.util.DisplayMetrics metrics=text.getResources().getDisplayMetrics();
        int high=Math.max(2,Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP,max,metrics)));
        int low=Math.min(high-1,Math.max(1,Math.round(TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP,9,metrics))));
        text.setAutoSizeTextTypeUniformWithConfiguration(low,high,1,TypedValue.COMPLEX_UNIT_PX);
    }
    private TextView text(String title,float size,int ink,int value){
        TextView t=new TextView(context);t.setText(title);t.setGravity(Gravity.CENTER);t.setTextSize(size);t.setTextColor(ink);
        t.setTypeface(weight(value));t.setIncludeFontPadding(false);return t;
    }
    static void stack(LinearLayout group,View v,int top){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=top;group.addView(v,p);
    }
    LinearLayout segments(String[] titles,int selected,boolean mix,IntConsumer change){
        LinearLayout group=new LinearLayout(context);group.setGravity(Gravity.CENTER_VERTICAL);group.setBaselineAligned(false);
        group.setBackground(inset(fill(mix?0xffeef0f4:0xffe8eef5,0,mix?20:12),mix?6:0));
        group.setPadding(dp(mix?2:3),dp(mix?2:3),dp(mix?2:3),dp(mix?2:3));
        float width=context.getResources().getConfiguration().screenWidthDp;
        float size=mix?14f:Math.max(12f,Math.min(15f,width*.038f));
        for(int i=0;i<titles.length;i++){
            int index=i;
            boolean active=i==selected;
            TextView t=text(titles[i],size,active?BRAND:mix?MUTED:0xff554b54,mix?700:650);
            t.setPadding(dp(mix?5:1),dp(4),dp(mix?5:1),dp(4));t.setMinHeight(dp(mix?40:44));if(mix)t.setMaxLines(2);else fitSingleLine(t,size);
            state(t,active?PAPER:Color.TRANSPARENT,0,mix?18:9,mix?6:0);if(active)t.setElevation(dp(1));
            button(t,active,()->change.accept(index));
            LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-1,1);
            if(i>0)p.leftMargin=dp(mix?0:2);group.addView(t,p);
        }
        return group;
    }
    LinearLayout categories(String[] titles,int selected,IntConsumer change){
        if(context.getResources().getConfiguration().screenWidthDp>=360&&
                context.getResources().getConfiguration().fontScale<=1.2f)
            return segments(titles,selected,false,change);
        LinearLayout items=new LinearLayout(context);
        items.setOrientation(LinearLayout.VERTICAL);
        for(int start=0;start<titles.length;start+=2){
            final int offset=start;
            String[] pair=java.util.Arrays.copyOfRange(titles,start,Math.min(start+2,titles.length));
            stack(items,segments(pair,selected-start,false,i->change.accept(offset+i)),start==0?0:dp(2));
        }
        return items;
    }
    LinearLayout filters(String restaurants,boolean busy,boolean custom,Runnable onRestaurants,Runnable onDates){
        LinearLayout row=new LinearLayout(context);row.setGravity(Gravity.CENTER_VERTICAL);row.setBaselineAligned(false);
        LinearLayout left=filter(restaurants,R.drawable.sales_filter_shop,false,onRestaurants);
        left.setEnabled(!busy);if(busy)left.setAlpha(.55f);
        LinearLayout right=filter("Свои даты",R.drawable.sales_filter_calendar,custom,onDates);
        row.addView(left,new LinearLayout.LayoutParams(0,-1,1.3f));
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-1,1);p.leftMargin=dp(8);row.addView(right,p);return row;
    }
    private LinearLayout filter(String label,int icon,boolean selected,Runnable callback){
        LinearLayout view=new LinearLayout(context);view.setGravity(Gravity.CENTER);view.setMinimumHeight(dp(44));view.setPadding(dp(6),dp(6),dp(6),dp(6));
        state(view,selected?SOFT:PAPER,selected?0xffe4c4ca:LINE,13);button(view,selected,callback);view.setContentDescription(label);
        ImageView image=new ImageView(context);image.setImageResource(icon);image.setColorFilter(selected?BRAND:MUTED);
        image.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        view.addView(image,new LinearLayout.LayoutParams(dp(18),dp(18)));
        TextView t=text(label,14,selected?BRAND:INK,650);
        android.content.res.Configuration config=context.getResources().getConfiguration();
        boolean wrap=config.screenWidthDp<=350&&config.fontScale>1.2f;
        if(wrap){view.setMinimumHeight(dp(48));t.setMaxLines(2);t.setBreakStrategy(android.text.Layout.BREAK_STRATEGY_SIMPLE);
            t.setHyphenationFrequency(android.text.Layout.HYPHENATION_FREQUENCY_NONE);}
        else t.setSingleLine(true);
        t.setEllipsize(TextUtils.TruncateAt.END);
        t.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-2,-2);p.leftMargin=dp(6);view.addView(t,p);return view;
    }
    LinearLayout plan(boolean hall,IntConsumer onSelect){
        LinearLayout row=new LinearLayout(context);String[] titles={"Все каналы","Зал"};
        for(int i=0;i<2;i++){
            int index=i;boolean selected=hall==(i==1);
            TextView t=text(titles[i],13.6f,selected?BRAND:INK,650);
            t.setPadding(dp(10),dp(8),dp(10),dp(8));t.setMinHeight(dp(44));
            state(t,selected?SOFT:0xfff4f4f6,selected?0xffe8cfd5:0xffe8e8ed,10);
            button(t,selected,()->onSelect.accept(index));LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-2,-2);
            if(i>0)p.leftMargin=dp(6);row.addView(t,p);
        }return row;
    }
}

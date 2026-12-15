package ru.wokker.nativepilot;

import android.animation.ArgbEvaluator;
import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.util.function.IntConsumer;

/** Portal only. No moving highlight under the labels; the Sales tabs keep their own control. */
final class PortalDock extends LinearLayout {
    private static final int BRAND=0xffb30f31, REST=0xff525c6e;
    private final TextView[] titles;
    private final ImageView[] marks;
    private final SalesControls controls;
    private ValueAnimator tint;
    private int selected=-1;

    PortalDock(Context context,int index,String[] labels,int[] icons,IntConsumer select){
        super(context);
        controls=new SalesControls(context);
        titles=new TextView[labels.length];
        marks=new ImageView[labels.length];
        setOrientation(HORIZONTAL);setGravity(Gravity.CENTER_VERTICAL);setBaselineAligned(false);
        GradientDrawable surface=new GradientDrawable();
        surface.setColor(Color.WHITE);surface.setCornerRadius(controls.dp(24));
        setBackground(surface);setElevation(controls.dp(1));setPadding(controls.dp(4),0,controls.dp(4),0);
        for(int i=0;i<labels.length;i++){
            int target=i;
            LinearLayout button=new LinearLayout(context);
            button.setOrientation(VERTICAL);button.setGravity(Gravity.CENTER);
            button.setPadding(0,controls.dp(6),0,controls.dp(6));
            button.setMinimumHeight(controls.dp(60));
            button.setFocusable(true);button.setContentDescription(labels[i]);
            button.setOnClickListener(v->select.accept(target));SalesControls.press(button);
            button.setAccessibilityDelegate(new AccessibilityDelegate(){
                @Override public void onInitializeAccessibilityNodeInfo(View host,AccessibilityNodeInfo info){
                    super.onInitializeAccessibilityNodeInfo(host,info);
                    info.setClassName("android.widget.Button");info.setSelected(host.isSelected());
                }
            });
            marks[i]=new ImageView(context);marks[i].setImageResource(icons[i]);
            marks[i].setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            button.addView(marks[i],new LayoutParams(controls.dp(23),controls.dp(23)));
            TextView title=titles[i]=new TextView(context);
            title.setText(labels[i]);title.setGravity(Gravity.CENTER);title.setIncludeFontPadding(false);
            title.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            title.setTextSize(13);SalesControls.fitSingleLine(title,13);
            LayoutParams caption=new LayoutParams(-1,title.getLineHeight()+controls.dp(2));
            caption.topMargin=controls.dp(3);button.addView(title,caption);
            addView(button,new LayoutParams(0,-2,1));
        }
        setActive(index);
    }
    private void paint(int i,int color){
        titles[i].setTextColor(color);marks[i].setColorFilter(color);
    }
    void setActive(int index){
        if(index==selected)return;
        if(tint!=null)tint.cancel();
        boolean animate=selected>=0&&SalesControls.motionEnabled();
        selected=index;
        int[] from=new int[titles.length],to=new int[titles.length];
        for(int i=0;i<titles.length;i++){
            boolean active=i==index;
            getChildAt(i).setSelected(active);titles[i].setTypeface(SalesControls.weight(active?800:630));
            marks[i].setScaleX(active?1.09f:1f);marks[i].setScaleY(active?1.09f:1f);
            from[i]=titles[i].getCurrentTextColor();to[i]=active?BRAND:REST;
            if(!animate)paint(i,to[i]);
        }
        if(!animate)return;
        ArgbEvaluator colors=new ArgbEvaluator();
        tint=ValueAnimator.ofFloat(0f,1f);tint.setDuration(145);tint.setInterpolator(SalesControls.motionCurve());
        tint.addUpdateListener(a->{
            float f=(float)a.getAnimatedValue();
            for(int i=0;i<titles.length;i++)paint(i,(int)colors.evaluate(f,from[i],to[i]));
        });
        tint.start();
    }
    @Override protected void onDetachedFromWindow(){
        if(tint!=null)tint.end();
        super.onDetachedFromWindow();
    }
}

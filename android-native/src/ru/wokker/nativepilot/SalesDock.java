package ru.wokker.nativepilot;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.view.Gravity;
import android.view.View;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.*;
import java.util.function.IntConsumer;

/** Native dock with one shared selection background. Parent already respects system insets. */
final class SalesDock extends FrameLayout {
    private static final int PAPER=Color.WHITE, BORDER=0xffe3e7ed, MUTED=0xff516074, RED=0xff932435, ACTIVE=0xfff8eaed;
    private static final String[] LABELS={"Сводка","План","Рейтинг","Ещё"};
    private static final int[] ICONS={R.drawable.sales_dock_overview,R.drawable.sales_dock_plans,R.drawable.sales_dock_rating,R.drawable.sales_dock_more};
    private final LinearLayout row;
    private final View indicator;
    private int active;
    private final ImageView[] marks;
    private final TextView[] captions;
    private ValueAnimator slide;

    SalesDock(Context context,int active,IntConsumer select){
        this(context,active,LABELS,ICONS,select);
    }

    SalesDock(Context context,int active,String[] labels,int[] icons,IntConsumer select){
        super(context);
        this.active=active;
        marks=new ImageView[labels.length];captions=new TextView[labels.length];
        setBackground(shape(PAPER,23,true));setPadding(dp(5),dp(5),dp(5),dp(5));setElevation(dp(6));
        indicator=new View(context);indicator.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        indicator.setBackground(shape(ACTIVE,17,false));addView(indicator,new FrameLayout.LayoutParams(0,0));
        row=new LinearLayout(context);row.setGravity(Gravity.CENTER_VERTICAL);row.setBaselineAligned(false);
        for(int i=0;i<marks.length;i++){
            int index=i,color=active==i?RED:MUTED;
            LinearLayout button=new LinearLayout(context);button.setOrientation(LinearLayout.VERTICAL);
            button.setGravity(Gravity.CENTER);button.setMinimumHeight(dp(51));button.setPadding(dp(1),dp(4),dp(1),dp(4));
            button.setContentDescription(labels[i]);button.setSelected(active==i);button.setFocusable(true);
            button.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_YES);
            button.setOnClickListener(v->{setActive(index);select.accept(index);});
            StateListDrawable focus=new StateListDrawable();
            focus.addState(new int[]{android.R.attr.state_focused},shape(0x23516074,17,false));
            focus.addState(new int[]{},shape(Color.TRANSPARENT,17,false));button.setBackground(focus);
            button.setAccessibilityDelegate(new AccessibilityDelegate(){
                @Override public void onInitializeAccessibilityNodeInfo(View host,AccessibilityNodeInfo info){
                    super.onInitializeAccessibilityNodeInfo(host,info);
                    info.setClassName("android.widget.Button");info.setSelected(host.isSelected());
                }
            });
            ImageView image=new ImageView(context);image.setImageResource(icons[i]);image.setColorFilter(color);
            image.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            button.addView(image,new LinearLayout.LayoutParams(dp(21),dp(21)));
            TextView label=new TextView(context);label.setText(labels[i]);label.setTextSize(12);label.setTextColor(color);
            label.setGravity(Gravity.CENTER);label.setIncludeFontPadding(false);SalesControls.fitSingleLine(label,12);
            label.setTypeface(SalesControls.weight(i==active?750:650));
            label.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            LinearLayout.LayoutParams caption=new LinearLayout.LayoutParams(-1,-2);caption.topMargin=dp(3);button.addView(label,caption);
            LinearLayout.LayoutParams place=new LinearLayout.LayoutParams(0,-2,1);if(i>0)place.leftMargin=dp(2);row.addView(button,place);marks[i]=image;captions[i]=label;
        }
        addView(row,new FrameLayout.LayoutParams(-1,-2));
    }
    private int dp(int n){return Math.round(n*getResources().getDisplayMetrics().density);}
    private GradientDrawable shape(int color,int radius,boolean border){
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));if(border)d.setStroke(dp(1),BORDER);return d;
    }
    @Override protected void onMeasure(int width,int height){
        int available=MeasureSpec.getSize(width);
        int desired=MeasureSpec.getMode(width)==MeasureSpec.UNSPECIFIED?dp(496):Math.min(available,dp(496));
        super.onMeasure(MeasureSpec.makeMeasureSpec(desired,MeasureSpec.EXACTLY),height);
    }
    @Override protected void onLayout(boolean changed,int left,int top,int right,int bottom){
        super.onLayout(changed,left,top,right,bottom);
        placeIndicator();
    }
    private void placeIndicator(){
        View slot=row.getChildAt(active);
        int x=row.getLeft()+slot.getLeft(),y=row.getTop();
        indicator.layout(x,y,x+slot.getWidth(),y+row.getHeight());
    }
    void setActive(int next){
        if(next==active)return;
        float start=indicator.getLeft()+indicator.getTranslationX();
        if(slide!=null)slide.cancel();
        active=next;
        for(int i=0;i<marks.length;i++){
            boolean selected=i==active;int color=selected?RED:MUTED;
            row.getChildAt(i).setSelected(selected);marks[i].setColorFilter(color);captions[i].setTextColor(color);captions[i].setTypeface(SalesControls.weight(selected?750:650));
        }
        placeIndicator();
        if(!isLaidOut()||!ValueAnimator.areAnimatorsEnabled()){indicator.setTranslationX(0f);return;}
        float from=start-indicator.getLeft();indicator.setTranslationX(from);
        slide=ValueAnimator.ofFloat(from,0f);
        slide.setDuration(SalesControls.MOTION_MS);slide.setInterpolator(SalesControls.motionCurve());
        slide.addUpdateListener(animation->indicator.setTranslationX((float)animation.getAnimatedValue()));slide.start();
    }
    @Override protected void onDetachedFromWindow(){
        if(slide!=null)slide.cancel();super.onDetachedFromWindow();
    }
}

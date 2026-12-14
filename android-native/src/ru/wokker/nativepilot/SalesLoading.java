package ru.wokker.nativepilot;

import android.animation.ObjectAnimator;
import android.content.Context;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;

/** Neutral placeholders, not zero totals. No animation if the system requests reduced motion. */
final class SalesLoading extends LinearLayout {
    private static final int LINE = 0xffe9eef4, MUTED = 0xff52647a;
    private final LinearLayout shapes;
    private ObjectAnimator pulse;

    SalesLoading(Context context, int tab, String message) {
        super(context);
        setOrientation(VERTICAL);
        TextView label=new TextView(context);
        label.setText(message);
        label.setTextSize(12);
        label.setTextColor(MUTED);
        label.setAccessibilityLiveRegion(ACCESSIBILITY_LIVE_REGION_POLITE);
        addView(label,new LayoutParams(-1,-2));
        shapes=new LinearLayout(context);
        shapes.setOrientation(VERTICAL);
        shapes.setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        addView(shapes,new LayoutParams(-1,-2));
        LinearLayout lead=block();
        bar(lead,tab==0?130:100,12,0);
        bar(lead,tab==0?185:135,24,10);
        if(tab==0)bar(lead,-1,62,12);
        if(tab==0){
            LinearLayout row=new LinearLayout(context);
            LayoutParams rowSize=new LayoutParams(-1,-2);
            rowSize.topMargin=dp(8);
            shapes.addView(row,rowSize);
            for(int i=0;i<3;i++){
                View tile=new View(context);
                tile.setBackground(shape(Color.WHITE,dp(12)));
                LayoutParams tileSize=new LayoutParams(0,dp(54),1);
                if(i>0)tileSize.leftMargin=dp(6);
                row.addView(tile,tileSize);
            }
        }
        LinearLayout list=block();
        for(int i=0;i<(tab==0?2:4);i++)bar(list,-1,11,i==0?0:13);
    }
    private LinearLayout block(){
        LinearLayout card=new LinearLayout(getContext());
        card.setOrientation(VERTICAL);
        int pad=dp(12);
        card.setPadding(pad,pad,pad,pad);
        card.setBackground(shape(Color.WHITE,dp(14)));
        LayoutParams size=new LayoutParams(-1,-2);
        size.topMargin=dp(8);
        shapes.addView(card,size);
        return card;
    }
    private void bar(LinearLayout parent,int width,int height,int gap){
        View strip=new View(getContext());
        strip.setBackground(shape(LINE,dp(5)));
        LayoutParams size=new LayoutParams(width<0?-1:dp(width),dp(height));
        size.topMargin=dp(gap);
        parent.addView(strip,size);
    }
    private int dp(int value){return Math.round(value*getResources().getDisplayMetrics().density);}
    private static GradientDrawable shape(int color,int radius){
        GradientDrawable bg=new GradientDrawable();
        bg.setColor(color);
        bg.setCornerRadius(radius);
        return bg;
    }
    @Override protected void onAttachedToWindow(){
        super.onAttachedToWindow();
        if(!android.animation.ValueAnimator.areAnimatorsEnabled())return;
        pulse=ObjectAnimator.ofFloat(shapes,View.ALPHA,1f,.65f);
        pulse.setDuration(650);
        pulse.setRepeatMode(ObjectAnimator.REVERSE);
        pulse.setRepeatCount(ObjectAnimator.INFINITE);
        pulse.start();
    }
    @Override protected void onDetachedFromWindow(){
        if(pulse!=null){pulse.cancel();pulse=null;}
        shapes.setAlpha(1f);
        super.onDetachedFromWindow();
    }
}

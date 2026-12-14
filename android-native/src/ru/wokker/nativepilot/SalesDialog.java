package ru.wokker.nativepilot;

import android.animation.ValueAnimator;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.view.View.MeasureSpec;
import android.view.Window;
import android.view.WindowManager;
import android.widget.ScrollView;

/** Shared dialog surface from the restaurant picker. Uses Window motion so Back/outside-dismiss also animate. */
final class SalesDialog {
    private SalesDialog(){}
    private static int dp(MainActivity ui,float n){return Math.round(n*ui.getResources().getDisplayMetrics().density);}
    static void prepare(MainActivity ui,Window window){
        GradientDrawable panel=new GradientDrawable();
        panel.setColor(Color.WHITE);
        panel.setCornerRadius(dp(ui,22));
        panel.setStroke(dp(ui,1),SalesControls.LINE);
        window.setBackgroundDrawable(panel);
        window.addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND);
        window.setDimAmount(.30f);
        if((ui.getWindow().getAttributes().flags&WindowManager.LayoutParams.FLAG_SECURE)!=0)
            window.addFlags(WindowManager.LayoutParams.FLAG_SECURE);
        window.setWindowAnimations(ValueAnimator.areAnimatorsEnabled()?R.style.SalesDialogMotion:0);
        // Keep the outside area touchable and honor centered platform dialog semantics.
        window.setLayout(Math.min(dp(ui,420),Math.round(ui.getResources().getDisplayMetrics().widthPixels*.94f)),
            WindowManager.LayoutParams.WRAP_CONTENT);
    }
    static ScrollView scrollBody(MainActivity ui){
        return new ScrollView(ui){
            @Override protected void onMeasure(int widthSpec,int heightSpec){
                int max=dp(ui,Math.round(ui.getResources().getConfiguration().screenHeightDp*.74f));
                if(MeasureSpec.getMode(heightSpec)!=MeasureSpec.UNSPECIFIED)
                    max=Math.min(max,MeasureSpec.getSize(heightSpec));
                super.onMeasure(widthSpec,MeasureSpec.makeMeasureSpec(max,MeasureSpec.AT_MOST));
            }
        };
    }
}

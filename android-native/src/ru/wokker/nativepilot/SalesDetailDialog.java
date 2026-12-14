package ru.wokker.nativepilot;

import android.animation.Animator;
import android.animation.AnimatorListenerAdapter;
import android.animation.ValueAnimator;
import android.app.AlertDialog;
import android.graphics.Outline;
import android.graphics.Rect;
import android.view.View;
import android.view.ViewOutlineProvider;
import android.view.ViewTreeObserver;
import android.view.animation.PathInterpolator;

/**
 * An anchored, interruptible reveal. No bitmap copies of the report.
 * User actions cancel(); programmatic dismiss() must always be immediate.
 */
final class SalesDetailDialog extends AlertDialog {
    private static final int ENTER_MS=340, EXIT_MS=260;
    private final Rect source=new Rect();
    private ValueAnimator motion;
    private float progress=1f;
    private boolean anchored;
    private boolean closing;

    SalesDetailDialog(MainActivity ui, View trigger){
        super(ui);
        setCanceledOnTouchOutside(true);
        if(!trigger.getGlobalVisibleRect(source))source.setEmpty();
        else {
            int[] location=new int[2];
            trigger.getRootView().getLocationOnScreen(location);
            source.offset(location[0],location[1]);
        }
    }

    @Override protected void onStart(){
        super.onStart();
        // Keep the normal dialog frame, scrim, focus handling and secure window.
        getWindow().setWindowAnimations(0);
        if(source.isEmpty()||!SalesControls.motionEnabled())return;
        View panel=getWindow().getDecorView();
        panel.getViewTreeObserver().addOnPreDrawListener(new ViewTreeObserver.OnPreDrawListener(){
            @Override public boolean onPreDraw(){
                panel.getViewTreeObserver().removeOnPreDrawListener(this);
                if(!isShowing()||closing||!SalesControls.motionEnabled()||panel.getWidth()==0||panel.getHeight()==0)return true;
                int[] location=new int[2];panel.getLocationOnScreen(location);
                source.offset(-location[0],-location[1]);
                source.set(Math.max(0,Math.min(panel.getWidth()-1,source.left)),
                    Math.max(0,Math.min(panel.getHeight()-1,source.top)),
                    Math.max(1,Math.min(panel.getWidth(),source.right)),
                    Math.max(1,Math.min(panel.getHeight(),source.bottom)));
                final float radius=22*panel.getResources().getDisplayMetrics().density;
                // Keep hit targets, text and scroll geometry stable at every frame.
                panel.setOutlineProvider(new ViewOutlineProvider(){
                    @Override public void getOutline(View view,Outline out){
                        final float remaining=1-progress;
                        out.setRoundRect(Math.round(source.left*remaining),Math.round(source.top*remaining),
                            Math.round(view.getWidth()*progress+source.right*remaining),
                            Math.round(view.getHeight()*progress+source.bottom*remaining),radius);
                    }
                });
                panel.setClipToOutline(true);
                anchored=true;
                paint(panel,0f);
                run(panel,true);
                return true;
            }
        });
    }

    private void paint(View panel,float value){
        progress=value;
        panel.invalidateOutline();
        panel.setAlpha(value);
    }
    private void stopMotion(){
        if(motion==null)return;
        motion.removeAllListeners();motion.removeAllUpdateListeners();motion.cancel();motion=null;
    }
    private void run(View panel,boolean entering){
        stopMotion();
        motion=ValueAnimator.ofFloat(progress,entering?1f:0f);
        motion.setDuration(entering?ENTER_MS:Math.max(1,Math.round(EXIT_MS*progress)));
        motion.setInterpolator(entering?new PathInterpolator(.22f,.71f,.24f,1f):new PathInterpolator(.45f,0f,.65f,.88f));
        motion.addUpdateListener(value->paint(panel,(float)value.getAnimatedValue()));
        if(!entering)motion.addListener(new AnimatorListenerAdapter(){
            @Override public void onAnimationEnd(Animator animator){finishCancel();}
        });
        motion.start();
    }
    private void finishCancel(){super.cancel();}
    @Override public void cancel(){
        if(closing)return;
        closing=true;
        View panel=getWindow().getDecorView();
        if(!anchored||!SalesControls.motionEnabled()||!panel.isShown()||progress<=0f){finishCancel();return;}
        run(panel,false);
    }
    @Override protected void onStop(){
        stopMotion();
        super.onStop();
    }
}

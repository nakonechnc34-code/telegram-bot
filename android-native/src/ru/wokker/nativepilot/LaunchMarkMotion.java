package ru.wokker.nativepilot;

import android.animation.Animator;
import android.animation.AnimatorListenerAdapter;
import android.animation.ValueAnimator;
import android.view.View;
import android.view.ViewTreeObserver;
import android.view.animation.LinearInterpolator;

/** Cosmetic only: no transition callbacks into session handling or screen navigation. */
final class LaunchMarkMotion {
    private boolean armed;
    private View target;
    private ViewTreeObserver.OnPreDrawListener preDraw;
    private ValueAnimator animator;
    private float progress;
    private boolean painted,splashReleased=true;

    LaunchMarkMotion(boolean eligible){armed=eligible;}
    boolean active(){return armed;}
    void waitForSystemSplash(){splashReleased=false;}
    void systemSplashReleased(){
        splashReleased=true;
        startIfVisible();
    }

    void bind(View next){
        if(!armed)return;
        clearPreDraw();
        target=next;painted=false;
        if(animator!=null){apply();return;} // Ready Login reuses the same timeline, never a new pulse.
        preDraw=()->{
            clearPreDraw();
            if(armed&&next==target){painted=true;startIfVisible();}
            return true;
        };
        next.getViewTreeObserver().addOnPreDrawListener(preDraw);
    }

    private void startIfVisible(){
        if(!armed||!painted||!splashReleased||animator!=null)return;
        if(!ValueAnimator.areAnimatorsEnabled()){stop();return;}
        animator=ValueAnimator.ofFloat(0f,1f);
        animator.setInterpolator(new LinearInterpolator());
        animator.setDuration(StartupPulse.DURATION_MS);
        animator.addUpdateListener(tick->{progress=tick.getAnimatedFraction();apply();});
        animator.addListener(new AnimatorListenerAdapter(){
            @Override public void onAnimationEnd(Animator ended){animator=null;stop();}
        });
        apply();
        animator.start();
    }

    void stop(){
        armed=false;
        clearPreDraw();
        ValueAnimator running=animator;
        animator=null;
        if(running!=null){
            running.removeAllListeners();running.removeAllUpdateListeners();running.cancel();
        }
        if(target!=null){target.setScaleX(1f);target.setScaleY(1f);target=null;}
    }

    private void clearPreDraw(){
        if(preDraw!=null&&target!=null&&target.getViewTreeObserver().isAlive())
            target.getViewTreeObserver().removeOnPreDrawListener(preDraw);
        preDraw=null;
    }

    private void apply(){
        if(target==null)return;
        float scale=StartupPulse.scale(progress);
        target.setScaleX(scale);target.setScaleY(scale);
    }
}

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

    LaunchMarkMotion(boolean eligible){armed=eligible&&ValueAnimator.areAnimatorsEnabled();}
    boolean active(){return armed;}

    void bind(View next){
        if(!armed)return;
        if(!ValueAnimator.areAnimatorsEnabled()){stop();return;}
        clearPreDraw();
        target=next;
        apply();
        if(animator!=null)return; // A ready login takes over the same timeline; no second pulse.
        preDraw=()->{
            clearPreDraw();
            if(!armed||next!=target)return true;
            if(!ValueAnimator.areAnimatorsEnabled()){stop();return true;}
            animator=ValueAnimator.ofFloat(0f,1f);
            animator.setInterpolator(new LinearInterpolator());
            animator.setDuration(StartupPulse.DURATION_MS);
            animator.addUpdateListener(tick->{progress=tick.getAnimatedFraction();apply();});
            animator.addListener(new AnimatorListenerAdapter(){
                @Override public void onAnimationEnd(Animator ended){animator=null;stop();}
            });
            animator.start();
            return true;
        };
        next.getViewTreeObserver().addOnPreDrawListener(preDraw);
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

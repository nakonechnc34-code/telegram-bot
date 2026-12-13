package ru.wokker.nativepilot;

import android.content.Context;
import android.graphics.Color;
import android.graphics.RectF;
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
    // Touch feedback is a short scale, not the platform's red surface flash.
    static boolean motionEnabled(){return android.animation.ValueAnimator.areAnimatorsEnabled();}
    static android.view.animation.PathInterpolator motionCurve(){return new android.view.animation.PathInterpolator(.22f,.61f,.36f,1f);}
    static final int MOTION_MS=360;
    static long periodDuration(){
        float scale=Build.VERSION.SDK_INT>=33?android.animation.ValueAnimator.getDurationScale():1f;
        return Math.max(1,Math.round(MOTION_MS*scale));
    }
    static void press(View view){
        view.setOnTouchListener((v,event)->{
            int action=event.getActionMasked();
            if(action==android.view.MotionEvent.ACTION_DOWN){
                v.animate().cancel();
                if(android.animation.ValueAnimator.areAnimatorsEnabled())v.animate().scaleX(.97f).scaleY(.97f).setDuration(80).start();
            }else if(action==android.view.MotionEvent.ACTION_UP||action==android.view.MotionEvent.ACTION_CANCEL){
                v.animate().cancel();
                if(android.animation.ValueAnimator.areAnimatorsEnabled())v.animate().scaleX(1f).scaleY(1f).setDuration(110).start();
                else{v.setScaleX(1);v.setScaleY(1);}
            }
            return false;
        });
    }
    void actionStyle(View view,int background,int border,int radius){state(view,background,border,radius);press(view);}
    TextView action(String label,float size,int ink,int background,int border,int radius,Runnable onClick){
        TextView view=text(label,size,ink,650);
        view.setMinHeight(dp(44));view.setPadding(dp(8),dp(4),dp(8),dp(4));
        actionStyle(view,background,border,radius);button(view,false,onClick);
        view.setAlpha(1f);
        return view;
    }
    void hourSelection(TextView view,boolean selected,boolean animate){
        boolean last=view.isSelected();
        view.setSelected(selected);view.setTextColor(selected?BRAND:MUTED);
        if(!animate||last==selected||!motionEnabled()){
            state(view,selected?SOFT:0xffeff3f8,0,7);return;
        }
        int start=last?SOFT:0xffeff3f8,end=selected?SOFT:0xffeff3f8;
        android.animation.ValueAnimator color=android.animation.ValueAnimator.ofArgb(start,end);
        color.setDuration(190);
        color.addUpdateListener(t->{
            if(view.isSelected()==selected)state(view,(int)t.getAnimatedValue(),0,7);
            else t.cancel();
        });
        color.start();
    }
    TextView hour(String label,Runnable onClick){
        TextView view=action(label,11,MUTED,0xffeff3f8,0,7,onClick);
        view.setPadding(dp(2),dp(4),dp(2),dp(4));fitSingleLine(view,11);
        return view;
    }
    LinearLayout periods(String[] titles,int selected,float initial,long started,IntConsumer change){
        return segments(titles,selected,false,change,true,initial,started);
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
        return segments(titles,selected,mix,change,false,-1,0);
    }
    private LinearLayout segments(String[] titles,int selected,boolean mix,IntConsumer change,boolean slider,float initial,long started){
        LinearLayout group=slider?new PeriodTrack(titles.length,selected,initial,started):new LinearLayout(context);
        group.setGravity(Gravity.CENTER_VERTICAL);group.setBaselineAligned(false);
        group.setBackground(inset(fill(mix?0xffeef0f4:0xffe8eef5,0,mix?20:12),mix?6:0));
        group.setPadding(dp(mix?2:3),dp(mix?2:3),dp(mix?2:3),dp(mix?2:3));
        float width=context.getResources().getConfiguration().screenWidthDp;
        float size=mix?14f:Math.max(12f,Math.min(15f,width*.038f));
        for(int i=0;i<titles.length;i++){
            int index=i;
            boolean active=i==selected;
            TextView t=text(titles[i],size,active?BRAND:mix?MUTED:0xff554b54,mix?700:650);
            t.setPadding(dp(mix?5:1),dp(4),dp(mix?5:1),dp(4));t.setMinHeight(dp(mix?40:44));if(mix)t.setMaxLines(2);else fitSingleLine(t,size);
            state(t,active&&!slider?PAPER:Color.TRANSPARENT,0,mix?18:9,mix?6:0);if(active&&!slider)t.setElevation(dp(1));
            button(t,active,()->change.accept(index));
            LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,-1,1);
            if(i>0)p.leftMargin=dp(mix?0:2);group.addView(t,p);
        }
        return group;
    }
    private final class PeriodTrack extends LinearLayout {
        private final int count,target;
        private final float initial;
        private final long started;
        private final android.graphics.Paint painter=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
        private final android.view.animation.PathInterpolator easing=motionCurve();
        PeriodTrack(int count,int target,float initial,long started){
            super(context);this.count=count;this.target=target;this.initial=initial;this.started=started;setWillNotDraw(false);
        }
        @Override protected void onDraw(android.graphics.Canvas canvas){
            super.onDraw(canvas);
            if(target<0||target>=count)return;
            float fraction=started>0&&initial>=0&&motionEnabled()
                ?Math.min(1,(android.os.SystemClock.uptimeMillis()-started)/(float)periodDuration()):1f;
            float position=initial>=0?initial+(target-initial)*easing.getInterpolation(fraction):target;
            float inset=dp(3),gap=dp(2),width=(getWidth()-2*inset-(count-1)*gap)/count;
            float x=inset+position*(width+gap);
            painter.setColor(0x193b2626);canvas.drawRoundRect(x,inset+dp(1),x+width,getHeight()-inset+dp(1),dp(9),dp(9),painter);
            painter.setColor(PAPER);canvas.drawRoundRect(x,inset,x+width,getHeight()-inset,dp(9),dp(9),painter);
            if(fraction<1)postInvalidateOnAnimation();
        }
    }
    /** State is owned by the screen, not an ephemeral view replaced after an API reply. */
    static final class SwitchMotion {
        private RectF from, visible;
        private long started;
        private int target=-1;
        void select(int previous,int next){
            if(previous==next)return;
            from=visible==null||target!=previous?null:new RectF(visible);
            target=next;started=android.os.SystemClock.uptimeMillis();
        }
        void reset(){from=null;visible=null;started=0;target=-1;}
        RectF frame(int selected,RectF end,boolean[] animate){
            if(selected!=target){target=selected;from=null;}
            float progress=from!=null&&motionEnabled()
                ?Math.min(1,(android.os.SystemClock.uptimeMillis()-started)/(float)periodDuration()):1;
            animate[0]=progress<1;
            if(animate[0]){
                float t=motionCurve().getInterpolation(progress);
                visible=new RectF(from.left+(end.left-from.left)*t,from.top+(end.top-from.top)*t,
                    from.right+(end.right-from.right)*t,from.bottom+(end.bottom-from.bottom)*t);
            }else visible=new RectF(end);
            return visible;
        }
    }
    private final class SwitchTrack extends LinearLayout {
        final boolean mix,plan;
        final java.util.List<TextView> cells=new java.util.ArrayList<>();
        final SwitchMotion motion;
        final int selected;
        final android.graphics.Paint painter=new android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG);
        final android.graphics.Rect bounds=new android.graphics.Rect();
        final boolean[] animate={false};
        SwitchTrack(int selected,SwitchMotion motion,boolean mix,boolean plan){
            super(context);this.selected=selected;this.motion=motion;this.mix=mix;this.plan=plan;
            setClipChildren(false);
        }
        @Override protected void dispatchDraw(android.graphics.Canvas canvas){
            if(selected>=0&&selected<cells.size()&&getWidth()>0){
                TextView active=cells.get(selected);
                bounds.set(0,0,active.getWidth(),active.getHeight());offsetDescendantRectToMyCoords(active,bounds);
                if(mix)bounds.inset(0,dp(6));
                RectF rect=motion.frame(selected,new RectF(bounds),animate);
                float corner=dp(mix?18:plan?10:9);
                if(!plan){
                    painter.setColor(0x193b2626);canvas.save();canvas.translate(0,dp(1));
                    canvas.drawRoundRect(rect,corner,corner,painter);canvas.restore();
                }
                painter.setColor(plan?SOFT:PAPER);canvas.drawRoundRect(rect,corner,corner,painter);
                if(animate[0])postInvalidateOnAnimation();
            }
            super.dispatchDraw(canvas);
        }
    }
    LinearLayout switching(String[] titles,int selected,boolean mix,SwitchMotion motion,IntConsumer change){
        return switching(titles,selected,mix,false,false,motion,change);
    }
    LinearLayout categories(String[] titles,int selected,SwitchMotion motion,IntConsumer change){
        boolean grid=context.getResources().getConfiguration().screenWidthDp<360||
            context.getResources().getConfiguration().fontScale>1.2f;
        return switching(titles,selected,false,false,grid,motion,change);
    }
    private LinearLayout switching(String[] titles,int selected,boolean mix,boolean plan,boolean grid,SwitchMotion motion,IntConsumer change){
        SwitchTrack group=new SwitchTrack(selected,motion,mix,plan);
        group.setGravity(Gravity.CENTER_VERTICAL);group.setBaselineAligned(false);
        if(!plan)group.setBackground(inset(fill(mix?0xffeef0f4:0xffe8eef5,0,mix?20:12),mix?6:0));
        group.setPadding(dp(mix?2:plan?0:3),dp(mix?2:plan?0:3),dp(mix?2:plan?0:3),dp(mix?2:plan?0:3));
        if(grid)group.setOrientation(LinearLayout.VERTICAL);
        LinearLayout row=group;float width=context.getResources().getConfiguration().screenWidthDp;
        for(int i=0;i<titles.length;i++){
            if(grid&&i%2==0){
                row=new LinearLayout(context);row.setGravity(Gravity.CENTER_VERTICAL);row.setBaselineAligned(false);
                stack(group,row,i==0?0:dp(2));
            }
            int index=i;
            boolean active=i==selected;
            float size=mix?14f:plan?13.6f:Math.max(12f,Math.min(15f,width*.038f));
            TextView t=text(titles[i],size,active?BRAND:mix?MUTED:INK,mix?700:650);
            t.setPadding(dp(mix?5:plan?10:1),dp(plan?8:4),dp(mix?5:plan?10:1),dp(plan?8:4));
            t.setMinHeight(dp(mix?40:44));
            if(mix)t.setMaxLines(2);else if(!plan)fitSingleLine(t,size);
            state(t,Color.TRANSPARENT,plan?0xffe8e8ed:0,mix?18:plan?10:9,mix?6:0);
            button(t,active,()->{motion.select(selected,index);change.accept(index);});
            LinearLayout.LayoutParams p=plan?new LinearLayout.LayoutParams(-2,-2):new LinearLayout.LayoutParams(0,-1,1);
            if(row.getChildCount()>0)p.leftMargin=dp(mix?0:plan?6:2);
            row.addView(t,p);group.cells.add(t);
        }
        return group;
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
        state(view,selected?SOFT:PAPER,selected?0xffe4c4ca:LINE,13);button(view,selected,callback);press(view);view.setContentDescription(label);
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
    LinearLayout plan(boolean hall,SwitchMotion motion,IntConsumer select){
        return switching(new String[]{"Все каналы","Зал"},hall?1:0,false,true,false,motion,select);
    }
}

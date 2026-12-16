package ru.wokker.nativepilot;

import android.app.Dialog;
import android.content.Context;
import android.graphics.Color;
import android.graphics.drawable.ColorDrawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.content.res.ColorStateList;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.view.accessibility.AccessibilityNodeInfo;
import android.widget.*;
import org.json.JSONObject;

/** Shared presentation for the compact native work area. No access decisions here. */
final class WorkspaceStyle {
    static final int PAPER=0xfff4f5f8, WHITE=Color.WHITE, INK=0xff171c26, SUB=0xff626b7a,
        LINE=0xffebedf1, RED=0xffcf203e, PINK=0xffffedf1, BLUE=0xff2459ab, SKY=0xffe9f1ff,
        GREEN=0xff08705b, MINT=0xffdef6eb, AMBER=0xff87500a, CREAM=0xfffff1d9,
        PURPLE=0xff6642a9, LAV=0xfff0ebff;
    private final Context ui;
    final android.graphics.Typeface regular,bold;
    WorkspaceStyle(Context ui){this.ui=ui;regular=ui.getResources().getFont(R.font.ws_inter_regular);bold=ui.getResources().getFont(R.font.ws_inter_bold);}
    int dp(float v){return Math.round(v*ui.getResources().getDisplayMetrics().density);}
    static String value(JSONObject obj,String key){
        return obj==null || obj.isNull(key)?"":obj.optString(key,"").trim();
    }
    LinearLayout group(){LinearLayout v=new LinearLayout(ui);v.setOrientation(LinearLayout.VERTICAL);return v;}
    LinearLayout row(){LinearLayout v=new LinearLayout(ui);v.setGravity(Gravity.CENTER_VERTICAL);return v;}
    TextView text(String copy,float size,int color,int weight){
        TextView t=new TextView(ui);t.setText(copy);t.setTextSize(size);t.setTextColor(color);
        t.setTypeface(weight>=620?bold:regular);t.setIncludeFontPadding(false);return t;
    }
    TextView heading(String label,float size){
        TextView v=text(label,size,INK,760);v.setLetterSpacing(-.032f);
        if(android.os.Build.VERSION.SDK_INT>=28)v.setAccessibilityHeading(true);return v;
    }
    GradientDrawable shape(int color,float radius){
        GradientDrawable s=new GradientDrawable();s.setColor(color);s.setCornerRadius(dp(radius));return s;
    }
    void add(LinearLayout parent,View child,int margin){
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(margin);parent.addView(child,lp);
    }
    void weighted(LinearLayout parent,View child){parent.addView(child,new LinearLayout.LayoutParams(0,-2,1));}
    void pad(View v,int x,int y){v.setPadding(dp(x),dp(y),dp(x),dp(y));}
    LinearLayout card(int pad){
        LinearLayout v=group();pad(v,pad,pad);v.setBackground(shape(WHITE,20));v.setElevation(dp(1));return v;
    }
    View divider(){View v=new View(ui);v.setBackgroundColor(LINE);v.setLayoutParams(new LinearLayout.LayoutParams(-1,dp(1)));return v;}
    void gap(LinearLayout host,int height){View v=new View(ui);host.addView(v,new LinearLayout.LayoutParams(-1,dp(height)));}
    ImageView mark(int res,int color){
        ImageView v=new ImageView(ui);v.setImageResource(res);if(color!=0)v.setColorFilter(color);
        v.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);return v;
    }
    void bind(View v,String label,Runnable action){
        if(label!=null)v.setContentDescription(label);v.setFocusable(true);v.setOnClickListener(w->action.run());
        SalesControls.press(v);
        v.setAccessibilityDelegate(new View.AccessibilityDelegate(){
            @Override public void onInitializeAccessibilityNodeInfo(View host,AccessibilityNodeInfo info){
                super.onInitializeAccessibilityNodeInfo(host,info);info.setClassName("android.widget.Button");
            }
        });
    }
    FrameLayout glyph(int res,int tone,int fill,int size,int mark){
        FrameLayout v=new FrameLayout(ui);v.setBackground(shape(fill,Math.min(14,size*.36f)));
        v.setLayoutParams(new LinearLayout.LayoutParams(dp(size),dp(size)));
        v.addView(mark(res,tone),new FrameLayout.LayoutParams(dp(mark),dp(mark),Gravity.CENTER));return v;
    }
    View circle(int res,String label,Runnable action){
        FrameLayout v=glyph(res,INK,WHITE,48,20);v.setBackground(new RippleDrawable(
            ColorStateList.valueOf(0x16001133),shape(WHITE,24),null));bind(v,label,action);return v;
    }
    TextView chip(String word,int color,int fill){
        TextView v=text(word,12,color,700);pad(v,8,5);v.setBackground(shape(fill,10));return v;
    }
    private void leading(TextView v,int res,int tint,int size){
        android.graphics.drawable.Drawable icon=ui.getDrawable(res).mutate();
        icon.setTint(tint);icon.setBounds(0,0,dp(size),dp(size));
        v.setCompoundDrawablePadding(dp(6));v.setCompoundDrawablesRelative(icon,null,null,null);
    }
    TextView action(String label,int color,int fill,int res,Runnable run){
        TextView v=action(label,color,fill,run);leading(v,res,color,17);
        // Keep the text+icon unit together even when buttons occupy unequal cells.
        return v;
    }
    TextView action(String label,int color,int fill,Runnable run){
        TextView v=text(label,14,color,700);pad(v,11,8);v.setGravity(Gravity.CENTER);v.setMinHeight(dp(48));
        v.setBackground(new RippleDrawable(ColorStateList.valueOf(0x1f001122),shape(fill,14),null));
        if(run==null){v.setEnabled(false);}else bind(v,null,run);
        return v;
    }
    EditText search(String hint,java.util.function.Consumer<String> filter){
        EditText v=new EditText(ui);v.setSingleLine(true);v.setHint(hint);v.setTextSize(14);
        v.setTextColor(INK);v.setHintTextColor(SUB);v.setTypeface(regular);leading(v,R.drawable.ws_search,SUB,19);v.setBackground(shape(0xffe7eaf0,14));v.setMinHeight(dp(48));pad(v,13,7);
        v.setInputType(android.text.InputType.TYPE_CLASS_TEXT);
        v.addTextChangedListener(new android.text.TextWatcher() {
            public void beforeTextChanged(CharSequence s,int start,int count,int after){}
            public void onTextChanged(CharSequence s,int start,int before,int count){filter.accept(s.toString().trim().toLowerCase(java.util.Locale.ROOT));}
            public void afterTextChanged(android.text.Editable s){}
        });return v;
    }
    Dialog sheet(String title,LinearLayout content){
        Dialog d=new Dialog(ui);d.requestWindowFeature(Window.FEATURE_NO_TITLE);
        LinearLayout body=group();body.setPadding(dp(18),dp(10),dp(18),dp(22));
        GradientDrawable bg=shape(WHITE,0);bg.setCornerRadii(new float[]{dp(28),dp(28),dp(28),dp(28),0,0,0,0});body.setBackground(bg);
        View handle=new View(ui);handle.setBackground(shape(0xffd6dae0,4));handle.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        LinearLayout.LayoutParams hp=new LinearLayout.LayoutParams(dp(38),dp(4));hp.gravity=Gravity.CENTER;body.addView(handle,hp);
        LinearLayout titleRow=row();weighted(titleRow,heading(title,22));
        FrameLayout close=new FrameLayout(ui);
        close.setLayoutParams(new LinearLayout.LayoutParams(dp(48),dp(48)));
        close.addView(glyph(R.drawable.ws_close,SUB,PAPER,36,17),new FrameLayout.LayoutParams(dp(36),dp(36),Gravity.CENTER));
        bind(close,"Закрыть",()->{
            if(!SalesControls.motionEnabled()){d.dismiss();return;}
            close.setEnabled(false);body.animate().cancel();body.animate().translationY(body.getHeight()).alpha(.55f)
                .setDuration(185).setInterpolator(SalesControls.motionCurve()).withEndAction(d::dismiss).start();
        });
        titleRow.addView(close);add(body,titleRow,10);
        ScrollView scroll=new ScrollView(ui){
            @Override protected void onMeasure(int width,int height){
                int max=Math.round(ui.getResources().getDisplayMetrics().heightPixels*.72f);
                int available=MeasureSpec.getMode(height)==MeasureSpec.UNSPECIFIED?max:Math.min(max,MeasureSpec.getSize(height));
                super.onMeasure(width,MeasureSpec.makeMeasureSpec(available,MeasureSpec.AT_MOST));
            }
        };scroll.setVerticalScrollBarEnabled(false);
        scroll.addView(content);add(body,scroll,10);
        d.setContentView(body);Window w=d.getWindow();if(w==null)return d;
        w.setBackgroundDrawable(new ColorDrawable(Color.TRANSPARENT));w.setDimAmount(.38f);
        w.setGravity(Gravity.BOTTOM);w.addFlags(WindowManager.LayoutParams.FLAG_DIM_BEHIND);w.setWindowAnimations(0);
        if(android.os.Build.VERSION.SDK_INT>=31){
            WindowManager wm=(WindowManager)ui.getSystemService(Context.WINDOW_SERVICE);
            if(wm!=null&&wm.isCrossWindowBlurEnabled()){
                w.addFlags(WindowManager.LayoutParams.FLAG_BLUR_BEHIND);
                WindowManager.LayoutParams params=w.getAttributes();params.setBlurBehindRadius(dp(3));w.setAttributes(params);
            }
        }
        d.setOnShowListener(v->{
            w.setLayout(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            if(SalesControls.motionEnabled()){
                body.setAlpha(0f);body.post(()->{if(!d.isShowing())return;
                    body.setTranslationY(body.getHeight());body.setAlpha(1f);
                    body.animate().translationY(0).setInterpolator(SalesControls.motionCurve()).setDuration(300).start();
                });
            }
        });
        if(ui instanceof MainActivity)((MainActivity)ui).trackWorkspaceSheet(d);
        d.show();return d;
    }
}

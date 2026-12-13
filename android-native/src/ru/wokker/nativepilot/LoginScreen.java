package ru.wokker.nativepilot;

import android.content.Context;
import android.content.res.ColorStateList;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.ColorFilter;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.PixelFormat;
import android.graphics.Rect;
import android.graphics.Shader;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.RippleDrawable;
import android.text.Editable;
import android.text.InputType;
import android.text.TextWatcher;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.function.Consumer;

/** Native login presentation only. Account validation and network calls stay in MainActivity. */
final class LoginScreen {
    static final int PAPER=0xfffffdfd, BASE=0xfff8f4f4;
    private static final int INK=0xff292225, MUTED=0xff605259, ACCENT=0xffa1263c;
    interface Submit { void run(String login, String password); }

    private final Context context;

    LoginScreen(Context context) {this.context=context;}

    View create(boolean busy,String status,Submit submit,Consumer<View> launchMark) {
        ScrollView root=new ScrollView(context);
        root.setFillViewport(true);
        root.setClipToPadding(false);
        root.setBackground(new Grid());
        root.setFocusableInTouchMode(true);

        FrameLayout surface=new FrameLayout(context);
        root.addView(surface,new ScrollView.LayoutParams(-1,-2));
        LinearLayout form=new LinearLayout(context);
        form.setOrientation(LinearLayout.VERTICAL);
        final int width=context.getResources().getConfiguration().screenWidthDp;
        final boolean compact=width<360||context.getResources().getConfiguration().fontScale>1.2f;
        final int side=dp(compact?24:48);
        FrameLayout.LayoutParams placement=new FrameLayout.LayoutParams(
            Math.min(dp(360),Math.max(dp(160),dp(width)-2*side)), -2, Gravity.TOP|Gravity.CENTER_HORIZONTAL);
        placement.topMargin=dp(compact?23:Math.min(90,Math.max(52,context.getResources().getConfiguration().screenHeightDp/8)));
        placement.bottomMargin=dp(24);
        surface.addView(form,placement);

        final int seal=compact?62:88;
        FrameLayout medallion=medallion(seal);
        launchMark.accept(medallion);
        LinearLayout.LayoutParams centered=new LinearLayout.LayoutParams(dp(seal),dp(seal));
        centered.gravity=Gravity.CENTER_HORIZONTAL;
        form.addView(medallion,centered);

        TextView wordmark=label("Wokker",34,INK,true);
        wordmark.setGravity(Gravity.CENTER_HORIZONTAL);
        add(form,wordmark,compact?9:21);
        TextView subtitle=label("Корпоративная система сети ресторанов",12,MUTED,false);
        subtitle.setGravity(Gravity.CENTER_HORIZONTAL);
        add(form,subtitle,compact?4:7);

        TextView heading=label("Вход для сотрудников",15,INK,true);
        heading.setAccessibilityHeading(true);
        add(form,heading,compact?13:30);

        EditText login=field(form,"Логин","Рабочий логин",false,busy,compact?11:19);
        EditText password=field(form,"Пароль","Рабочий пароль",true,busy,compact?10:13);
        login.setNextFocusForwardId(password.getId());
        login.setNextFocusDownId(password.getId());

        Button enter=new Button(context);
        enter.setAllCaps(false);
        enter.setText("Войти");
        enter.setTextColor(Color.WHITE);
        enter.setTextSize(15);
        enter.setTypeface(Typeface.DEFAULT,Typeface.BOLD);
        enter.setMinimumHeight(0);
        enter.setMinHeight(dp(48));
        enter.setPadding(dp(12),dp(6),dp(12),dp(6));
        enter.setStateListAnimator(null);
        GradientDrawable gradient=new GradientDrawable(GradientDrawable.Orientation.LEFT_RIGHT,
            new int[]{0xffc43a4f,0xffc1374d});
        gradient.setCornerRadius(dp(13));
        enter.setBackground(new RippleDrawable(ColorStateList.valueOf(0x20ffffff),gradient,null));
        enter.setAlpha(busy?.66f:1f);
        enter.setEnabled(!busy);
        enter.setOnClickListener(v->{
            String secret=password.getText().toString();
            password.getText().clear();
            InputMethodManager keyboard=(InputMethodManager) context.getSystemService(Context.INPUT_METHOD_SERVICE);
            if(keyboard!=null)keyboard.hideSoftInputFromWindow(enter.getWindowToken(),0);
            submit.run(login.getText().toString(),secret);
        });
        login.setOnEditorActionListener((v,action,event)->{
            if(action!=EditorInfo.IME_ACTION_NEXT&&!isEnter(event))return false;
            if(event==null||event.getAction()==KeyEvent.ACTION_UP)password.requestFocus();
            return true;
        });
        password.setOnEditorActionListener((v,action,event)->{
            if(action!=EditorInfo.IME_ACTION_DONE&&!isEnter(event))return false;
            if((event==null||event.getAction()==KeyEvent.ACTION_UP)&&enter.isEnabled())enter.performClick();
            return true;
        });
        add(form,enter,compact?13:20);

        if(!status.isEmpty()){
            TextView message=label(status,13,busy?MUTED:ACCENT,false);
            message.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
            add(form,message,10);
        }
        root.requestFocus();
        return root;
    }

    /** Cold entry while an encrypted session is checked. No credentials or private content here. */
    View checkingSession(String status,Consumer<View> launchMark){
        FrameLayout root=new FrameLayout(context);
        root.setBackground(new Grid());
        LinearLayout stack=new LinearLayout(context);
        stack.setOrientation(LinearLayout.VERTICAL);
        stack.setGravity(Gravity.CENTER_HORIZONTAL);
        FrameLayout.LayoutParams placement=new FrameLayout.LayoutParams(-1,-2,Gravity.CENTER);
        placement.leftMargin=dp(24);placement.rightMargin=dp(24);
        root.addView(stack,placement);
        FrameLayout mark=medallion(88);
        stack.addView(mark,new LinearLayout.LayoutParams(dp(88),dp(88)));
        launchMark.accept(mark);
        TextView wordmark=label("Wokker",32,INK,true);
        wordmark.setGravity(Gravity.CENTER_HORIZONTAL);
        add(stack,wordmark,10);
        TextView note=label(status,13,MUTED,false);
        note.setGravity(Gravity.CENTER_HORIZONTAL);
        note.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        add(stack,note,7);
        ProgressBar progress=new ProgressBar(context,null,android.R.attr.progressBarStyleSmall);
        progress.setIndeterminateTintList(ColorStateList.valueOf(ACCENT));
        progress.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        LinearLayout.LayoutParams loader=new LinearLayout.LayoutParams(dp(20),dp(20));
        loader.topMargin=dp(12);stack.addView(progress,loader);
        return root;
    }

    private FrameLayout medallion(int size){
        FrameLayout seal=new FrameLayout(context);
        seal.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        seal.setBackground(round(0xfff5e3e7,size/2,0xffeed2d9));
        seal.setElevation(dp(2));
        View inset=new View(context);
        inset.setBackground(round(0xfffaf0f2,(size-10)/2,Color.WHITE));
        seal.addView(inset,new FrameLayout.LayoutParams(dp(size-10),dp(size-10),Gravity.CENTER));
        ImageView mark=new ImageView(context);
        mark.setImageResource(R.drawable.wokker_login_mark);
        int image=dp(size==62?42:57);
        seal.addView(mark,new FrameLayout.LayoutParams(image,image,Gravity.CENTER));
        return seal;
    }

    private static boolean isEnter(KeyEvent event) {
        return event!=null&&(event.getKeyCode()==KeyEvent.KEYCODE_ENTER||
            event.getKeyCode()==KeyEvent.KEYCODE_NUMPAD_ENTER);
    }

    private EditText field(LinearLayout form,String hint,String accessible,boolean secret,boolean busy,int margin) {
        FrameLayout shell=new FrameLayout(context);
        EditText edit=new EditText(context);
        edit.setId(View.generateViewId());
        edit.setSingleLine(true);
        edit.setInputType(InputType.TYPE_CLASS_TEXT|(secret?InputType.TYPE_TEXT_VARIATION_PASSWORD:
            InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD|InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS));
        edit.setImeOptions((secret?EditorInfo.IME_ACTION_DONE:EditorInfo.IME_ACTION_NEXT)|EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        edit.setTextSize(14);
        edit.setGravity(Gravity.CENTER_VERTICAL|Gravity.START);
        edit.setIncludeFontPadding(true);
        edit.setTextColor(INK);
        edit.setHintTextColor(MUTED);
        edit.setContentDescription(accessible);
        edit.setSaveEnabled(false);
        edit.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        edit.setEnabled(!busy);
        shell.addView(edit,new FrameLayout.LayoutParams(-1,-2));

        TextView floatLabel=label(hint,10,ACCENT,true);
        floatLabel.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        FrameLayout.LayoutParams sticky=new FrameLayout.LayoutParams(-2,-2,Gravity.TOP|Gravity.START);
        sticky.leftMargin=dp(15);
        sticky.topMargin=dp(7);
        shell.addView(floatLabel,sticky);
        Runnable sync=()->{
            boolean floating=edit.length()>0;
            floatLabel.setVisibility(floating?View.VISIBLE:View.GONE);
            edit.setHint(floating?null:hint);
            int floatSpace=(int)Math.ceil(floatLabel.getPaint().getFontSpacing())+dp(3);
            edit.setPadding(dp(15),dp(10)+(floating?floatSpace:0),dp(15),dp(9));
            edit.setMinHeight(dp(53));
            edit.setBackground(round(0xfffffdfd,13,edit.hasFocus()?ACCENT:0xffd8cecd));
        };
        edit.setOnFocusChangeListener((v,focus)->sync.run());
        edit.addTextChangedListener(new TextWatcher(){
            private boolean hadText;
            public void beforeTextChanged(CharSequence s,int start,int count,int after){}
            public void onTextChanged(CharSequence s,int start,int before,int count){
                boolean hasText=s.length()>0;
                if(hasText!=hadText){hadText=hasText;sync.run();}
            }
            public void afterTextChanged(Editable s){}
        });
        sync.run();
        add(form,shell,margin);
        return edit;
    }
    private TextView label(String words,int sp,int color,boolean bold) {
        TextView t=new TextView(context);
        t.setText(words);t.setTextColor(color);t.setTextSize(sp);
        if(bold)t.setTypeface(Typeface.DEFAULT,Typeface.BOLD);
        return t;
    }
    private void add(LinearLayout parent,View view,int margin) {
        LinearLayout.LayoutParams params=new LinearLayout.LayoutParams(-1,-2);
        params.topMargin=dp(margin);parent.addView(view,params);
    }
    private GradientDrawable round(int fill,int radius,int border) {
        GradientDrawable d=new GradientDrawable();
        d.setCornerRadius(dp(radius));d.setColor(fill);d.setStroke(dp(1),border);
        return d;
    }
    private int dp(float v) {return Math.round(v*context.getResources().getDisplayMetrics().density);}

    private final class Grid extends Drawable {
        private final Paint p=new Paint(Paint.ANTI_ALIAS_FLAG);
        private final Path diamond=new Path();
        private Shader gradient;
        @Override protected void onBoundsChange(Rect b) {
            gradient=new LinearGradient(0,b.top,0,Math.max(b.top+1,b.bottom),PAPER,BASE,Shader.TileMode.CLAMP);
        }
        @Override public void draw(Canvas c) {
            Rect b=getBounds();p.setAlpha(255);p.setShader(gradient);c.drawRect(b,p);p.setShader(null);
            float unit=context.getResources().getDisplayMetrics().density;
            int step=dp(18);
            for(int j=0,y=b.top+dp(7);y<b.bottom;j++,y+=step){
                for(int i=0,x=b.left+dp(12)+(j%2)*dp(4);x<b.right;i++,x+=step){
                    int q=(i*17+j*31+i*j*3)%23;
                    float center=1-Math.min(1,Math.abs((float)x-b.exactCenterX())/(b.width()*.5f));
                    float t=(float)(y-b.top)/Math.max(1,b.height());
                    float fade=(t>.36f&&t<.76f)?1-.63f*center:1;
                    p.setColor(0xffbc5368);p.setAlpha(Math.round((q<4?47:q<7?34:27)*fade));
                    float r=(q<4?1.42f:.82f)*unit;
                    if(q==4){
                        diamond.rewind();diamond.moveTo(x,y-r*1.6f);diamond.lineTo(x+r*1.6f,y);
                        diamond.lineTo(x,y+r*1.6f);diamond.lineTo(x-r*1.6f,y);diamond.close();c.drawPath(diamond,p);
                    }else if(q==5){
                        p.setStrokeWidth(unit*.65f);c.drawLine(x-r*1.65f,y,x+r*1.65f,y,p);
                        c.drawLine(x,y-r*1.65f,x,y+r*1.65f,p);
                    }else c.drawCircle(x,y,r,p);
                }
            }
        }
        @Override public void setAlpha(int alpha){}
        @Override public void setColorFilter(ColorFilter filter){}
        @Override public int getOpacity(){return PixelFormat.OPAQUE;}
    }
}

package ru.wokker.nativepilot;

import android.app.Activity;
import android.graphics.Color;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.LayerDrawable;
import android.net.ConnectivityManager;
import android.net.NetworkCapabilities;
import android.os.Handler;
import android.os.Looper;
import android.os.SystemClock;
import android.view.Gravity;
import android.view.View;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONObject;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Isolated holiday presentation; does not change authorisation or update policy. */
final class HolidayVitrine {
    private static final String THEME="wokker-winter-2026-vitrine-v1";
    private final Activity host;
    private final NativeHttp api;
    private final Handler main=new Handler(Looper.getMainLooper());
    private final ExecutorService queue=Executors.newSingleThreadExecutor();
    private final Runnable tick=this::tick;
    private ScrollView anchor;
    private boolean login, foreground, pending, applied;
    private long epoch, activate, expire, refreshAt;
    private Drawable normal;
    private FrameLayout loginFrame, giftFrame, snowFrame;
    private HolidaySnow snow;
    private Drawable snowBackdrop;
    private View normalSeal, homeHeader;
    private TextView loginHeading, homeGreeting;
    private CharSequence normalLoginHeading;
    private LinearLayout homeBody;
    private HolidayTreeArt homeTree;
    private ImageView fir, boxes;
    private final View.OnAttachStateChangeListener attachListener=new View.OnAttachStateChangeListener(){
        public void onViewAttachedToWindow(View v){tick();}
        public void onViewDetachedFromWindow(View v){
            main.post(()->{if(v==anchor&&!v.isAttachedToWindow())bind(null,false);});
        }
    };
    private final Runnable placeGiftsLater=this::placeGifts;
    private final View.OnLayoutChangeListener layout=(v,l,t,r,b,ol,ot,or,ob)->queueGiftPlacement();

    // A child's layout listener runs inside the parent's layout pass. Adding or removing
    // sibling decorations there can invalidate the platform's child iteration.
    private void queueGiftPlacement(){
        main.removeCallbacks(placeGiftsLater);
        if(applied)main.post(placeGiftsLater);
    }

    HolidayVitrine(Activity host,NativeHttp api){this.host=host;this.api=api;}
    void bind(View view, boolean loginScene){
        if(view==anchor && login==loginScene)return;
        if(anchor!=null){anchor.removeOnAttachStateChangeListener(attachListener);anchor.removeOnLayoutChangeListener(layout);anchor.setOnScrollChangeListener(null);}
        clearArt();
        anchor=view instanceof ScrollView?(ScrollView)view:null;
        login=loginScene;
        if(anchor==null){invalidate();return;}
        anchor.addOnAttachStateChangeListener(attachListener);
        anchor.addOnLayoutChangeListener(layout);
        anchor.setOnScrollChangeListener((v,x,y,oldX,oldY)->queueGiftPlacement());
        anchor.post(tick);
    }
    void pause(){foreground=false;invalidate();}
    void resume(){foreground=true;tick();}
    void close(){pause();bind(null,false);queue.shutdownNow();}
    private void invalidate(){
        ++epoch;pending=false;activate=expire=refreshAt=0;main.removeCallbacks(tick);clearArt();
    }
    private static long longField(JSONObject obj,String k){
        Object v=obj.opt(k);
        return (v instanceof Integer || v instanceof Long)?((Number)v).longValue():-1;
    }
    static long[] lease(JSONObject value,long sent,long received){
        if(value==null || longField(value,"version")!=1 || !Boolean.TRUE.equals(value.opt("enabled")) ||
                !THEME.equals(value.opt("theme")) || !value.has("endsAtMs") || !value.isNull("endsAtMs"))
            return null;
        return VitrineWindow.parse(longField(value,"startsAtMs"),longField(value,"serverNowMs"),
            longField(value,"validUntilMs"),sent,received);
    }

    private boolean online(){
        ConnectivityManager manager=host.getSystemService(ConnectivityManager.class);
        NetworkCapabilities capabilities=manager==null?null:manager.getNetworkCapabilities(manager.getActiveNetwork());
        return capabilities!=null&&capabilities.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET);
    }
    private void tick(){
        main.removeCallbacks(tick);
        if(!foreground||anchor==null||!anchor.isAttachedToWindow()){clearArt();return;}
        if(!online()){
            invalidate();main.postDelayed(tick,2000);return;
        }
        long now=SystemClock.elapsedRealtime();
        if(VitrineWindow.visible(now,activate,expire,true,true,true)){if(!applied)applyArt();placeGifts();}else clearArt();
        if(!pending&&now>=refreshAt){
            pending=true;long requestEpoch=epoch; long requested=now;
            queue.execute(()->{
                long[] result=null;
                try{result=lease(new JSONObject(api.readVitrine()),requested,SystemClock.elapsedRealtime());}
                catch(Exception unavailable){/* Ordinary view is the safe fallback. */}
                long[] response=result;
                main.post(()->{
                    if(epoch!=requestEpoch)return;
                    pending=false;activate=response==null?0:response[0];expire=response==null?0:response[1];
                    refreshAt=SystemClock.elapsedRealtime()+(response==null?15000:40000);
                    tick();
                });
            });
        }
        long next=pending?Long.MAX_VALUE:refreshAt;
        if(activate>now)next=Math.min(next,activate);
        if(expire>now)next=Math.min(next,expire);
        if(applied)next=Math.min(next,now+1000);
        if(next!=Long.MAX_VALUE)main.postDelayed(tick,Math.max(1,next-now));
    }
    private int dp(int n){return Math.round(n*host.getResources().getDisplayMetrics().density);}
    private ImageView decoration(int asset){
        ImageView view=new ImageView(host);view.setImageResource(asset);view.setScaleType(ImageView.ScaleType.FIT_XY);
        view.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO);
        view.setClickable(false);view.setFocusable(false);
        return view.getDrawable()==null?null:view;
    }
    private void applyArt(){
        if(anchor.getChildCount()!=1)return;
        try{
            View content=anchor.getChildAt(0);
            if(login&&content instanceof FrameLayout&&((FrameLayout)content).getChildAt(0) instanceof LinearLayout){
                FrameLayout frame=(FrameLayout)content;
                LinearLayout brand=(LinearLayout)frame.getChildAt(0);
                View title=brand.findViewById(R.id.vitrine_login_heading);
                if(brand.getChildCount()<3||!(title instanceof TextView))return;
                ImageView art=decoration(R.drawable.vitrine_login_fir);
                if(art==null)return;
                art.setScaleType(ImageView.ScaleType.CENTER_CROP);
                FrameLayout.LayoutParams placement=new FrameLayout.LayoutParams(-1,dp(160),Gravity.TOP);
                frame.addView(art,0,placement);fir=art;loginFrame=frame;
                normalSeal=brand.getChildAt(0);normalSeal.setVisibility(View.INVISIBLE);
                loginHeading=(TextView)title;normalLoginHeading=loginHeading.getText();
                loginHeading.setText("С наступающим Новым годом!");
            }else if(!login&&content instanceof LinearLayout){
                LinearLayout body=(LinearLayout)content;
                View header=body.findViewById(R.id.vitrine_home_brand);
                if(header==null||header.getParent()!=body)return;
                Drawable asset=host.getDrawable(R.drawable.vitrine_home_fir);
                if(asset==null)return;
                normal=header.getBackground();homeHeader=header;homeBody=body;
                header.setBackground(new LayerDrawable(new Drawable[]{asset,new GradientDrawable(
                    GradientDrawable.Orientation.TOP_BOTTOM,new int[]{0xc8ffffff,Color.WHITE})}));
                homeGreeting=new TextView(host);
                homeGreeting.setText("С наступающим Новым годом!");
                homeGreeting.setTextColor(0xff9e2443);
                homeGreeting.setTextSize(15);
                homeGreeting.setTypeface(android.graphics.Typeface.DEFAULT,android.graphics.Typeface.BOLD);
                LinearLayout.LayoutParams words=new LinearLayout.LayoutParams(-1,-2);
                words.topMargin=dp(8);body.addView(homeGreeting,body.indexOfChild(header)+1,words);
                homeTree=new HolidayTreeArt(host);
                if(homeTree.hasArt()){
                    LinearLayout.LayoutParams scene=new LinearLayout.LayoutParams(-1,-2);
                    scene.topMargin=dp(16);body.addView(homeTree,scene);
                    homeTree.refreshVisibility();
                }
            }else return;
            if (anchor.getParent() instanceof FrameLayout) {
                snowFrame=(FrameLayout)anchor.getParent();
                snow=new HolidaySnow(host);
                int afterScroll=snowFrame.indexOfChild(anchor)+1;
                // Keep the scroll view at its existing child index for tab replacement.
                // Move its paper backdrop behind the snow; the UI and dock paint above it.
                snowBackdrop=anchor.getBackground();
                anchor.setBackground(null);
                snow.setBackground(snowBackdrop);
                snow.setTranslationZ(-1f);
                snowFrame.addView(snow, afterScroll, new FrameLayout.LayoutParams(-1,-1));
                snow.refresh();
            }
            applied=true;
        }catch(RuntimeException invalidAsset){clearArt();}
    }
    private void placeGifts(){
        if(!applied||anchor==null||!anchor.isAttachedToWindow())return;
        if(anchor.isInLayout()||(anchor.getParent() instanceof View&&((View)anchor.getParent()).isInLayout())){
            queueGiftPlacement();return;
        }
        if(snow!=null)snow.refresh();
        if(!login){if(homeTree!=null)homeTree.refreshVisibility();return;}
        if(anchor.getScrollY()!=0){removeGifts();return;}
        boolean keyboard=anchor.getHeight()<anchor.getRootView().getHeight()-dp(155);
        if(!VitrineWindow.gifts(host.getResources().getConfiguration().screenWidthDp,
            host.getResources().getConfiguration().fontScale,keyboard)||!(anchor.getParent() instanceof FrameLayout)){removeGifts();return;}
        FrameLayout parent=(FrameLayout)anchor.getParent();
        View content=anchor.getChildAt(0),last;
        if(login&&loginFrame!=null&&loginFrame.getChildCount()>1&&loginFrame.getChildAt(1) instanceof LinearLayout){
            LinearLayout b=(LinearLayout)loginFrame.getChildAt(1);
            last=b.getChildAt(b.getChildCount()-1);
        }else if(content instanceof LinearLayout){
            LinearLayout b=(LinearLayout)content;last=b.getChildAt(b.getChildCount()-1);
        }else {removeGifts();return;}
        if(last==null){removeGifts();return;}
        int[] root=new int[2],edge=new int[2];parent.getLocationInWindow(root);last.getLocationInWindow(edge);
        int start=edge[1]-root[1]+last.getHeight()+dp(8),end=anchor.getBottom()-dp(login?16:82);
        if(end-start<dp(74)){removeGifts();return;}
        int y=Math.min(end-dp(74),start+(end-start-dp(74))/2+dp(8));
        if(boxes==null){
            try{boxes=decoration(login?R.drawable.vitrine_login_gifts:R.drawable.vitrine_home_gifts);}
            catch(RuntimeException fail){return;}
            if(boxes==null)return;
            giftFrame=parent;
            FrameLayout.LayoutParams place=new FrameLayout.LayoutParams(dp(184),dp(74),Gravity.TOP|Gravity.CENTER_HORIZONTAL);
            place.topMargin=y;parent.addView(boxes,place);
        }else{
            FrameLayout.LayoutParams p=(FrameLayout.LayoutParams)boxes.getLayoutParams();
            if(p.topMargin!=y){p.topMargin=y;boxes.setLayoutParams(p);}
        }
    }
    private void removeGifts(){if(boxes!=null&&giftFrame!=null)giftFrame.removeView(boxes);boxes=null;giftFrame=null;}
    private void clearArt(){
        main.removeCallbacks(placeGiftsLater);
        applied=false;removeGifts();
        if(snow!=null){
            snow.stop();
            if(snowFrame!=null)snowFrame.removeView(snow);
            snow.setBackground(null);
            if(anchor!=null)anchor.setBackground(snowBackdrop);
        }
        snow=null;snowFrame=null;snowBackdrop=null;
        if(fir!=null&&loginFrame!=null)loginFrame.removeView(fir);
        if(normalSeal!=null)normalSeal.setVisibility(View.VISIBLE);
        if(loginHeading!=null)loginHeading.setText(normalLoginHeading);
        if(homeTree!=null){homeTree.stop();if(homeBody!=null)homeBody.removeView(homeTree);}
        if(homeBody!=null&&homeGreeting!=null)homeBody.removeView(homeGreeting);
        if(homeHeader!=null)homeHeader.setBackground(normal);
        fir=null;loginFrame=null;normalSeal=null;loginHeading=null;normalLoginHeading=null;
        homeHeader=null;normal=null;homeBody=null;homeGreeting=null;homeTree=null;
    }
}

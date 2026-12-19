package ru.wokker.nativepilot;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.RadialGradient;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.Shader;
import android.os.SystemClock;
import android.view.View;

/** Non-interactive local artwork. Only the glow is animated, never the application layout. */
final class HolidayTreeArt extends View {
    private static Bitmap cachedArtwork;
    private static final float[][] POINTS={
        {0.615347f,0.161386f,1f},
        {0.561285f,0.237413f,1f},
        {0.649097f,0.262768f,1f},
        {0.689618f,0.279659f,1f},
        {0.541042f,0.313477f,1f},
        {0.601806f,0.330367f,1f},
        {0.676111f,0.355722f,1f},
        {0.507257f,0.372613f,1f},
        {0.581562f,0.397967f,1f},
        {0.642361f,0.423322f,1f},
        {0.723403f,0.406395f,1f},
        {0.480243f,0.431749f,1f},
        {0.541042f,0.44864f,1f},
        {0.723403f,0.566949f,1f},
        {0.797708f,0.58384f,1f},
        {0.439722f,0.617622f,1f},
        {0.507257f,0.626085f,1f},
        {0.601806f,0.634549f,1f},
        {0.682882f,0.65144f,1f},
        {0.743646f,0.66833f,1f},
        {0.817951f,0.685221f,1f},
        {0.426215f,0.719039f,1f},
        {0.487014f,0.73593f,1f},
        {0.568056f,0.727467f,1f},
        {0.642361f,0.752821f,1f},
        {0.723403f,0.752821f,1f},
        {0.784201f,0.769712f,1f},
        {0.608576f,0.795067f,1f},
        {0.439722f,0.482458f,1.45f},
        {0.510625f,0.507812f,1.45f},
        {0.581562f,0.524703f,1.45f},
        {0.652465f,0.524703f,1.45f},
        {0.723403f,0.507812f,1.45f},
        {0.794306f,0.482458f,1.45f},
        {0.534271f,0.397967f,1.8f},
        {0.622083f,0.25434f,1.8f},
        {0.716632f,0.65144f,1.8f}
    };
    private final Bitmap artwork;
    private final Rect visibleRect=new Rect();
    private final RectF artworkBounds=new RectF();
    private final Paint image=new Paint(Paint.ANTI_ALIAS_FLAG|Paint.FILTER_BITMAP_FLAG);
    private final Paint light=new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RadialGradient halo=new RadialGradient(0,0,1,
        new int[]{0x9dfff3ac,0x82ffd77c,0x46ffbf5d,0x00ffb45b},new float[]{0f,.19f,.43f,1f},Shader.TileMode.CLAMP);
    private boolean running;
    HolidayTreeArt(Context context){
        super(context);
        if(cachedArtwork==null)cachedArtwork=BitmapFactory.decodeResource(getResources(),R.drawable.vitrine_home_tree_scene);
        artwork=cachedArtwork;
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
        setFocusable(false);
        setClickable(false);
        light.setShader(halo);
    }
    boolean hasArt(){return artwork!=null;}
    void refreshVisibility(){
        boolean next=artwork!=null&&isAttachedToWindow()&&getWindowVisibility()==VISIBLE
            &&isShown()&&getLocalVisibleRect(visibleRect)&&HolidaySnow.motionAllowed(getContext());
        if(next!=running){running=next;invalidate();}
    }
    void stop(){running=false;}
    @Override protected void onAttachedToWindow(){super.onAttachedToWindow();post(this::refreshVisibility);}
    @Override protected void onDetachedFromWindow(){stop();super.onDetachedFromWindow();}
    @Override protected void onMeasure(int widthSpec,int heightSpec){
        int width=MeasureSpec.getSize(widthSpec),height=artwork==null?0:Math.round(width * (float)artwork.getHeight() / artwork.getWidth());
        setMeasuredDimension(resolveSize(width,widthSpec),resolveSize(height,heightSpec));
    }
    @Override protected void onDraw(Canvas canvas){
        if(artwork==null||getWidth()==0||getHeight()==0)return;
        float width=getWidth(),height=getHeight();
        artworkBounds.set(0,0,width,height);
        canvas.drawBitmap(artwork,null,artworkBounds,image);
        float seconds=(SystemClock.uptimeMillis()%60000L)/1000f;
        for(int i=0;i<POINTS.length;i++){
            float[] point=POINTS[i];
            float size=width*.024f*point[2];
            float wave=running?(float)(.5+.5*Math.sin(seconds*(1.22+(i%7)*.12)+i*2.39)):.58f;
            light.setAlpha((int)(86+wave*131));
            int save=canvas.save();
            canvas.translate(width*point[0],height*point[1]);canvas.scale(size,size);
            canvas.drawCircle(0,0,1,light);
            canvas.restoreToCount(save);
        }
        if(running)postInvalidateDelayed(33);
    }
}

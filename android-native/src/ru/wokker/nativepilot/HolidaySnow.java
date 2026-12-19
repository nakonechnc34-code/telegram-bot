package ru.wokker.nativepilot;

import android.animation.ValueAnimator;
import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.os.PowerManager;
import android.os.SystemClock;
import android.view.View;

/** Non-interactive snowfall across the seasonal screen. */
final class HolidaySnow extends View {
    private static final int COUNT = 36;
    private static final float[] ARM_X = {.866f, .866f, 0f, -.866f, -.866f, 0f};
    private static final float[] ARM_Y = {-.5f, .5f, 1f, .5f, -.5f, -1f};
    private final Paint ink = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint ice = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final PowerManager power;
    private final float density;
    private boolean running;
    private boolean installed = true;
    private long started;

    HolidaySnow(Context context) {
        super(context);
        power = context.getSystemService(PowerManager.class);
        density = getResources().getDisplayMetrics().density;
        setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        setFocusable(false);
        setClickable(false);
        ink.setColor(0xfffafcff);
        ice.setColor(0xff7392b3);
        ink.setStrokeCap(Paint.Cap.ROUND);
        ice.setStrokeCap(Paint.Cap.ROUND);
        ink.setStrokeWidth(.63f * density);
        ice.setStrokeWidth(1.55f * density);
    }

    static boolean motionAllowed(Context context) {
        PowerManager manager = context.getSystemService(PowerManager.class);
        return ValueAnimator.areAnimatorsEnabled() && (manager == null || !manager.isPowerSaveMode());
    }

    void refresh() {
        boolean next = installed && isAttachedToWindow() && isShown() && hasWindowFocus()
            && getWindowVisibility() == VISIBLE && motionAllowed(getContext());
        if (next != running) {
            running = next;
            if (next) started = SystemClock.uptimeMillis();
            invalidate();
        }
    }

    void stop() { installed = false; running = false; invalidate(); }

    @Override protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        refresh();
    }
    @Override public void onWindowFocusChanged(boolean focused) {
        super.onWindowFocusChanged(focused);
        refresh();
    }
    @Override protected void onDetachedFromWindow() {
        running = false;
        super.onDetachedFromWindow();
    }
    @Override public boolean onTouchEvent(android.view.MotionEvent ignored) { return false; }

    @Override protected void onDraw(Canvas canvas) {
        if (!running || getWidth() == 0 || getHeight() == 0) return;
        float secs = (SystemClock.uptimeMillis() - started) / 1000f;
        float fall = Math.max(0, getHeight() - 34f * density);
        for (int i = 0; i < COUNT; i++) {
            float phase = (secs / (9f + i % 11) + ((i * 43) % 97) / 97f) % 1f;
            float opacity = Math.min(1f, Math.min(phase * 9f, (1f - phase) * 8f));
            float y = phase * fall;
            float x = getWidth() * (.03f + ((i * 371) % 997) / 1061f)
                + density * 6f * (float)Math.sin(secs * .48f + i);
            if (x > getWidth() * .15f && x < getWidth() * .85f) opacity *= .44f;
            float radius = (i % 4 == 0 ? 5.7f : 2.2f + .46f * (i % 5)) * density;
            ink.setAlpha(Math.round(222 * opacity));
            ice.setAlpha(Math.round(221 * opacity));
            if (i % 4 != 0) {
                canvas.drawCircle(x,y,radius,ice);
                canvas.drawCircle(x,y,radius * .73f,ink);
            } else {
                for (int a = 0; a < ARM_X.length; a++) {
                    float ex = x + ARM_X[a] * radius, ey = y + ARM_Y[a] * radius;
                    canvas.drawLine(x,y,ex,ey,ice);
                    canvas.drawLine(x,y,ex,ey,ink);
                }
            }
        }
        postInvalidateDelayed(45L);
    }
}

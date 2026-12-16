package ru.wokker.nativepilot;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.DashPathEffect;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.drawable.GradientDrawable;
import android.view.Gravity;
import android.view.View;
import android.widget.LinearLayout;
import android.widget.TextView;
import java.text.NumberFormat;
import java.time.LocalDate;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import org.json.JSONObject;

/** Read-only projection of the authorized, unfiltered Sales overview, never a separate total. */
final class HomeSales {
    private static final int INK=WokkerHome.INK, MUTED=WokkerHome.MUTED;
    private final Context ui;
    private final WorkspaceStyle style;
    HomeSales(Context context){this(context,null);}
    HomeSales(Context context,WorkspaceStyle style){ui=context;this.style=style;}

    static boolean matches(JSONObject raw,LocalDate day){
        if(raw==null)return false;
        String date=day.toString();
        JSONObject live=raw.optJSONObject("live_today");
        return date.equals(raw.optString("date_from"))&&date.equals(raw.optString("date_to"))
            &&(live==null||live.length()==0||date.equals(live.optString("date")));
    }
    private int dp(float v){return Math.round(v*ui.getResources().getDisplayMetrics().density);}
    private TextView label(String copy,int size,int ink,int weight){
        TextView t=new TextView(ui);t.setText(copy);t.setTextColor(ink);t.setTextSize(size);
        t.setTypeface(style==null?SalesControls.weight(weight):weight>=620?style.bold:style.regular);t.setIncludeFontPadding(false);return t;
    }
    private void add(LinearLayout parent,View child,int gap){
        LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.topMargin=dp(gap);parent.addView(child,lp);
    }
    private GradientDrawable shape(int tint,int radius){
        GradientDrawable bg=new GradientDrawable();bg.setColor(tint);bg.setCornerRadius(dp(radius));return bg;
    }
    private String number(double value){
        NumberFormat fmt=NumberFormat.getNumberInstance(new Locale("ru"));fmt.setMaximumFractionDigits(1);
        return fmt.format(value);
    }
    void draw(LinearLayout card,LinearLayout head,JSONObject raw,boolean loading,boolean failed,boolean stale){
        LocalDate day=LocalDate.now(PilotFilters.MSK);
        boolean valid=matches(raw,day);
        JSONObject live=valid?PilotData.obj(raw,"live_today"):new JSONObject();
        Double liveValue=PilotData.value(live,"turnover");
        Double current=valid&&raw.optBoolean("has_data")?PilotData.value(raw,"turnover"):null;
        String priorDay=day.minusDays(7).toString();
        boolean comparable=current!=null&&priorDay.equals(raw.optString("previous_date_from"))&&priorDay.equals(raw.optString("previous_date_to"));
        Double prior=comparable?PilotData.value(raw,"previous_turnover"):null;
        int hour=valid?raw.optInt("cutoff_hour",-1):-1;
        String cutoff=hour>=0&&hour<=24?String.format(Locale.ROOT,"до %02d:00",hour):"";
        String clock=live.optString("loaded_at","");
        boolean hasTime=liveValue!=null&&clock.matches("([01][0-9]|2[0-3]):[0-5][0-9]");
        String stamp="Сегодня"+(hasTime?" к "+clock+" МСК":current!=null&&!cutoff.isEmpty()?" "+cutoff+" МСК":"");
        boolean tight=ui.getResources().getConfiguration().screenWidthDp<355||ui.getResources().getConfiguration().fontScale>1.16f;
        TextView time=label(stamp,13,MUTED,510);
        if(tight)add(card,time,7);else head.addView(time);
        card.setMinimumHeight(dp(158));
        if(loading){
            add(card,label("Загружаем данные Sales…",14,MUTED,560),12);
            return;
        }
        if(current==null&&(liveValue==null||liveValue==0)){
            add(card,label(failed?"Не удалось обновить":"Нет данных",18,MUTED,640),12);
            add(card,label("Сводка · План · Рейтинг",13,MUTED,510),6);
            return;
        }
        Double value=liveValue!=null?liveValue:current;
        String total=live.optBoolean("confirmed_empty")&&value==0?"0,00 ₽":number(value)+" ₽";
        List<SalesOverview.Point> series=prior!=null?SalesOverview.points(raw,current,prior):Collections.emptyList();
        LinearLayout group=new LinearLayout(ui);group.setOrientation(tight?LinearLayout.VERTICAL:LinearLayout.HORIZONTAL);
        group.setGravity(Gravity.CENTER_VERTICAL);group.setBaselineAligned(false);
        LinearLayout values=new LinearLayout(ui);values.setOrientation(LinearLayout.VERTICAL);
        TextView amount=label(total,26,INK,790);add(values,amount,0);
        if(prior!=null){
            add(values,label("К прошлой неделе"+(cutoff.isEmpty()?"":" · "+cutoff),12,MUTED,540),6);
            double diff=current-prior;String sign=diff>0?"+":"";
            int ink=diff>0?0xff08714a:diff<0?0xffb30f31:MUTED;
            TextView delta=label(sign+number(diff)+" ₽",14,ink,700);
            LinearLayout change=new LinearLayout(ui);change.setGravity(Gravity.CENTER_VERTICAL);
            if(prior>0){
                TextView percent=label(sign+number(diff/prior*100)+"%",13,ink,720);
                percent.setPadding(dp(6),dp(3),dp(6),dp(3));
                percent.setBackground(shape(diff>0?0xffe0f6ea:diff<0?0xffffe8ed:0xffe9edf3,7));
                change.addView(percent);delta.setPadding(dp(6),0,0,0);
            }
            change.addView(delta);add(values,change,6);
        }else add(values,label("Нет сравнения",13,MUTED,510),8);
        if(stale)add(values,label("Последние доступные данные",12,MUTED,530),5);
        boolean stack=tight||amount.getPaint().measureText(total)>dp(154);
        if(stack)group.setOrientation(LinearLayout.VERTICAL);
        group.addView(values,new LinearLayout.LayoutParams(stack?-1:0,-2,stack?0:1));
        if(!series.isEmpty()){
            LinearLayout.LayoutParams chart=new LinearLayout.LayoutParams(stack?-1:dp(132),dp(stack?45:64));
            if(stack)chart.topMargin=dp(8);else chart.leftMargin=dp(7);
            group.addView(new Spark(series),chart);
        }
        add(card,group,9);
    }

    private final class Spark extends View {
        private final List<SalesOverview.Point> series;
        private final Paint stroke=new Paint(Paint.ANTI_ALIAS_FLAG);
        private final DashPathEffect dotted=new DashPathEffect(new float[]{dp(4),dp(4)},0);
        private final Path line=new Path();
        Spark(List<SalesOverview.Point> source){
            super(ui);series=source;setImportantForAccessibility(IMPORTANT_FOR_ACCESSIBILITY_NO);
            stroke.setStyle(Paint.Style.STROKE);stroke.setStrokeCap(Paint.Cap.ROUND);stroke.setStrokeJoin(Paint.Join.ROUND);
        }
        @Override protected void onDraw(Canvas canvas){
            float pad=dp(5),width=getWidth()-2*pad,height=getHeight()-2*pad;
            long first=series.get(0).slot,span=series.get(series.size()-1).slot-first;
            if(span<=0||width<=0||height<=0)return;
            double low=0,high=0;
            for(SalesOverview.Point p:series){low=Math.min(low,Math.min(p.current,p.past));high=Math.max(high,Math.max(p.current,p.past));}
            if(high<=low)return;
            for(boolean past:new boolean[]{true,false}){
                line.reset();long last=Long.MIN_VALUE;
                for(SalesOverview.Point p:series){
                    float x=pad+width*(p.slot-first)/span,y=pad+height*(float)((high-(past?p.past:p.current))/(high-low));
                    if(p.slot==last+1)line.lineTo(x,y);else line.moveTo(x,y);
                    last=p.slot;
                }
                stroke.setStrokeWidth(dp(past?1.6f:2.4f));stroke.setColor(past?0xff8a94a5:0xffdb173c);
                stroke.setPathEffect(past?dotted:null);canvas.drawPath(line,stroke);
            }
            final SalesOverview.Point end=series.get(series.size()-1);
            final float y=pad+height*(float)((high-end.current)/(high-low));
            stroke.setStyle(Paint.Style.FILL);stroke.setColor(WokkerHome.WHITE);
            canvas.drawCircle(getWidth()-pad,y,dp(4),stroke);
            stroke.setColor(0xffdb173c);canvas.drawCircle(getWidth()-pad,y,dp(3),stroke);
            stroke.setStyle(Paint.Style.STROKE);
        }
    }
}

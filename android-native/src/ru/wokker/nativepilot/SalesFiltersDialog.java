package ru.wokker.nativepilot;

import android.app.AlertDialog;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.text.TextWatcher;
import android.text.Editable;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.*;
import java.time.LocalDate;
import java.time.YearMonth;
import java.time.format.DateTimeFormatter;
import java.time.temporal.ChronoUnit;
import java.util.*;

final class SalesFiltersDialog {
    private static final int RED=0xff932435, TINT=0xfff8e9ed, INK=0xff172338, MUTED=0xff52647a, PALE=0xfff4f6fa;
    private static final Locale RU=new Locale("ru");
    interface RestaurantApply{void accept(Set<String> selected);}
    interface RangeApply{void accept(LocalDate from,LocalDate to);}
    private final MainActivity ui;
    SalesFiltersDialog(MainActivity ui){this.ui=ui;}
    private int dp(int n){return Math.round(n*ui.getResources().getDisplayMetrics().density);}
    private LinearLayout col(){LinearLayout box=new LinearLayout(ui);box.setOrientation(LinearLayout.VERTICAL);return box;}
    private LinearLayout row(){LinearLayout box=new LinearLayout(ui);box.setGravity(Gravity.CENTER_VERTICAL);return box;}
    private TextView text(String copy,int size,int fg){
        TextView t=new TextView(ui);t.setText(copy);t.setTextSize(size);t.setTextColor(fg);return t;
    }
    private void add(LinearLayout parent,View view,int top){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.topMargin=dp(top);parent.addView(view,p);
    }
    private void side(LinearLayout row,View v,int h){
        row.addView(v,new LinearLayout.LayoutParams(0,h<0?h:dp(h),1));
    }
    private Button btn(String label,int size,Runnable click){
        Button b=new Button(ui);b.setAllCaps(false);b.setTextSize(size);b.setTextColor(INK);
        b.setMinWidth(0);b.setMinimumWidth(0);b.setMinHeight(0);b.setMinimumHeight(0);b.setPadding(dp(2),dp(2),dp(2),dp(2));
        b.setText(label);b.setOnClickListener(v->click.run());return b;
    }
    private GradientDrawable fill(int color){
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(7));return d;
    }
    private ScrollView scroll(LinearLayout child){
        ScrollView scroll=new ScrollView(ui);scroll.setFillViewport(false);scroll.addView(child);return scroll;
    }
    private static String normalize(String s){return s.trim().toLowerCase(RU).replace('ё','е');}
    void restaurants(Map<String,String> directory,Set<String> selected,RestaurantApply onApply){
        Set<String> draft=new LinkedHashSet<>();
        if(selected.isEmpty())draft.addAll(directory.keySet());
        else for(String id:directory.keySet())if(selected.contains(id))draft.add(id);
        LinearLayout content=col();content.setPadding(dp(12),0,dp(12),dp(8));
        EditText search=new EditText(ui);search.setHint("Найти ресторан");search.setContentDescription("Поиск ресторана");
        search.setSingleLine(true);search.setTextSize(15);search.setSaveEnabled(false);add(content,search,3);
        LinearLayout commands=row();
        TextView status=text("",13,MUTED);LinearLayout list=col();
        ScrollView directoryScroll=scroll(list);
        int height=Math.max(112,Math.min(270,ui.getResources().getConfiguration().screenHeightDp/3));
        content.addView(commands,new LinearLayout.LayoutParams(-1,-2));add(content,status,5);
        content.addView(directoryScroll,new LinearLayout.LayoutParams(-1,dp(height)));
        AlertDialog dialog=new AlertDialog.Builder(ui).setTitle("Рестораны").setView(content)
            .setNegativeButton("Отмена",null).setPositiveButton("Применить",null).create();
        Runnable count=()->{
            status.setText(directory.isEmpty()?"Нет доступных ресторанов.":
                draft.size()==directory.size()?"Все рестораны":draft.size()+" из "+directory.size());
            dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(!draft.isEmpty()&&(draft.size()<=100||draft.size()==directory.size()));
        };
        Runnable draw=()->{
            list.removeAllViews();String needle=normalize(search.getText().toString());
            for(Map.Entry<String,String> entry:directory.entrySet()){
                if(!normalize(entry.getValue()).contains(needle))continue;
                CheckBox check=new CheckBox(ui);check.setText(entry.getValue());check.setTextColor(INK);check.setTextSize(15);
                check.setButtonTintList(ColorStateList.valueOf(RED));check.setMinHeight(dp(44));check.setChecked(draft.contains(entry.getKey()));
                check.setOnCheckedChangeListener((v,on)->{if(on)draft.add(entry.getKey());else draft.remove(entry.getKey());count.run();});
                add(list,check,1);
            }
            if(!directory.isEmpty()&&list.getChildCount()==0)add(list,text("Ничего не найдено",13,MUTED),12);
            count.run();
        };
        Button all=btn("Выбрать все",12,()->{draft.addAll(directory.keySet());draw.run();});
        Button clear=btn("Снять все",12,()->{draft.clear();draw.run();});
        all.setEnabled(!directory.isEmpty());clear.setEnabled(!directory.isEmpty());search.setEnabled(!directory.isEmpty());
        side(commands,all,44);side(commands,clear,44);
        content.setFocusableInTouchMode(true);content.requestFocus();
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN|WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        ui.showSalesDialog(dialog);draw.run();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            if(draft.isEmpty()||(draft.size()>100&&draft.size()!=directory.size()))return;
            LinkedHashSet<String> result=new LinkedHashSet<>();
            if(draft.size()<directory.size())for(String key:directory.keySet())if(draft.contains(key))result.add(key);
            dialog.dismiss();onApply.accept(result);
        });
        search.addTextChangedListener(new TextWatcher(){
            public void beforeTextChanged(CharSequence s,int start,int count,int after){}
            public void onTextChanged(CharSequence s,int start,int before,int count){draw.run();}
            public void afterTextChanged(Editable s){}
        });
    }

    private static final class Dates {
        LocalDate first,last;
        YearMonth month;
        boolean second;
        Dates(LocalDate now,LocalDate min,LocalDate start,LocalDate end){
            first=start.isBefore(min)?min:start;last=end.isAfter(now)?now:end;
            if(last.isBefore(first))first=last=now;
            month=YearMonth.from(last);
        }
        void choose(LocalDate value){
            if(!second){first=value;last=null;second=true;}
            else{last=value;if(last.isBefore(first)){LocalDate prev=first;first=last;last=prev;}second=false;}
        }
        boolean valid(){return last!=null&&ChronoUnit.DAYS.between(first,last)<=366;}
    }
    private GradientDrawable dayFill(int color,int left,int right){
        GradientDrawable bg=new GradientDrawable();
        bg.setColor(color);
        bg.setCornerRadii(new float[]{dp(left),dp(left),dp(right),dp(right),dp(right),dp(right),dp(left),dp(left)});
        return bg;
    }
    private void flat(Button key,int color,android.graphics.drawable.Drawable background){
        key.setStateListAnimator(null);
        key.setTextColor(color);
        key.setBackground(new android.graphics.drawable.RippleDrawable(
            ColorStateList.valueOf(0x21932435),background,fill(Color.WHITE)));
    }
    void calendar(LocalDate now,LocalDate min,LocalDate start,LocalDate end,RangeApply onApply){
        Dates d=new Dates(now,min,start,end);
        DateTimeFormatter monthName=DateTimeFormatter.ofPattern("LLLL yyyy",RU);
        DateTimeFormatter full=DateTimeFormatter.ofPattern("d MMMM yyyy",RU);
        DateTimeFormatter shortDate=DateTimeFormatter.ofPattern("dd.MM.yyyy",RU);
        LinearLayout content=col();content.setPadding(dp(6),0,dp(6),dp(5));
        LinearLayout grid=col(), navigation=row(), week=row();
        TextView month=text("",15,INK), preview=text("",13,MUTED);month.setGravity(Gravity.CENTER);
        month.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        preview.setAccessibilityLiveRegion(View.ACCESSIBILITY_LIVE_REGION_POLITE);
        AlertDialog popup=new AlertDialog.Builder(ui).setTitle("Свои даты").setView(scroll(content))
            .setNegativeButton("Отмена",null).setPositiveButton("Применить",null).create();
        Button[] arrows=new Button[2];
        Runnable redraw=()->{
            String label=d.month.format(monthName);
            month.setText(label.substring(0,1).toUpperCase(RU)+label.substring(1));
            arrows[0].setEnabled(d.month.isAfter(YearMonth.from(min)));
            arrows[1].setEnabled(d.month.isBefore(YearMonth.from(now)));
            for(Button arrow:arrows)arrow.setTextColor(arrow.isEnabled()?RED:MUTED);
            grid.removeAllViews();int offset=d.month.atDay(1).getDayOfWeek().getValue()-1;
            int slots=offset+d.month.lengthOfMonth();
            for(int index=0;index<slots;){
                LinearLayout line=row();
                for(int weekday=0;weekday<7;weekday++,index++){
                    int number=index-offset+1;
                    if(number<1||number>d.month.lengthOfMonth()){side(line,new Space(ui),44);continue;}
                    LocalDate day=d.month.atDay(number);
                    Button cell=btn(String.valueOf(number),12,()->{
                        d.choose(day);((Runnable)grid.getTag()).run();
                        View refreshed=grid.findViewWithTag(day);if(refreshed!=null)refreshed.requestFocus();
                    });
                    cell.setTag(day);
                    cell.setContentDescription(day.format(full));
                    boolean available=!day.isBefore(min)&&!day.isAfter(now);
                    boolean first=day.equals(d.first), last=day.equals(d.last);
                    boolean edge=first||last;
                    boolean inside=!day.isBefore(d.first)&&(d.last==null?edge:!day.isAfter(d.last));
                    cell.setEnabled(available);cell.setSelected(inside);
                    FrameLayout slot=new FrameLayout(ui);
                    if(inside)slot.setBackground(dayFill(TINT,first?14:0,(last||d.last==null)?14:0));
                    flat(cell,!available?0xff768399:edge?Color.WHITE:inside?RED:INK,
                        edge?new android.graphics.drawable.InsetDrawable(dayFill(RED,14,14),dp(1),dp(2),dp(1),dp(2)):null);
                    if(edge)cell.setTypeface(android.graphics.Typeface.DEFAULT,android.graphics.Typeface.BOLD);
                    FrameLayout.LayoutParams cellSize=new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER);
                    slot.addView(cell,cellSize);
                    side(line,slot,44);
                }
                add(grid,line,0);
            }
            preview.setText(d.last==null?"Выбери начало и конец периода (для одного дня нажми его дважды).":
                !d.valid()?"Выбери период не длиннее 367 дней.":
                d.first.equals(d.last)?d.first.format(shortDate):d.first.format(shortDate)+" — "+d.last.format(shortDate));
            popup.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(d.valid());
        };
        grid.setTag(redraw);
        arrows[0]=btn("‹",23,()->{d.month=d.month.minusMonths(1);redraw.run();});
        arrows[1]=btn("›",23,()->{d.month=d.month.plusMonths(1);redraw.run();});
        arrows[0].setContentDescription("Предыдущий месяц");arrows[1].setContentDescription("Следующий месяц");
        flat(arrows[0],RED,null);flat(arrows[1],RED,null);
        navigation.addView(arrows[0],new LinearLayout.LayoutParams(dp(42),dp(44)));
        side(navigation,month,-2);navigation.addView(arrows[1],new LinearLayout.LayoutParams(dp(42),dp(44)));
        for(String day:new String[]{"Пн","Вт","Ср","Чт","Пт","Сб","Вс"}){
            TextView label=text(day,10,MUTED);label.setGravity(Gravity.CENTER);side(week,label,22);
        }
        add(content,navigation,0);add(content,week,2);add(content,grid,0);add(content,preview,5);
        ui.showSalesDialog(popup);
        for(int button:new int[]{AlertDialog.BUTTON_NEGATIVE,AlertDialog.BUTTON_POSITIVE}){
            Button action=popup.getButton(button);
            action.setAllCaps(false);
            action.setTextColor(new ColorStateList(new int[][]{new int[]{-android.R.attr.state_enabled},new int[]{}},
                new int[]{MUTED,button==AlertDialog.BUTTON_POSITIVE?RED:INK}));
        }
        redraw.run();
        popup.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{if(d.valid()){popup.dismiss();onApply.accept(d.first,d.last);}});
    }
}

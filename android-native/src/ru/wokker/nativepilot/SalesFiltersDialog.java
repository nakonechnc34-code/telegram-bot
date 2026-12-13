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
        SalesControls design=new SalesControls(ui);
        LinearLayout content=col();content.setPadding(dp(15),dp(13),dp(15),dp(12));
        TextView heading=text("Рестораны",18,INK);heading.setTypeface(SalesControls.weight(750));
        if(android.os.Build.VERSION.SDK_INT>=28)heading.setAccessibilityHeading(true);
        add(content,heading,0);
        EditText search=new EditText(ui);search.setHint("Найти ресторан");search.setContentDescription("Поиск ресторана");
        search.setSingleLine(true);search.setTextSize(15);search.setSaveEnabled(false);
        search.setTextColor(INK);search.setHintTextColor(MUTED);search.setMinimumHeight(dp(44));search.setPadding(dp(10),dp(4),dp(10),dp(4));
        GradientDrawable field=fill(Color.WHITE);field.setCornerRadius(dp(10));field.setStroke(dp(1),SalesControls.LINE);
        search.setBackground(field);add(content,search,7);
        LinearLayout commands=row();commands.setGravity(Gravity.END|Gravity.CENTER_VERTICAL);
        TextView status=text("",13,MUTED);LinearLayout list=col();
        int height=Math.max(112,Math.min(335,Math.round(ui.getResources().getConfiguration().screenHeightDp*.39f)));
        ScrollView directoryScroll=new ScrollView(ui){
            @Override protected void onMeasure(int widthSpec,int heightSpec){
                int max=dp(height), mode=View.MeasureSpec.getMode(heightSpec);
                if(mode!=View.MeasureSpec.UNSPECIFIED)max=Math.min(max,View.MeasureSpec.getSize(heightSpec));
                super.onMeasure(widthSpec,View.MeasureSpec.makeMeasureSpec(max,View.MeasureSpec.AT_MOST));
            }
        };
        directoryScroll.setVerticalScrollBarEnabled(false);directoryScroll.addView(list);
        add(content,commands,2);add(content,status,2);add(content,directoryScroll,6);
        LinearLayout footer=row();footer.setGravity(Gravity.END|Gravity.CENTER_VERTICAL);add(content,footer,10);
        AlertDialog dialog=new AlertDialog.Builder(ui).setView(content).create();
        TextView apply=design.action("Применить",14,Color.WHITE,RED,0,10,()->{
            if(draft.isEmpty()||(draft.size()>100&&draft.size()!=directory.size()))return;
            LinkedHashSet<String> result=new LinkedHashSet<>();
            if(draft.size()<directory.size())for(String key:directory.keySet())if(draft.contains(key))result.add(key);
            dialog.dismiss();onApply.accept(result);
        });
        Runnable count=()->{
            status.setText(directory.isEmpty()?"Нет доступных ресторанов.":
                draft.size()==directory.size()?"Все рестораны":draft.size()+" из "+directory.size());
            boolean enabled=!draft.isEmpty()&&(draft.size()<=100||draft.size()==directory.size());
            apply.setEnabled(enabled);apply.setAlpha(enabled?1f:.55f);
        };
        Map<String,CheckBox> boxes=new LinkedHashMap<>();
        for(Map.Entry<String,String> entry:directory.entrySet()){
            View divider=new View(ui);divider.setBackgroundColor(SalesControls.LINE);
            list.addView(divider,new LinearLayout.LayoutParams(-1,dp(1)));
            CheckBox check=new CheckBox(ui);check.setText(entry.getValue());check.setTextColor(INK);check.setTextSize(15);
            check.setPadding(0,dp(3),dp(4),dp(3));check.setCompoundDrawablePadding(dp(7));
            check.setButtonTintList(new ColorStateList(new int[][]{new int[]{android.R.attr.state_checked},new int[]{}},new int[]{RED,MUTED}));
            check.setMinHeight(dp(44));check.setChecked(draft.contains(entry.getKey()));
            check.setStateListAnimator(null);design.actionStyle(check,Color.TRANSPARENT,0,7);
            check.setOnCheckedChangeListener((v,on)->{if(on)draft.add(entry.getKey());else draft.remove(entry.getKey());count.run();});
            add(list,check,0);boxes.put(entry.getKey(),check);
            check.setTag(divider);
        }
        TextView empty=text("Ничего не найдено",13,MUTED);add(list,empty,10);empty.setVisibility(View.GONE);
        Runnable filter=()->{
            String needle=normalize(search.getText().toString());boolean any=false;
            for(Map.Entry<String,CheckBox> entry:boxes.entrySet()){
                CheckBox box=entry.getValue();
                boolean visible=normalize(directory.get(entry.getKey())).contains(needle);
                box.setVisibility(visible?View.VISIBLE:View.GONE);((View)box.getTag()).setVisibility(box.getVisibility());
                any|=visible;
            }
            empty.setVisibility(!directory.isEmpty()&&!any?View.VISIBLE:View.GONE);
            directoryScroll.scrollTo(0,0);
        };
        TextView all=design.action("Выбрать все",13,RED,Color.TRANSPARENT,0,10,()->{
            for(CheckBox box:boxes.values())box.setChecked(true);
        });
        TextView clear=design.action("Снять все",13,RED,Color.TRANSPARENT,0,10,()->{
            for(CheckBox box:boxes.values())box.setChecked(false);
        });
        for(TextView control:new TextView[]{all,clear}){
            control.setEnabled(!directory.isEmpty());if(directory.isEmpty())control.setAlpha(.55f);
            SalesControls.fitSingleLine(control,13);side(commands,control,-2);
        }
        search.setEnabled(!directory.isEmpty());
        TextView cancel=design.action("Отмена",14,INK,Color.TRANSPARENT,0,10,dialog::dismiss);
        side(footer,cancel,-2);side(footer,apply,-2);
        content.setFocusableInTouchMode(true);content.requestFocus();
        dialog.getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_HIDDEN|WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        if(!ui.showSalesDialog(dialog))return;
        if(dialog.getWindow()!=null){
            GradientDrawable panel=fill(Color.WHITE);panel.setCornerRadius(dp(22));panel.setStroke(dp(1),SalesControls.LINE);
            dialog.getWindow().setBackgroundDrawable(panel);
            dialog.getWindow().setLayout(Math.min(dp(420),Math.round(ui.getResources().getDisplayMetrics().widthPixels*.94f)),-2);
        }
        count.run();
        search.addTextChangedListener(new TextWatcher(){
            public void beforeTextChanged(CharSequence s,int start,int count,int after){}
            public void onTextChanged(CharSequence s,int start,int before,int count){filter.run();}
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
        android.graphics.drawable.StateListDrawable states=new android.graphics.drawable.StateListDrawable();
        GradientDrawable focus=fill(Color.TRANSPARENT);focus.setStroke(dp(1),RED);
        states.addState(new int[]{android.R.attr.state_focused},background==null?focus:
            new android.graphics.drawable.LayerDrawable(new android.graphics.drawable.Drawable[]{background.getConstantState().newDrawable(),focus}));
        states.addState(new int[]{},background==null?fill(Color.TRANSPARENT):background);
        key.setBackground(states);SalesControls.press(key);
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
            Button apply=popup.getButton(AlertDialog.BUTTON_POSITIVE);
            if(popup.isShowing()&&apply!=null)apply.setEnabled(d.valid());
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
        if(!ui.showSalesDialog(popup))return;
        for(int button:new int[]{AlertDialog.BUTTON_NEGATIVE,AlertDialog.BUTTON_POSITIVE}){
            Button action=popup.getButton(button);
            if(action==null)continue;
            action.setAllCaps(false);action.setStateListAnimator(null);
            new SalesControls(ui).actionStyle(action,Color.TRANSPARENT,0,10);
            action.setTextColor(new ColorStateList(new int[][]{new int[]{-android.R.attr.state_enabled},new int[]{}},
                new int[]{MUTED,button==AlertDialog.BUTTON_POSITIVE?RED:INK}));
        }
        redraw.run();
        Button apply=popup.getButton(AlertDialog.BUTTON_POSITIVE);
        if(apply!=null)apply.setOnClickListener(v->{if(popup.isShowing()&&d.valid()){popup.dismiss();onApply.accept(d.first,d.last);}});
    }
}

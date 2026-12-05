package ru.wokker.sales;

import android.text.Layout;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import android.widget.TextView;

/** QA only: inspect native text bounds after Activity layout, independent from UI click script. */
final class TypographyProbe {
    static void attach(android.app.Activity activity) {
        View decor = activity.getWindow().getDecorView();
        decor.getViewTreeObserver().addOnGlobalLayoutListener(() -> scan(decor));
    }
    private static void scan(View view) {
        if (view.getVisibility() != View.VISIBLE || view.getWidth() == 0 || view.getHeight() == 0) return;
        if (view instanceof ViewGroup) {
            ViewGroup group = (ViewGroup) view;
            for (int i = 0; i < group.getChildCount(); i++) scan(group.getChildAt(i));
        } else if (view instanceof TextView && !(view instanceof EditText)) {
            TextView text = (TextView)view;
            Layout layout = text.getLayout();
            if (layout == null || text.getText().length() == 0) return;
            int width = text.getWidth() - text.getCompoundPaddingLeft() - text.getCompoundPaddingRight();
            int height = text.getHeight() - text.getCompoundPaddingTop() - text.getCompoundPaddingBottom();
            if (layout.getHeight() > height + 2) {
                android.util.Log.e("WokkerFontQA", "vertical layout overflow chars=" + text.getText().length() + " available=" + height + " measured=" + layout.getHeight());
            }
            for (int line = 0; line < layout.getLineCount(); line++) {
                if (layout.getEllipsisCount(line) > 0 || layout.getLineMax(line) > width + 2f)
                    android.util.Log.e("WokkerFontQA", "horizontal layout overflow chars=" + text.getText().length() + " line=" + line + " available=" + width + " measured=" + layout.getLineMax(line));
            }
        }
    }
}

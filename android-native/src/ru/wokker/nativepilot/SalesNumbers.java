package ru.wokker.nativepilot;

import java.text.NumberFormat;
import java.util.Locale;

/** One instance per overview on the UI thread. NumberFormat is mutable. */
final class SalesNumbers {
    private final NumberFormat formatter = NumberFormat.getNumberInstance(new Locale("ru"));

    SalesNumbers() {
        formatter.setMaximumFractionDigits(1);
    }

    String format(Double value) {
        return value == null ? "—" : formatter.format(value);
    }
}

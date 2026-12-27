package ru.wokker.nativepilot;

import java.text.NumberFormat;
import java.util.Arrays;
import java.util.Locale;

public final class SalesNumbersTest {
    private static final Double[] VALUES = {63000., 53000., 10000., 18.8679, 123., 512.195,
        3., 0., -14.55, 33.333, 25000., 12000., 26000., 50., 24., 49., 0.125, null};
    private static String original(Double value) {
        if (value == null) return "—";
        NumberFormat f = NumberFormat.getNumberInstance(new Locale("ru"));
        f.setMaximumFractionDigits(1);
        return f.format(value);
    }
    private static volatile int sink;
    private static long batch(boolean reuse) {
        long start = System.nanoTime();
        int hash = 0;
        for (int i = 0; i < 1000; i++) {
            SalesNumbers numbers = reuse ? new SalesNumbers() : null;
            for (Double value : VALUES)
                hash = 31 * hash + (reuse ? numbers.format(value) : original(value)).hashCode();
        }
        sink = hash;
        return (System.nanoTime() - start) / 1000;
    }
    public static void main(String[] args) {
        SalesNumbers numbers = new SalesNumbers();
        for (Double value : VALUES)
            if (!original(value).equals(numbers.format(value))) throw new AssertionError(value);
        if (args.length == 0) return;
        batch(false);
        batch(true);
        long[] before = new long[9], after = new long[9];
        for (int i = 0; i < before.length; i++) {
            if (i % 2 == 0) before[i] = batch(false);
            after[i] = batch(true);
            if (i % 2 != 0) before[i] = batch(false);
        }
        Arrays.sort(before);
        Arrays.sort(after);
        System.out.println("JVM microseconds per 1000 sets: " + Arrays.toString(before)
            + " -> " + Arrays.toString(after));
    }
}

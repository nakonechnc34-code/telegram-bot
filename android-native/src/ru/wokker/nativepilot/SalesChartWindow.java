package ru.wokker.nativepilot;

/** Hours in the API describe bucket starts; points are shown at the closing hour. */
final class SalesChartWindow {
    private SalesChartWindow() {}
    static boolean visibleBucket(String label) { return !label.matches("0[0-8]:00"); }
    static boolean single(int count, boolean unpaired, Object cutoff, long slot, boolean hourly) {
        return count == 1 && !unpaired && hourly && (cutoff instanceof Integer || cutoff instanceof Long)
            && ((Number)cutoff).longValue() == slot + 1 && slot >= 9 && slot <= 23;
    }
    static final int FIRST_SLOT = 8, LAST_SLOT = 23;
}

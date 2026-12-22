package ru.wokker.nativepilot;
public final class SalesChartWindowTest {
    private static void check(boolean value){ if(!value)throw new AssertionError(); }
    public static void main(String[] args) {
        check(!SalesChartWindow.visibleBucket("00:00") && !SalesChartWindow.visibleBucket("08:00"));
        check(SalesChartWindow.visibleBucket("09:00") && SalesChartWindow.visibleBucket("23:00"));
        check(SalesChartWindow.visibleBucket("2026-12-22"));
        check(SalesChartWindow.single(1,false,11,10,true));
        check(!SalesChartWindow.single(1,true,11,10,true));
        check(!SalesChartWindow.single(1,false,"11",10,true));
        check(!SalesChartWindow.single(1,false,12,10,true));
        check(!SalesChartWindow.single(1,false,11,10,false));
        check(!SalesChartWindow.single(1,false,9,8,true));
        check(SalesChartWindow.single(1,false,24L,23,true));
        check(SalesChartWindow.LAST_SLOT-SalesChartWindow.FIRST_SLOT==15);
        System.out.println("Sales chart working-window contract OK");
    }
}

package ru.wokker.nativepilot;

public final class ReleaseNoticeTest {
    private static void require(boolean actual) {
        if(!actual)throw new AssertionError();
    }
    public static void main(String[] args) {
        ReleaseNotice state = new ReleaseNotice();
        long first = state.begin(0);
        require(first!=0 && state.begin(1)==0 && !state.visible(1));
        require(state.complete(first,9,10) && state.visible(10));
        require(!state.complete(first,12,11) && state.begin(299999)==0);
        long same = state.begin(300000);
        require(same!=0 && !state.complete(same,9,300005));
        require(state.visible(300009) && !state.visible(600005));
        long revoked = state.begin(600000);
        require(state.complete(revoked,0,600010) && !state.visible(600010));
        long old = state.begin(900000);
        state.clear();
        long current = state.begin(900001);
        require(old!=current && !state.complete(old,19,900002));
        require(!state.complete(current,0,900003) && !state.visible(900003));
        System.out.println("Release notice policy: OK");
    }
}

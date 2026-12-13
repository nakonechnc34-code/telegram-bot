package ru.wokker.nativepilot;

/** Host-native launch policy, independent from user/account or networking. */
public final class StartupPulseTest {
    private static void check(boolean good,String message){if(!good)throw new AssertionError(message);}
    private static void at(float time,float expected){check(Math.abs(StartupPulse.scale(time)-expected)<.0001f,"Unexpected launch motion at "+time);}
    public static void main(String[] args){
        at(-.1f,.82f);at(0f,.82f);at(.20f,1.10f);at(.43f,.985f);at(.65f,1.075f);at(1f,1f);at(1.1f,1f);
        check(StartupPulse.scale(.10f)>StartupPulse.scale(0f),"First rise");
        check(StartupPulse.scale(.35f)<StartupPulse.scale(.20f),"First settle");
        check(StartupPulse.scale(.50f)>StartupPulse.scale(.43f),"Second rise");
        check(StartupPulse.scale(.85f)<StartupPulse.scale(.65f),"Final settle");
        check(StartupPulse.DURATION_MS>=750 && StartupPulse.DURATION_MS<=900,"Expected short approved trace");
        StartupPulse.Once cold=new StartupPulse.Once(), newProcess=new StartupPulse.Once();
        check(cold.claim()&&!cold.claim()&&!cold.claim(),"A process may animate only once including configuration changes");
        check(newProcess.claim(),"A genuinely restarted process may animate once even when Android restores its task");
        System.out.println("PASS: Wokker brand two-beat timeline and process-once guard");
    }
}

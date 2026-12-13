package ru.wokker.nativepilot;

/** The two approved beats, with zero slope at each change of direction. */
final class StartupPulse {
    static final int DURATION_MS=820;
    private static final float[] TIMES={0f,.20f,.43f,.65f,1f};
    private static final float[] SCALES={.82f,1.10f,.985f,1.075f,1f};
    private StartupPulse(){}

    static float scale(float progress){
        if(progress<=0f)return SCALES[0];
        for(int i=1;i<TIMES.length;i++){
            if(progress<=TIMES[i]){
                float t=(progress-TIMES[i-1])/(TIMES[i]-TIMES[i-1]);
                float smooth=t*t*(3f-2f*t);
                return SCALES[i-1]+(SCALES[i]-SCALES[i-1])*smooth;
            }
        }
        return 1f;
    }

    /** One cold-entry claim per process, not per Activity or authentication retry. */
    static final class Once {
        private boolean claimed;
        boolean claim(boolean recreating){
            if(claimed)return false;
            claimed=true;
            return !recreating;
        }
    }
}

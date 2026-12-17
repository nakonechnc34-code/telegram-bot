package ru.wokker.nativepilot;

import java.util.Map;

/** Data-only signal; no downloadable URI, version metadata, or user information accepted. */
final class ReleaseHint {
    static boolean accepts(Map<String,String> data) {
        return data!=null && data.size()==1 && "android_release".equals(data.get("kind"));
    }
    static boolean acceptsWork(Map<String,String> data) {
        return data!=null && data.size()==1 && "work_event".equals(data.get("kind"));
    }
    private ReleaseHint() {}
}

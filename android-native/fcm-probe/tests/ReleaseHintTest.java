package ru.wokker.nativepilot;
import java.util.HashMap;
import java.util.Map;

public final class ReleaseHintTest {
    public static void main(String[] args) {
        if (ReleaseHint.accepts(null)) throw new AssertionError();
        Map<String,String> data=new HashMap<>();
        if (ReleaseHint.accepts(data)) throw new AssertionError();
        data.put("kind","android_release");
        if (!ReleaseHint.accepts(data)) throw new AssertionError();
        data.put("url","https://example.com");
        if (ReleaseHint.accepts(data)) throw new AssertionError();
        data.clear(); data.put("kind","other");
        if (ReleaseHint.accepts(data)) throw new AssertionError();
    }
}
package ru.wokker.one.pilot;

import androidx.core.content.ContextCompat;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

@CapacitorPlugin(name = "MobileAppearance")
public class MobileAppearancePlugin extends Plugin {
    @PluginMethod
    public void setTheme(PluginCall call) {
        Boolean dark = call.getBoolean("dark");
        if (dark == null) {
            call.reject("A theme mode is required.");
            return;
        }
        getBridge().executeOnMainThread(() -> {
            getActivity().setTheme(dark ? R.style.AppTheme_Dark : R.style.AppTheme);
            int canvas = dark ? R.color.wokker_dark_canvas : R.color.wokker_light_canvas;
            getActivity().getWindow().getDecorView().setBackgroundColor(ContextCompat.getColor(getContext(), canvas));
            call.resolve();
        });
    }
}

package ru.wokker.nativepilot;

import org.json.JSONObject;

final class BuildChannel {
    static final boolean PREVIEW=false;
    static JSONObject read(MainActivity activity,NativeHttp http,NativeHttp.Route route,String token,JSONObject input)throws Exception{
        return new JSONObject(http.request(route,token,input==null?null:input.toString()));
    }
}

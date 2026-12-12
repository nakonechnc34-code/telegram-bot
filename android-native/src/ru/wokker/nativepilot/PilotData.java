package ru.wokker.nativepilot;

import org.json.JSONArray;
import org.json.JSONObject;

final class PilotData {
    static JSONArray array(JSONObject b,String key){JSONArray a=b.optJSONArray(key);return a==null?new JSONArray():a;}
    static JSONObject obj(JSONObject b,String key){JSONObject o=b.optJSONObject(key);return o==null?new JSONObject():o;}
    static Double value(JSONObject b,String key){
        Object o=b.opt(key);
        if(!(o instanceof Number))return null;
        double n=((Number)o).doubleValue();
        return Double.isFinite(n)?n:null;
    }
}

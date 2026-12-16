package ru.wokker.nativepilot;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.time.LocalDate;
import org.json.JSONObject;

/** Demo data only. This variant has no INTERNET permission and never calls NativeHttp. */
final class BuildChannel {
    static final boolean PREVIEW=true;
    private static volatile String data;
    private static final String DEMO_TOKEN_SUFFIX=".AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA";

    static JSONObject read(MainActivity activity,NativeHttp ignored,NativeHttp.Route route,String token,JSONObject input)throws Exception{
        if(route==NativeHttp.Route.LOGIN){
            if(token!=null || input==null || !"preview-tu".equals(input.optString("login")) ||
                !"demo-only".equals(input.optString("password")))throw new NativeHttp.Status(401);
            String previewToken="wn1."+(System.currentTimeMillis()/1000)+DEMO_TOKEN_SUFFIX;
            return new JSONObject().put("access_token",previewToken).put("token_type","Bearer").put("expires_in",43200);
        }
        if(!NativeHttp.validToken(token)||!token.endsWith(DEMO_TOKEN_SUFFIX))throw new NativeHttp.Status(401);
        if(route==NativeHttp.Route.LOGOUT)return new JSONObject().put("ok",true);
        // Fail closed on anything absent from this explicit set of bundled UI samples.
        switch(route){
            case WORKSPACE:case HOME_NEWS:case HOME_DIRECTORY:case RESTAURANTS:case OVERVIEW:
            case PLANS:case RATING:case ORDERS_OWNER_QUEUE:case TEAM:case CONTROL_LIST:case CONTROL_REPORT:break;
            default:throw new NativeHttp.Status(403);
        }
        LocalDate today=LocalDate.now(PilotFilters.MSK);
        String payload=load(activity)
            .replace("__PREVIEW_TODAY__",today.toString())
            .replace("__PREVIEW_YESTERDAY__",today.minusDays(1).toString())
            .replace("__PREVIEW_PRIOR__",today.minusDays(7).toString());
        JSONObject result=new JSONObject(payload).getJSONObject(route.name());
        if(route==NativeHttp.Route.OVERVIEW&&input!=null){
            String period=input.optString("period","1d");
            if(!"1d".equals(period)){
                result.remove("cutoff_hour");
                result.remove("live_today");
                if("yesterday".equals(period)){
                    result.put("date_from",today.minusDays(1).toString());
                    result.put("date_to",today.minusDays(1).toString());
                }else if("custom".equals(period)){
                    result.put("date_from",input.optString("date_from",today.toString()));
                    result.put("date_to",input.optString("date_to",today.toString()));
                }
            }
        }
        return result;
    }

    private static String load(MainActivity activity)throws Exception{
        String loaded=data;
        if(loaded!=null)return loaded;
        try(InputStream in=activity.getResources().openRawResource(R.raw.wokker_preview);
            ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] bytes=new byte[4096];
            for(int n;(n=in.read(bytes))!=-1;)out.write(bytes,0,n);
            return data=out.toString("UTF-8");
        }
    }
}

package ru.wokker.nativepilot;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

final class NativeHttp {
    static final String PREFIX = "/api/wokker/native/v1";
    private static final URI PRODUCTION = URI.create("https://wokkeruser.ru");
    private static final int MAX_BYTES = 8 * 1024 * 1024;

    enum Route {
        WORK_NOTICE("GET","/updates/push/work"), WORK_NOTICE_OPEN("POST","/updates/push/work/open"), PUSH_STATUS("GET","/updates/push"),
        PUSH_REGISTER("POST","/updates/push"), PUSH_REVOKE("DELETE","/updates/push"),
        LOGIN("POST","/login"), WORKSPACE("GET","/workspace"), LOGOUT("POST","/logout"),
        HOME_NEWS("GET","/home/news"), HOME_DIRECTORY("GET","/home/restaurants"),
        RESTAURANTS("GET","/sales/restaurants"), OVERVIEW("POST","/sales/overview"),
        PLANS("POST","/sales/plans"), RATING("POST","/sales/rating"),
        ORDERS_SETUP("POST","/orders/setup"), ORDERS_HISTORY("POST","/orders/history"),
        ORDERS_SUPPLIERS("POST","/orders/supplier_choices"), ORDERS_FORM("POST","/orders/form"),
        ORDERS_OWNER_QUEUE("POST","/orders/owner_queue"),
        ORDERS_SUBMIT("POST","/orders/submit"),
        TEAM("GET","/team"), TEAM_SCHEDULE("POST","/team-schedule"), TEAM_ATTENDANCE_DAY("POST","/team-attendance-day"), TEAM_SCHEDULE_V7("POST","/team-schedule-v7"),
        WEEK_CURRENT("GET","/personal-week/current"), WEEK_NEXT("GET","/personal-week/next"),
        CONTROL_LIST("POST","/control/registry"), CONTROL_REPORT("POST","/control/report"),
        MEDBOOKS_LIST("POST","/medbooks/list"), MEDBOOKS_GET("POST","/medbooks/get"), MEDBOOKS_DATE("POST","/medbooks/date");
        final String method, path;
        Route(String method,String path){this.method=method;this.path=path;}
    }
    static final class Status extends IOException {
        final int status;
        Status(int status){super("HTTP "+status);this.status=status;}
    }
    private final URI origin;
    NativeHttp(){origin=PRODUCTION;}
    // Loopback only, package-private, never selected by the application, configuration or an Intent.
    NativeHttp(URI localTestOrigin){
        if(!"http".equals(localTestOrigin.getScheme()) || !"127.0.0.1".equals(localTestOrigin.getHost()) ||
            localTestOrigin.getPort()<1 || !"".equals(localTestOrigin.getRawPath()) || localTestOrigin.getRawUserInfo()!=null ||
            localTestOrigin.getRawQuery()!=null || localTestOrigin.getRawFragment()!=null){
            throw new IllegalArgumentException("Expected an isolated test server");
        }
        origin=localTestOrigin;
    }
    String request(Route route,String bearer,String json) throws IOException {
        if(route!=Route.LOGIN && !validToken(bearer))throw new Status(401);
        if(route==Route.LOGIN && bearer!=null)throw new IllegalArgumentException("Login cannot carry an old credential");
        HttpURLConnection conn=(HttpURLConnection)origin.resolve(PREFIX+route.path).toURL().openConnection();
        try{
            conn.setInstanceFollowRedirects(false);conn.setUseCaches(false);
            conn.setConnectTimeout(10000);conn.setReadTimeout(18000);
            conn.setRequestMethod(route.method);conn.setRequestProperty("Accept","application/json");
            conn.setRequestProperty("Cache-Control","no-store");
            if(bearer!=null)conn.setRequestProperty("Authorization","Bearer "+bearer);
            if("POST".equals(route.method)){
                byte[] bytes=(json==null?"{}":json).getBytes(StandardCharsets.UTF_8);
                conn.setRequestProperty("Content-Type","application/json");
                conn.setFixedLengthStreamingMode(bytes.length);conn.setDoOutput(true);
                try(java.io.OutputStream dest=conn.getOutputStream()){dest.write(bytes);}
                finally{java.util.Arrays.fill(bytes,(byte)0);}
            }
            int code=conn.getResponseCode();
            if(code!=200)throw new Status(code);
            String type=conn.getContentType();
            if(type==null || !type.split(";",2)[0].trim().toLowerCase(Locale.ROOT).equals("application/json")){
                throw new IOException("Unexpected response type");
            }
            try(InputStream input=conn.getInputStream();ByteArrayOutputStream output=new ByteArrayOutputStream()){
                byte[] bytes=new byte[8192];
                for(int n;(n=input.read(bytes))!=-1;){
                    if(output.size()+n>MAX_BYTES)throw new IOException("Response too large");
                    output.write(bytes,0,n);
                }
                return output.toString("UTF-8");
            }
        }finally{conn.disconnect();}
    }
    String readVitrine() throws IOException {
        HttpURLConnection conn=(HttpURLConnection)origin.resolve("/api/portal/mobile/vitrine").toURL().openConnection();
        try {
            conn.setInstanceFollowRedirects(false); conn.setUseCaches(false);
            conn.setConnectTimeout(2200); conn.setReadTimeout(2200);
            conn.setRequestProperty("Accept","application/json");conn.setRequestProperty("Cache-Control","no-store");
            if(conn.getResponseCode()!=200 || conn.getContentType()==null ||
                !conn.getContentType().split(";",2)[0].trim().equalsIgnoreCase("application/json"))
                throw new IOException("Vitrine unavailable");
            try(InputStream input=conn.getInputStream(); ByteArrayOutputStream out=new ByteArrayOutputStream()){
                byte[] chunk=new byte[512];
                for(int n;(n=input.read(chunk))!=-1;){ if(out.size()+n>4096)throw new IOException("Vitrine response too large");out.write(chunk,0,n); }
                return out.toString("UTF-8");
            }
        }finally{conn.disconnect();}
    }
    static boolean validToken(String s){return s!=null && s.matches("wn1\\.[0-9]{10}\\.[A-Za-z0-9_-]{43}");}
}

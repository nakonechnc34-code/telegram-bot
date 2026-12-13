package ru.wokker.nativepilot;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.time.LocalDate;

final class NativeHttp {
    static final String PREFIX = "/api/wokker/native/v1";
    private static final URI PRODUCTION = URI.create("https://wokkeruser.ru");
    private static final int MAX_BYTES = 8 * 1024 * 1024;

    enum Route {
        LOGIN("POST","/login"), WORKSPACE("GET","/workspace"), LOGOUT("POST","/logout"),
        HOME_NEWS("GET","/home/news"), HOME_DIRECTORY("GET","/home/restaurants"),
        RESTAURANTS("GET","/sales/restaurants"), OVERVIEW("POST","/sales/overview"),
        NETWORK_TURNOVER("GET","/sales/network-turnover"),
        PLANS("POST","/sales/plans"), RATING("POST","/sales/rating"),
        ORDERS_SETUP("POST","/orders/setup"), ORDERS_HISTORY("POST","/orders/history"),
        ORDERS_SUPPLIERS("POST","/orders/supplier_choices"), ORDERS_FORM("POST","/orders/form"),
        ORDERS_SUBMIT("POST","/orders/submit");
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
    String networkTurnover(String bearer, LocalDate first, LocalDate last) throws IOException {
        if(first.isBefore(LocalDate.of(2000,1,1))||last.isAfter(LocalDate.now(PilotFilters.MSK))
            ||last.isBefore(first)||first.plusDays(366).isBefore(last))
            throw new IllegalArgumentException("Invalid turnover dates");
        return request(Route.NETWORK_TURNOVER,bearer,null,"?date_from="+first+"&date_to="+last);
    }
    String request(Route route,String bearer,String json) throws IOException {
        return request(route,bearer,json,"");
    }
    private String request(Route route,String bearer,String json,String query) throws IOException {
        if(route!=Route.LOGIN && !validToken(bearer))throw new Status(401);
        if(route==Route.LOGIN && bearer!=null)throw new IllegalArgumentException("Login cannot carry an old credential");
        HttpURLConnection conn=(HttpURLConnection)origin.resolve(PREFIX+route.path+query).toURL().openConnection();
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
    static boolean validToken(String s){return s!=null && s.matches("wn1\\.[0-9]{10}\\.[A-Za-z0-9_-]{43}");}
}

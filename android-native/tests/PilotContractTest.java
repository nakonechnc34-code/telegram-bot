package ru.wokker.nativepilot;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.*;
import java.util.concurrent.atomic.*;

public final class PilotContractTest {
    private static final String TOKEN="wn1.1780000000."+"A".repeat(43);
    private static final String AUTH="Bearer "+TOKEN;
    private static final String ROOT=NativeHttp.PREFIX;
    private static final AtomicInteger calls=new AtomicInteger();
    private static final AtomicReference<Throwable> handlerFailure=new AtomicReference<>();
    private static final AtomicBoolean grant=new AtomicBoolean(), active=new AtomicBoolean(), oversize=new AtomicBoolean();
    private static void check(boolean b,String label){if(!b)throw new AssertionError(label);}
    private static HttpServer server()throws IOException{return HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);}
    private static String origin(HttpServer server){return "http://127.0.0.1:"+server.getAddress().getPort();}
    private static void response(HttpExchange exchange,int code,String json)throws IOException{
        byte[] bytes=json.getBytes(StandardCharsets.UTF_8);exchange.getResponseHeaders().set("Content-Type","application/json; charset=utf-8");
        exchange.sendResponseHeaders(code,bytes.length);try(OutputStream out=exchange.getResponseBody()){out.write(bytes);}
    }
    private static void fixture(HttpExchange e,String sink)throws IOException{
        calls.incrementAndGet();
        String route=e.getRequestURI().getPath().substring(ROOT.length());
        String auth=e.getRequestHeaders().getFirst("Authorization");
        String input=new String(e.getRequestBody().readAllBytes(),StandardCharsets.UTF_8);
        check(e.getRequestHeaders().getFirst("Cookie")==null,"Never send browser cookies");
        check(e.getRequestHeaders().getFirst("Origin")==null,"Never emulate browser");
        check(e.getRequestURI().getRawQuery()==null,"Never put credentials into query");
        switch(route){
        case "/login":
            check(e.getRequestMethod().equals("POST"),"login is POST");
            check(auth==null,"No credential prior to auth");check(e.getRequestHeaders().getFirst("Content-Type").equals("application/json"),"login is JSON");
            if(input.equals("{\"login\":\"redirect_fixture\",\"password\":\"test-only-credential\"}")){
                e.getResponseHeaders().set("Location",sink+"/sink");response(e,307,"{}");return;
            }
            if(!input.equals("{\"login\":\"demo01\",\"password\":\"test-only-credential\"}")){response(e,401,"{}");return;}
            active.set(true);response(e,200,"{\"access_token\":\""+TOKEN+"\",\"token_type\":\"Bearer\",\"expires_in\":43200}");return;
        case "/workspace":
            check(e.getRequestMethod().equals("GET")&&input.isEmpty(),"workspace GET with no body");
            if(active.get()&&AUTH.equals(auth)){response(e,200,"{\"name\":\"Demo\",\"role\":\"hr\",\"modules\":"+(grant.get()?"[\"sales\"]":"[]")+"}");return;}
            response(e,401,"{}");return;
        case "/personal-week/current":case "/personal-week/next":
        case "/home/news":case "/home/restaurants":
            check(e.getRequestMethod().equals("GET")&&input.isEmpty(),"home routes read without a request body");
            if(!active.get()||!AUTH.equals(auth)){response(e,401,"{}");return;}
            response(e,200,"{\"synthetic_home\":true}");return;
        case "/team-schedule-v7":
            check(e.getRequestMethod().equals("POST")&&e.getRequestHeaders().getFirst("Content-Type").equals("application/json"),"V7 POST JSON");
            if(!active.get()||!AUTH.equals(auth)){response(e,401,"{}");return;}
            if(!grant.get()){response(e,403,"{}");return;}
            check(input.equals("{\"date\":\"2026-12-23\",\"plan_only\":true}"),"Explicit date and plan-only flag preserved");
            response(e,200,"{\"date\":\"2026-12-23\",\"restaurants\":[]}");return;
        case "/sales/restaurants":
            check(e.getRequestMethod().equals("GET")&&input.isEmpty(),"restaurants GET with no body");
            if(!active.get()||!AUTH.equals(auth)){response(e,401,"{}");return;}
            if(!grant.get()){response(e,403,"{}");return;}
            if(oversize.get()){response(e,200,"x".repeat(8*1024*1024+1));return;}
            response(e,200,"{\"restaurants\":[{\"key\":\"north\",\"name\":\"Тест\"}]}");return;
        case "/sales/overview":case "/sales/plans":case "/sales/rating":
            check(e.getRequestMethod().equals("POST")&&e.getRequestHeaders().getFirst("Content-Type").equals("application/json"),"reports POST JSON");
            check(AUTH.equals(auth)&&active.get()&&grant.get(),"report grant is server checked");
            check(input.equals("{\"fixture\":true}"),"JSON bytes preserved");
            response(e,200,"{\"success\":true}");return;
        case "/logout":
            check(e.getRequestMethod().equals("POST")&&input.equals("{}"),"logout POST");
            check(AUTH.equals(auth),"logout contains dedicated token");active.set(false);response(e,200,"{\"ok\":true}");return;
        default:throw new AssertionError("Unexpected route "+route);
        }
    }
    private interface Scenario{void run()throws Exception;}
    private static void status(int wanted,Scenario s)throws Exception{
        try{s.run();throw new AssertionError("expected HTTP "+wanted);}catch(NativeHttp.Status e){check(e.status==wanted,"status "+wanted);}
    }
    private static void transport()throws Exception{
        HttpServer sink=server(), source=server();
        AtomicInteger redirected=new AtomicInteger();
        sink.createContext("/sink",e->{redirected.incrementAndGet();response(e,200,"{}");});
        source.createContext(ROOT,e->{
            try{fixture(e,origin(sink));}catch(Throwable t){handlerFailure.compareAndSet(null,t);response(e,500,"{}");}finally{e.close();}
        });sink.start();source.start();
        try{
            NativeHttp transport=new NativeHttp(URI.create(origin(source)));NativeHttp.Route login=NativeHttp.Route.LOGIN;
            status(401,()->transport.request(NativeHttp.Route.WORKSPACE,null,null));
            status(401,()->transport.request(NativeHttp.Route.WORKSPACE,"invalid",null));
            check(calls.get()==0,"No network requests without native token");
            try{new NativeHttp(URI.create("http://non-local.invalid:80"));throw new AssertionError("bad test host");}
            catch(IllegalArgumentException expected){}
            status(307,()->transport.request(login,null,"{\"login\":\"redirect_fixture\",\"password\":\"test-only-credential\"}"));
            check(redirected.get()==0,"Credential not sent to redirect sink");
            status(401,()->transport.request(login,null,"{\"login\":\"bad\",\"password\":\"test-only-credential\"}"));
            check(transport.request(login,null,"{\"login\":\"demo01\",\"password\":\"test-only-credential\"}").contains(TOKEN),"native login");
            check(transport.request(NativeHttp.Route.WORKSPACE,TOKEN,null).contains("\"modules\":[]"),"initial no grant");
            for(NativeHttp.Route r:new NativeHttp.Route[]{NativeHttp.Route.HOME_NEWS,NativeHttp.Route.HOME_DIRECTORY,
                    NativeHttp.Route.WEEK_CURRENT,NativeHttp.Route.WEEK_NEXT}){
                status(401,()->transport.request(r,null,null));
                check(transport.request(r,TOKEN,null).contains("synthetic_home"),r.name());
            }
            status(403,()->transport.request(NativeHttp.Route.RESTAURANTS,TOKEN,null));
            status(403,()->transport.request(NativeHttp.Route.TEAM_SCHEDULE_V7,TOKEN,"{\"date\":\"2026-12-23\",\"plan_only\":true}"));
            grant.set(true);
            check(transport.request(NativeHttp.Route.TEAM_SCHEDULE_V7,TOKEN,"{\"date\":\"2026-12-23\",\"plan_only\":true}").contains("restaurants"),"V7 authorized snapshot");
            check(transport.request(NativeHttp.Route.WORKSPACE,TOKEN,null).contains("\"sales\""),"server grant appears");
            check(transport.request(NativeHttp.Route.RESTAURANTS,TOKEN,null).contains("Тест"),"UTF-8 restaurant directory");
            for(NativeHttp.Route r:new NativeHttp.Route[]{NativeHttp.Route.OVERVIEW,NativeHttp.Route.PLANS,NativeHttp.Route.RATING})
                check(transport.request(r,TOKEN,"{\"fixture\":true}").contains("true"),r.name());
            oversize.set(true);
            try{transport.request(NativeHttp.Route.RESTAURANTS,TOKEN,null);throw new AssertionError("oversized response accepted");}
            catch(IOException expected){check(expected.getMessage().equals("Response too large"),"size limit");}
            check(transport.request(NativeHttp.Route.LOGOUT,TOKEN,null).contains("true"),"logout");
            status(401,()->transport.request(NativeHttp.Route.WORKSPACE,TOKEN,null));
            if(handlerFailure.get()!=null)throw new AssertionError(handlerFailure.get());
            System.out.println("PASS: native login/403/blocked redirect, no Cookie / Origin, report routes, byte limit, logout");
        }finally{source.stop(0);sink.stop(0);}
    }
    private static void eq(Object actual,Object expected){check(expected.equals(actual),actual+" != "+expected);}
    private static void rejects(Runnable action){try{action.run();throw new AssertionError("Invalid input accepted");}catch(IllegalArgumentException expected){}}
    private static void filters(){
        LocalDate now=LocalDate.of(2026,1,2);
        PilotFilters.Selection s=new PilotFilters.Selection();
        eq(PilotFilters.payload(NativeHttp.Route.OVERVIEW,s,now,Set.of(),"all",2),Map.of("period","1d","channel","all","mobile_summary",true));
        s.period=1;
        eq(PilotFilters.payload(NativeHttp.Route.PLANS,s,now,Set.of(),"hall",2),Map.of("date_from","2026-01-01","date_to","2026-01-01","channel","hall"));
        s.period=2;
        eq(PilotFilters.payload(NativeHttp.Route.RATING,s,now,Set.of(),"all",0),Map.of("date_from","2025-12-27","date_to","2026-01-02","restaurant_keys",List.of(),"category","starters"));
        s.period=3;
        eq(PilotFilters.payload(NativeHttp.Route.RATING,s,now,Set.of("fixture-1"),"all",3),Map.of("date_from","2025-12-04","date_to","2026-01-02","restaurant_keys",List.of("fixture-1"),"category","lemonades"));
        s.period=4;s.from=now.minusDays(1);s.to=now;
        eq(PilotFilters.payload(NativeHttp.Route.OVERVIEW,s,now,Set.of("fixture-1"),"all",2),Map.of("period","custom","channel","all","mobile_summary",true,"date_from","2026-01-01","date_to","2026-01-02","restaurant_keys",List.of("fixture-1")));
        s.from=now.minusDays(30);rejects(()->PilotFilters.payload(NativeHttp.Route.RATING,s,now,Set.of(),"all",2));
        s.from=now.minusDays(367);rejects(()->PilotFilters.payload(NativeHttp.Route.PLANS,s,now,Set.of(),"all",2));
        s.from=now;s.to=now.minusDays(1);rejects(()->PilotFilters.payload(NativeHttp.Route.OVERVIEW,s,now,Set.of(),"all",2));
        s.to=now.plusDays(1);rejects(()->PilotFilters.payload(NativeHttp.Route.OVERVIEW,s,now,Set.of(),"all",2));
        s.to=now;rejects(()->PilotFilters.payload(NativeHttp.Route.OVERVIEW,s,now,Set.of("  spaced"),"all",2));
        Set<String> tooMany=new HashSet<>();for(int i=0;i<101;i++)tooMany.add("demo"+i);
        rejects(()->PilotFilters.payload(NativeHttp.Route.OVERVIEW,s,now,tooMany,"all",2));
        System.out.println("PASS: native report filters and bounds");
    }
    public static void main(String[] args)throws Exception{filters();transport();}
}

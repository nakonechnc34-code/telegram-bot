package ru.wokker.nativepilot;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.URI;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
/** Exact old NativeHttp + NativeSessionTicket classes compiled from pinned v16. */
public final class ExistingNativeLoginFixture {
    static void need(boolean ok){if(!ok)throw new AssertionError();}
    static String value(String body,String field){
        Matcher m=Pattern.compile("\""+field+"\"\\s*:\\s*\"([A-Za-z0-9._-]+)\"").matcher(body);
        need(m.find());String v=m.group(1);need(!m.find());return v;
    }
    public static void main(String[] args)throws Exception{
        need(args.length==1);
        String password=new BufferedReader(new InputStreamReader(System.in)).readLine();
        need(password.matches("fixture-[a-f0-9]{32}"));
        NativeHttp http=new NativeHttp(URI.create("http://127.0.0.1:"+args[0]));
        String result=http.request(NativeHttp.Route.LOGIN,null,"{\"login\":\"own99\",\"password\":\""+password+"\"}");
        need("Bearer".equals(value(result,"token_type")));
        Matcher m=Pattern.compile("\"expires_in\"\\s*:\\s*([0-9]+)").matcher(result);
        need(m.find());int ttl=Integer.parseInt(m.group(1));need(!m.find()&&ttl==43200);
        NativeSessionTicket ticket=new NativeSessionTicket(value(result,"access_token"),ttl);
        long now=System.currentTimeMillis();need(ticket.remainingMillis(now)>0);
        long issued=Long.parseLong(ticket.token.substring(4,14))*1000;
        need(ticket.remainingMillis(issued-120001)==0&&ticket.remainingMillis(issued-120000)>0);
        need(ticket.remainingMillis(issued+43200000)==0);
        String workspace=http.request(NativeHttp.Route.WORKSPACE,ticket.token,null);
        need(workspace.contains("\"modules\"")&&workspace.contains("\"sales\""));
        http.request(NativeHttp.Route.LOGOUT,ticket.token,"{}");
        try{http.request(NativeHttp.Route.WORKSPACE,ticket.token,null);throw new AssertionError();}
        catch(NativeHttp.Status e){need(e.status==401);}
        System.out.println("OLD_V16_NATIVE_HTTP_TICKET_REAL_PG_UNIX_AUTH_OK");
    }
}

package ru.wokker.sales;

import android.content.Context;
import android.util.Log;
import java.io.File;
import java.io.IOException;
import org.json.JSONArray;
import org.json.JSONObject;

/** QA only. No imports for networking and no connection to real Sales. */
final class SalesApi {
    private static Context fixture;
    static void fixtureContext(Context context) {
        fixture = context.getApplicationContext();
    }

    private static boolean flagged(String mode) {
        return new File(fixture.getFilesDir(), "qa-" + mode).isFile();
    }

    private static void trace(Route route, String state) {
        Log.i("WokkerSessionQA", "route=" + route.name() + " state=" + state);
    }
    static final class Failure extends IOException {
        final int code;
        Failure(int code) { super("HTTP " + code); this.code = code; }
    }

    static JSONObject body(Object... args) throws Exception {
        JSONObject json = new JSONObject();
        for (int i = 0; i < args.length; i += 2)
            json.put((String) args[i], args[i + 1] == null ? JSONObject.NULL : args[i + 1]);
        return json;
    }

    enum Route {
        LOGIN("login"), LOGOUT("logout"), DASHBOARD("dashboard"), RESTAURANTS("restaurants"), RESTAURANT_TURNOVER("restaurant-turnover"), PLANS("plans"), RATING("rating");
        final String path;
        Route(String path) { this.path = path; }
    }

    static JSONObject post(Route route, String token, JSONObject input) throws Exception {
        trace(route, "start");
        if (route == Route.DASHBOARD && !"only".equals(input.optString("live_turnover")) && flagged("slow")) {
            for (int i=0;i<220 && flagged("slow");i++) Thread.sleep(100);
        }
        if (route != Route.LOGIN && route != Route.LOGOUT) {
            if (flagged("offline")) {
                trace(route, "offline");
                throw new IOException("Synthetic connectivity error");
            }
            if (flagged("revoked")) {
                trace(route, "revoked");
                throw new Failure(403);
            }
        }
        if (route == Route.LOGIN) {
            if ("qa-sales".equals(input.optString("login")) && "NoSalesAccess42".equals(input.optString("password"))) throw new Failure(403);
            if (!"qa-sales".equals(input.optString("login")) || !"FixturePass42".equals(input.optString("password"))) throw new Failure(401);
            return body("success", true, "token", "fixture-only-session-token42", "full_name", "Робот проверки");
        }
        if (!"fixture-only-session-token42".equals(token)) throw new Failure(403);
        if (route == Route.LOGOUT) {
            trace(route, "complete");
            return body("success", true);
        }
        JSONObject first = body("key","belyaevo","name","Беляево","territory_manager_id","17","territory_manager_name","Москва · Территория 1");
        JSONObject second = body("key","long","name","Мега Белая Дача · ресторан с очень длинным названием","territory_manager_id","18","territory_manager_name","Москва · Территория 2");
        if (route==Route.RESTAURANT_TURNOVER && "today".equals(input.optString("detail"))){
            String date=java.time.LocalDate.now(java.time.ZoneId.of("Europe/Moscow")).toString();
            if(!date.equals(input.optString("date_from"))||!date.equals(input.optString("date_to")))throw new Failure(400);
            JSONArray detail=new JSONArray();
            detail.put(body("key","belyaevo","name","Беляево","total",1234567,"checks",197,
                "channels",body("hall",700000,"delivery",400000,"app",100000,"kiosk",34567,"other",0)));
            detail.put(body("key","long","name","Мега Белая Дача · ресторан с очень длинным названием","total",2100000,
                "checks",JSONObject.NULL,"channels",body("hall",2100000,"delivery",0,"app",0,"kiosk",0,"other",0)));
            return body("success",true,"today_detail",true,"date",date,"loaded_at","19:52:01","data",detail);
        }
        if (route == Route.RESTAURANT_TURNOVER) return body("success",true,"data",new JSONArray()
            .put(body("key","long","turnover",body("total",2100000)))
            .put(body("key","belyaevo","turnover",body("total",1234567)))
            .put(body("key","closed-demo","turnover",body("total",5000000))));
        if (route == Route.RATING) {
            String category=input.getString("category");
            if(!java.util.Arrays.asList("starters","extras","topping","lemonades").contains(category))throw new Failure(400);
            java.time.LocalDate start=java.time.LocalDate.parse(input.getString("date_from"));
            java.time.LocalDate finish=java.time.LocalDate.parse(input.getString("date_to"));
            if(start.isAfter(finish)||java.time.temporal.ChronoUnit.DAYS.between(start,finish)>29)throw new Failure(400);
            JSONArray keys=input.getJSONArray("restaurant_keys"), rows=new JSONArray();
            java.util.Set<String> allowed=new java.util.HashSet<>();
            for(int i=0;i<keys.length();i++){
                String key=keys.getString(i);
                if(!"belyaevo".equals(key)&&!"long".equals(key))throw new Failure(403);
                allowed.add(key);
            }
            if(allowed.isEmpty()||allowed.contains("belyaevo"))
                rows.put(body("key","belyaevo","name","Беляево","quantity","topping".equals(category)?62:31));
            if(allowed.isEmpty()||allowed.contains("long"))
                rows.put(body("key","long","name","Мега Белая Дача","quantity",JSONObject.NULL));
            trace(route,"verified");
            return body("success",true,"category",category,"period_goal", "topping".equals(category)?50:24,
                "configured",true,"rows",rows);
        }
        if (route == Route.RESTAURANTS) return body("success", true, "data", new JSONArray().put(first).put(second));
        if (route == Route.PLANS) {
            if (!"get".equals(input.optString("action"))) throw new Failure(405);
            int days=1+(int)java.time.temporal.ChronoUnit.DAYS.between(
                java.time.LocalDate.parse(input.getString("date_from")),java.time.LocalDate.parse(input.getString("date_to")));
            boolean hall="hall".equals(input.optString("channel"));
            first.put("plan",hall?1000000:500000); first.put("actual",hall?834567:420000); first.put("plan_days",days); first.put("actual_days",days);
            second.put("plan",0); second.put("actual",0); second.put("plan_days",days); second.put("actual_days",days);
            boolean intraday=days==1&&java.time.LocalDate.now(java.time.ZoneId.of("Europe/Moscow")).toString().equals(input.optString("date_from"));
            if(intraday){
                int[] amounts={0,0,0,0,0,0,0,0,0,0,12000,28000,53000,80000,60000,42000,34000,34000,50000,51000,36000,20000,0,0};
                JSONArray hours=new JSONArray();for(int value:amounts)hours.put(value);
                if(hall){
                    first.put("plan",500000);first.put("actual",218000);
                    first.put("pace",body("as_of","14:37","actual",218000,"plan_to_now",210000,"history_days",3,"hourly_plan",hours));
                    second.put("plan",300000);
                    second.put("pace",body("as_of","14:36","actual",89000,"history_days",1));
                }else{
                    JSONArray totalHours=new JSONArray();for(int value:amounts)totalHours.put(value*2);
                    first.put("plan",1000000);first.put("actual",360000);
                    first.put("pace",body("as_of","14:37","actual",360000,"plan_to_now",420000,"history_days",3,"hourly_plan",totalHours));
                }
            }
            return body("success",true,"data",body("days",days,"hall_configured",true,"intraday",intraday,"restaurants",selected(input,first,second)));
        }
        JSONObject old = body("total_sales", 10000000.00, "checks", 75, "avg_check", 400, "discounts", 7500,
            "date_from", "2026-11-28", "date_to", "2026-11-28", "cutoff_hour", 15);
        JSONArray channels = new JSONArray()
            .put(body("type","Касса","sales",12345678.90,"has_activity",true))
            .put(body("type","Доставка","sales",234567.89,"has_activity",true))
            .put(body("type","Приложение","sales",18943.25,"previous_sales",14000,"has_activity",true))
            .put(body("type","Киоск","sales",0,"has_activity",false));
        JSONObject live = body("date",java.time.LocalDate.now(java.time.ZoneId.of("Europe/Moscow")).toString(),"closed_revision","fixture-closed-1","turnover",12345678.90,"loaded_at","15:03","channels",channels);
        if ("only".equals(input.optString("live_turnover"))) {
            trace(route, "verified");
            return body("success",true,"data",body("live_today",live));
        }
        JSONObject overview = body("total_sales", 12345678.90, "has_data", true, "checks", 99,
            "avg_check", 555.5, "discounts", 6743.21, "previous_metrics", old, "cutoff_hour", 15);
        if ("1d".equals(input.optString("period"))) overview.put("live_today",live);
        JSONArray points = new JSONArray();
        for (int h = 10; h < 15; h++) {
            JSONObject p = body("label", h+":00", "hour",h,"sales",41234*h,"total",41234*h,
                "previous",body("total",42345*h),"has_data",true,"previous_has_data",true);
            points.put(p);
        }
        first.put("total_sales",10012453.30); second.put("total_sales",1233456.33);
        first.put("current",body("sales",10012453.30,"checks",58,"avg_check",524.33,"discounts",4000,
            "hall",6000000,"delivery",3900000,"app",100000,"kiosk",12453.30,"other",0));
        first.put("previous",body("sales",10009561.30,"checks",45));
        second.put("current",body("sales",1233456.33,"checks",41,"avg_check",442.36,"discounts",2743));
        second.put("previous",JSONObject.NULL);
        if("7d".equals(input.optString("period"))){
            overview.put("discounts",18270.26);
            old.put("discounts",12300);
            java.time.LocalDate from=java.time.LocalDate.parse(input.getString("date_from"));
            java.time.LocalDate to=java.time.LocalDate.parse(input.getString("date_to"));
            if(!from.plusDays(6).equals(to))throw new Failure(400);
            old.put("date_from",from.minusDays(7).toString());old.put("date_to",to.minusDays(7).toString());
            overview.put("cutoff_hour",JSONObject.NULL);
        }
        trace(route, "verified");
        JSONArray scoped=selected(input,first,second);
        return body("success",true,"data",body("overview",overview,"daily_trend",points,"hourly_revenue",points,
            "turnover_chart",body("points",points,"granularity","hour"),"by_order_type",channels,
            "by_restaurant",scoped,"executive_restaurants",scoped));
    }
    private static JSONArray selected(JSONObject request,JSONObject... rows){
        JSONArray keys=request.optJSONArray("restaurant_keys"), out=new JSONArray();
        for(JSONObject row:rows){
            boolean include=keys==null;
            for(int i=0;keys!=null&&i<keys.length();i++)include|=row.optString("key").equals(keys.optString(i));
            if(include)out.put(row);
        }
        return out;
    }
}

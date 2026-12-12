package ru.wokker.nativepilot;

import java.time.LocalDate;
import java.time.ZoneId;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;

final class PilotFilters {
    static final ZoneId MSK=ZoneId.of("Europe/Moscow");
    static final String[] PERIOD_LABELS={"Сегодня","Вчера","7 дней","30 дней"};
    static final String[] PERIODS={"1d","yesterday","7d","30d"};
    static final String[] CATEGORIES={"Закуски","Допы","Топпинг","Лимонады"};
    static final String[] CATEGORY_IDS={"starters","extras","topping","lemonades"};
    static final class Selection {
        int period=0;
        LocalDate from,to;
        LocalDate start(LocalDate now){
            if(period==4)return from;
            if(period==1)return now.minusDays(1);
            return now.minusDays(period==2?6:period==3?29:0);
        }
        LocalDate end(LocalDate now){return period==4?to:period==1?now.minusDays(1):now;}
    }
    static Map<String,Object> payload(NativeHttp.Route route,Selection filter,LocalDate now,Set<String> keys,String kitchen,int category){
        if (route!=NativeHttp.Route.OVERVIEW && route!=NativeHttp.Route.PLANS && route!=NativeHttp.Route.RATING) throw new IllegalArgumentException("Expected report route");
        if(filter.period<0||filter.period>4||keys.size()>100||(!"hall".equals(kitchen)&&!"all".equals(kitchen))||category<0||category>=CATEGORY_IDS.length)
            throw new IllegalArgumentException("Report filters outside supported range");
        for(String key:keys)if(key==null||key.length()<1||key.length()>150||!key.equals(key.trim())||key.chars().anyMatch(Character::isISOControl))
            throw new IllegalArgumentException("Invalid restaurant key");
        if(filter.period==4 && (filter.from==null||filter.to==null||filter.from.isAfter(filter.to)
            ||filter.to.isAfter(now)||filter.from.isBefore(LocalDate.of(1900,1,1))||filter.from.plusDays(366).isBefore(filter.to)
            ||route==NativeHttp.Route.RATING&&filter.from.isBefore(now.minusDays(29)))) throw new IllegalArgumentException("Invalid report range");
        Map<String,Object> out=new LinkedHashMap<>();
        if(route==NativeHttp.Route.OVERVIEW){
            out.put("period",filter.period==4?"custom":PERIODS[filter.period]);
            out.put("channel","all");
            out.put("mobile_summary",true);
        }
        if(route!=NativeHttp.Route.OVERVIEW||filter.period==4){
            out.put("date_from",filter.start(now).toString());out.put("date_to",filter.end(now).toString());
        }
        if(route==NativeHttp.Route.PLANS)out.put("channel",kitchen);
        if(route==NativeHttp.Route.RATING)out.put("category",CATEGORY_IDS[category]);
        if(!keys.isEmpty() || route==NativeHttp.Route.RATING)out.put("restaurant_keys",new ArrayList<>(keys));
        return out;
    }
}

package ru.wokker.updates.contract;

import static ru.wokker.updates.contract.UpdateFlow.*;
import java.util.ArrayDeque;
import java.util.Arrays;

public final class UpdateFlowTest {
    // All fingerprints are dummy data, not from either installed application.
    private static String pin(char c) { char[] s=new char[64]; Arrays.fill(s,c); return new String(s); }
    private static final String APP_PIN=pin('a'), STORE_PIN=pin('b'), WRONG=pin('c');
    private static final class Memory implements Ledger {
        long deferred, pending;
        public long deferred() { return deferred; }
        public void defer(long v) { deferred=Math.max(deferred,v); }
        public long pending() { return pending; }
        public void pending(long v) { pending=v; }
    }
    private static final class Fake implements TestProvider {
        int queries, starts, installs;
        long ticket;
        Object lastOffer;
        boolean go=true, finish=true, offlineError;
        final ArrayDeque<Report> queue=new ArrayDeque<>();
        public Report query() {
            queries++;
            if (offlineError) throw new IllegalStateException("test provider offline");
            return queue.poll();
        }
        public boolean startFlexible(Report fresh, long token) {
            if (fresh.freshHandle==lastOffer) throw new AssertionError("Reused provider handle");
            lastOffer=fresh.freshHandle;
            starts++; ticket=token;
            return go;
        }
        public boolean requestInstall(long token) {
            eq(token,ticket);
            installs++;
            return finish;
        }
    }
    private static void eq(Object a,Object b) {
        if (!a.equals(b)) throw new AssertionError(a+" != "+b);
    }
    private static Report available(long version) {
        return report(true,true,APP,APP_PIN,version,STORE,STORE_PIN,new Object());
    }
    private static Report report(boolean online,boolean present,String pkg,String app,
            long version,String store,String signer,Object flow) {
        return new Report(online,present,new Identity(pkg,app,version),store,signer,flow);
    }
    private static UpdateFlow start(Fake fake,Memory ledger,long version) {
        return new UpdateFlow(Mode.INTERNAL_TEST,new Identity(APP,APP_PIN,version),APP_PIN,STORE_PIN,fake,ledger);
    }
    private static void denied(Report report) {
        Fake fake=new Fake(); Memory ledger=new Memory();
        fake.queue.add(report);
        UpdateFlow ui=start(fake,ledger,65);
        ui.check(); ui.update(); ui.install();
        eq(ui.status(),Status.QUIET); eq(fake.starts,0); eq(fake.installs,0);
    }
    public static void main(String[] args) {
        for (Mode mode: Mode.values()) {
            Fake fake=new Fake(); Memory ledger=new Memory();
            UpdateFlow ui=new UpdateFlow(mode,
                new Identity(APP,mode==Mode.DISABLED?APP_PIN:WRONG,65),APP_PIN,STORE_PIN,fake,ledger);
            fake.queue.add(available(66));
            ui.check(); ui.update();
            eq(ui.status(),Status.QUIET); eq(fake.queries,0);
        }
        denied(report(true,false,APP,APP_PIN,66,STORE,STORE_PIN,new Object()));
        denied(report(false,true,APP,APP_PIN,66,STORE,STORE_PIN,new Object()));
        denied(report(true,true,APP,APP_PIN,66,null,null,new Object()));
        denied(report(true,true,APP,APP_PIN,66,"fake.store",STORE_PIN,new Object()));
        denied(report(true,true,APP,APP_PIN,66,STORE,WRONG,new Object()));
        denied(report(true,true,"other.wokker",APP_PIN,66,STORE,STORE_PIN,new Object()));
        denied(report(true,true,APP,WRONG,66,STORE,STORE_PIN,new Object()));
        denied(report(true,true,APP,APP_PIN,66,STORE,STORE_PIN,null));
        denied(available(65)); denied(available(64)); denied(available(Long.MAX_VALUE));

        Fake store=new Fake(); Memory saved=new Memory(); UpdateFlow ui=start(store,saved,65);
        store.offlineError=true; ui.check(); eq(ui.status(),Status.QUIET);
        store.offlineError=false; store.queue.add(available(66)); ui.check();
        eq(ui.offeredVersion(),66L); ui.later(); eq(ui.status(),Status.QUIET);
        ui=start(store,saved,65); store.queue.add(available(66)); ui.check(); eq(ui.status(),Status.QUIET);
        store.queue.add(available(67)); ui.check(); store.queue.add(available(68)); ui.update();
        eq(ui.status(),Status.QUIET); eq(store.starts,0);

        Report snapshot=available(68), fresh=available(68);
        store.queue.add(snapshot); ui.check(); store.queue.add(fresh); ui.update(); ui.update();
        eq(ui.status(),Status.DOWNLOADING); eq(store.starts,1);
        eq(store.lastOffer,fresh.freshHandle);
        ui.install(); eq(store.installs,0);
        ui.onEvent(store.ticket+1,Event.DOWNLOADED); eq(ui.status(),Status.DOWNLOADING);
        ui.onEvent(store.ticket,Event.CANCELED); ui.onEvent(store.ticket,Event.DOWNLOADED);
        eq(ui.status(),Status.QUIET);
        store.queue.add(available(68)); ui.check(); eq(ui.status(),Status.QUIET);

        store.queue.add(available(69)); ui.check(); store.queue.add(available(69)); ui.update();
        ui.onEvent(store.ticket,Event.DOWNLOADED); ui.install(); ui.install();
        eq(ui.status(),Status.INSTALLING); eq(store.installs,1); eq(saved.pending,69L);
        ui.onEvent(store.ticket,Event.CANCELED);
        eq(ui.status(),Status.QUIET); eq(saved.pending,0L);
        store.queue.add(available(69)); ui.check(); eq(ui.status(),Status.QUIET);

        store.queue.add(available(70)); ui.check(); store.queue.add(available(70)); ui.update();
        ui.onEvent(store.ticket,Event.DOWNLOADED); ui.install();
        UpdateFlow notInstalled=start(store,saved,65);
        store.queue.add(available(70)); notInstalled.check(); eq(notInstalled.status(),Status.QUIET);
        UpdateFlow installed=start(store,saved,70); installed.check(); eq(installed.status(),Status.UPDATED);
        eq(saved.pending,0L); installed.dismissUpdated(); installed.check(); eq(installed.status(),Status.QUIET);

        store.queue.add(available(71)); ui=start(store,saved,70); ui.check();
        store.queue.add(available(71)); store.go=false; ui.update();
        eq(ui.status(),Status.QUIET);
        store.queue.add(available(71)); ui.check(); eq(ui.status(),Status.QUIET);

        store.queue.add(available(72)); ui.check();
        store.queue.add(available(72)); store.go=true; store.finish=false; ui.update();
        ui.onEvent(store.ticket,Event.DOWNLOADED); ui.install();
        eq(ui.status(),Status.QUIET); eq(saved.pending,0L);

        System.out.println("PASS: optional RuStore flow, identity, upgrades, defer/restart, offline, cancellation");
    }
}

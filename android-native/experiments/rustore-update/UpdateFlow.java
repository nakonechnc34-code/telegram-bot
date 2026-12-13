package ru.wokker.updates.contract;

import java.util.Objects;

/**
 * Test-only, synchronous UI-thread contract sketch. Lives outside Android src;
 * no Android capabilities, package installation, network, or production switch.
 */
final class UpdateFlow {
    static final String APP = "ru.wokker.nativepilot";
    static final String STORE = "ru.vk.store";
    enum Mode { DISABLED, INTERNAL_TEST }
    enum Status { QUIET, OFFER, DOWNLOADING, READY, INSTALLING, UPDATED }
    enum Event { DOWNLOADED, CANCELED, FAILED }
    static final class Identity {
        final String pkg, cert;
        final long version;
        Identity(String p, String c, long v) { pkg=p; cert=c; version=v; }
    }
    static final class Report {
        final boolean online, available;
        final Identity release;
        final String installer, installerCert;
        final Object freshHandle;
        Report(boolean online, boolean available, Identity release,
                String installer, String installerCert, Object freshHandle) {
            this.online=online; this.available=available; this.release=release;
            this.installer=installer; this.installerCert=installerCert; this.freshHandle=freshHandle;
        }
    }
    interface TestProvider {
        Report query();
        boolean startFlexible(Report fresh, long ticket);
        boolean requestInstall(long ticket);
    }
    /**
     * Store only version codes in an app-owned namespace; never credentials or
     * corporate state. The proof uses an in-memory implementation.
     */
    interface Ledger {
        long deferred();
        void defer(long version);
        long pending();
        void pending(long version);
    }
    private final TestProvider provider;
    private final Ledger ledger;
    private final boolean enabled;
    private final Identity installed;
    private final String appPin, storePin;
    private Status status=Status.QUIET;
    private long offered, ticket, active;

    UpdateFlow(Mode mode, Identity installed, String appPin, String storePin, TestProvider provider, Ledger ledger) {
        this.installed=installed;
        this.appPin=appPin;
        this.storePin=storePin;
        this.provider=Objects.requireNonNull(provider);
        this.ledger=Objects.requireNonNull(ledger);
        enabled=mode==Mode.INTERNAL_TEST && installed != null && APP.equals(installed.pkg)
                && installed.version>0 && validPin(appPin) && validPin(storePin)
                && appPin.equals(installed.cert);
    }
    private static boolean validPin(String pin) { return pin!=null && pin.matches("[a-f0-9]{64}"); }
    Status status() { return status; }
    long offeredVersion() { return status==Status.OFFER ? offered : 0; }

    /** Call on first settled home screen, never during an in-progress workflow. */
    void check() {
        if (!enabled || status==Status.DOWNLOADING || status==Status.READY || status==Status.INSTALLING) return;
        long pending=ledger.pending();
        if (pending>0 && installed.version>=pending) {
            ledger.pending(0);
            status=Status.UPDATED; // Verified installed package at app launch, not merely an SDK callback.
            return;
        }
        if (status==Status.UPDATED) return;
        Report report=query();
        offered=valid(report) && report.release.version>Math.max(ledger.deferred(),pending) ? report.release.version : 0;
        status=offered>0 ? Status.OFFER : Status.QUIET;
    }
    void later() {
        if (status!=Status.OFFER) return;
        ledger.defer(offered);
        quiet();
    }
    void update() {
        if (!enabled || status!=Status.OFFER) return;
        Report fresh=query();
        if (!valid(fresh) || fresh.release.version!=offered || offered<=ledger.deferred()) {
            quiet();
            return;
        }
        active=++ticket;
        status=Status.DOWNLOADING;
        try {
            if (!provider.startFlexible(fresh,active)) failAttempt();
        } catch (RuntimeException unavailable) {
            failAttempt();
        }
    }
    void onEvent(long callbackTicket, Event event) {
        if (active==0 || active!=callbackTicket || event==null) return;
        if (status!=Status.DOWNLOADING && status!=Status.READY && status!=Status.INSTALLING) return;
        if (event==Event.DOWNLOADED && status==Status.DOWNLOADING) {
            status=Status.READY;
        } else if (event!=Event.DOWNLOADED) {
            failAttempt();
        }
    }
    void install() {
        if (!enabled || status!=Status.READY) return;
        status=Status.INSTALLING;
        ledger.pending(offered);
        try {
            if (!provider.requestInstall(active)) failAttempt();
        } catch (RuntimeException unavailable) {
            failAttempt();
        }
    }
    void dismissUpdated() {
        if (status==Status.UPDATED) quiet();
    }
    private Report query() {
        try {
            return provider.query();
        } catch (RuntimeException unavailable) {
            return null;
        }
    }
    private boolean valid(Report r) {
        return r!=null && r.online && r.available && r.freshHandle!=null && STORE.equals(r.installer)
                && storePin.equals(r.installerCert) && r.release!=null && APP.equals(r.release.pkg)
                && appPin.equals(r.release.cert) && r.release.version>installed.version && r.release.version<=2100000000L;
    }
    private void failAttempt() {
        if (offered>0) ledger.defer(offered);
        ledger.pending(0);
        quiet();
    }
    private void quiet() { active=0; offered=0; status=Status.QUIET; }
}

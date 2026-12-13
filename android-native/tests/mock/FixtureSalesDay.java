package ru.wokker.nativepilot;

import android.content.Context;
import java.io.File;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;

/** Compiled only into the loopback mock; device time and session expiry remain real. */
final class FixtureSalesDay {
    static LocalDate today(Context app) {
        File root = app.getFilesDir();
        if (!new File(root, "fixture-msk-active").exists()) return LocalDate.now(PilotFilters.MSK);
        boolean after = new File(root, "fixture-msk-after").exists();
        Instant edge = Instant.parse(after ? "2025-11-24T21:00:00Z" : "2025-11-24T20:59:59Z");
        return LocalDate.now(Clock.fixed(edge, PilotFilters.MSK));
    }
}

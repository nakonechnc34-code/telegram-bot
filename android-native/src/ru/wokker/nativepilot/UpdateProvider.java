package ru.wokker.nativepilot;

import android.content.ContentProvider;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.MatrixCursor;
import android.net.Uri;
import android.os.ParcelFileDescriptor;
import android.provider.OpenableColumns;
import java.io.File;
import java.io.FileNotFoundException;

public final class UpdateProvider extends ContentProvider {
    @Override public boolean onCreate() { return true; }
    private File get(Uri uri) {
        Context c = getContext();
        if (c == null || !(c.getPackageName() + ".update").equals(uri.getAuthority()) ||
            uri.getPathSegments().size() != 1 || uri.getLastPathSegment() == null ||
            !uri.getLastPathSegment().matches("[a-f0-9-]{36}\\.apk")) throw new IllegalArgumentException("Invalid URI");
        return new File(new File(c.getCacheDir(), "wokker-update"), uri.getLastPathSegment());
    }
    @Override public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) throw new FileNotFoundException("read-only");
        return ParcelFileDescriptor.open(get(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }
    @Override public String getType(Uri uri) { get(uri); return DirectUpdate.APK; }
    @Override public Cursor query(Uri uri, String[] fields, String selection, String[] args, String order) {
        File f = get(uri);
        String[] selected = fields == null ? new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE} : fields;
        MatrixCursor out = new MatrixCursor(selected, 1);
        Object[] values = new Object[selected.length];
        for (int j=0;j<selected.length;j++) {
            if (OpenableColumns.DISPLAY_NAME.equals(selected[j])) values[j]="Wokker.apk";
            if (OpenableColumns.SIZE.equals(selected[j])) values[j]=f.length();
        }
        out.addRow(values);
        return out;
    }
    @Override public Uri insert(Uri uri, ContentValues values) { throw new UnsupportedOperationException(); }
    @Override public int update(Uri uri, ContentValues values, String where, String[] args) { throw new UnsupportedOperationException(); }
    @Override public int delete(Uri uri, String where, String[] args) { throw new UnsupportedOperationException(); }
}

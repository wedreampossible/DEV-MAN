package org.devman.fieldops;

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

/**
 * Native FileProvider-compatible ContentProvider for verified DEV-ROUTER APK updates.
 * Serves only SHA-256-verified APKs staged inside cache/dev_router_updates/<64-hex>.apk.
 */
public final class DevRouterFileProvider extends ContentProvider {
    public static final String AUTHORITY = "org.devman.fieldops.fileprovider";
    public static final String APK_MIME = "application/vnd.android.package-archive";

    public static File updatesDir(Context context) {
        return new File(context.getCacheDir(), "dev_router_updates");
    }

    public static Uri uriForDigest(String sha256Hex) {
        return new Uri.Builder()
                .scheme("content")
                .authority(AUTHORITY)
                .appendPath(sha256Hex + ".apk")
                .build();
    }

    private File resolveVerifiedFile(Uri uri) throws FileNotFoundException {
        Context ctx = getContext();
        if (ctx == null || uri == null) {
            throw new FileNotFoundException("Provider context unavailable");
        }
        String seg = uri.getLastPathSegment();
        if (uri.getPathSegments().size() != 1 || seg == null || !seg.matches("[0-9a-f]{64}\\.apk")) {
            throw new FileNotFoundException("Invalid verified APK URI");
        }
        File target = new File(updatesDir(ctx), seg);
        if (!target.isFile()) {
            throw new FileNotFoundException("Verified APK file missing");
        }
        return target;
    }

    @Override
    public boolean onCreate() {
        return true;
    }

    @Override
    public String getType(Uri uri) {
        return APK_MIME;
    }

    @Override
    public ParcelFileDescriptor openFile(Uri uri, String mode) throws FileNotFoundException {
        if (!"r".equals(mode)) {
            throw new FileNotFoundException("Read-only update provider");
        }
        return ParcelFileDescriptor.open(resolveVerifiedFile(uri), ParcelFileDescriptor.MODE_READ_ONLY);
    }

    @Override
    public Cursor query(Uri uri, String[] projection, String selection, String[] selectionArgs, String sortOrder) {
        String[] cols = projection != null ? projection : new String[]{OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE};
        MatrixCursor cursor = new MatrixCursor(cols);
        try {
            File apk = resolveVerifiedFile(uri);
            MatrixCursor.RowBuilder row = cursor.newRow();
            for (String c : cols) {
                if (OpenableColumns.DISPLAY_NAME.equals(c)) {
                    row.add("DEV-APP-verified.apk");
                } else if (OpenableColumns.SIZE.equals(c)) {
                    row.add(apk.length());
                } else {
                    row.add(null);
                }
            }
        } catch (FileNotFoundException ignored) {
        }
        return cursor;
    }

    @Override
    public Uri insert(Uri uri, ContentValues values) {
        throw new UnsupportedOperationException();
    }

    @Override
    public int delete(Uri uri, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException();
    }

    @Override
    public int update(Uri uri, ContentValues values, String selection, String[] selectionArgs) {
        throw new UnsupportedOperationException();
    }
}

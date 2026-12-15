package app.expensetracker.local;

import android.content.Context;
import android.net.Uri;

/** Stand-in used when the build is made with NO_OCR=1: pictures are not read, shared text still works. */
final class ReceiptOcr {
    interface Done { void text(String t); void fail(); }

    static boolean available() { return false; }

    static void read(Context c, Uri uri, Done cb) { cb.fail(); }
}

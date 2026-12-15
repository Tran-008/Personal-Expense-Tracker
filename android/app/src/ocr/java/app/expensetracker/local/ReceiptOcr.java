package app.expensetracker.local;

import android.content.Context;
import android.net.Uri;

import com.google.mlkit.vision.common.InputImage;
import com.google.mlkit.vision.text.TextRecognition;
import com.google.mlkit.vision.text.TextRecognizer;
import com.google.mlkit.vision.text.latin.TextRecognizerOptions;

/** Reads the text in a shared receipt picture, fully on the phone (no internet, nothing uploaded). */
final class ReceiptOcr {
    interface Done { void text(String t); void fail(); }

    static boolean available() { return true; }

    static void read(Context c, Uri uri, Done cb) {
        try {
            InputImage img = InputImage.fromFilePath(c, uri);
            TextRecognizer r = TextRecognition.getClient(TextRecognizerOptions.DEFAULT_OPTIONS);
            r.process(img)
                    .addOnSuccessListener(t -> { cb.text(t.getText()); r.close(); })
                    .addOnFailureListener(e -> { cb.fail(); r.close(); });
        } catch (Exception e) {
            cb.fail();
        }
    }
}

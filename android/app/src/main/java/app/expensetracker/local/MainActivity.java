package app.expensetracker.local;

import android.app.Activity;
import android.content.ContentValues;
import android.content.Intent;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.provider.MediaStore;
import android.system.Os;
import android.webkit.CookieManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Toast;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URL;
import java.security.SecureRandom;
import java.util.TimeZone;

/** Runs the Flask app on this phone and shows it in a WebView. No internet needed. */
public class MainActivity extends Activity {
    private static final int PICK = 7;
    private WebView web;
    private ValueCallback<Uri[]> chooser;
    private int port;
    private String token;
    private static boolean started;  // server survives rotation / activity recreation
    private boolean ready;           // the local server answers (UI thread only)
    private String pendingUrl;       // a shared receipt that arrived before the server was ready

    @Override protected void onCreate(Bundle b) {
        super.onCreate(b);
        web = new WebView(this);
        web.setBackgroundColor(Color.TRANSPARENT);
        setContentView(web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);           // only our own tiny money.js runs (CSP allows scripts from this app only; no other site can load)
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setDomStorageEnabled(false);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                return !("127.0.0.1".equals(r.getUrl().getHost()));  // never leave the app
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams p) {
                if (chooser != null) chooser.onReceiveValue(null);
                chooser = cb;
                try { startActivityForResult(p.createIntent(), PICK); }
                catch (Exception e) { chooser = null; return false; }
                return true;
            }
        });
        web.setDownloadListener((url, ua, cd, mime, len) -> saveDownload(url, cd, mime));
        handleShare(getIntent());
        launch(b);
    }

    /** A receipt shared from Google Pay / PhonePe / SMS: text is read directly, a picture is read on-device (OCR). */
    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleShare(intent);
    }

    private void handleShare(Intent in) {
        if (in == null || !Intent.ACTION_SEND.equals(in.getAction())) return;
        String type = in.getType() == null ? "" : in.getType();
        if (type.startsWith("text/")) {
            String t = in.getStringExtra(Intent.EXTRA_TEXT);
            String sub = in.getStringExtra(Intent.EXTRA_SUBJECT);
            openReceipt(((sub == null ? "" : sub + "\n") + (t == null ? "" : t)).trim());
        } else if (type.startsWith("image/")) {
            Uri img = android.os.Build.VERSION.SDK_INT >= 33
                    ? in.getParcelableExtra(Intent.EXTRA_STREAM, Uri.class) : in.getParcelableExtra(Intent.EXTRA_STREAM);
            if (img == null) return;
            if (!ReceiptOcr.available()) {
                Toast.makeText(this, "Reading pictures isn't included in this build. Share the receipt as text instead.", Toast.LENGTH_LONG).show();
                return;
            }
            Toast.makeText(this, "Reading receipt…", Toast.LENGTH_SHORT).show();
            ReceiptOcr.read(this, img, new ReceiptOcr.Done() {
                @Override public void text(String t) { openReceipt(t); }
                @Override public void fail() {
                    Toast.makeText(MainActivity.this, "Couldn't read that picture. Try sharing it as text.", Toast.LENGTH_LONG).show();
                }
            });
        }
    }

    private void openReceipt(String text) {
        if (text == null || text.trim().isEmpty()) return;
        if (text.length() > 3000) text = text.substring(0, 3000);
        String url = "/receipt?text=" + Uri.encode(text);
        if (ready) web.loadUrl("http://127.0.0.1:" + port + url + "&t=" + token);
        else pendingUrl = url;
    }

    private void launch(Bundle saved) {
        new Thread(() -> {
            try {
                if (!started) {
                    File dir = new File(getFilesDir(), "webapp");
                    copyAssets("webapp", dir);
                    File data = new File(getFilesDir(), "data");
                    data.mkdirs();
                    try (ServerSocket ss = new ServerSocket(0, 1, java.net.InetAddress.getByName("127.0.0.1"))) { port = ss.getLocalPort(); }
                    byte[] raw = new byte[24]; new SecureRandom().nextBytes(raw);
                    token = android.util.Base64.encodeToString(raw, android.util.Base64.URL_SAFE | android.util.Base64.NO_WRAP | android.util.Base64.NO_PADDING);
                    int offMin = TimeZone.getDefault().getOffset(System.currentTimeMillis()) / 60000;
                    Os.setenv("EXPENSE_LOCAL_DIR", data.getAbsolutePath(), true);
                    Os.setenv("EXPENSE_LOCAL_TOKEN", token, true);
                    Os.setenv("APP_UTC_OFFSET_MINUTES", String.valueOf(offMin), true);
                    if (!Python.isStarted()) Python.start(new AndroidPlatform(this));
                    final int p = port;
                    Thread srv = new Thread(() -> Python.getInstance().getModule("local_server")
                            .callAttr("start", dir.getAbsolutePath(), p), "flask");
                    srv.setDaemon(true);
                    srv.start();
                    started = true;
                    prefs(port, token);
                } else { readPrefs(); }
                for (int i = 0; i < 100; i++) {  // wait up to ~10 s for the server
                    try (Socket k = new Socket("127.0.0.1", port)) { break; }
                    catch (Exception e) { Thread.sleep(100); }
                }
                final int fp = port; final String ft = token;
                runOnUiThread(() -> {
                    ready = true;
                    String path = pendingUrl == null ? "/?t=" + ft : pendingUrl + "&t=" + ft;
                    pendingUrl = null;
                    web.loadUrl("http://127.0.0.1:" + fp + path);
                });
            } catch (Throwable t) {
                runOnUiThread(() -> Toast.makeText(this, "Could not start: " + t, Toast.LENGTH_LONG).show());
            }
        }, "boot").start();
    }

    private void prefs(int p, String t) {
        getSharedPreferences("run", MODE_PRIVATE).edit().putInt("port", p).putString("token", t).apply();
    }
    private void readPrefs() {
        port = getSharedPreferences("run", MODE_PRIVATE).getInt("port", 0);
        token = getSharedPreferences("run", MODE_PRIVATE).getString("token", "");
    }

    /** Copies assets/<name> to dir, replacing old files, so app updates take effect. */
    private void copyAssets(String name, File dir) throws Exception {
        dir.mkdirs();
        String[] list = getAssets().list(name);
        if (list == null) return;
        for (String f : list) {
            String path = name + "/" + f;
            String[] sub = getAssets().list(path);
            if (sub != null && sub.length > 0) { copyAssets(path, new File(dir, f)); continue; }
            try (InputStream in = getAssets().open(path); OutputStream out = new FileOutputStream(new File(dir, f))) {
                byte[] buf = new byte[16384]; int n;
                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
            }
        }
    }

    /** CSV / JSON backups: fetch from our own server and save to the Downloads folder. */
    private void saveDownload(String url, String cd, String mime) {
        if (android.os.Build.VERSION.SDK_INT < 29) {
            Toast.makeText(this, "Backups need Android 10 or newer", Toast.LENGTH_LONG).show();
            return;
        }
        String cookie = CookieManager.getInstance().getCookie(url);
        new Thread(() -> {
            try {
                HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
                if (cookie != null) c.setRequestProperty("Cookie", cookie);
                String name = url.contains("json") ? "expenses-backup.json" : "expenses.csv";
                ContentValues v = new ContentValues();
                v.put(MediaStore.Downloads.DISPLAY_NAME, name);
                v.put(MediaStore.Downloads.MIME_TYPE, mime == null ? "application/octet-stream" : mime);
                v.put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS);
                Uri u = getContentResolver().insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, v);
                try (InputStream in = c.getInputStream(); OutputStream out = getContentResolver().openOutputStream(u)) {
                    byte[] buf = new byte[16384]; int n;
                    while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                }
                runOnUiThread(() -> Toast.makeText(this, "Saved to Downloads: " + name, Toast.LENGTH_LONG).show());
            } catch (Exception e) {
                runOnUiThread(() -> Toast.makeText(this, "Download failed", Toast.LENGTH_LONG).show());
            }
        }).start();
    }

    @Override protected void onActivityResult(int req, int res, Intent data) {
        if (req == PICK && chooser != null) {
            chooser.onReceiveValue(res == RESULT_OK && data != null
                    ? android.webkit.WebChromeClient.FileChooserParams.parseResult(res, data) : null);
            chooser = null;
        }
        super.onActivityResult(req, res, data);
    }

    @Override public void onBackPressed() {
        if (web.canGoBack()) web.goBack(); else super.onBackPressed();
    }
}

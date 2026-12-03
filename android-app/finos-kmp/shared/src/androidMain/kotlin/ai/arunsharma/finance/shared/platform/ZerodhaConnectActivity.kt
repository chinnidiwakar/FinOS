package ai.arunsharma.finance.shared.platform

import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Toast
import androidx.activity.ComponentActivity

private const val EXTRA_LOGIN_URL = "zerodha_login_url"

/**
 * In-app WebView for Zerodha Kite Connect login.
 * Kite redirects to the registered FinOS callback URL (/api/v1/connectors/zerodha/callback),
 * which exchanges request_token for access_token on the backend and then redirects to
 * /connections?connected=zerodha (or ?error=...). Once that final redirect completes,
 * this activity closes and returns to ConnectionsScreen.
 */
class ZerodhaConnectActivity : ComponentActivity() {

    private lateinit var webView: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val loginUrl = intent.getStringExtra(EXTRA_LOGIN_URL)
        if (loginUrl.isNullOrBlank()) {
            finish()
            return
        }

        webView = WebView(this).apply {
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(
                    view: WebView,
                    request: WebResourceRequest,
                ): Boolean = false

                override fun onPageFinished(view: WebView, url: String) {
                    if (url.contains("/connections?connected=zerodha")) {
                        Toast.makeText(this@ZerodhaConnectActivity, "Zerodha connected", Toast.LENGTH_SHORT).show()
                        finish()
                    } else if (url.contains("/connections?error=")) {
                        Toast.makeText(this@ZerodhaConnectActivity, "Zerodha login failed", Toast.LENGTH_LONG).show()
                        finish()
                    }
                }
            }
        }
        setContentView(webView)
        webView.loadUrl(loginUrl)
    }

    override fun onDestroy() {
        if (::webView.isInitialized) webView.destroy()
        super.onDestroy()
    }
}

fun launchZerodhaConnect(context: Context, loginUrl: String) {
    val intent = Intent(context, ZerodhaConnectActivity::class.java).apply {
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        putExtra(EXTRA_LOGIN_URL, loginUrl)
    }
    context.startActivity(intent)
}

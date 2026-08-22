package ai.arunsharma.finance.shared.platform

import ai.arunsharma.finance.shared.api.repos.MFCentralRepo
import ai.arunsharma.finance.shared.api.toUserMessage
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.util.Log
import android.webkit.CookieManager
import android.webkit.WebStorage
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Snackbar
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.json.Json
import kotlinx.serialization.Serializable
import org.koin.core.context.GlobalContext

private const val TAG = "MFCentralConnect"
private const val SIGNIN_URL = "https://app.mfcentral.com/investor/signin"
private const val POLL_INTERVAL_MS = 1_500L
private const val MAX_POLL_INTERVAL_MS = 30_000L
private const val MAX_PARSE_FAILURES = 3

// Redux-persist stores the whole app state as a JSON string inside another
// JSON string (localStorage['persist:mf-central'].authReducer). Mirrors
// exactly what was confirmed live against a real session — see
// api/services/mfcentral_token.py's module docstring on the backend.
private const val HARVEST_JS = """
(function() {
    try {
        var raw = localStorage.getItem('persist:mf-central');
        if (!raw) return null;
        var outer = JSON.parse(raw);
        if (!outer.authReducer) return null;
        var auth = JSON.parse(outer.authReducer);
        if (!auth.token || !auth.isLoggedIn) return null;
        return JSON.stringify({token: auth.token, reqId: auth.reqId, mobile: auth.mobile});
    } catch (e) {
        return null;
    }
})();
"""

@Serializable
private data class HarvestedAuth(val token: String, val reqId: String, val mobile: String)

class MFCentralConnectActivity : ComponentActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MFCentralConnectScreen(onDone = { finish() })
        }
    }
}

fun launchMFCentralConnect(context: Context) {
    val intent = Intent(context, MFCentralConnectActivity::class.java).apply {
        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
    }
    context.startActivity(intent)
}

private sealed interface HarvestStatus {
    data object WaitingForLogin : HarvestStatus
    data object Saving : HarvestStatus
    data object Saved : HarvestStatus
    data class Failed(val message: String) : HarvestStatus
}

@Composable
private fun MFCentralConnectScreen(onDone: () -> Unit) {
    val repo = remember { GlobalContext.get().get<MFCentralRepo>() }
    val scope = rememberCoroutineScope()
    var status by remember { mutableStateOf<HarvestStatus>(HarvestStatus.WaitingForLogin) }
    var alreadyHarvested by remember { mutableStateOf(false) }
    // Guards the async evaluateJavascript round-trip itself, separate from
    // alreadyHarvested — without this, onPageFinished and the poll loop
    // could both pass the alreadyHarvested check and fire concurrent
    // evaluateJavascript calls (alreadyHarvested only flips true inside the
    // callback, which fires after the JS actually runs), risking a double
    // saveToken() call. 2026-08-07 fix.
    var harvestInFlight by remember { mutableStateOf(false) }
    var webViewRef by remember { mutableStateOf<WebView?>(null) }
    var parseFailures by remember { mutableStateOf(0) }
    var pollDelayMs by remember { mutableStateOf(POLL_INTERVAL_MS) }
    val snackbarHostState = remember { SnackbarHostState() }

    fun tryHarvest(webView: WebView) {
        if (alreadyHarvested || harvestInFlight) return
        harvestInFlight = true
        webView.evaluateJavascript(HARVEST_JS) { rawResult ->
            harvestInFlight = false
            if (rawResult == null || rawResult == "null") return@evaluateJavascript
            val jsonString = runCatching { Json.decodeFromString<String>(rawResult) }.getOrNull() ?: return@evaluateJavascript
            val auth = runCatching { Json.decodeFromString<HarvestedAuth>(jsonString) }.getOrNull()
            if (auth == null) {
                Log.w(TAG, "Harvest fired but payload didn't parse: $jsonString")
                // Without this, a payload shape we can't decode leaves the
                // screen silently polling forever with nothing user-visible
                // — surface it after a few tries instead of hanging forever.
                parseFailures++
                if (parseFailures >= MAX_PARSE_FAILURES) {
                    status = HarvestStatus.Failed("Logged in, but couldn't read the session — please try again.")
                }
                return@evaluateJavascript
            }
            alreadyHarvested = true
            status = HarvestStatus.Saving
            scope.launch {
                repo.saveToken(auth.token, auth.reqId, auth.mobile).fold(
                    onSuccess = { verified ->
                        status = if (verified) {
                            HarvestStatus.Saved
                        } else {
                            // Backend stored the token but couldn't verify it
                            // works (e.g. PAN not configured yet) — this is
                            // not the same as a confirmed working connection.
                            HarvestStatus.Failed("Token saved, but couldn't verify it works yet.")
                        }
                        Log.d(TAG, "MFCentral token saved (verified=$verified)")
                    },
                    onFailure = { e ->
                        // Backend actively rejected the token (e.g. MFCentral
                        // itself rejected it as dead) — the API already
                        // cleared it server-side, so retrying with the same
                        // harvested value would just fail again identically.
                        status = HarvestStatus.Failed(e.toUserMessage())
                        alreadyHarvested = false  // allow retry once a *different* login happens
                        pollDelayMs = (pollDelayMs * 2).coerceAtMost(MAX_POLL_INTERVAL_MS)
                    },
                )
            }
        }
    }

    // MFCentral's site is a single-page app — after the initial page load,
    // navigation to /portal/* almost certainly happens via history.pushState
    // (React Router), not a real page load. WebViewClient.onPageFinished
    // only fires on real navigations, so relying on it alone meant the
    // harvest could simply never fire even after a fully successful login
    // (confirmed live: a real login produced zero attempt at the save
    // endpoint). Poll the actual thing we care about — whether localStorage
    // now holds a logged-in token — instead of trying to infer "logged in"
    // from a navigation callback that may never come. pollDelayMs backs off
    // (capped) after a save failure instead of hammering the backend every
    // 1.5s indefinitely.
    LaunchedEffect(Unit) {
        while (!alreadyHarvested) {
            delay(pollDelayMs)
            webViewRef?.let { tryHarvest(it) }
        }
    }

    LaunchedEffect(status) {
        val message = when (val s = status) {
            is HarvestStatus.Saved  -> "MFCentral connected — token saved."
            is HarvestStatus.Failed -> "Couldn't save token: ${s.message}"
            else -> null
        }
        if (message != null) snackbarHostState.showSnackbar(message)
        // Success closes the screen on its own — the user came here to
        // reconnect, not to keep looking at MFCentral's own logged-in page.
        // A failure leaves it open so they can see what actually happened
        // (retry, a different security question, etc) instead of getting
        // bounced back to Connections with nothing but a snackbar to go on.
        if (status is HarvestStatus.Saved) {
            delay(1_500L)
            onDone()
        }
    }

    Scaffold(
        snackbarHost = { SnackbarHost(snackbarHostState) { Snackbar(it) } },
    ) { padding ->
        Box(modifier = Modifier.fillMaxSize().padding(padding)) {
            AndroidView(
                modifier = Modifier.fillMaxSize(),
                factory = { context ->
                    // "Reconnect" is always meant as a fresh login — clear
                    // any cached session first so a stale (possibly already
                    // server-side-expired) auto-restored login can't get
                    // silently harvested and reported as a working
                    // reconnect. 2026-08-07 fix.
                    CookieManager.getInstance().removeAllCookies(null)
                    WebStorage.getInstance().deleteAllData()
                    WebView(context).apply {
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        clearCache(true)
                        clearHistory()
                        webViewClient = object : WebViewClient() {
                            override fun onPageFinished(view: WebView, url: String?) {
                                super.onPageFinished(view, url)
                                tryHarvest(view)  // cheap no-op if not logged in yet — see poll loop above for the primary mechanism
                            }
                        }
                        loadUrl(SIGNIN_URL)
                        webViewRef = this
                    }
                },
            )
            if (status is HarvestStatus.Saving) {
                CircularProgressIndicator(modifier = Modifier.align(Alignment.TopCenter).padding(16.dp))
            }
        }
    }
}

package ai.arunsharma.finance.shared.platform

actual fun openMFCentralConnect() {
    // Not available on iOS yet — MFCentralConnectActivity is Android-only
    // (native WebView + CookieManager-adjacent localStorage access).
}

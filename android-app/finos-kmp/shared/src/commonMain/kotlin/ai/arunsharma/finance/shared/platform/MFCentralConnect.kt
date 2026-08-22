package ai.arunsharma.finance.shared.platform

/** Launches the native WebView-based MFCentral login flow (Android only —
 * see MFCentralConnectActivity). The harvested token is POSTed to the
 * backend from inside that flow; there's nothing to return here. */
expect fun openMFCentralConnect()

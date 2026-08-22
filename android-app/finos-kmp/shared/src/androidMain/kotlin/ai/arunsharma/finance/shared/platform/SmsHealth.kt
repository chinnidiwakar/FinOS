package ai.arunsharma.finance.shared.platform

import ai.arunsharma.finance.shared.auth.TokenStore
import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.os.PowerManager
import androidx.core.content.ContextCompat
import org.koin.core.context.GlobalContext

private val SMS_PERMISSIONS = arrayOf(Manifest.permission.RECEIVE_SMS, Manifest.permission.READ_SMS)

actual fun checkSmsHealth(): List<String> {
    val context = GlobalContext.get().get<Context>()
    val issues = mutableListOf<String>()

    if (SMS_PERMISSIONS.any { ContextCompat.checkSelfPermission(context, it) != PackageManager.PERMISSION_GRANTED }) {
        issues += "SMS permission not granted — bank SMS won't sync"
    }

    val powerManager = context.getSystemService(Context.POWER_SERVICE) as PowerManager
    if (!powerManager.isIgnoringBatteryOptimizations(context.packageName)) {
        issues += "Battery optimization may block SMS sync in the background"
    }

    if (TokenStore().loadSmsToken() == null) {
        issues += "SMS sync isn't set up on this device — open Settings once to fix"
    }

    return issues
}

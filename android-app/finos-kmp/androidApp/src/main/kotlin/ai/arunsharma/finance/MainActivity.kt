package ai.arunsharma.finance

import ai.arunsharma.finance.shared.FinosApp
import ai.arunsharma.finance.sms.SmsSenderConfigWorker
import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import java.util.concurrent.TimeUnit

class MainActivity : ComponentActivity() {

    companion object {
        private const val SENDER_CONFIG_PERIODIC_WORK = "sms-sender-config-periodic"
        private const val SENDER_CONFIG_ONESHOT_WORK = "sms-sender-config-refresh"
    }

    private val smsPermissions = arrayOf(
        Manifest.permission.RECEIVE_SMS,
        Manifest.permission.READ_SMS,
    )

    private val requestSmsPermissions = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { /* SmsReceiver fires automatically once permissions are granted */ }

    private val requestBatteryExemption = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { /* User may decline — re-asked on next launch via requestBatteryOptimizationExemptionIfNeeded() */ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        if (smsPermissions.any { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }) {
            requestSmsPermissions.launch(smsPermissions)
        }

        requestBatteryOptimizationExemptionIfNeeded()

        // Keep SmsReceiver's sender allowlist fresh: a daily background sync plus
        // an immediate refresh on every app foreground.
        val workManager = WorkManager.getInstance(this)
        workManager.enqueueUniquePeriodicWork(
            SENDER_CONFIG_PERIODIC_WORK,
            ExistingPeriodicWorkPolicy.KEEP,
            PeriodicWorkRequestBuilder<SmsSenderConfigWorker>(1, TimeUnit.DAYS).build(),
        )
        workManager.enqueueUniqueWork(
            SENDER_CONFIG_ONESHOT_WORK,
            ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<SmsSenderConfigWorker>().build(),
        )

        setContent {
            FinosApp()
        }
    }

    // SMS forwarding depends entirely on a BroadcastReceiver + a WorkManager job
    // running with no UI in front of the user — exactly the background work
    // Android's Doze / App Standby Buckets throttle for apps that are rarely
    // opened directly. Without this exemption, SmsForwardWorker can end up
    // queued for hours to days, silently, with nothing surfaced to the user
    // or logged server-side. See docs/ctx/sms.md.
    private fun requestBatteryOptimizationExemptionIfNeeded() {
        val powerManager = getSystemService(POWER_SERVICE) as PowerManager
        if (!powerManager.isIgnoringBatteryOptimizations(packageName)) {
            requestBatteryExemption.launch(
                Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS).apply {
                    data = Uri.parse("package:$packageName")
                }
            )
        }
    }
}

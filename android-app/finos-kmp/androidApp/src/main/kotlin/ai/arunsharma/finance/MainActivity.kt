package ai.arunsharma.finance

import ai.arunsharma.finance.bills.BillDueWorker
import ai.arunsharma.finance.shared.FinosApp
import ai.arunsharma.finance.sms.SmsSenderConfigWorker
import ai.arunsharma.finance.zerodha.ZerodhaStatusWorker
import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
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
        private const val ZERODHA_DAILY_CHECK_WORK = "zerodha-daily-status-check"
        private const val BILL_DUE_DAILY_CHECK_WORK = "bill-due-daily-check"
        private const val BILL_DUE_ONESHOT_WORK = "bill-due-oneshot-check"
    }

    private val runtimePermissions = buildList {
        add(Manifest.permission.RECEIVE_SMS)
        add(Manifest.permission.READ_SMS)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            add(Manifest.permission.POST_NOTIFICATIONS)
        }
    }.toTypedArray()

    private val requestRuntimePermissions = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { /* SmsReceiver & notifications fire automatically once permissions are granted */ }

    private val requestBatteryExemption = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { /* User may decline — re-asked on next launch via requestBatteryOptimizationExemptionIfNeeded() */ }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        if (runtimePermissions.any { ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED }) {
            requestRuntimePermissions.launch(runtimePermissions)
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
        workManager.enqueueUniquePeriodicWork(
            ZERODHA_DAILY_CHECK_WORK,
            ExistingPeriodicWorkPolicy.KEEP,
            PeriodicWorkRequestBuilder<ZerodhaStatusWorker>(24, TimeUnit.HOURS)
                .setInitialDelay(ZerodhaStatusWorker.initialDelayTo10AmMillis(), TimeUnit.MILLISECONDS)
                .build(),
        )
        workManager.enqueueUniquePeriodicWork(
            BILL_DUE_DAILY_CHECK_WORK,
            ExistingPeriodicWorkPolicy.KEEP,
            PeriodicWorkRequestBuilder<BillDueWorker>(24, TimeUnit.HOURS)
                .setInitialDelay(BillDueWorker.initialDelayTo9AmMillis(), TimeUnit.MILLISECONDS)
                .build(),
        )
        workManager.enqueueUniqueWork(
            BILL_DUE_ONESHOT_WORK,
            ExistingWorkPolicy.KEEP,
            OneTimeWorkRequestBuilder<BillDueWorker>().build(),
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

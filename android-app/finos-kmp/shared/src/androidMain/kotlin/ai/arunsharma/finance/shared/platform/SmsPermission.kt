package ai.arunsharma.finance.shared.platform

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat
import org.koin.core.context.GlobalContext

actual fun smsPermissionGranted(): Boolean {
    val context = GlobalContext.get().get<Context>()
    return ContextCompat.checkSelfPermission(context, Manifest.permission.RECEIVE_SMS) ==
        PackageManager.PERMISSION_GRANTED
}

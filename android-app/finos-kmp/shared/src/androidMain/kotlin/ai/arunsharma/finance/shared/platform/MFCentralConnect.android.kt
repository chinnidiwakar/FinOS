package ai.arunsharma.finance.shared.platform

import android.content.Context
import org.koin.core.context.GlobalContext

actual fun openMFCentralConnect() {
    val context = GlobalContext.get().get<Context>()
    launchMFCentralConnect(context)
}

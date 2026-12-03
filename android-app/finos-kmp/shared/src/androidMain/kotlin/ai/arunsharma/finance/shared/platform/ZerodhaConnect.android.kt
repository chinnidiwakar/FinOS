package ai.arunsharma.finance.shared.platform

import android.content.Context
import org.koin.core.context.GlobalContext

actual fun openZerodhaConnect(loginUrl: String) {
    val context = GlobalContext.get().get<Context>()
    launchZerodhaConnect(context, loginUrl)
}

package ai.arunsharma.finance

import android.app.Application
import ai.arunsharma.finance.shared.di.appModule
import org.koin.android.ext.koin.androidContext
import org.koin.android.ext.koin.androidLogger
import org.koin.core.context.startKoin
import org.koin.core.logger.Level

class FinOSApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        startKoin {
            androidLogger(Level.ERROR)
            androidContext(this@FinOSApplication)
            modules(appModule)
        }
    }
}

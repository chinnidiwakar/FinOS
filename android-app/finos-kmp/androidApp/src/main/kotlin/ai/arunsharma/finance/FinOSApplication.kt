package ai.arunsharma.finance

import android.app.Application
import ai.arunsharma.finance.bills.BillDueWorker
import ai.arunsharma.finance.shared.di.appModule
import ai.arunsharma.finance.zerodha.ZerodhaStatusWorker
import org.koin.android.ext.koin.androidContext
import org.koin.android.ext.koin.androidLogger
import org.koin.core.context.startKoin
import org.koin.core.logger.Level

class FinOSApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        ZerodhaStatusWorker.createNotificationChannel(this)
        BillDueWorker.createNotificationChannel(this)
        startKoin {
            androidLogger(Level.ERROR)
            androidContext(this@FinOSApplication)
            modules(appModule)
        }
    }
}

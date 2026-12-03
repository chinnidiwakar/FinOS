package ai.arunsharma.finance.shared.di

import ai.arunsharma.finance.shared.api.FinosApi
import ai.arunsharma.finance.shared.api.repos.AuthRepo
import ai.arunsharma.finance.shared.api.repos.BillsRepo
import ai.arunsharma.finance.shared.api.repos.ActivityRepo
import ai.arunsharma.finance.shared.api.repos.ConnectionsRepo
import ai.arunsharma.finance.shared.api.repos.DashboardRepo
import ai.arunsharma.finance.shared.api.repos.HoldingsRepo
import ai.arunsharma.finance.shared.api.repos.MFCentralRepo
import ai.arunsharma.finance.shared.api.repos.ZerodhaRepo
import ai.arunsharma.finance.shared.api.repos.SettingsRepo
import ai.arunsharma.finance.shared.api.repos.InvestmentsRepo
import ai.arunsharma.finance.shared.api.repos.RecurringRepo
import ai.arunsharma.finance.shared.api.repos.SpendRepo
import ai.arunsharma.finance.shared.api.repos.TransactionRepo
import ai.arunsharma.finance.shared.auth.AuthViewModel
import ai.arunsharma.finance.shared.auth.SessionEventBus
import ai.arunsharma.finance.shared.auth.TokenStore
import ai.arunsharma.finance.shared.ui.screens.viewmodels.BillsViewModel
import ai.arunsharma.finance.shared.ui.screens.viewmodels.ConnectionsViewModel
import ai.arunsharma.finance.shared.ui.screens.viewmodels.DashboardViewModel
import ai.arunsharma.finance.shared.ui.screens.viewmodels.SettingsViewModel
import ai.arunsharma.finance.shared.ui.screens.viewmodels.SmsActivityViewModel
import ai.arunsharma.finance.shared.ui.screens.viewmodels.InvestmentsViewModel
import ai.arunsharma.finance.shared.ui.screens.viewmodels.NetWorthViewModel
import ai.arunsharma.finance.shared.ui.screens.viewmodels.RecurringViewModel
import ai.arunsharma.finance.shared.ui.screens.viewmodels.SpendViewModel
import ai.arunsharma.finance.shared.ui.screens.viewmodels.TransactionsViewModel
import org.koin.core.module.dsl.viewModel
import org.koin.dsl.module

val appModule = module {
    single { TokenStore() }
    single { SessionEventBus() }
    single { FinosApi(get(), get()) }

    single { AuthRepo(get()) }
    single { DashboardRepo(get()) }
    single { TransactionRepo(get()) }
    single { SpendRepo(get()) }
    single { BillsRepo(get()) }
    single { InvestmentsRepo(get()) }
    single { RecurringRepo(get()) }
    single { ConnectionsRepo(get()) }
    single { ActivityRepo(get()) }
    single { SettingsRepo(get()) }
    single { HoldingsRepo(get()) }
    single { MFCentralRepo(get()) }
    single { ZerodhaRepo(get()) }

    viewModel { AuthViewModel(get(), get(), get()) }
    viewModel { DashboardViewModel(get(), get(), get()) }
    viewModel { TransactionsViewModel(get(), get()) }
    viewModel { SpendViewModel(get()) }
    viewModel { BillsViewModel(get()) }
    viewModel { NetWorthViewModel(get()) }
    viewModel { InvestmentsViewModel(get()) }
    viewModel { RecurringViewModel(get()) }
    viewModel { ConnectionsViewModel(get(), get(), get()) }
    viewModel { SettingsViewModel(get(), get()) }
    viewModel { SmsActivityViewModel(get()) }
}

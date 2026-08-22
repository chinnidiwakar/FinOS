package ai.arunsharma.finance.shared.navigation

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.navigation.NavHostController
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import ai.arunsharma.finance.shared.ui.screens.BillsScreen
import ai.arunsharma.finance.shared.ui.screens.SmsActivityScreen
import ai.arunsharma.finance.shared.ui.screens.CategoriesScreen
import ai.arunsharma.finance.shared.ui.screens.ConnectionsScreen
import ai.arunsharma.finance.shared.ui.screens.DashboardScreen
import ai.arunsharma.finance.shared.ui.screens.DesignShowcaseScreen
import ai.arunsharma.finance.shared.ui.screens.InvestmentsScreen
import ai.arunsharma.finance.shared.ui.screens.NetWorthScreen
import ai.arunsharma.finance.shared.ui.screens.RecurringScreen
import ai.arunsharma.finance.shared.ui.screens.SettingsScreen
import ai.arunsharma.finance.shared.ui.screens.SpendScreen
import ai.arunsharma.finance.shared.ui.screens.TransactionsScreen
import ai.arunsharma.finance.shared.ui.screens.UploadScreen

@Composable
fun AppNavHost(
    navController: NavHostController,
    onLogout: () -> Unit,
    modifier: Modifier = Modifier,
) {
    NavHost(
        navController = navController,
        startDestination = Screen.Dashboard.route,
        modifier = modifier,
    ) {
        composable(Screen.Dashboard.route)    {
            DashboardScreen(
                onNavigateToConnections = { navController.navigate(Screen.Connections.route) },
                onNavigateToSettings = { navController.navigate(Screen.Settings.route) },
            )
        }
        composable(Screen.Transactions.route) { TransactionsScreen() }
        composable(Screen.Spend.route)        { SpendScreen() }
        composable(Screen.Bills.route)        { BillsScreen() }
        composable(Screen.NetWorth.route)     { NetWorthScreen() }
        composable(Screen.Investments.route)  { InvestmentsScreen() }
        composable(Screen.Recurring.route)    { RecurringScreen() }
        composable(Screen.Categories.route)   { CategoriesScreen() }
        composable(Screen.Upload.route)       { UploadScreen() }
        composable(Screen.Connections.route)  { ConnectionsScreen() }
        composable(Screen.Settings.route)     { SettingsScreen(onLogout = onLogout) }
        composable(Screen.SmsActivity.route)  { SmsActivityScreen() }
        composable(Screen.Design.route)       { DesignShowcaseScreen() }
    }
}

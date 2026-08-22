package ai.arunsharma.finance.shared.ui.shell

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AccountBalanceWallet
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.automirrored.filled.ShowChart
import androidx.compose.material.icons.filled.SwapHoriz
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.navigation.NavController
import androidx.navigation.compose.currentBackStackEntryAsState
import ai.arunsharma.finance.shared.navigation.Screen
import ai.arunsharma.finance.shared.ui.theme.NocturneColors

private data class TabItem(
    val screen: Screen,
    val label: String,
    val icon: ImageVector,
)

private val TABS = listOf(
    TabItem(Screen.Dashboard,    "Home",  Icons.Default.Home),
    TabItem(Screen.Transactions, "Txns",  Icons.Default.SwapHoriz),
    TabItem(Screen.Spend,        "Spend", Icons.AutoMirrored.Filled.ShowChart),
    TabItem(Screen.Bills,        "Bills", Icons.Default.CalendarMonth),
    TabItem(Screen.NetWorth,     "Wealth",Icons.Default.AccountBalanceWallet),
)

@Composable
fun BottomTabBar(navController: NavController) {
    val backStack by navController.currentBackStackEntryAsState()
    val currentRoute = backStack?.destination?.route

    NavigationBar(
        containerColor = NocturneColors.Surface,
        contentColor = NocturneColors.Accent,
        tonalElevation = 0.dp_local,
    ) {
        TABS.forEach { tab ->
            val selected = currentRoute == tab.screen.route
            NavigationBarItem(
                selected = selected,
                onClick = {
                    if (!selected) {
                        navController.navigate(tab.screen.route) {
                            popUpTo(Screen.Dashboard.route) { saveState = true }
                            launchSingleTop = true
                            restoreState = true
                        }
                    }
                },
                icon = { Icon(tab.icon, contentDescription = tab.label) },
                label = { Text(tab.label) },
                colors = NavigationBarItemDefaults.colors(
                    selectedIconColor   = MaterialTheme.colorScheme.onPrimaryContainer,
                    selectedTextColor   = MaterialTheme.colorScheme.onPrimaryContainer,
                    unselectedIconColor = NocturneColors.TextMuted,
                    unselectedTextColor = NocturneColors.TextMuted,
                    indicatorColor      = MaterialTheme.colorScheme.primaryContainer,
                ),
            )
        }
    }
}

// Zero-dp helper (NavigationBar needs tonalElevation as Dp)
private val Int.dp_local get() = androidx.compose.ui.unit.Dp(this.toFloat())

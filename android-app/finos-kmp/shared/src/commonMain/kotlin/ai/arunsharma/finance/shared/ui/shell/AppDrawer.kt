package ai.arunsharma.finance.shared.ui.shell

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Label
import androidx.compose.material.icons.automirrored.filled.ShowChart
import androidx.compose.material.icons.automirrored.filled.TrendingUp
import androidx.compose.material.icons.filled.AccountBalanceWallet
import androidx.compose.material.icons.filled.Cable
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Repeat
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Sms
import androidx.compose.material.icons.filled.SwapHoriz
import androidx.compose.material.icons.filled.Upload
import androidx.compose.material3.DrawerState
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalDrawerSheet
import androidx.compose.material3.NavigationDrawerItem
import androidx.compose.material3.NavigationDrawerItemDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.unit.dp
import androidx.navigation.NavController
import androidx.navigation.compose.currentBackStackEntryAsState
import ai.arunsharma.finance.shared.navigation.Screen
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import kotlinx.coroutines.launch

private data class DrawerItem(val screen: Screen, val label: String, val icon: ImageVector)

private val DRAWER_ITEMS = listOf(
    DrawerItem(Screen.Dashboard,    "Dashboard",        Icons.Default.Home),
    DrawerItem(Screen.Transactions, "Transactions",     Icons.Default.SwapHoriz),
    DrawerItem(Screen.Spend,        "Spend Analysis",   Icons.AutoMirrored.Filled.ShowChart),
    DrawerItem(Screen.Bills,        "Bills",            Icons.Default.CalendarMonth),
    DrawerItem(Screen.NetWorth,     "Net Worth",        Icons.Default.AccountBalanceWallet),
    DrawerItem(Screen.Investments,  "Investments",      Icons.AutoMirrored.Filled.TrendingUp),
    DrawerItem(Screen.Recurring,    "Recurring",        Icons.Default.Repeat),
    DrawerItem(Screen.Categories,   "Categories",       Icons.AutoMirrored.Filled.Label),
    DrawerItem(Screen.Upload,       "Upload Statement", Icons.Default.Upload),
    DrawerItem(Screen.Connections,  "Connections",      Icons.Default.Cable),
    DrawerItem(Screen.SmsActivity,  "SMS Activity",     Icons.Default.Sms),
    DrawerItem(Screen.Settings,     "Settings",         Icons.Default.Settings),
)

@Composable
fun AppDrawer(navController: NavController, drawerState: DrawerState) {
    val scope = rememberCoroutineScope()
    val backStack by navController.currentBackStackEntryAsState()
    val currentRoute = backStack?.destination?.route

    ModalDrawerSheet(
        drawerContainerColor = NocturneColors.Surface,
        modifier = Modifier.fillMaxHeight(),
    ) {
        Column(modifier = Modifier.padding(horizontal = 12.dp)) {
            Spacer(Modifier.height(24.dp))
            Text(
                text = "FinOS",
                style = MaterialTheme.typography.headlineMedium,
                color = NocturneColors.Accent400,
                modifier = Modifier.padding(horizontal = 4.dp),
            )
            Spacer(Modifier.height(8.dp))
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            Spacer(Modifier.height(8.dp))

            DRAWER_ITEMS.forEach { item ->
                NavigationDrawerItem(
                    icon = { Icon(item.icon, contentDescription = null) },
                    label = { Text(item.label) },
                    selected = currentRoute == item.screen.route,
                    onClick = {
                        scope.launch { drawerState.close() }
                        navController.navigate(item.screen.route) {
                            launchSingleTop = true
                            restoreState = true
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                    colors = NavigationDrawerItemDefaults.colors(
                        selectedContainerColor   = MaterialTheme.colorScheme.primaryContainer,
                        unselectedContainerColor = NocturneColors.Surface,
                        selectedTextColor        = MaterialTheme.colorScheme.onPrimaryContainer,
                        unselectedTextColor      = NocturneColors.Text,
                        selectedIconColor        = MaterialTheme.colorScheme.onPrimaryContainer,
                        unselectedIconColor      = NocturneColors.TextMuted,
                    ),
                )
            }
        }
    }
}

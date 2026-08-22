package ai.arunsharma.finance.shared.ui.shell

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material3.DrawerValue
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalNavigationDrawer
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.material3.rememberDrawerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.navigation.NavHostController
import androidx.navigation.compose.currentBackStackEntryAsState
import ai.arunsharma.finance.shared.navigation.AppNavHost
import ai.arunsharma.finance.shared.navigation.TAB_ROUTES
import ai.arunsharma.finance.shared.navigation.screenTitle
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import kotlinx.coroutines.launch

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppScaffold(navController: NavHostController, onLogout: () -> Unit) {
    val drawerState = rememberDrawerState(DrawerValue.Closed)
    val scope = rememberCoroutineScope()
    val backStack by navController.currentBackStackEntryAsState()
    val currentRoute = backStack?.destination?.route
    val showBottomBar = currentRoute in TAB_ROUTES
    val title = screenTitle(currentRoute)

    ModalNavigationDrawer(
        drawerState = drawerState,
        drawerContent = { AppDrawer(navController, drawerState) },
        scrimColor = androidx.compose.ui.graphics.Color(0xAA292B31),
    ) {
        Scaffold(
            topBar = {
                TopAppBar(
                    title = {
                        Text(
                            title,
                            style = MaterialTheme.typography.titleMedium,
                            color = NocturneColors.Accent400,
                        )
                    },
                    navigationIcon = {
                        IconButton(onClick = { scope.launch { drawerState.open() } }) {
                            Icon(
                                Icons.Default.Menu,
                                contentDescription = "Open menu",
                                tint = NocturneColors.Text,
                            )
                        }
                    },
                    colors = TopAppBarDefaults.topAppBarColors(
                        containerColor = NocturneColors.Surface,
                    ),
                )
            },
            bottomBar = {
                if (showBottomBar) BottomTabBar(navController)
            },
            containerColor = NocturneColors.Bg,
        ) { innerPadding ->
            AppNavHost(
                navController = navController,
                onLogout = onLogout,
                modifier = Modifier.padding(innerPadding),
            )
        }
    }
}

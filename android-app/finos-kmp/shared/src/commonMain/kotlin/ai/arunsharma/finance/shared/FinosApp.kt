package ai.arunsharma.finance.shared

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.navigation.compose.rememberNavController
import ai.arunsharma.finance.shared.auth.AuthViewModel
import ai.arunsharma.finance.shared.ui.auth.LoginScreen
import ai.arunsharma.finance.shared.ui.shell.AppScaffold
import ai.arunsharma.finance.shared.ui.theme.FinOSTheme
import org.koin.compose.viewmodel.koinViewModel

@Composable
fun FinosApp() {
    FinOSTheme {
        Surface(color = MaterialTheme.colorScheme.background) {
            val authVm: AuthViewModel = koinViewModel()
            val isLoggedIn by authVm.isLoggedIn.collectAsState()

            if (isLoggedIn) {
                val navController = rememberNavController()
                AppScaffold(
                    navController = navController,
                    onLogout = { authVm.logout() },
                )
            } else {
                LoginScreen()
            }
        }
    }
}

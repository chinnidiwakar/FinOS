package ai.arunsharma.finance.shared.navigation

sealed class Screen(val route: String) {
    // Auth
    data object Login : Screen("login")

    // Tab bar (5 destinations)
    data object Dashboard     : Screen("dashboard")
    data object Transactions  : Screen("transactions")
    data object Spend         : Screen("spend")
    data object Bills         : Screen("bills")
    data object NetWorth      : Screen("networth")

    // Drawer-only destinations
    data object Investments   : Screen("investments")
    data object Recurring     : Screen("recurring")
    data object Categories    : Screen("categories")
    data object Upload        : Screen("upload")
    data object Connections   : Screen("connections")
    data object Settings      : Screen("settings")
    data object SmsActivity   : Screen("sms_activity")

    // Dev-only — deliberately not in TAB_ROUTES or AppDrawer's item list, mirrors
    // web's unlinked /design route. Reachable only by direct navigation.
    data object Design        : Screen("design")
}

/** Routes shown as tabs in the bottom bar. */
val TAB_ROUTES = setOf(
    Screen.Dashboard.route,
    Screen.Transactions.route,
    Screen.Spend.route,
    Screen.Bills.route,
    Screen.NetWorth.route,
)

fun screenTitle(route: String?): String = when (route) {
    Screen.Dashboard.route    -> "FinOS"
    Screen.Transactions.route -> "Transactions"
    Screen.Spend.route        -> "Spend"
    Screen.Bills.route        -> "Bills"
    Screen.NetWorth.route     -> "Net Worth"
    Screen.Investments.route  -> "Investments"
    Screen.Recurring.route    -> "Recurring"
    Screen.Categories.route   -> "Categories"
    Screen.Upload.route       -> "Upload"
    Screen.Connections.route  -> "Connections"
    Screen.Settings.route     -> "Settings"
    Screen.SmsActivity.route  -> "SMS Activity"
    Screen.Design.route       -> "Design System"
    else                      -> "FinOS"
}

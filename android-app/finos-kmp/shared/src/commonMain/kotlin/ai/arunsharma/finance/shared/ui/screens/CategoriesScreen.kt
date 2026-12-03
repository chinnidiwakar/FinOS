package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.auth.TokenStore
import ai.arunsharma.finance.shared.ui.components.FinCard
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

@Composable
fun CategoriesScreen() {
    val host = remember { TokenStore().loadServerHost() }
    Column(
        Modifier.fillMaxSize().padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        FinCard {
            Text("Category Rules", style = MaterialTheme.typography.titleSmall, color = NocturneColors.Text)
            Text(
                "Create and manage auto-categorization rules at:\n$host/categories",
                style = MaterialTheme.typography.bodySmall,
                color = NocturneColors.TextMuted,
            )
        }
    }
}

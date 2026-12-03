package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.auth.TokenStore
import ai.arunsharma.finance.shared.ui.components.FinCard
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp

@Composable
fun UploadScreen() {
    val host = remember { TokenStore().loadServerHost() }
    Column(
        Modifier.fillMaxSize().padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        FinCard {
            Text("Upload Bank Statement", style = MaterialTheme.typography.titleSmall, color = NocturneColors.Text)
            Spacer(Modifier.height(4.dp))
            Text(
                "Upload PDF/CSV/XLSX bank or credit card statements at:\n$host/upload",
                style = MaterialTheme.typography.bodySmall,
                color = NocturneColors.TextMuted,
            )
        }
        FinCard {
            Text("Supported formats", style = MaterialTheme.typography.titleSmall, color = NocturneColors.Text)
            Spacer(Modifier.height(4.dp))
            listOf(
                "Axis Bank savings (PDF, CSV)",
                "HDFC savings (TXT)",
                "Axis CC (XLSX)",
                "HDFC CC (PDF, CSV)",
                "ICICI CC (PDF)",
            ).forEach {
                Text("· $it", style = MaterialTheme.typography.bodySmall, color = NocturneColors.TextMuted)
            }
        }
    }
}

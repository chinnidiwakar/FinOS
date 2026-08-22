package ai.arunsharma.finance.shared.ui.components

import ai.arunsharma.finance.shared.ui.theme.Elevation
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable

/**
 * Themed [ModalBottomSheet] wrapper — large corner radius + modal elevation from
 * the shared token set, one `rememberModalBottomSheetState()` per call site handled
 * for you. Content keeps managing its own padding (sheets vary: some pad the whole
 * body, some — like a filters form — pad internally), this only standardizes the
 * chrome around it.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun FinBottomSheet(
    onDismissRequest: () -> Unit,
    content: @Composable ColumnScope.() -> Unit,
) {
    ModalBottomSheet(
        onDismissRequest = onDismissRequest,
        sheetState = rememberModalBottomSheetState(),
        shape = MaterialTheme.shapes.large,
        containerColor = MaterialTheme.colorScheme.surface,
        tonalElevation = Elevation.modal.tonal,
        content = content,
    )
}

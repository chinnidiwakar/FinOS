package ai.arunsharma.finance.shared.ui.screens

import ai.arunsharma.finance.shared.api.models.ApiTransaction
import ai.arunsharma.finance.shared.api.models.HoldingRead
import ai.arunsharma.finance.shared.api.models.PaginatedTransactions
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.common.epochMillisFromIsoDate
import ai.arunsharma.finance.shared.common.isoDateFromEpochMillis
import ai.arunsharma.finance.shared.common.shortDate
import ai.arunsharma.finance.shared.ui.components.AmountText
import ai.arunsharma.finance.shared.ui.components.ErrorContent
import ai.arunsharma.finance.shared.ui.components.FinBottomSheet
import ai.arunsharma.finance.shared.ui.components.FinTag
import ai.arunsharma.finance.shared.ui.components.LoadingContent
import ai.arunsharma.finance.shared.ui.components.SectionLabel
import ai.arunsharma.finance.shared.ui.components.TagVariant
import ai.arunsharma.finance.shared.ui.components.amountSign
import ai.arunsharma.finance.shared.ui.components.formatInr
import ai.arunsharma.finance.shared.ui.screens.viewmodels.TransactionsViewModel
import ai.arunsharma.finance.shared.ui.screens.viewmodels.TxnFilters
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import ai.arunsharma.finance.shared.ui.theme.Spacing
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.BorderStroke
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.FilterList
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Checkbox
import androidx.compose.material3.CheckboxDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.DatePicker
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.koin.compose.viewmodel.koinViewModel

/** Standard category list — mirrors web/components/category-edit.tsx's CATEGORIES. */
private val CATEGORIES = listOf(
    "Food & Dining", "Groceries", "Transport", "Fuel", "Shopping",
    "Entertainment", "Health", "Utilities", "Rent", "Salary",
    "Dividend Income", "Investments", "Transfer", "EMI", "Insurance",
    "Education", "Travel", "Banking Fees", "Credit Card Payment",
    "Subscription", "Lending", "Other",
)

/** Small colored dot per category — mirrors web's CAT_COLORS (approximate hues). */
private fun categoryDotColor(category: String): Color = when (category) {
    "Food & Dining", "Rent"                 -> Color(0xFFFB923C)
    "Groceries"                             -> Color(0xFFA3E635)
    "Transport", "Travel"                   -> Color(0xFF38BDF8)
    "Fuel"                                  -> Color(0xFFFACC15)
    "Shopping"                              -> Color(0xFFA78BFA)
    "Entertainment"                         -> Color(0xFFF472B6)
    "Health", "EMI"                         -> Color(0xFFF87171)
    "Utilities"                             -> Color(0xFF22D3EE)
    "Investments"                           -> Color(0xFF818CF8)
    "Salary"                                -> Color(0xFF34D399)
    "Dividend Income"                       -> Color(0xFF2DD4BF)
    "Transfer", "Credit Card Payment",
    "Banking Fees"                          -> Color(0xFF94A3B8)
    "Insurance"                             -> Color(0xFF60A5FA)
    "Education"                             -> Color(0xFFFBBF24)
    "Lending"                               -> Color(0xFFC084FC)
    "Subscription"                          -> Color(0xFFFB7185)
    else                                    -> Color(0xFF9CA3AF)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TransactionsScreen(vm: TransactionsViewModel = koinViewModel()) {
    val state by vm.state.collectAsState()
    val search by vm.search.collectAsState()
    val filters by vm.filters.collectAsState()
    val accounts by vm.accounts.collectAsState()
    val isRefreshing by vm.isRefreshing.collectAsState()
    val isLoadingMore by vm.isLoadingMore.collectAsState()

    var categorySheetTxn by remember { mutableStateOf<ApiTransaction?>(null) }
    var detailSheetTxn by remember { mutableStateOf<ApiTransaction?>(null) }
    var filtersSheetOpen by remember { mutableStateOf(false) }

    PullToRefreshBox(
        isRefreshing = isRefreshing,
        onRefresh = vm::onRefresh,
        modifier = Modifier.fillMaxSize(),
    ) {
        Column(Modifier.fillMaxSize()) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(horizontal = Spacing.md, vertical = Spacing.sm),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(Spacing.sm),
            ) {
                OutlinedTextField(
                    value = search,
                    onValueChange = vm::setSearch,
                    placeholder = { Text("Search merchant, category…", color = NocturneColors.TextMuted) },
                    singleLine = true,
                    leadingIcon = { Icon(Icons.Default.Search, contentDescription = null, tint = NocturneColors.TextMuted) },
                    modifier = Modifier.weight(1f),
                    colors = OutlinedTextFieldDefaults.colors(
                        focusedBorderColor   = NocturneColors.Accent,
                        unfocusedBorderColor = NocturneColors.Neutral700,
                        focusedTextColor     = NocturneColors.Text,
                        unfocusedTextColor   = NocturneColors.Text,
                        cursorColor          = NocturneColors.Accent,
                    ),
                )
                OutlinedButton(
                    onClick = { filtersSheetOpen = true },
                    modifier = Modifier.height(56.dp),
                    border = BorderStroke(1.dp, if (filters.isActive) NocturneColors.Accent else NocturneColors.Neutral700),
                ) {
                    Icon(Icons.Default.FilterList, contentDescription = "Filters", tint = if (filters.isActive) NocturneColors.Accent else NocturneColors.TextMuted)
                    if (filters.isActive) {
                        Spacer(Modifier.width(4.dp))
                        Text("${filters.activeCount}", color = NocturneColors.Accent, style = MaterialTheme.typography.labelSmall)
                    }
                }
            }

            when (val s = state) {
                is UiState.Loading -> LoadingContent()
                is UiState.Error   -> ErrorContent(s.message, vm::refresh)
                is UiState.Success -> TxnList(
                    data = s.data,
                    isLoadingMore = isLoadingMore,
                    onLoadMore = vm::loadMore,
                    onOpenCategory = { categorySheetTxn = it },
                    onOpenDetails = { detailSheetTxn = it },
                )
            }
        }
    }

    categorySheetTxn?.let { txn ->
        FinBottomSheet(onDismissRequest = { categorySheetTxn = null }) {
            Column(Modifier.fillMaxWidth().padding(horizontal = Spacing.md).navigationBarsPadding()) {
                SectionLabel("Category")
                CategoryPicker(
                    current = txn.user_category ?: txn.category,
                    onSave = { value -> vm.saveCategory(txn.id, value); categorySheetTxn = null },
                )
                Spacer(Modifier.height(Spacing.md))
            }
        }
    }

    detailSheetTxn?.let { txn ->
        FinBottomSheet(onDismissRequest = { detailSheetTxn = null }) {
            Column(
                Modifier.fillMaxWidth().padding(horizontal = Spacing.md).navigationBarsPadding(),
                verticalArrangement = Arrangement.spacedBy(Spacing.md),
            ) {
                Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    SectionLabel("Full description")
                    Text(txn.description_raw, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurface)
                    val meta = buildList {
                        txn.txn_ref?.let { add("Ref: $it") }
                        add("Source: ${txn.source}")
                        add("Confidence: ${txn.confidence}")
                        if (txn.is_pending) add("Pending")
                        if (txn.observation_count > 1) add("${txn.observation_count} observations")
                    }
                    if (meta.isNotEmpty()) {
                        Text(meta.joinToString(" · "), style = MaterialTheme.typography.labelSmall, color = NocturneColors.TextMuted)
                    }
                }

                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)

                Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
                    SectionLabel("Note")
                    NoteEditor(
                        current = txn.notes,
                        onSave = { value -> vm.saveNotes(txn.id, value) },
                    )
                }
                Spacer(Modifier.height(Spacing.md))
            }
        }
    }

    if (filtersSheetOpen) {
        FinBottomSheet(onDismissRequest = { filtersSheetOpen = false }) {
            FiltersSheetContent(
                initial = filters,
                accounts = accounts,
                onApply = { vm.applyFilters(it); filtersSheetOpen = false },
                onClear = { vm.clearFilters(); filtersSheetOpen = false },
            )
        }
    }
}

@Composable
private fun TxnList(
    data: PaginatedTransactions,
    isLoadingMore: Boolean,
    onLoadMore: () -> Unit,
    onOpenCategory: (ApiTransaction) -> Unit,
    onOpenDetails: (ApiTransaction) -> Unit,
) {
    if (data.items.isEmpty()) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text("No transactions found", color = NocturneColors.TextMuted, style = MaterialTheme.typography.bodyMedium)
        }
        return
    }

    val listState = rememberLazyListState()
    val hasMore = data.items.size < data.total
    val shouldLoadMore by remember {
        derivedStateOf {
            val last = listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0
            hasMore && last >= data.items.size - 5
        }
    }
    LaunchedEffect(shouldLoadMore) {
        if (shouldLoadMore) onLoadMore()
    }

    LazyColumn(
        state = listState,
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(horizontal = Spacing.md, vertical = Spacing.xs),
    ) {
        item {
            Text(
                text = "${data.total} transactions",
                style = MaterialTheme.typography.labelSmall,
                color = NocturneColors.TextMuted,
                modifier = Modifier.padding(vertical = 6.dp),
            )
        }
        itemsIndexed(data.items, key = { _, txn -> txn.id }) { idx, txn ->
            TxnRow(
                txn = txn,
                isLast = idx == data.items.lastIndex,
                onTapCategory = { onOpenCategory(txn) },
                onTapRow = { onOpenDetails(txn) },
            )
        }
        if (isLoadingMore) {
            item {
                Box(Modifier.fillMaxWidth().padding(vertical = Spacing.md), contentAlignment = Alignment.Center) {
                    CircularProgressIndicator(modifier = Modifier.size(20.dp), color = NocturneColors.Accent)
                }
            }
        }
    }
}

@Composable
private fun TxnRow(
    txn: ApiTransaction,
    isLast: Boolean,
    onTapCategory: () -> Unit,
    onTapRow: () -> Unit,
) {
    val name = txn.merchant_clean?.takeIf { it.isNotBlank() } ?: txn.description_raw.take(32)
    val category = txn.user_category ?: txn.category
    val isUserSet = txn.user_category != null

    Column(Modifier.fillMaxWidth().clickable { onTapRow() }) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (txn.needs_review) {
                Box(contentAlignment = Alignment.Center) { FinTag("!", variant = TagVariant.Accent) }
                Spacer(Modifier.width(10.dp))
            }
            Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(name, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurface)
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(shortDate(txn.txn_date), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(4.dp),
                        modifier = Modifier.clickable(onClick = onTapCategory),
                    ) {
                        if (category != null) {
                            Box(Modifier.size(6.dp).background(categoryDotColor(category), CircleShape))
                            Text(
                                category,
                                style = MaterialTheme.typography.bodySmall,
                                color = if (isUserSet) MaterialTheme.colorScheme.onSurfaceVariant else NocturneColors.TextMuted,
                            )
                        } else {
                            Text("+ add category", style = MaterialTheme.typography.bodySmall, color = NocturneColors.Accent)
                        }
                    }
                }
            }
            Spacer(Modifier.width(10.dp))
            AmountText(
                text = formatInr(txn.amount),
                sign = amountSign(txn.amount, txn.txn_type),
                style = MaterialTheme.typography.titleMedium,
            )
        }

        if (!isLast) {
            HorizontalDivider(thickness = 1.dp, color = MaterialTheme.colorScheme.outlineVariant)
        }
    }
}

@Composable
private fun CategoryPicker(current: String?, onSave: (String) -> Unit) {
    var query by remember { mutableStateOf("") }
    val allCategories = remember(current) {
        if (current != null && current !in CATEGORIES) listOf(current) + CATEGORIES else CATEGORIES
    }
    val filtered = remember(query, allCategories) {
        if (query.isBlank()) allCategories else allCategories.filter { it.contains(query, ignoreCase = true) }
    }
    val showCustom = query.isNotBlank() && allCategories.none { it.equals(query.trim(), ignoreCase = true) }

    OutlinedTextField(
        value = query,
        onValueChange = { query = it },
        placeholder = { Text("Search or type custom…", color = NocturneColors.TextMuted) },
        singleLine = true,
        trailingIcon = if (query.isNotBlank()) ({
            IconButton(onClick = { onSave(query) }) {
                Icon(Icons.Default.Check, contentDescription = "Save category", tint = NocturneColors.Accent)
            }
        }) else null,
        modifier = Modifier.fillMaxWidth(),
        colors = OutlinedTextFieldDefaults.colors(
            focusedBorderColor   = NocturneColors.Accent,
            unfocusedBorderColor = NocturneColors.Neutral700,
        ),
    )
    Spacer(Modifier.height(Spacing.xs))
    Column(Modifier.heightIn(max = 420.dp).verticalScroll(rememberScrollState())) {
        if (showCustom) {
            CategoryOptionRow(label = "Use \"${query.trim()}\"", dotColor = null, selected = false) { onSave(query) }
        }
        filtered.forEach { cat ->
            CategoryOptionRow(label = cat, dotColor = categoryDotColor(cat), selected = cat == current) { onSave(cat) }
        }
    }
}

@Composable
private fun CategoryOptionRow(label: String, dotColor: Color?, selected: Boolean, onClick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .background(if (selected) MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f) else Color.Transparent)
            .padding(horizontal = 10.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (dotColor != null) {
            Box(Modifier.size(8.dp).background(dotColor, CircleShape))
        }
        Text(
            label,
            style = MaterialTheme.typography.bodyMedium,
            color = if (selected) NocturneColors.Accent else MaterialTheme.colorScheme.onSurface,
            modifier = Modifier.weight(1f),
            overflow = TextOverflow.Ellipsis,
        )
        if (selected) {
            Icon(Icons.Default.Check, contentDescription = null, tint = NocturneColors.Accent, modifier = Modifier.size(16.dp))
        }
    }
}

@Composable
private fun NoteEditor(current: String?, onSave: (String?) -> Unit) {
    var draft by remember { mutableStateOf(current ?: "") }

    Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
        OutlinedTextField(
            value = draft,
            onValueChange = { draft = it },
            placeholder = { Text("Why was this payment made?", color = NocturneColors.TextMuted) },
            minLines = 2,
            maxLines = 4,
            modifier = Modifier.fillMaxWidth(),
            colors = OutlinedTextFieldDefaults.colors(
                focusedBorderColor   = NocturneColors.Accent,
                unfocusedBorderColor = NocturneColors.Neutral700,
            ),
        )
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
            TextButton(
                onClick = { onSave(draft.trim().ifEmpty { null }) },
                enabled = draft.trim() != (current ?: ""),
            ) {
                Text("Save", color = NocturneColors.Accent)
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun FiltersSheetContent(
    initial: TxnFilters,
    accounts: List<HoldingRead>,
    onApply: (TxnFilters) -> Unit,
    onClear: () -> Unit,
) {
    var categories by remember { mutableStateOf(initial.categories) }
    var accountId by remember { mutableStateOf(initial.accountId) }
    var fromDate by remember { mutableStateOf(initial.fromDate) }
    var toDate by remember { mutableStateOf(initial.toDate) }

    var showFromPicker by remember { mutableStateOf(false) }
    var showToPicker by remember { mutableStateOf(false) }

    Column(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.md).navigationBarsPadding(),
        verticalArrangement = Arrangement.spacedBy(Spacing.md),
    ) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Text("Filters", style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.onSurface)
            TextButton(onClick = {
                categories = emptySet(); accountId = null; fromDate = null; toDate = null
                onClear()
            }) {
                Text("Clear all", color = NocturneColors.Accent)
            }
        }

        Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
            SectionLabel("Date range")
            Row(horizontalArrangement = Arrangement.spacedBy(Spacing.sm)) {
                OutlinedButton(onClick = { showFromPicker = true }, modifier = Modifier.weight(1f)) {
                    Text(
                        fromDate?.let { shortDate(it) } ?: "From",
                        color = if (fromDate != null) NocturneColors.Accent else NocturneColors.TextMuted,
                    )
                }
                OutlinedButton(onClick = { showToPicker = true }, modifier = Modifier.weight(1f)) {
                    Text(
                        toDate?.let { shortDate(it) } ?: "To",
                        color = if (toDate != null) NocturneColors.Accent else NocturneColors.TextMuted,
                    )
                }
            }
        }

        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)

        Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
            SectionLabel("Account")
            Column(Modifier.heightIn(max = 220.dp).verticalScroll(rememberScrollState())) {
                AccountOptionRow(label = "All accounts", selected = accountId == null) { accountId = null }
                accounts.forEach { acct ->
                    AccountOptionRow(label = acct.nickname, selected = accountId == acct.id) { accountId = acct.id }
                }
            }
        }

        HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)

        Column(verticalArrangement = Arrangement.spacedBy(Spacing.xs)) {
            SectionLabel("Categories")
            Column(Modifier.heightIn(max = 260.dp).verticalScroll(rememberScrollState())) {
                CATEGORIES.forEach { cat ->
                    CategoryFilterRow(
                        label = cat,
                        checked = cat in categories,
                        onToggle = { categories = if (cat in categories) categories - cat else categories + cat },
                    )
                }
            }
        }

        Button(
            onClick = { onApply(TxnFilters(categories, accountId, fromDate, toDate)) },
            modifier = Modifier.fillMaxWidth().height(48.dp),
            colors = ButtonDefaults.buttonColors(containerColor = NocturneColors.Accent, contentColor = MaterialTheme.colorScheme.onPrimary),
        ) {
            Text("Apply Filters")
        }
        Spacer(Modifier.height(Spacing.md))
    }

    if (showFromPicker) {
        val pickerState = rememberDatePickerState(initialSelectedDateMillis = fromDate?.let { epochMillisFromIsoDate(it) })
        DatePickerDialog(
            onDismissRequest = { showFromPicker = false },
            confirmButton = {
                TextButton(onClick = {
                    fromDate = pickerState.selectedDateMillis?.let { isoDateFromEpochMillis(it) }
                    showFromPicker = false
                }) { Text("OK") }
            },
            dismissButton = { TextButton(onClick = { showFromPicker = false }) { Text("Cancel") } },
        ) { DatePicker(state = pickerState) }
    }
    if (showToPicker) {
        val pickerState = rememberDatePickerState(initialSelectedDateMillis = toDate?.let { epochMillisFromIsoDate(it) })
        DatePickerDialog(
            onDismissRequest = { showToPicker = false },
            confirmButton = {
                TextButton(onClick = {
                    toDate = pickerState.selectedDateMillis?.let { isoDateFromEpochMillis(it) }
                    showToPicker = false
                }) { Text("OK") }
            },
            dismissButton = { TextButton(onClick = { showToPicker = false }) { Text("Cancel") } },
        ) { DatePicker(state = pickerState) }
    }
}

@Composable
private fun AccountOptionRow(label: String, selected: Boolean, onClick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .background(if (selected) MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f) else Color.Transparent)
            .padding(horizontal = 10.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            label,
            style = MaterialTheme.typography.bodyMedium,
            color = if (selected) NocturneColors.Accent else MaterialTheme.colorScheme.onSurface,
            modifier = Modifier.weight(1f),
        )
        if (selected) {
            Icon(Icons.Default.Check, contentDescription = null, tint = NocturneColors.Accent, modifier = Modifier.size(16.dp))
        }
    }
}

@Composable
private fun CategoryFilterRow(label: String, checked: Boolean, onToggle: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clickable(onClick = onToggle)
            .padding(horizontal = 10.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Box(Modifier.size(6.dp).background(categoryDotColor(label), CircleShape))
        Text(label, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurface, modifier = Modifier.weight(1f))
        Checkbox(
            checked = checked,
            onCheckedChange = { onToggle() },
            colors = CheckboxDefaults.colors(checkedColor = NocturneColors.Accent),
        )
    }
}

package ai.arunsharma.finance.shared.ui.screens.viewmodels

import ai.arunsharma.finance.shared.api.models.ApiTransaction
import ai.arunsharma.finance.shared.api.models.HoldingRead
import ai.arunsharma.finance.shared.api.models.PaginatedTransactions
import ai.arunsharma.finance.shared.api.repos.HoldingsRepo
import ai.arunsharma.finance.shared.api.repos.TransactionRepo
import ai.arunsharma.finance.shared.api.toUserMessage
import ai.arunsharma.finance.shared.common.UiState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/** @param fromDate/[toDate] ISO `yyyy-MM-dd`, inclusive. */
data class TxnFilters(
    val categories: Set<String> = emptySet(),
    val accountId: String? = null,
    val fromDate: String? = null,
    val toDate: String? = null,
) {
    val isActive: Boolean get() = categories.isNotEmpty() || accountId != null || fromDate != null || toDate != null
    val activeCount: Int get() = (if (categories.isNotEmpty()) 1 else 0) +
        (if (accountId != null) 1 else 0) +
        (if (fromDate != null || toDate != null) 1 else 0)
}

class TransactionsViewModel(
    private val repo: TransactionRepo,
    private val holdingsRepo: HoldingsRepo,
) : ViewModel() {

    private val _state = MutableStateFlow<UiState<PaginatedTransactions>>(UiState.Loading)
    val state: StateFlow<UiState<PaginatedTransactions>> = _state.asStateFlow()

    private val _search = MutableStateFlow("")
    val search: StateFlow<String> = _search.asStateFlow()

    private val _filters = MutableStateFlow(TxnFilters())
    val filters: StateFlow<TxnFilters> = _filters.asStateFlow()

    private val _accounts = MutableStateFlow<List<HoldingRead>>(emptyList())
    val accounts: StateFlow<List<HoldingRead>> = _accounts.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    private val _isLoadingMore = MutableStateFlow(false)
    val isLoadingMore: StateFlow<Boolean> = _isLoadingMore.asStateFlow()

    private var currentPage = 1

    init {
        refresh()
        viewModelScope.launch {
            holdingsRepo.list().onSuccess { _accounts.value = it }
        }
    }

    fun setSearch(query: String) {
        _search.value = query
        refresh()
    }

    fun applyFilters(filters: TxnFilters) {
        _filters.value = filters
        refresh()
    }

    fun clearFilters() {
        _filters.value = TxnFilters()
        refresh()
    }

    fun refresh() {
        currentPage = 1
        viewModelScope.launch {
            _state.value = UiState.Loading
            _state.value = fetchPage(currentPage).fold(
                onSuccess = { UiState.Success(it) },
                onFailure = { UiState.Error(it.toUserMessage()) }
            )
        }
    }

    fun onRefresh() {
        if (_isRefreshing.value) return
        currentPage = 1
        viewModelScope.launch {
            _isRefreshing.value = true
            _state.value = fetchPage(currentPage).fold(
                onSuccess = { UiState.Success(it) },
                onFailure = { UiState.Error(it.toUserMessage()) }
            )
            _isRefreshing.value = false
        }
    }

    fun loadMore() {
        val current = (_state.value as? UiState.Success)?.data ?: return
        if (_isLoadingMore.value) return
        if (current.items.size >= current.total) return

        viewModelScope.launch {
            _isLoadingMore.value = true
            fetchPage(currentPage + 1).onSuccess { next ->
                currentPage += 1
                _state.value = UiState.Success(
                    next.copy(items = current.items + next.items)
                )
            }
            _isLoadingMore.value = false
        }
    }

    private suspend fun fetchPage(page: Int): Result<PaginatedTransactions> {
        val f = _filters.value
        return repo.getTransactions(
            page = page,
            search = _search.value.takeIf { it.isNotBlank() },
            accountId = f.accountId,
            fromDate = f.fromDate,
            toDate = f.toDate,
            categories = f.categories.toList(),
        )
    }

    fun saveCategory(id: String, value: String) {
        val trimmed = value.trim()
        if (trimmed.isEmpty()) return
        viewModelScope.launch {
            repo.updateCategory(id, trimmed).onSuccess { updated ->
                patchItem(id) {
                    it.copy(
                        category = updated.category,
                        user_category = updated.user_category,
                        needs_review = updated.needs_review,
                        txn_type = updated.txn_type,
                    )
                }
            }
        }
    }

    fun saveNotes(id: String, value: String?) {
        viewModelScope.launch {
            repo.updateNotes(id, value).onSuccess { updated ->
                patchItem(id) { it.copy(notes = updated.notes) }
            }
        }
    }

    private inline fun patchItem(id: String, transform: (ApiTransaction) -> ApiTransaction) {
        val current = (_state.value as? UiState.Success)?.data ?: return
        _state.value = UiState.Success(
            current.copy(items = current.items.map { if (it.id == id) transform(it) else it })
        )
    }
}

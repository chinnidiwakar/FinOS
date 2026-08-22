package ai.arunsharma.finance.shared.ui.screens.viewmodels

import ai.arunsharma.finance.shared.api.models.IngestEvent
import ai.arunsharma.finance.shared.api.repos.ActivityRepo
import ai.arunsharma.finance.shared.api.toUserMessage
import ai.arunsharma.finance.shared.common.UiState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

private const val PAGE_SIZE = 100

class SmsActivityViewModel(private val repo: ActivityRepo) : ViewModel() {
    private val _state = MutableStateFlow<UiState<List<IngestEvent>>>(UiState.Loading)
    val state: StateFlow<UiState<List<IngestEvent>>> = _state.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    private val _isLoadingMore = MutableStateFlow(false)
    val isLoadingMore: StateFlow<Boolean> = _isLoadingMore.asStateFlow()

    // No total count from this endpoint — a short page is the end-of-data signal.
    private var hasMore = true

    init { load() }

    fun refresh() { load() }

    fun onRefresh() {
        if (_isRefreshing.value) return
        viewModelScope.launch {
            _isRefreshing.value = true
            hasMore = true
            repo.listSms(limit = PAGE_SIZE, offset = 0).fold(
                onSuccess = {
                    hasMore = it.size >= PAGE_SIZE
                    _state.value = UiState.Success(it)
                },
                onFailure = { _state.value = UiState.Error(it.toUserMessage()) },
            )
            _isRefreshing.value = false
        }
    }

    fun loadMore() {
        val current = (_state.value as? UiState.Success)?.data ?: return
        if (_isLoadingMore.value || !hasMore) return

        viewModelScope.launch {
            _isLoadingMore.value = true
            repo.listSms(limit = PAGE_SIZE, offset = current.size).onSuccess { next ->
                hasMore = next.size >= PAGE_SIZE
                _state.value = UiState.Success(current + next)
            }
            _isLoadingMore.value = false
        }
    }

    private fun load() {
        viewModelScope.launch {
            _state.value = UiState.Loading
            hasMore = true
            repo.listSms(limit = PAGE_SIZE, offset = 0).fold(
                onSuccess = {
                    hasMore = it.size >= PAGE_SIZE
                    _state.value = UiState.Success(it)
                },
                onFailure = { _state.value = UiState.Error(it.toUserMessage()) },
            )
        }
    }
}

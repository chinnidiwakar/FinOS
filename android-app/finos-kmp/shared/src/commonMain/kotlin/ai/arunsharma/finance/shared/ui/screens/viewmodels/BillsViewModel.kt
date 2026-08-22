package ai.arunsharma.finance.shared.ui.screens.viewmodels

import ai.arunsharma.finance.shared.api.models.BillRead
import ai.arunsharma.finance.shared.api.repos.BillsRepo
import ai.arunsharma.finance.shared.api.toUserMessage
import ai.arunsharma.finance.shared.common.UiState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class BillsViewModel(private val repo: BillsRepo) : ViewModel() {

    private val _state = MutableStateFlow<UiState<List<BillRead>>>(UiState.Loading)
    val state: StateFlow<UiState<List<BillRead>>> = _state.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    init { refresh() }

    fun refresh() {
        viewModelScope.launch {
            _state.value = UiState.Loading
            _state.value = repo.getBills().fold(
                onSuccess = { UiState.Success(it) },
                onFailure = { UiState.Error(it.toUserMessage()) }
            )
        }
    }

    fun onRefresh() {
        if (_isRefreshing.value) return
        viewModelScope.launch {
            _isRefreshing.value = true
            _state.value = repo.getBills().fold(
                onSuccess = { UiState.Success(it) },
                onFailure = { UiState.Error(it.toUserMessage()) }
            )
            _isRefreshing.value = false
        }
    }
}

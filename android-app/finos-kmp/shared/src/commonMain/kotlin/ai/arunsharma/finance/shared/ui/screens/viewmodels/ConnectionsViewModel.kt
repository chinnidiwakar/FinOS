package ai.arunsharma.finance.shared.ui.screens.viewmodels

import ai.arunsharma.finance.shared.api.models.ConnectionsResponse
import ai.arunsharma.finance.shared.api.repos.ConnectionsRepo
import ai.arunsharma.finance.shared.api.repos.MFCentralRepo
import ai.arunsharma.finance.shared.api.repos.MFCentralStatus
import ai.arunsharma.finance.shared.api.toUserMessage
import ai.arunsharma.finance.shared.common.UiState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class ConnectionsViewModel(
    private val repo: ConnectionsRepo,
    private val mfCentralRepo: MFCentralRepo,
) : ViewModel() {

    private val _state = MutableStateFlow<UiState<ConnectionsResponse>>(UiState.Loading)
    val state: StateFlow<UiState<ConnectionsResponse>> = _state.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    // Separate from `state` on purpose — a slow/failed MFCentral status call
    // shouldn't block or error out the rest of the Connections screen. Null
    // means "not loaded yet", not "not connected".
    private val _mfCentralStatus = MutableStateFlow<MFCentralStatus?>(null)
    val mfCentralStatus: StateFlow<MFCentralStatus?> = _mfCentralStatus.asStateFlow()

    init { refresh() }

    private fun loadMFCentralStatus() {
        viewModelScope.launch {
            mfCentralRepo.getStatus().onSuccess { _mfCentralStatus.value = it }
        }
    }

    fun refresh() {
        viewModelScope.launch {
            _state.value = UiState.Loading
            _state.value = repo.list().fold(
                onSuccess = { UiState.Success(it) },
                onFailure = { UiState.Error(it.toUserMessage()) }
            )
        }
        loadMFCentralStatus()
    }

    fun onRefresh() {
        if (_isRefreshing.value) return
        viewModelScope.launch {
            _isRefreshing.value = true
            _state.value = repo.list().fold(
                onSuccess = { UiState.Success(it) },
                onFailure = { UiState.Error(it.toUserMessage()) }
            )
            _isRefreshing.value = false
        }
        loadMFCentralStatus()
    }
}

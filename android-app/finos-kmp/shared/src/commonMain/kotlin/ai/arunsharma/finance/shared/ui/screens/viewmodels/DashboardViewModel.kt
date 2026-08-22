package ai.arunsharma.finance.shared.ui.screens.viewmodels

import ai.arunsharma.finance.shared.api.models.DashboardSummary
import ai.arunsharma.finance.shared.api.repos.ConnectionsRepo
import ai.arunsharma.finance.shared.api.repos.DashboardRepo
import ai.arunsharma.finance.shared.api.repos.MFCentralRepo
import ai.arunsharma.finance.shared.api.toUserMessage
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.platform.checkSmsHealth
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class DashboardViewModel(
    private val repo: DashboardRepo,
    private val connectionsRepo: ConnectionsRepo,
    private val mfCentralRepo: MFCentralRepo,
) : ViewModel() {

    private val _state = MutableStateFlow<UiState<DashboardSummary>>(UiState.Loading)
    val state: StateFlow<UiState<DashboardSummary>> = _state.asStateFlow()

    private val _isRefreshing = MutableStateFlow(false)
    val isRefreshing: StateFlow<Boolean> = _isRefreshing.asStateFlow()

    // Separate from `state` on purpose — connection health is a secondary
    // signal and a slow/failed check here shouldn't block or error out the
    // rest of the dashboard.
    private val _connectionIssues = MutableStateFlow<List<String>>(emptyList())
    val connectionIssues: StateFlow<List<String>> = _connectionIssues.asStateFlow()

    // Local device checks only (permission, battery exemption, cached token) — no
    // network call needed, so this can't fail/block like connectionIssues can.
    private val _smsIssues = MutableStateFlow<List<String>>(emptyList())
    val smsIssues: StateFlow<List<String>> = _smsIssues.asStateFlow()

    init {
        refresh()
        loadConnectionIssues()
        _smsIssues.value = checkSmsHealth()
    }

    private fun loadConnectionIssues() {
        viewModelScope.launch {
            val issues = mutableListOf<String>()

            connectionsRepo.list().onSuccess { res ->
                for (provider in res.providers) {
                    if (provider.connections.any { it.status == "error" }) {
                        issues += "${provider.display_name} needs to be reconnected"
                    }
                }
            }

            mfCentralRepo.getStatus().onSuccess { status ->
                if (status.configured && !status.token_connected) {
                    issues += "MFCentral session expired — reconnect to resume syncing"
                }
            }

            _connectionIssues.value = issues
        }
    }

    fun refresh() {
        viewModelScope.launch {
            _state.value = UiState.Loading
            _state.value = repo.getSummary().fold(
                onSuccess = { UiState.Success(it) },
                onFailure = { UiState.Error(it.toUserMessage()) }
            )
        }
        loadConnectionIssues()
        _smsIssues.value = checkSmsHealth()
    }

    fun onRefresh() {
        if (_isRefreshing.value) return
        viewModelScope.launch {
            _isRefreshing.value = true
            _state.value = repo.getSummary().fold(
                onSuccess = { UiState.Success(it) },
                onFailure = { UiState.Error(it.toUserMessage()) }
            )
            _isRefreshing.value = false
        }
        loadConnectionIssues()
        _smsIssues.value = checkSmsHealth()
    }
}

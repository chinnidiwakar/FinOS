package ai.arunsharma.finance.shared.ui.screens.viewmodels

import ai.arunsharma.finance.shared.api.models.ConnectionsResponse
import ai.arunsharma.finance.shared.api.repos.ConnectionsRepo
import ai.arunsharma.finance.shared.api.repos.MFCentralRepo
import ai.arunsharma.finance.shared.api.repos.MFCentralStatus
import ai.arunsharma.finance.shared.api.repos.ZerodhaRepo
import ai.arunsharma.finance.shared.api.repos.ZerodhaStatus
import ai.arunsharma.finance.shared.api.toUserMessage
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.platform.openZerodhaConnect
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class ConnectionsViewModel(
    private val repo: ConnectionsRepo,
    private val mfCentralRepo: MFCentralRepo,
    private val zerodhaRepo: ZerodhaRepo,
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

    private val _zerodhaStatus = MutableStateFlow<ZerodhaStatus?>(null)
    val zerodhaStatus: StateFlow<ZerodhaStatus?> = _zerodhaStatus.asStateFlow()

    private val _zerodhaMessage = MutableStateFlow<String?>(null)
    val zerodhaMessage: StateFlow<String?> = _zerodhaMessage.asStateFlow()

    private val _zerodhaBusy = MutableStateFlow(false)
    val zerodhaBusy: StateFlow<Boolean> = _zerodhaBusy.asStateFlow()

    init { refresh() }

    private fun loadMFCentralStatus() {
        viewModelScope.launch {
            mfCentralRepo.getStatus().onSuccess { _mfCentralStatus.value = it }
        }
    }

    private fun loadZerodhaStatus() {
        viewModelScope.launch {
            zerodhaRepo.getStatus().onSuccess { _zerodhaStatus.value = it }
        }
    }

    fun saveZerodhaCredentials(apiKey: String, apiSecret: String) {
        if (apiKey.isBlank() || apiSecret.isBlank()) return
        viewModelScope.launch {
            _zerodhaBusy.value = true
            _zerodhaMessage.value = null
            zerodhaRepo.saveCredentials(apiKey, apiSecret).fold(
                onSuccess = {
                    _zerodhaStatus.value = it
                    _zerodhaMessage.value = "API credentials saved. Tap Connect with Kite to log in."
                },
                onFailure = { _zerodhaMessage.value = it.toUserMessage() }
            )
            _zerodhaBusy.value = false
        }
    }

    fun connectZerodha() {
        viewModelScope.launch {
            _zerodhaBusy.value = true
            _zerodhaMessage.value = null
            zerodhaRepo.getLoginUrl().fold(
                onSuccess = { url -> openZerodhaConnect(url) },
                onFailure = { _zerodhaMessage.value = it.toUserMessage() }
            )
            _zerodhaBusy.value = false
        }
    }

    fun syncZerodha() {
        viewModelScope.launch {
            _zerodhaBusy.value = true
            _zerodhaMessage.value = null
            zerodhaRepo.sync().fold(
                onSuccess = { res ->
                    _zerodhaMessage.value = "Synced ${res.stocks_count} stocks/ETFs and ${res.mf_count} mutual funds"
                    loadZerodhaStatus()
                },
                onFailure = { err ->
                    _zerodhaMessage.value = err.toUserMessage()
                    loadZerodhaStatus()
                }
            )
            _zerodhaBusy.value = false
        }
    }

    fun disconnectZerodha() {
        viewModelScope.launch {
            _zerodhaBusy.value = true
            zerodhaRepo.disconnect().onSuccess {
                _zerodhaStatus.value = ZerodhaStatus(configured = false)
                _zerodhaMessage.value = null
            }
            _zerodhaBusy.value = false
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
        loadZerodhaStatus()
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
        loadZerodhaStatus()
    }
}

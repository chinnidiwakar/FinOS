package ai.arunsharma.finance.shared.ui.screens.viewmodels

import ai.arunsharma.finance.shared.api.models.PersonInfo
import ai.arunsharma.finance.shared.api.repos.SettingsRepo
import ai.arunsharma.finance.shared.api.toUserMessage
import ai.arunsharma.finance.shared.auth.TokenStore
import ai.arunsharma.finance.shared.common.UiState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

data class SettingsData(
    val person: PersonInfo,
    val smsToken: String,
    val serverUrl: String,
)

class SettingsViewModel(private val repo: SettingsRepo, private val tokenStore: TokenStore) : ViewModel() {

    private val _state = MutableStateFlow<UiState<SettingsData>>(UiState.Loading)
    val state: StateFlow<UiState<SettingsData>> = _state.asStateFlow()

    private val _serverUrl = MutableStateFlow(tokenStore.loadServerUrl())
    val serverUrl: StateFlow<String> = _serverUrl.asStateFlow()

    init { load() }

    fun load() {
        viewModelScope.launch {
            _state.value = UiState.Loading
            val person = repo.getMe().getOrElse {
                _state.value = UiState.Error(it.toUserMessage())
                return@launch
            }
            val token = repo.getSmsToken().getOrNull()?.token ?: ""
            if (token.isNotEmpty()) tokenStore.saveSmsToken(token)
            _state.value = UiState.Success(SettingsData(person, token, tokenStore.loadServerUrl()))
        }
    }

    fun updateServerUrl(url: String) {
        tokenStore.saveServerUrl(url)
        val normalized = tokenStore.loadServerUrl()
        _serverUrl.value = normalized
        val current = (_state.value as? UiState.Success)?.data
        if (current != null) {
            _state.value = UiState.Success(current.copy(serverUrl = normalized))
        }
    }
}

package ai.arunsharma.finance.shared.auth

import ai.arunsharma.finance.shared.api.repos.AuthRepo
import ai.arunsharma.finance.shared.api.toLoginErrorMessage
import ai.arunsharma.finance.shared.common.UiState
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class AuthViewModel(
    private val tokenStore: TokenStore,
    private val authRepo: AuthRepo,
    private val sessionEventBus: SessionEventBus,
) : ViewModel() {

    private val _isLoggedIn = MutableStateFlow(tokenStore.hasToken() && tokenStore.hasServerUrl())
    val isLoggedIn: StateFlow<Boolean> = _isLoggedIn.asStateFlow()

    private val _loginState = MutableStateFlow<UiState<Unit>?>(null)
    val loginState: StateFlow<UiState<Unit>?> = _loginState.asStateFlow()

    private val _serverUrl = MutableStateFlow(
        if (tokenStore.hasServerUrl()) tokenStore.loadServerUrl() else ""
    )
    val serverUrl: StateFlow<String> = _serverUrl.asStateFlow()

    init {
        viewModelScope.launch {
            sessionEventBus.unauthorized.collect {
                // Only a live session can go stale this way; ignore stray events
                // firing after the user already isn't logged in (e.g. race on logout).
                if (_isLoggedIn.value) {
                    tokenStore.clear()
                    _isLoggedIn.value = false
                    _loginState.value = UiState.Error("Your session has expired. Please log in again.")
                }
            }
        }
    }

    fun setServerUrl(url: String) {
        tokenStore.saveServerUrl(url)
        _serverUrl.value = if (tokenStore.hasServerUrl()) tokenStore.loadServerUrl() else ""
    }

    fun login(email: String, password: String, serverUrl: String? = null) {
        val effectiveUrl = (serverUrl ?: _serverUrl.value).trim()
        if (effectiveUrl.isEmpty()) {
            _loginState.value = UiState.Error("Please enter your Server URL (e.g. https://your-server or http://192.168.x.x:8000).")
            return
        }
        if (email.isBlank() || password.isBlank()) {
            _loginState.value = UiState.Error("Please enter your email and password.")
            return
        }
        setServerUrl(effectiveUrl)
        viewModelScope.launch {
            _loginState.value = UiState.Loading
            authRepo.login(email.trim(), password).fold(
                onSuccess = {
                    _loginState.value = UiState.Success(Unit)
                    _isLoggedIn.value = true
                },
                onFailure = {
                    _loginState.value = UiState.Error(it.toLoginErrorMessage())
                }
            )
        }
    }

    fun loginDemo() = login("demo@finos.app", "FinosDemo#2026")

    fun logout() {
        viewModelScope.launch {
            authRepo.logout()
            tokenStore.clear()
            _isLoggedIn.value = false
            _loginState.value = null
        }
    }
}

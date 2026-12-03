package ai.arunsharma.finance.shared.ui.auth

import ai.arunsharma.finance.shared.auth.AuthViewModel
import ai.arunsharma.finance.shared.common.UiState
import ai.arunsharma.finance.shared.ui.theme.NocturneColors
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.autofill.ContentType
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.platform.LocalAutofillManager
import androidx.compose.ui.semantics.contentType
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import org.koin.compose.viewmodel.koinViewModel

@Composable
fun LoginScreen(viewModel: AuthViewModel = koinViewModel()) {
    val loginState by viewModel.loginState.collectAsState()
    val savedServerUrl by viewModel.serverUrl.collectAsState()
    val isLoading = loginState is UiState.Loading
    val errorMessage = (loginState as? UiState.Error)?.message

    var serverUrl by remember(savedServerUrl) { mutableStateOf(savedServerUrl) }
    var showServerField by remember { mutableStateOf(false) }
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var passwordVisible by remember { mutableStateOf(false) }

    // Tells the platform Autofill framework (Google Password Manager on Android,
    // same mechanism Chrome uses) that the form was submitted, so it can offer to
    // save the credentials that were just entered.
    val autofillManager = LocalAutofillManager.current
    LaunchedEffect(loginState) {
        if (loginState is UiState.Success) {
            autofillManager?.commit()
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(
                Brush.radialGradient(
                    colors = listOf(NocturneColors.Accent900, NocturneColors.Bg),
                    radius = 900f,
                )
            )
            .imePadding(),
        contentAlignment = Alignment.Center,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 32.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            Text(
                "FinOS",
                style = MaterialTheme.typography.displayLarge,
                color = NocturneColors.Accent400,
            )
            Text(
                "The ledger that writes itself.",
                style = MaterialTheme.typography.bodyMedium,
                color = NocturneColors.TextMuted,
            )

            Spacer(Modifier.height(8.dp))

            val fieldColors = OutlinedTextFieldDefaults.colors(
                focusedBorderColor   = NocturneColors.Accent,
                unfocusedBorderColor = NocturneColors.Neutral800,
                focusedLabelColor    = NocturneColors.Accent,
                unfocusedLabelColor  = NocturneColors.TextMuted,
                cursorColor          = NocturneColors.Accent,
                focusedTextColor     = NocturneColors.Text,
                unfocusedTextColor   = NocturneColors.Text,
            )

            if (showServerField) {
                OutlinedTextField(
                    value = serverUrl,
                    onValueChange = { serverUrl = it },
                    label = { Text("Server URL") },
                    placeholder = { Text("https://finos.example.com") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
                    colors = fieldColors,
                    enabled = !isLoading,
                )
            }

            OutlinedTextField(
                value = email,
                onValueChange = { email = it },
                label = { Text("Email") },
                singleLine = true,
                modifier = Modifier
                    .fillMaxWidth()
                    .semantics { contentType = ContentType.Username },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email),
                colors = fieldColors,
                enabled = !isLoading,
            )

            OutlinedTextField(
                value = password,
                onValueChange = { password = it },
                label = { Text("Password") },
                singleLine = true,
                modifier = Modifier
                    .fillMaxWidth()
                    .semantics { contentType = ContentType.Password },
                visualTransformation = if (passwordVisible) VisualTransformation.None else PasswordVisualTransformation(),
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                trailingIcon = {
                    IconButton(onClick = { passwordVisible = !passwordVisible }) {
                        Icon(
                            imageVector = if (passwordVisible) Icons.Filled.VisibilityOff else Icons.Filled.Visibility,
                            contentDescription = if (passwordVisible) "Hide password" else "Show password",
                            tint = NocturneColors.TextMuted,
                        )
                    }
                },
                colors = fieldColors,
                enabled = !isLoading,
            )

            if (errorMessage != null) {
                Text(
                    text = errorMessage,
                    color = NocturneColors.Negative,
                    style = MaterialTheme.typography.bodySmall,
                    textAlign = TextAlign.Center,
                    modifier = Modifier.fillMaxWidth(),
                )
            }

            Button(
                onClick = { viewModel.login(email, password, serverUrl) },
                modifier = Modifier.fillMaxWidth().height(48.dp),
                enabled = !isLoading,
                colors = ButtonDefaults.buttonColors(
                    containerColor = NocturneColors.Accent,
                    contentColor   = MaterialTheme.colorScheme.onPrimary,
                ),
            ) {
                if (isLoading) {
                    CircularProgressIndicator(
                        color = MaterialTheme.colorScheme.onPrimary,
                        strokeWidth = 2.dp,
                        modifier = Modifier.height(20.dp),
                    )
                } else {
                    Text("Log in", style = MaterialTheme.typography.titleSmall)
                }
            }

            OutlinedButton(
                onClick = {
                    viewModel.setServerUrl(serverUrl)
                    viewModel.loginDemo()
                },
                modifier = Modifier.fillMaxWidth().height(48.dp),
                enabled = !isLoading,
                border = BorderStroke(1.dp, NocturneColors.Neutral800),
                colors = ButtonDefaults.outlinedButtonColors(contentColor = NocturneColors.Text),
            ) {
                Text("Log in as demo", style = MaterialTheme.typography.titleSmall)
            }

            TextButton(
                onClick = { showServerField = !showServerField },
                enabled = !isLoading,
            ) {
                Text(
                    text = if (showServerField) "Hide server URL" else "Server: ${serverUrl.removePrefix("https://").removePrefix("http://")} · Change",
                    style = MaterialTheme.typography.bodySmall,
                    color = NocturneColors.TextMuted,
                )
            }
        }
    }
}

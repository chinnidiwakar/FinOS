package ai.arunsharma.finance.shared.api

import io.ktor.client.plugins.ClientRequestException
import io.ktor.client.plugins.ServerResponseException
import io.ktor.http.HttpStatusCode
import kotlinx.io.IOException

/** Turns a caught exception from an API call into copy that's safe to show a user. */
fun Throwable.toUserMessage(): String = when {
    this is ClientRequestException && response.status == HttpStatusCode.Unauthorized ->
        "Your session has expired. Please log in again."
    this is ClientRequestException && response.status == HttpStatusCode.Forbidden ->
        "You don't have permission to do that."
    this is ClientRequestException && response.status == HttpStatusCode.NotFound ->
        "That couldn't be found."
    this is ClientRequestException ->
        "Something went wrong (${response.status.value}). Please try again."
    this is ServerResponseException ->
        "Something went wrong on our end. Please try again shortly."
    this is IOException -> {
        val detail = message?.takeIf { it.isNotBlank() }?.let { " ($it)" } ?: ""
        "Couldn't connect to server$detail. Check your Server URL and internet connection."
    }
    else -> "Something went wrong. Please try again."
}

/** Same as [toUserMessage] but tailored for the login form, where a 401 means bad credentials. */
fun Throwable.toLoginErrorMessage(): String = when {
    this is ClientRequestException && response.status == HttpStatusCode.Unauthorized ->
        "Incorrect email or password."
    else -> toUserMessage()
}

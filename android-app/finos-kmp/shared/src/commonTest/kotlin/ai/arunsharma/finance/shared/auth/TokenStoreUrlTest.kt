package ai.arunsharma.finance.shared.auth

import kotlin.test.Test
import kotlin.test.assertEquals

class TokenStoreUrlTest {
    @Test
    fun normalizeServerUrlHandlesBlankTrailingSlashAndMissingScheme() {
        assertEquals(TokenStore.DEFAULT_SERVER_URL, TokenStore.normalizeServerUrl(""))
        assertEquals(TokenStore.DEFAULT_SERVER_URL, TokenStore.normalizeServerUrl("   "))
        assertEquals("https://finos.example.com", TokenStore.normalizeServerUrl("https://finos.example.com/"))
        assertEquals("https://finos.example.com", TokenStore.normalizeServerUrl("  finos.example.com/// "))
        assertEquals("http://192.168.1.10:8000", TokenStore.normalizeServerUrl("http://192.168.1.10:8000/"))
    }
}

package top.youzix.bang.data

import kotlinx.serialization.decodeFromString
import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class CloudContractTest {
    private val json = Json { ignoreUnknownKeys = true }

    @Test
    fun loginResponse_decodesHttpsAvatarAndUnknownFields() {
        val result = json.decodeFromString<LoginResponse>(
            """{"token":"abc","account":{"qq":"10001","status":"active","avatar":"https://q.qlogo.cn/a.jpg"},"future":true}""",
        )
        assertEquals("abc", result.token)
        assertEquals("10001", result.account.qq)
        assertTrue(result.account.avatar.startsWith("https://"))
    }

    @Test
    fun profileResponse_decodesDevicesPrefsAndPendingMessage() {
        val result = json.decodeFromString<ProfileResponse>(
            """
            {
              "account":{"qq":"10001","status":"pending"},
              "prefs":{"theme":"Dark","dynamic_color":"true"},
              "devices":[{"name":"平板","current":true,"last_seen":123}],
              "status_error":"等待审核",
              "future":"ignored"
            }
            """,
        )
        assertEquals("Dark", result.prefs["theme"].toString().trim('"'))
        assertEquals(1, result.devices.size)
        assertTrue(result.devices[0].current)
        assertEquals("等待审核", result.statusError)
    }
}

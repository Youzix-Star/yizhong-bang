package top.youzix.bang.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject

@Serializable
data class CloudAccount(
    val qq: String = "",
    val role: String = "user",
    val status: String = "pending",
    val scope: String = "all",
    @SerialName("student_no") val studentNo: String = "",
    val note: String = "",
    val avatar: String = "",
)

@Serializable
data class CloudDevice(
    val name: String = "",
    @SerialName("created_at") val createdAt: Long = 0,
    @SerialName("last_seen") val lastSeen: Long = 0,
    val current: Boolean = false,
)

@Serializable
data class LoginRequest(
    val qq: String,
    val device: String,
    val name: String,
)

@Serializable
data class LoginResponse(
    val token: String,
    val account: CloudAccount,
)

@Serializable
data class ProfileRequest(
    val prefs: Map<String, String>,
)

@Serializable
data class ProfileResponse(
    val account: CloudAccount,
    val prefs: JsonObject = JsonObject(emptyMap()),
    val devices: List<CloudDevice> = emptyList(),
    @SerialName("status_error") val statusError: String? = null,
)

@Serializable
data class CloudError(
    val error: String = "",
    val message: String = "",
)

package top.youzix.bang.data

import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import top.youzix.bang.BuildConfig

class CloudException(message: String, val httpCode: Int = 0) : IOException(message)

/** 只保存设备通行证；学校上游密钥和管理员口令都不进入 App。 */
class CloudClient(
    val baseUrl: String = BuildConfig.CLOUD_BASE_URL,
) {
    private val root = baseUrl.trimEnd('/')
    private val json = Json { ignoreUnknownKeys = true }
    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .build()

    suspend fun login(qq: String, device: String, name: String): LoginResponse =
        withContext(Dispatchers.IO) {
            val body = json.encodeToString(LoginRequest(qq, device, name))
                .toRequestBody(JSON_TYPE)
            val request = Request.Builder().url("$root/api/auth/login").post(body).build()
            send(request) { json.decodeFromString<LoginResponse>(it) }
        }

    suspend fun profile(token: String): ProfileResponse = withContext(Dispatchers.IO) {
        val request = Request.Builder()
            .url("$root/api/account/profile")
            .header("X-Yz-Token", token)
            .get()
            .build()
        send(request) { json.decodeFromString<ProfileResponse>(it) }
        }

    suspend fun saveProfile(token: String, prefs: Map<String, String>) =
        withContext(Dispatchers.IO) {
            val body = json.encodeToString(ProfileRequest(prefs)).toRequestBody(JSON_TYPE)
            val request = Request.Builder()
                .url("$root/api/account/profile")
                .header("X-Yz-Token", token)
                .post(body)
                .build()
            send(request) { }
        }

    suspend fun logout(token: String) = withContext(Dispatchers.IO) {
        val request = Request.Builder()
            .url("$root/api/auth/logout")
            .header("X-Yz-Token", token)
            .post(ByteArray(0).toRequestBody(null))
            .build()
        send(request) { }
    }

    fun schoolClient(token: String): SchoolClient = SchoolClient(
        baseUrl = root,
        authToken = token,
    )

    fun scoreEntryUrl(): String = "$root/SSQ/Default.aspx?SysCode=0401"

    fun answerEntryUrl(): String = "$root/TPTQ/Default.aspx?UserID=0"

    private fun <T> send(request: Request, decode: (String) -> T): T {
        client.newCall(request).execute().use { response ->
            val text = response.body?.string().orEmpty()
            if (!response.isSuccessful) {
                val error = runCatching { json.decodeFromString<CloudError>(text) }.getOrNull()
                val message = error?.message?.takeIf { it.isNotBlank() }
                    ?: "服务器返回 ${response.code}，请稍后重试"
                throw CloudException(message, response.code)
            }
            if (text.length > MAX_RESPONSE_CHARS) throw CloudException("服务器响应异常")
            return decode(text)
        }
    }

    companion object {
        private val JSON_TYPE = "application/json; charset=utf-8".toMediaType()
        private const val MAX_RESPONSE_CHARS = 1_000_000

        fun avatarUrl(qq: String): String =
            "https://q.qlogo.cn/headimg_dl?dst_uin=$qq&spec=640&img_type=jpg"
    }
}

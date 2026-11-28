package top.youzix.bang.data

import android.content.Context
import android.os.Build
import java.util.UUID

/** 私有存储中的设备身份。清掉登录不会换设备码，应用不允许系统备份。 */
class AccountStore(context: Context) {
    private val prefs = context.getSharedPreferences("yz_account", Context.MODE_PRIVATE)

    val deviceId: String = prefs.getString("device_id", null)
        ?: UUID.randomUUID().toString().also {
            prefs.edit().putString("device_id", it).apply()
        }

    val deviceName: String = listOf(Build.MANUFACTURER, Build.MODEL)
        .map { it.trim() }
        .filter { it.isNotEmpty() }
        .distinct()
        .joinToString(" ")
        .take(40)
        .ifBlank { "Android 设备" }

    val token: String?
        get() = prefs.getString("token", null)?.takeIf { it.isNotBlank() }

    val savedQq: String
        get() = prefs.getString("qq", "").orEmpty()

    fun saveSession(token: String, qq: String) {
        prefs.edit().putString("token", token).putString("qq", qq).apply()
    }

    fun clearSession() {
        prefs.edit().remove("token").apply()
    }
}

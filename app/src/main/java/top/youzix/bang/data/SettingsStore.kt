package top.youzix.bang.data

import android.content.Context
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

enum class AppTheme { System, Light, Dark }

data class AppSettings(
    val theme: AppTheme = AppTheme.System,
    val dynamicColor: Boolean = false,
    val amoled: Boolean = false,
)

class SettingsStore(context: Context) {

    private val prefs = context.getSharedPreferences("yz_settings", Context.MODE_PRIVATE)
    private val _state = MutableStateFlow(read())
    val state: StateFlow<AppSettings> = _state.asStateFlow()

    fun setTheme(theme: AppTheme) = update { it.copy(theme = theme) }
    fun setDynamicColor(enabled: Boolean) = update { it.copy(dynamicColor = enabled) }
    fun setAmoled(enabled: Boolean) = update { it.copy(amoled = enabled) }

    /** 答题卡模板按「年级|考试」分开存，格式 "base|paper"。 */
    fun answerTemplate(key: String): Pair<String, String>? =
        prefs.getString("answer_template_$key", null)
            ?.split('|')
            ?.takeIf { it.size == 2 && it[0].length == 18 && it[1].length == 4 }
            ?.let { it[0] to it[1] }

    fun setAnswerTemplate(key: String, base: String, paper: String) {
        prefs.edit().putString("answer_template_$key", "$base|$paper").apply()
    }

    var schoolLink: String
        get() = prefs.getString("school_link", "").orEmpty()
        set(value) {
            prefs.edit().putString("school_link", value).apply()
        }

    fun exportPrefs(): Map<String, String> = _state.value.let {
        mapOf(
            "theme" to it.theme.name,
            "dynamic_color" to it.dynamicColor.toString(),
            "amoled" to it.amoled.toString(),
        )
    }

    fun applyRemote(theme: AppTheme?, dynamicColor: Boolean?, amoled: Boolean?) {
        update {
            it.copy(
                theme = theme ?: it.theme,
                dynamicColor = dynamicColor ?: it.dynamicColor,
                amoled = amoled ?: it.amoled,
            )
        }
    }

    private fun update(block: (AppSettings) -> AppSettings) {
        val next = block(_state.value)
        _state.value = next
        prefs.edit()
            .putString("theme", next.theme.name)
            .putBoolean("dynamic_color", next.dynamicColor)
            .putBoolean("amoled", next.amoled)
            .apply()
    }

    private fun read(): AppSettings = AppSettings(
        theme = runCatching {
            AppTheme.valueOf(prefs.getString("theme", AppTheme.System.name) ?: AppTheme.System.name)
        }.getOrDefault(AppTheme.System),
        dynamicColor = prefs.getBoolean("dynamic_color", false),
        amoled = prefs.getBoolean("amoled", false),
    )
}

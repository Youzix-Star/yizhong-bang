package top.youzix.bang

import android.content.Context
import android.os.Build
import android.util.Log
import java.io.File
import java.util.Date

/**
 * 未捕获异常落盘：下次启动时由 [CrashActivity] 展示，方便复制日志。
 * 只记录，不吞异常，进程仍按系统默认退出。
 */
object CrashHandler {
    private const val FILE_NAME = "last_crash.txt"

    fun install(context: Context) {
        val app = context.applicationContext
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, error ->
            runCatching {
                val log = buildString {
                    appendLine("time: ${Date()}")
                    appendLine("version: ${BuildConfig.VERSION_NAME}")
                    appendLine("device: ${Build.MANUFACTURER} ${Build.MODEL} · Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})")
                    appendLine("thread: ${thread.name}")
                    appendLine()
                    append(Log.getStackTraceString(error))
                }
                File(app.filesDir, FILE_NAME).writeText(log)
            }
            previous?.uncaughtException(thread, error)
        }
    }

    fun pendingLog(context: Context): String? = runCatching {
        val file = File(context.filesDir, FILE_NAME)
        if (file.exists() && file.length() > 0) file.readText() else null
    }.getOrNull()

    fun clear(context: Context) {
        runCatching { File(context.filesDir, FILE_NAME).delete() }
    }
}

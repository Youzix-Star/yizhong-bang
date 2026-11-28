package top.youzix.bang.data

import android.content.Context
import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/**
 * 长效磁盘缓存：成绩元信息、成绩单和头像都落盘，冷启动直接出内容。
 * 文件放在私有目录，清数据或卸载时一起清掉。
 */
class ResultCache(context: Context) {

    private val dir = File(context.filesDir, "yz_cache").apply { mkdirs() }
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }

    fun readMeta(): Meta? = runCatching {
        val file = File(dir, "meta.json")
        if (!file.exists()) return null
        json.decodeFromString<Meta>(file.readText())
    }.getOrNull()

    fun writeMeta(meta: Meta) = runCatching {
        File(dir, "meta.json").writeText(json.encodeToString(meta))
    }

    fun readSheet(key: String): Sheet? = runCatching {
        val file = sheetFile(key)
        if (!file.exists()) return null
        json.decodeFromString<Sheet>(file.readText())
    }.getOrNull()

    fun writeSheet(key: String, sheet: Sheet) = runCatching {
        sheetFile(key).writeText(json.encodeToString(sheet))
    }

    fun readAvatar(qq: String): ByteArray? = runCatching {
        val file = avatarFile(qq)
        if (!file.exists()) return null
        if (System.currentTimeMillis() - file.lastModified() > AVATAR_TTL_MS) return null
        file.readBytes()
    }.getOrNull()

    fun writeAvatar(qq: String, bytes: ByteArray) = runCatching {
        avatarFile(qq).writeBytes(bytes)
    }

    private fun sheetFile(key: String) =
        File(dir, "sheet_" + sha1(key).take(20) + ".json")

    private fun avatarFile(qq: String) = File(dir, "avatar_" + qq.filter(Char::isDigit) + ".img")

    private fun sha1(text: String): String {
        val digest = MessageDigest.getInstance("SHA-1").digest(text.toByteArray())
        return digest.joinToString("") { "%02x".format(it) }
    }

    private companion object {
        const val AVATAR_TTL_MS = 7L * 24 * 60 * 60 * 1000
    }
}

package top.youzix.bang.ui

import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.sp
import top.youzix.bang.data.ResultCache
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import top.yukonga.miuix.kmp.basic.Text
import top.yukonga.miuix.kmp.theme.MiuixTheme

@Composable
fun QqAvatar(url: String?, size: Dp, contentDescription: String? = null) {
    val context = LocalContext.current
    val cache = remember(context) { ResultCache(context) }
    val qq = remember(url) { url?.substringAfter("dst_uin=")?.substringBefore("&").orEmpty() }
    val imageState = produceState<ImageBitmap?>(initialValue = null, url) {
        value = null
        if (!url.isNullOrBlank()) {
            value = withContext(Dispatchers.IO) {
                runCatching {
                    if (qq.isNotBlank()) {
                        cache.readAvatar(qq)?.let { bytes ->
                            return@runCatching BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                        }
                    }
                    AvatarClient.newCall(Request.Builder().url(url).get().build()).execute().use { response ->
                        if (!response.isSuccessful) return@use null
                        val bytes = response.body?.bytes() ?: return@use null
                        if (bytes.size > MAX_AVATAR_BYTES) return@use null
                        if (qq.isNotBlank()) cache.writeAvatar(qq, bytes)
                        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
                    }
                }.getOrNull()
            }
        }
    }
    val image = imageState.value
    val colors = MiuixTheme.colorScheme
    Box(
        modifier = Modifier.size(size).clip(CircleShape).background(colors.surfaceContainerHigh),
        contentAlignment = Alignment.Center,
    ) {
        if (image != null) {
            Image(
                bitmap = image,
                contentDescription = contentDescription,
                modifier = Modifier.size(size),
                contentScale = ContentScale.Crop,
            )
        } else {
            Text("QQ", fontSize = (size.value * 0.28f).sp, color = colors.onSurfaceVariantSummary)
        }
    }
}

private val AvatarClient = OkHttpClient.Builder()
    .connectTimeout(8, TimeUnit.SECONDS)
    .readTimeout(12, TimeUnit.SECONDS)
    .build()

private const val MAX_AVATAR_BYTES = 4 * 1024 * 1024

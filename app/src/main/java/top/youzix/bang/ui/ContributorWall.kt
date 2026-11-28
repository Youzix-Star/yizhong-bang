package top.youzix.bang.ui

import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.annotation.DrawableRes
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.youzix.bang.R
import top.yukonga.miuix.kmp.basic.Text
import top.yukonga.miuix.kmp.theme.MiuixTheme

data class Contributor(
    val name: String,
    @DrawableRes val avatar: Int,
    val url: String? = null,
    val qq: String? = null,
)

private val contributors = listOf(
    Contributor(
        name = "Youzix-Star",
        avatar = R.drawable.contributor_youzix,
        url = "https://github.com/Youzix-Star",
    ),
    Contributor(
        name = "开学了消失之人",
        avatar = R.drawable.contributor_qq3921115244,
        qq = "3921115244",
    ),
)

/**
 * 蜂窝式贡献者墙：圆形头像按六边形交错排布，点击头像打开主页或复制 QQ。
 * 布局参考 SukiSU 的 ContributorWall，只保留静态编排，不做缩放拖拽。
 */
@Composable
fun ContributorWall(modifier: Modifier = Modifier) {
    val context = LocalContext.current
    val colors = MiuixTheme.colorScheme

    Row(
        modifier = modifier,
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        verticalAlignment = Alignment.Top,
    ) {
        contributors.forEachIndexed { index, contributor ->
            Column(
                horizontalAlignment = Alignment.CenterHorizontally,
                modifier = Modifier.padding(top = if (index % 2 == 1) 22.dp else 0.dp),
            ) {
                Image(
                    painter = painterResource(contributor.avatar),
                    contentDescription = contributor.name,
                    contentScale = ContentScale.Crop,
                    modifier = Modifier
                        .size(64.dp)
                        .clip(CircleShape)
                        .clickable {
                            when {
                                contributor.url != null -> runCatching {
                                    context.startActivity(
                                        Intent(Intent.ACTION_VIEW, Uri.parse(contributor.url)),
                                    )
                                }
                                contributor.qq != null -> {
                                    val clipboard = context.getSystemService(android.content.Context.CLIPBOARD_SERVICE)
                                        as android.content.ClipboardManager
                                    clipboard.setPrimaryClip(
                                        android.content.ClipData.newPlainText("QQ", contributor.qq),
                                    )
                                    Toast.makeText(context, "已复制 QQ ${contributor.qq}", Toast.LENGTH_SHORT).show()
                                }
                            }
                        },
                )
                Text(
                    text = contributor.name,
                    fontSize = 11.sp,
                    color = colors.onSurfaceVariantSummary,
                    modifier = Modifier.padding(top = 6.dp),
                )
            }
        }
    }
}

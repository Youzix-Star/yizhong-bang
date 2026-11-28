package top.youzix.bang.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.youzix.bang.MainViewModel
import top.youzix.bang.UiState
import top.youzix.bang.data.CloudClient
import top.yukonga.miuix.kmp.basic.Button
import top.yukonga.miuix.kmp.basic.Card
import top.yukonga.miuix.kmp.basic.Icon
import top.yukonga.miuix.kmp.basic.IconButton
import top.yukonga.miuix.kmp.basic.InfiniteProgressIndicator
import top.yukonga.miuix.kmp.basic.Text
import top.yukonga.miuix.kmp.basic.TextButton
import top.yukonga.miuix.kmp.icon.MiuixIcons
import top.yukonga.miuix.kmp.icon.extended.Clear
import top.yukonga.miuix.kmp.icon.extended.Link
import top.yukonga.miuix.kmp.theme.MiuixTheme

/**
 * 一个入口：QQ 号或成绩分析链接都能直接粘进来，由输入内容自动判断走哪条路。
 * 不再让用户在「绑定并进入」和「通过链接进入」之间二选一。
 */
@Composable
fun GateScreen(state: UiState, viewModel: MainViewModel) {
    var input by remember { mutableStateOf("") }
    val colors = MiuixTheme.colorScheme
    val text = input.trim()
    val looksQq = text.matches(Regex("\\d{5,12}"))
    val looksLink = text.startsWith("http://") || text.startsWith("https://")
    val pendingHere = state.account?.status == "pending" && state.account?.qq == text
    val avatar = state.account?.avatar?.takeIf { state.account?.qq == text && it.isNotBlank() }
        ?: CloudClient.avatarUrl(text).takeIf { looksQq }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .systemBarsPadding()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 24.dp),
        contentAlignment = Alignment.TopCenter,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .widthIn(max = 480.dp)
                .padding(top = 24.dp),
        ) {
            Card(insideMargin = PaddingValues(18.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    AppIconMark(54.dp)
                    Column(modifier = Modifier.padding(start = 14.dp)) {
                        Text("一中帮", fontSize = 27.sp, fontWeight = FontWeight.ExtraBold, color = colors.onSurface)
                        Text(
                            text = "邦邦咔邦",
                            fontSize = 12.sp,
                            color = colors.onSurfaceVariantSummary,
                            modifier = Modifier.padding(top = 2.dp),
                        )
                    }
                }

                Text(
                    text = "用 QQ 号绑定，或者直接粘贴成绩分析链接。",
                    fontSize = 13.sp,
                    lineHeight = 20.sp,
                    color = colors.onSurfaceVariantSummary,
                    modifier = Modifier.padding(top = 18.dp),
                )

                Spacer(Modifier.height(14.dp))
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(15.dp))
                        .background(colors.surfaceContainerHigh)
                        .padding(horizontal = 12.dp, vertical = 12.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (looksQq) {
                        QqAvatar(avatar, 34.dp, "QQ 头像")
                    } else {
                        Box(
                            modifier = Modifier
                                .size(34.dp)
                                .clip(RoundedCornerShape(10.dp))
                                .background(colors.surface),
                            contentAlignment = Alignment.Center,
                        ) {
                            Icon(
                                imageVector = MiuixIcons.Link,
                                contentDescription = null,
                                modifier = Modifier.size(17.dp),
                                tint = colors.onSurfaceVariantSummary,
                            )
                        }
                    }
                    Box(
                        modifier = Modifier
                            .weight(1f)
                            .padding(start = 12.dp),
                        contentAlignment = Alignment.CenterStart,
                    ) {
                        if (input.isEmpty()) {
                            Text("QQ 号 / 成绩分析链接", fontSize = 13.sp, color = colors.onSurfaceVariantSummary)
                        }
                        BasicTextField(
                            value = input,
                            onValueChange = { input = it },
                            singleLine = true,
                            textStyle = TextStyle(fontSize = 14.5.sp, color = colors.onSurface),
                            cursorBrush = SolidColor(colors.primary),
                            keyboardOptions = KeyboardOptions(
                                keyboardType = if (looksLink) KeyboardType.Uri else KeyboardType.Text,
                                imeAction = ImeAction.Go,
                            ),
                            keyboardActions = KeyboardActions(onGo = { submit(input, pendingHere, state.busy, viewModel) }),
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                    if (input.isNotEmpty()) {
                        IconButton(onClick = { input = "" }, modifier = Modifier.size(30.dp)) {
                            Icon(
                                imageVector = MiuixIcons.Clear,
                                contentDescription = "清空",
                                modifier = Modifier.size(17.dp),
                                tint = colors.onSurfaceVariantSummary,
                            )
                        }
                    }
                }

                Text(
                    text = hintFor(text, looksQq, looksLink, pendingHere),
                    fontSize = 11.5.sp,
                    lineHeight = 17.sp,
                    color = colors.onSurfaceVariantSummary,
                    modifier = Modifier.padding(top = 8.dp),
                )

                Spacer(Modifier.height(14.dp))
                Button(
                    onClick = { submit(input, pendingHere, state.busy, viewModel) },
                    modifier = Modifier.fillMaxWidth(),
                    enabled = !state.busy && (looksQq || looksLink || pendingHere),
                ) {
                    if (state.busy) {
                        InfiniteProgressIndicator(
                            color = colors.onPrimary,
                            size = 18.dp,
                            strokeWidth = 2.dp,
                            orbitingDotSize = 2.dp,
                        )
                        Spacer(Modifier.width(8.dp))
                    }
                    Text(
                        text = when {
                            state.busy -> "连接中…"
                            pendingHere -> "刷新审核状态"
                            looksLink -> "打开链接"
                            else -> "绑定并进入"
                        },
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                }

                Text(
                    text = "QQ 登录会登记这台设备并同步外观设置；粘贴链接只读进入，不保存账号，需要答题卡时可以在设置里再补一条链接。",
                    fontSize = 11.5.sp,
                    lineHeight = 17.sp,
                    color = colors.onSurfaceVariantSummary,
                    modifier = Modifier.padding(top = 10.dp),
                )
            }

            val gateError = state.gateError
            if (!gateError.isNullOrBlank()) {
                Text(
                    text = gateError,
                    fontSize = 12.5.sp,
                    lineHeight = 19.sp,
                    color = if (pendingHere) colors.primary else colors.error,
                    modifier = Modifier.padding(horizontal = 6.dp, vertical = 10.dp),
                )
            }

            TextButton(
                text = "先看看示例",
                onClick = { if (!state.busy) viewModel.loadDemo() },
                modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
            )

            Row(
                modifier = Modifier.padding(top = 8.dp, start = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("设计参考", fontSize = 11.sp, color = colors.onSurfaceVariantSummary)
                Text(
                    "HyperOS 4 · Miuix · InstallerX Revived",
                    fontSize = 11.sp,
                    color = colors.onSurfaceVariantSummary,
                )
            }
        }
    }
}

private fun submit(input: String, pending: Boolean, busy: Boolean, viewModel: MainViewModel) {
    if (busy) return
    if (pending) {
        viewModel.restoreCloudSession(manual = true)
        return
    }
    viewModel.enter(input)
}

private fun hintFor(text: String, looksQq: Boolean, looksLink: Boolean, pending: Boolean): String = when {
    text.isEmpty() -> "支持 5—12 位 QQ 号，或一条以 http 开头的成绩分析链接。"
    pending -> "本机已登记这个 QQ，等待管理员审核；点按钮可刷新状态。"
    looksQq -> "将在服务器绑定这台设备，之后可同步主题等外观设置。"
    looksLink -> "只读进入，不保存账号；需要答题卡时可在设置里再补一条链接。"
    else -> "这看起来既不是 QQ 号，也不是链接；QQ 号是 5—12 位数字，链接以 http 开头。"
}

package top.youzix.bang.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.youzix.bang.MainViewModel
import top.youzix.bang.UiState
import top.yukonga.miuix.kmp.basic.Text
import top.yukonga.miuix.kmp.basic.TextButton
import top.yukonga.miuix.kmp.theme.MiuixTheme
import top.yukonga.miuix.kmp.glass.GlassDialog

/** 进入主页后弹出的登录框：QQ 号或成绩分析链接，回车/点击即可。 */
@Composable
fun LoginDialog(state: UiState, viewModel: MainViewModel, onDismiss: () -> Unit) {
    val colors = MiuixTheme.colorScheme
    val glass = LocalMiuixComponentScope.current
    val context = androidx.compose.ui.platform.LocalContext.current
    var input by remember { mutableStateOf("") }

    LaunchedEffect(state.cloud, state.meta) {
        if (state.cloud || state.meta != null) onDismiss()
    }

    GlassDialog(
        onDismissRequest = onDismiss,
        show = true,
        backdrop = glass.pageBackdrop,
        title = "登录一中帮",
        summary = "输入 QQ 号，或粘贴成绩分析链接",
        onDismissFinished = onDismiss,
    ) {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(colors.surfaceContainerHigh)
                    .padding(horizontal = 14.dp, vertical = 14.dp),
                contentAlignment = Alignment.CenterStart,
            ) {
                if (input.isEmpty()) {
                    Text("QQ 号 / 成绩分析链接", fontSize = 13.sp, color = colors.onSurfaceVariantSummary)
                }
                BasicTextField(
                    value = input,
                    onValueChange = { input = it },
                    singleLine = true,
                    textStyle = TextStyle(fontSize = 14.sp, color = colors.onSurface),
                    cursorBrush = SolidColor(colors.primary),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Go),
                    keyboardActions = KeyboardActions(onGo = {
                        viewModel.enter(input)
                        input = ""
                    }),
                    modifier = Modifier.fillMaxWidth(),
                )
            }
            Spacer(Modifier.height(10.dp))
            TextButton(
                text = "进入",
                onClick = {
                    viewModel.enter(input)
                    input = ""
                },
                modifier = Modifier.fillMaxWidth(),
            )
            TextButton(
                text = "使用云笺账号登录",
                onClick = {
                    runCatching {
                        context.startActivity(
                            android.content.Intent(
                                android.content.Intent.ACTION_VIEW,
                                android.net.Uri.parse(viewModel.oauthStartUrl),
                            ),
                        )
                    }
                },
                modifier = Modifier.fillMaxWidth(),
            )
            state.gateError?.let {
                Text(
                    text = it,
                    fontSize = 12.sp,
                    color = colors.error,
                    modifier = Modifier.padding(top = 6.dp),
                )
            }
            Spacer(Modifier.height(4.dp))
        }
    }
}

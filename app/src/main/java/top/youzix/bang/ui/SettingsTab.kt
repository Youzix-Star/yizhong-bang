package top.youzix.bang.ui

import android.os.Build
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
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
import androidx.compose.ui.input.nestedscroll.nestedScroll
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import top.youzix.bang.BuildConfig
import top.youzix.bang.MainViewModel
import top.youzix.bang.UiState
import top.youzix.bang.data.AppTheme
import top.yukonga.miuix.kmp.basic.Card
import top.yukonga.miuix.kmp.basic.ScrollBehavior
import top.yukonga.miuix.kmp.basic.DropdownItem
import top.yukonga.miuix.kmp.basic.Text
import top.yukonga.miuix.kmp.basic.TextButton
import top.yukonga.miuix.kmp.preference.ArrowPreference
import top.yukonga.miuix.kmp.preference.SwitchPreference
import top.yukonga.miuix.kmp.theme.MiuixTheme
import top.yukonga.miuix.kmp.utils.overScrollVertical

@Composable
fun SettingsTab(
    state: UiState,
    viewModel: MainViewModel,
    scrollBehavior: ScrollBehavior,
    onOpenAbout: () -> Unit,
) {
    val settings by viewModel.settings.collectAsStateWithLifecycle()
    val colors = MiuixTheme.colorScheme

    LazyColumn(
        state = rememberLazyListState(),
        modifier = Modifier
            .fillMaxSize()
            .overScrollVertical()
            .nestedScroll(scrollBehavior.nestedScrollConnection),
        contentPadding = PaddingValues(bottom = 104.dp),
    ) {
        item { Spacer(Modifier.height(4.dp)) }
        if (state.cloud) {
            item { SettingsSectionTitle("账号与同步") }
            item {
                Card(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp)
                        .padding(bottom = 12.dp),
                    insideMargin = PaddingValues(16.dp),
                ) {
                    val account = state.account
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        QqAvatar(account?.avatar, 48.dp, "QQ 头像")
                        Column(modifier = Modifier.padding(start = 12.dp)) {
                            Text(
                                text = "QQ ${account?.qq.orEmpty()}",
                                fontSize = 16.sp,
                                fontWeight = FontWeight.SemiBold,
                            )
                            Text(
                                text = when (account?.status) {
                                    "active" -> "账号正常"
                                    "pending" -> "等待管理员审核"
                                    "banned" -> "账号已停用"
                                    else -> "云端设备账号"
                                },
                                fontSize = 12.sp,
                                color = colors.onSurfaceVariantSummary,
                                modifier = Modifier.padding(top = 3.dp),
                            )
                        }
                    }
                    Text(
                        text = "数据范围：" + when (account?.scope) {
                            "self" -> "只看自己" + account?.studentNo.orEmpty().takeIf { it.isNotBlank() }?.let { "（$it）" }.orEmpty()
                            else -> "全年级"
                        },
                        fontSize = 12.5.sp,
                        modifier = Modifier.padding(top = 14.dp),
                    )
                    Text(
                        text = "同一账号会自动同步外观设置",
                        fontSize = 12.sp,
                        color = colors.onSurfaceVariantSummary,
                        modifier = Modifier.padding(top = 6.dp),
                    )
                    TextButton(
                        text = "立即同步",
                        onClick = viewModel::syncNow,
                        modifier = Modifier.fillMaxWidth().padding(top = 8.dp),
                    )
                    Text(
                        text = state.syncMessage ?: "成绩与答题卡按需读取，不会打包同步到其他设备。",
                        fontSize = 11.5.sp,
                        lineHeight = 17.sp,
                        color = if (state.syncMessage?.startsWith("同步失败") == true) colors.error else colors.onSurfaceVariantSummary,
                    )
                }
            }
        }

        if (state.cloud) {
            item { SettingsSectionTitle("教师链接与答题卡") }
            item {
                var link by remember { mutableStateOf("") }
                var sample by remember { mutableStateOf("") }
                Card(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 12.dp)
                        .padding(bottom = 12.dp),
                    insideMargin = PaddingValues(16.dp),
                ) {
                    Text("教师链接", fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
                    Text(
                        text = if (state.schoolBound) {
                            "已绑定：答题卡直连一中，服务器没有的考试会现查现用"
                        } else {
                            "补一条成绩分析链接才能看答题卡，也能查服务器没有的考试"
                        },
                        fontSize = 12.sp,
                        lineHeight = 18.sp,
                        color = colors.onSurfaceVariantSummary,
                        modifier = Modifier.padding(top = 4.dp, bottom = 10.dp),
                    )
                    MiniField(link, { link = it }, "粘贴成绩分析链接")
                    TextButton(
                        text = if (state.schoolBound) "更换链接" else "绑定链接",
                        onClick = { viewModel.bindSchoolLink(link) },
                        modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
                    )
                    state.schoolError?.let {
                        Text(it, fontSize = 11.5.sp, color = colors.error, modifier = Modifier.padding(top = 4.dp))
                    }

                    Text(
                        text = "答题卡模板",
                        fontSize = 15.sp,
                        fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.padding(top = 14.dp),
                    )
                    Text(
                        text = "当前：" + state.answerTemplate.ifBlank { "默认（高一期中）" },
                        fontSize = 11.5.sp,
                        color = colors.onSurfaceVariantSummary,
                        modifier = Modifier.padding(top = 4.dp),
                    )
                    Text(
                        text = "换考试取不到答卷时，粘一条该校该考试的 BrowseTestImage 链接校准。",
                        fontSize = 11.5.sp,
                        lineHeight = 17.sp,
                        color = colors.onSurfaceVariantSummary,
                        modifier = Modifier.padding(top = 3.dp, bottom = 10.dp),
                    )
                    MiniField(sample, { sample = it }, "粘贴 BrowseTestImage 样例链接")
                    TextButton(
                        text = "用样例校准",
                        onClick = { viewModel.calibrateAnswer(sample) },
                        modifier = Modifier.fillMaxWidth().padding(top = 6.dp),
                    )
                }
            }
        }

        item { SettingsSectionTitle("外观") }
        item {
            Card(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 12.dp)
                    .padding(bottom = 12.dp),
            ) {
                YzSpinnerPreference(
                    items = AppTheme.values().map {
                        DropdownItem(
                            title = when (it) {
                                AppTheme.System -> "跟随系统"
                                AppTheme.Light -> "浅色"
                                AppTheme.Dark -> "深色"
                            },
                        )
                    },
                    selectedIndex = settings.theme.ordinal,
                    title = "主题",
                    onSelectedIndexChange = { index ->
                        AppTheme.values().getOrNull(index)?.let(viewModel::setTheme)
                    },
                )
                SwitchPreference(
                    title = "动态取色",
                    summary = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) "跟随壁纸主色" else "需要 Android 12",
                    checked = settings.dynamicColor,
                    enabled = Build.VERSION.SDK_INT >= Build.VERSION_CODES.S,
                    onCheckedChange = viewModel::setDynamicColor,
                )
                SwitchPreference(
                    title = "纯黑背景",
                    summary = "深色模式下生效",
                    checked = settings.amoled,
                    onCheckedChange = viewModel::setAmoled,
                )
            }
        }

        item { SettingsSectionTitle("数据") }
        item {
            Card(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 12.dp)
                    .padding(bottom = 12.dp),
            ) {
                ArrowPreference(
                    title = if (state.demo) "退出示例" else "退出登录",
                    summary = when {
                        state.demo -> "返回登录页"
                        state.cloud -> "只退出当前设备，保留云端账号"
                        else -> "清除会话并返回登录"
                    },
                    onClick = viewModel::logout,
                )
            }
        }

        item { SettingsSectionTitle("其他") }
        item {
            Card(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 12.dp)
                    .padding(bottom = 12.dp),
            ) {
                ArrowPreference(
                    title = "关于一中帮",
                    summary = "v${BuildConfig.VERSION_NAME}",
                    onClick = onOpenAbout,
                )
            }
        }
    }
}

@Composable
private fun SettingsSectionTitle(text: String) {
    Text(
        text = text,
        fontSize = 11.5.sp,
        color = MiuixTheme.colorScheme.onSurfaceVariantSummary,
        modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp),
    )
}

@Composable
private fun MiniField(value: String, onValueChange: (String) -> Unit, placeholder: String) {
    val colors = MiuixTheme.colorScheme
    Box(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(colors.surfaceContainerHigh)
            .padding(horizontal = 12.dp, vertical = 12.dp),
        contentAlignment = Alignment.CenterStart,
    ) {
        if (value.isEmpty()) {
            Text(placeholder, fontSize = 12.5.sp, color = colors.onSurfaceVariantSummary)
        }
        BasicTextField(
            value = value,
            onValueChange = onValueChange,
            singleLine = true,
            textStyle = TextStyle(fontSize = 13.sp, color = colors.onSurface),
            cursorBrush = SolidColor(colors.primary),
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

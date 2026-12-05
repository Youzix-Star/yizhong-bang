package top.youzix.bang.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.youzix.bang.BuildConfig
import top.youzix.bang.data.UpdateChecker
import top.youzix.bang.data.UpdateInfo
import top.yukonga.miuix.kmp.blur.layerBackdrop
import top.youzix.bang.ui.effect.BgEffectBackground
import top.youzix.bang.ui.egg.EggController
import top.youzix.bang.ui.egg.EggOverlay
import top.youzix.bang.ui.egg.NoteBlockMark
import top.yukonga.miuix.kmp.basic.BasicComponent
import top.yukonga.miuix.kmp.glass.GlassCard
import top.yukonga.miuix.kmp.basic.Icon
import top.yukonga.miuix.kmp.basic.IconButton
import top.yukonga.miuix.kmp.basic.SmallTitle
import top.yukonga.miuix.kmp.basic.Text
import top.yukonga.miuix.kmp.basic.TextButton
import top.yukonga.miuix.kmp.icon.MiuixIcons
import top.yukonga.miuix.kmp.icon.extended.ChevronBackward
import top.yukonga.miuix.kmp.icon.extended.Link
import kotlinx.coroutines.launch
import top.yukonga.miuix.kmp.theme.MiuixTheme
import top.yukonga.miuix.kmp.glass.GlassDialog

@Composable
fun AboutScreen(
    onClose: () -> Unit,
    onOpenLicenses: () -> Unit,
) {
    val colors = MiuixTheme.colorScheme
    val context = LocalContext.current
    val listState = rememberLazyListState()
    val statusBarTop = WindowInsets.statusBars.asPaddingValues().calculateTopPadding()
    val scope = rememberCoroutineScope()
    var checkingUpdate by remember { mutableStateOf(false) }
    var manualUpdate by remember { mutableStateOf<UpdateInfo?>(null) }
    var upToDate by remember { mutableStateOf(false) }
    var updateError by remember { mutableStateOf<String?>(null) }
    val egg = remember { EggController() }
    val glass = LocalMiuixComponentScope.current
    val density = LocalDensity.current

    var headerHeight by remember { mutableStateOf(190.dp) }
    val scrollProgress by remember {
        derivedStateOf {
            val spacer = listState.layoutInfo.visibleItemsInfo.firstOrNull { it.key == "logoSpacer" }
            if (listState.firstVisibleItemIndex > 0) 1f
            else if (spacer != null && spacer.size > 0) {
                (listState.firstVisibleItemScrollOffset.toFloat() / spacer.size).coerceIn(0f, 1f)
            } else 0f
        }
    }
    val barAlpha by animateFloatAsState(
        targetValue = scrollProgress,
        animationSpec = tween(200),
    )

    val aboutBackdrop = rememberMiuixBlurBackdrop(glass.useOs4)

    PredictiveBackContainer(onBack = onClose) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(colors.background),
        ) {
            BgEffectBackground(
                dynamicBackground = true,
                modifier = Modifier
                    .fillMaxSize()
                    .then(if (aboutBackdrop != null) Modifier.layerBackdrop(aboutBackdrop) else Modifier),
                effectBackground = true,
                isOs3Effect = true,
            ) {
                LazyColumn(
                    state = listState,
                    modifier = Modifier
                        .fillMaxSize()
                        .navigationBarsPadding(),
                    contentPadding = PaddingValues(
                        top = statusBarTop,
                        bottom = 32.dp,
                    ),
                    verticalArrangement = Arrangement.spacedBy(0.dp),
                ) {
                    item(key = "logoSpacer") {
                        Spacer(
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(headerHeight + 218.dp),
                        )
                    }
                    item { SmallTitle("关于") }
                    item {
                        GlassCard(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 12.dp)
                                .padding(bottom = 12.dp),
                            cornerRadius = 18.dp,
                        ) {
                            BasicComponent(
                                title = "GitHub 仓库",
                                summary = "查看源码",
                                onClick = {
                                    openUrl(context, "https://github.com/Youzix-Star/yizhong-bang")
                                },
                                endActions = {
                                    Icon(
                                        imageVector = MiuixIcons.Link,
                                        contentDescription = null,
                                        modifier = Modifier.size(18.dp),
                                        tint = colors.onSurfaceVariantSummary,
                                    )
                                },
                            )
                            BasicComponent(
                                title = "构建记录",
                                summary = "GitHub Actions",
                                onClick = {
                                    openUrl(
                                        context,
                                        "https://github.com/Youzix-Star/yizhong-bang/actions",
                                    )
                                },
                            )
                            BasicComponent(
                                title = "检查更新",
                                summary = if (checkingUpdate) "正在检查…" else "手动检查 GitHub Release",
                                onClick = {
                                    if (!checkingUpdate) {
                                        checkingUpdate = true
                                        scope.launch {
                                            UpdateChecker.checkResult()
                                                .onSuccess { info ->
                                                    if (info != null) {
                                                        manualUpdate = info
                                                    } else {
                                                        upToDate = true
                                                    }
                                                }
                                                .onFailure {
                                                    updateError = it.message ?: "检查更新失败"
                                                }
                                            checkingUpdate = false
                                        }
                                    }
                                },
                            )
                            BasicComponent(
                                title = "开源许可",
                                summary = "使用的开源项目与许可证",
                                onClick = onOpenLicenses,
                            )
                        }
                    }
                item { SmallTitle("主要贡献者") }
                item {
                    GlassCard(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp)
                            .padding(bottom = 12.dp),
                        cornerRadius = 18.dp,
                    ) {
                        ContributorWall(
                            modifier = Modifier.padding(18.dp),
                        )
                    }
                }
                item {
                    Text(
                        text = "关注塔菲谢谢喵",
                        fontSize = 11.sp,
                        color = colors.onSurfaceVariantSummary,
                        textAlign = TextAlign.Center,
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 4.dp),
                    )
                }
                }

                // 固定头部：滚动时淡出、缩小；内容从它下面滑过。
                // 与 Melox AboutHeader 相同的实现：版本号 → 名称 → 图标 依次淡出并缩小。
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = statusBarTop + 92.dp)
                        .onSizeChanged { headerHeight = with(density) { it.height.toDp() } },
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Box(
                        modifier = Modifier
                            .requiredSize(112.dp)
                            .graphicsLayer {
                                val iconProgress = ((scrollProgress - 0.35f) / 0.15f).coerceIn(0f, 1f)
                                alpha = 1f - iconProgress
                                scaleX = 1f - iconProgress * 0.05f
                                scaleY = 1f - iconProgress * 0.05f
                            },
                        contentAlignment = Alignment.Center,
                    ) {
                        NoteBlockMark(egg, 88.dp)
                    }
                    Text(
                        text = "一中帮",
                        fontSize = 35.sp,
                        fontWeight = FontWeight.Bold,
                        color = colors.onSurface,
                        modifier = Modifier
                            .padding(top = 12.dp, bottom = 5.dp)
                            .graphicsLayer {
                                val nameProgress = ((scrollProgress - 0.20f) / 0.15f).coerceIn(0f, 1f)
                                alpha = 1f - nameProgress
                                scaleX = 1f - nameProgress * 0.05f
                                scaleY = 1f - nameProgress * 0.05f
                            },
                    )
                    Text(
                        text = "v${BuildConfig.VERSION_NAME} · 邦邦咔邦",
                        fontSize = 14.sp,
                        color = colors.onSurfaceVariantSummary,
                        textAlign = TextAlign.Center,
                        modifier = Modifier
                            .fillMaxWidth()
                            .graphicsLayer {
                                val versionProgress = ((scrollProgress - 0.05f) / 0.15f).coerceIn(0f, 1f)
                                alpha = 1f - versionProgress
                                scaleX = 1f - versionProgress * 0.05f
                                scaleY = 1f - versionProgress * 0.05f
                            },
                    )
                }

            }
                CompositionLocalProvider(
                    LocalTopAppBarBackdrop provides aboutBackdrop,
                    LocalTopAppBarTitleAlpha provides { barAlpha },
                    LocalBlurEnabled provides glass.useOs4,
                ) {
                    AdaptiveTopAppBar(
                        title = "关于",
                        expandable = false,
                        isContentScrolled = barAlpha > 0f,
                        navigationIcon = { BackNavigationIcon(onClick = onClose) },
                    )
                }
            EggOverlay(egg)
        }
    }

    manualUpdate?.let { info ->
        UpdateDialog(info = info, onDismiss = { manualUpdate = null })
    }
    if (upToDate) {
        GlassDialog(
            onDismissRequest = { upToDate = false },
            show = true,
            backdrop = glass.pageBackdrop,
            title = "检查更新",
            summary = "已是最新版本 v${BuildConfig.VERSION_NAME}",
            onDismissFinished = { upToDate = false },
        ) {
            TextButton(
                text = "好",
                onClick = { upToDate = false },
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
    updateError?.let { message ->
        GlassDialog(
            onDismissRequest = { updateError = null },
            show = true,
            backdrop = glass.pageBackdrop,
            title = "检查更新失败",
            summary = message,
            onDismissFinished = { updateError = null },
        ) {
            TextButton(
                text = "好",
                onClick = { updateError = null },
                modifier = Modifier.fillMaxWidth(),
            )
        }
    }
}

private fun openUrl(context: Context, url: String) {
    runCatching {
        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
    }
}

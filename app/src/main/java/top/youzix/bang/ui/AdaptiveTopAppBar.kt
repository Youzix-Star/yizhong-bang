package top.youzix.bang.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import top.yukonga.miuix.kmp.basic.Icon
import top.yukonga.miuix.kmp.basic.ScrollBehavior
import top.yukonga.miuix.kmp.blur.LayerBackdrop
import top.yukonga.miuix.kmp.glass.GlassIconButton
import top.yukonga.miuix.kmp.glass.GlassTopAppBar
import top.yukonga.miuix.kmp.glass.GlassTopAppBarDefaults
import top.yukonga.miuix.kmp.icon.MiuixIcons
import top.yukonga.miuix.kmp.icon.glass.ChevronBackward
import top.yukonga.miuix.kmp.theme.MiuixTheme

internal val LocalTopAppBarBackdrop = compositionLocalOf<LayerBackdrop?> { null }
internal val LocalTopAppBarTitleAlpha = compositionLocalOf<() -> Float> { { 1f } }
internal val LocalBlurEnabled = compositionLocalOf { true }

/**
 * 顶栏实现直接取自 Mishka 的 AdaptiveTopAppBar（去掉侧栏/刘海 inset 依赖）：
 * 大标题可折叠、标题透明度可门控、按钮/背景跟随滚动。
 */
@Composable
fun AdaptiveTopAppBar(
    title: String,
    modifier: Modifier = Modifier,
    contentModifier: Modifier = Modifier,
    expandable: Boolean = true,
    scrollBehavior: ScrollBehavior? = null,
    isContentScrolled: Boolean? = null,
    navigationIcon: @Composable () -> Unit = {},
    actions: @Composable RowScope.() -> Unit = {},
) {
    val backdrop = LocalTopAppBarBackdrop.current
    val barTitleAlpha = LocalTopAppBarTitleAlpha.current
    val surfaceColor = MiuixTheme.colorScheme.surface
    val bandBrush = remember(surfaceColor) { GlassTopAppBarDefaults.bandBrush(surfaceColor) }
    val resolvedContentScrolled by remember(scrollBehavior, isContentScrolled) {
        derivedStateOf {
            val overscrolled = scrollBehavior?.state?.let { it.overscrollOffset < -1f } ?: false
            (isContentScrolled ?: (scrollBehavior?.state?.let { it.contentOffset < -1f } ?: false)) || overscrolled
        }
    }
    GlassTopAppBar(
        title = title,
        isContentScrolled = resolvedContentScrolled,
        modifier = modifier,
        contentModifier = contentModifier,
        expandable = expandable,
        progressiveBlur = LocalBlurEnabled.current,
        backdrop = backdrop,
        scrollBehavior = scrollBehavior,
        bandBrush = bandBrush,
        bandOverhang = GlassTopAppBarDefaults.BandOverhang,
        titleAlpha = { barTitleAlpha() },
        navigationIcon = navigationIcon,
        actions = { Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) { actions() } },
    )
}

@Composable
fun BackNavigationIcon(onClick: () -> Unit) {
    GlassIconButton(onClick = onClick) {
        Icon(
            imageVector = MiuixIcons.Glass.ChevronBackward,
            contentDescription = "返回",
            modifier = Modifier.size(28.dp),
        )
    }
}

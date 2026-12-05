package top.youzix.bang.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.derivedStateOf
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.mikepenz.aboutlibraries.Libs
import com.mikepenz.aboutlibraries.entity.Library
import com.mikepenz.aboutlibraries.ui.compose.util.author
import com.mikepenz.aboutlibraries.ui.compose.android.produceLibraries
import top.youzix.bang.R
import top.yukonga.miuix.kmp.basic.ButtonDefaults
import top.yukonga.miuix.kmp.basic.Card
import top.yukonga.miuix.kmp.basic.CardDefaults
import top.yukonga.miuix.kmp.basic.Icon
import top.yukonga.miuix.kmp.basic.Text
import top.yukonga.miuix.kmp.basic.TextButton
import top.yukonga.miuix.kmp.blur.layerBackdrop
import top.yukonga.miuix.kmp.glass.GlassDialog
import top.yukonga.miuix.kmp.icon.MiuixIcons
import top.yukonga.miuix.kmp.icon.extended.ChevronBackward
import top.yukonga.miuix.kmp.theme.MiuixTheme
import top.yukonga.miuix.kmp.utils.overScrollVertical
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.statusBars

@Composable
fun LicenseScreen(onClose: () -> Unit) {
    val libraries by produceLibraries(R.raw.aboutlibraries)
    val colors = MiuixTheme.colorScheme
    var selected by remember { mutableStateOf<Library?>(null) }

    val glass = LocalMiuixComponentScope.current
    val backdrop = rememberMiuixBlurBackdrop(glass.useOs4)
    val statusTop = WindowInsets.statusBars.asPaddingValues().calculateTopPadding()
    val listState = rememberLazyListState()
    val scrollProgress by remember {
        derivedStateOf {
            val index = listState.firstVisibleItemIndex
            val offset = listState.firstVisibleItemScrollOffset
            if (index > 0) 1f else (offset / 140f).coerceIn(0f, 1f)
        }
    }
    val barAlpha by animateFloatAsState(targetValue = scrollProgress, animationSpec = tween(200))

    PredictiveBackContainer(onBack = onClose) {
        Box(modifier = Modifier.fillMaxSize().background(colors.background)) {
            LazyColumn(
                state = listState,
                modifier = Modifier
                    .fillMaxSize()
                    .then(backdrop?.let { Modifier.layerBackdrop(it) } ?: Modifier)
                    .overScrollVertical(),
                contentPadding = PaddingValues(top = statusTop + 64.dp, bottom = 32.dp),
                verticalArrangement = Arrangement.spacedBy(0.dp),
            ) {
                item { Spacer(Modifier.size(16.dp)) }
                items(libraries?.libraries ?: listOf()) { library ->
                    LibraryCard(library = library, onClick = { selected = library })
                }
                item { Spacer(Modifier.navigationBarsPadding()) }
            }

            CompositionLocalProvider(
                LocalTopAppBarBackdrop provides backdrop,
                LocalTopAppBarTitleAlpha provides { barAlpha },
                LocalBlurEnabled provides glass.useOs4,
            ) {
                AdaptiveTopAppBar(
                    title = "开源许可",
                    expandable = false,
                    isContentScrolled = barAlpha > 0f,
                    navigationIcon = { BackNavigationIcon(onClick = onClose) },
                )
            }
        }
    }

    selected?.let { library ->
        val uriHandler = LocalUriHandler.current
        GlassDialog(
            onDismissRequest = { selected = null },
            show = true,
            backdrop = LocalMiuixComponentScope.current.pageBackdrop,
            title = library.name,
            summary = "许可证：" + library.licenses.joinToString(", ") { it.name },
            onDismissFinished = { selected = null },
        ) {
            Column(modifier = Modifier.fillMaxWidth().heightIn(max = 420.dp)) {
                LazyColumn(
                    modifier = Modifier
                        .fillMaxWidth()
                        .weight(1f, fill = false)
                        .overScrollVertical(),
                    contentPadding = PaddingValues(bottom = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    items(library.licenses.toList()) { license ->
                        Card(
                            modifier = Modifier.fillMaxWidth(),
                            colors = CardDefaults.defaultColors(
                                color = MiuixTheme.colorScheme.surfaceContainerHighest,
                            ),
                        ) {
                            Column(modifier = Modifier.padding(16.dp)) {
                                Text(
                                    text = license.name,
                                    style = MiuixTheme.textStyles.title4,
                                    color = MiuixTheme.colorScheme.primary,
                                    modifier = Modifier.clickable {
                                        license.url?.let { uriHandler.openUri(it) }
                                    },
                                )
                                Spacer(Modifier.height(8.dp))
                                Text(
                                    text = license.licenseContent ?: "该库未附带许可证文本。",
                                    style = MiuixTheme.textStyles.body2,
                                    color = MiuixTheme.colorScheme.onSurfaceContainer,
                                )
                            }
                        }
                    }
                }

                Spacer(Modifier.height(24.dp))

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    if (!library.website.isNullOrBlank()) {
                        TextButton(
                            modifier = Modifier.weight(1f),
                            onClick = { uriHandler.openUri(library.website!!) },
                            text = "访问主页",
                        )
                    }
                    TextButton(
                        modifier = Modifier.weight(1f),
                        onClick = { selected = null },
                        text = "关闭",
                        colors = ButtonDefaults.textButtonColorsPrimary(),
                    )
                }
            }
        }
    }
}

@Composable
private fun LibraryCard(library: Library, onClick: () -> Unit) {
    Card(
        modifier = Modifier
            .padding(horizontal = 12.dp)
            .padding(bottom = 12.dp),
        onClick = onClick,
    ) {
        Column(modifier = Modifier.padding(16.dp)) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = library.name,
                    style = MiuixTheme.textStyles.title2,
                    overflow = TextOverflow.Ellipsis,
                    maxLines = 1,
                    modifier = Modifier
                        .weight(1f)
                        .padding(end = 5.dp),
                )
                library.artifactVersion?.let {
                    Text(
                        text = it,
                        style = MiuixTheme.textStyles.headline1,
                        color = MiuixTheme.colorScheme.secondary,
                    )
                }
            }

            Spacer(Modifier.height(8.dp))

            Text(
                text = library.author.ifBlank { "未知作者" },
                style = MiuixTheme.textStyles.body1,
                color = MiuixTheme.colorScheme.onSurface,
            )

            Spacer(Modifier.height(12.dp))

            library.licenses.forEach { license ->
                Card(
                    colors = CardDefaults.defaultColors(
                        color = MiuixTheme.colorScheme.primaryContainer.copy(alpha = 0.2f),
                        contentColor = MiuixTheme.colorScheme.onSurface,
                    ),
                ) {
                    Box(modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp)) {
                        Text(
                            text = license.name,
                            color = MiuixTheme.colorScheme.primary,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                }
            }
        }
    }
}

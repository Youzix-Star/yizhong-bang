package top.youzix.bang.ui.guide

import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.youzix.bang.R
import top.yukonga.miuix.kmp.basic.Icon
import top.yukonga.miuix.kmp.basic.Text
import top.yukonga.miuix.kmp.basic.TextButton
import top.yukonga.miuix.kmp.icon.MiuixIcons
import top.yukonga.miuix.kmp.icon.extended.ChevronForward
import top.yukonga.miuix.kmp.theme.MiuixTheme

/** 首次启动向导：页面、转场、光晕全部来自 NekoPlus（AGPL-3.0）的同名实现。 */
@Composable
fun GuideScreen(onFinish: () -> Unit) {
    val scheme = MiuixTheme.colorScheme
    val palette = glowPaletteOf(scheme.primary, scheme.secondary, scheme.tertiaryContainer, scheme.surface)
    GuideWizard(pages = GuidePages, palette = palette, onFinish = onFinish) { nav ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .safeDrawingPadding(),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 20.dp, vertical = 10.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                if (!nav.isFirst) {
                    Text(
                        text = "返回",
                        fontSize = 14.sp,
                        color = scheme.primary,
                        modifier = Modifier
                            .clip(RoundedCornerShape(12.dp))
                            .clickable { nav.onBack() }
                            .padding(horizontal = 10.dp, vertical = 6.dp),
                    )
                }
                Spacer(Modifier.weight(1f))
                if (!nav.isLast) {
                    Text(
                        text = "跳过",
                        fontSize = 14.sp,
                        color = scheme.onSurfaceVariantSummary,
                        modifier = Modifier
                            .clip(RoundedCornerShape(12.dp))
                            .clickable { nav.onSkip() }
                            .padding(horizontal = 10.dp, vertical = 6.dp),
                    )
                }
            }

            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .weight(1f),
            ) {
                when (nav.page.step) {
                    GuideStep.Welcome -> WelcomePage(nav)
                    GuideStep.Features -> RowsPage(nav)
                    GuideStep.Done -> DonePage(nav)
                }
            }

            if (nav.page.step != GuideStep.Welcome) {
                TextButton(
                    text = if (nav.isLast) "开始使用" else "继续",
                    onClick = { if (nav.isLast) nav.onSkip() else nav.onNext() },
                    enabled = !nav.busy,
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 16.dp),
                )
            }
        }
    }
}

@Composable
private fun WelcomePage(nav: GuideNav) {
    Column(
        modifier = Modifier.fillMaxSize(),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Spacer(Modifier.weight(30f))
        Image(
            painter = painterResource(R.drawable.ic_launcher_foreground),
            contentDescription = null,
            contentScale = ContentScale.Crop,
            modifier = nav.reportGlowAnchor(Modifier)
                .size(96.dp)
                .clip(CircleShape),
        )
        Spacer(Modifier.height(20.dp))
        Text(nav.page.title, fontSize = 30.sp, fontWeight = FontWeight.Bold, color = MiuixTheme.colorScheme.onBackground)
        Spacer(Modifier.height(6.dp))
        Text(nav.page.subtitle, fontSize = 14.sp, color = MiuixTheme.colorScheme.onSurfaceVariantSummary)
        Spacer(Modifier.weight(40f))
        Box(
            modifier = nav.reportStartCircle(Modifier)
                .padding(bottom = 18.dp)
                .size(64.dp)
                .clip(CircleShape)
                .background(MiuixTheme.colorScheme.primary)
                .clickable(enabled = !nav.busy) { nav.onNext() },
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                imageVector = MiuixIcons.ChevronForward,
                contentDescription = "开始",
                tint = Color.White,
                modifier = Modifier.size(30.dp),
            )
        }
    }
}

@Composable
private fun RowsPage(nav: GuideNav) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 20.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Spacer(Modifier.height(24.dp))
        Text(nav.page.title, fontSize = 24.sp, fontWeight = FontWeight.Bold, color = MiuixTheme.colorScheme.onBackground)
        Spacer(Modifier.height(4.dp))
        Text(nav.page.subtitle, fontSize = 13.sp, color = MiuixTheme.colorScheme.onSurfaceVariantSummary, textAlign = TextAlign.Center)
        Spacer(Modifier.height(24.dp))
        nav.page.rows.forEach { row ->
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(bottom = 16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Icon(
                    imageVector = row.icon,
                    contentDescription = null,
                    tint = MiuixTheme.colorScheme.primary,
                    modifier = Modifier.size(22.dp),
                )
                Spacer(Modifier.width(14.dp))
                Column {
                    Text(row.title, fontSize = 15.sp, color = MiuixTheme.colorScheme.onBackground)
                    Text(row.detail, fontSize = 12.sp, color = MiuixTheme.colorScheme.onSurfaceVariantSummary)
                }
            }
        }
    }
}

@Composable
private fun DonePage(nav: GuideNav) {
    Column(
        modifier = Modifier.fillMaxSize(),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Spacer(Modifier.weight(2f))
        Image(
            painter = painterResource(R.drawable.ic_launcher_foreground),
            contentDescription = null,
            contentScale = ContentScale.Crop,
            modifier = Modifier.size(80.dp).clip(CircleShape),
        )
        Spacer(Modifier.height(18.dp))
        Text(nav.page.title, fontSize = 26.sp, fontWeight = FontWeight.Bold, color = MiuixTheme.colorScheme.onBackground)
        Spacer(Modifier.height(6.dp))
        Text(nav.page.subtitle, fontSize = 14.sp, color = MiuixTheme.colorScheme.onSurfaceVariantSummary, textAlign = TextAlign.Center)
        Spacer(Modifier.weight(3f))
    }
}

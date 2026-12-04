package top.youzix.bang.ui.guide

import androidx.compose.ui.graphics.vector.ImageVector
import top.yukonga.miuix.kmp.icon.MiuixIcons
import top.yukonga.miuix.kmp.icon.extended.ChevronForward
import top.yukonga.miuix.kmp.icon.extended.Link
import top.yukonga.miuix.kmp.icon.extended.Refresh

internal enum class GuideStep { Welcome, Features, Done }

internal class GuideRow(
    val icon: ImageVector,
    val title: String,
    val detail: String,
)

internal class GuidePage(
    val step: GuideStep,
    val title: String,
    val subtitle: String,
    val rows: List<GuideRow> = emptyList(),
)

internal val GuidePages: List<GuidePage> = listOf(
    GuidePage(
        step = GuideStep.Welcome,
        title = "一中帮",
        subtitle = "城固一中 · 成绩与答题卡",
    ),
    GuidePage(
        step = GuideStep.Features,
        title = "它能做什么",
        subtitle = "登录后，这些都在一个 App 里",
        rows = listOf(
            GuideRow(
                icon = MiuixIcons.Refresh,
                title = "成绩同步",
                detail = "按年级、考试、班级一次取回",
            ),
            GuideRow(
                icon = MiuixIcons.Link,
                title = "原始答题卡",
                detail = "直接从学校系统取图，不是截图",
            ),
            GuideRow(
                icon = MiuixIcons.ChevronForward,
                title = "成绩分析链接",
                detail = "粘贴链接即可绑定，之后自动记住",
            ),
        ),
    ),
    GuidePage(
        step = GuideStep.Done,
        title = "都准备好了",
        subtitle = "用 QQ 号或分析链接登录，就能开始",
    ),
)

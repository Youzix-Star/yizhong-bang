package top.youzix.bang.data

import java.net.URLEncoder
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.withContext

/**
 * 答题卡会话。
 *
 * 学校把「成绩」和「试卷分析」拆成了两个模块，token 也是一次性、分模块的，
 * 所以这里单独持有一个 [SchoolClient]；入口链接从成绩页菜单里自动带出来。
 *
 * testImageCode 的规律（高一 2026-2027 上学期期中，已验证）：
 *   4360012151 260104 02 01 0003 01
 *   └─学校───┘ └日期┘ 考试 科目 卷型 页
 * 换考试时卷型/日期会变，所以把模板做成可替换的；当前默认值就是这场期中考试。
 */
class AnswerSheetRepository(
    private val clientFactory: () -> SchoolClient = { SchoolClient() },
) {

    private var client: SchoolClient? = null
    private var userId: String? = null

    private var codeBase: String = DEFAULT_BASE
    private var paper: String = DEFAULT_PAPER

    val bound: Boolean
        get() = client != null && userId != null

    suspend fun bind(rawUrl: String): String = withContext(Dispatchers.IO) {
        val fresh = clientFactory()
        val uid = fresh.bindModule(rawUrl)
            ?: throw IllegalArgumentException("链接里没有 UserID，不是试卷系统的链接")
        val page = fresh.getText("/TPTQ/teacher/SeletedAnswerSheet.aspx")
        if (!page.contains("学生答卷查询")) {
            throw IllegalStateException("这不是试卷分析链接，或者链接已经过期")
        }
        client = fresh
        userId = uid
        uid
    }

    /**
     * 拉取某个学生某科的答卷图片（JPEG 原始字节）。
     *
     * 每取到一页就 emit 一页，页面可以边下边看；全部取完再结束。
     * 服务端把 Content-Type 错写成 text/html，但字节本身是合法 JPEG，因此只认文件头。
     */
    fun loadPages(
        gradeCode: String,
        studentNo: String,
        studentName: String,
        subject: String,
        subjectIndex: Int,
        className: String,
    ): Flow<ByteArray> = flow {
        val c = client ?: throw IllegalStateException("还没有绑定答题卡链接")
        val uid = userId ?: throw IllegalStateException("还没有绑定答题卡链接")

        val studentCode = studentNumber(c, uid, gradeCode, studentNo)
            ?: studentNumber(c, uid, gradeCode, studentName)
            ?: throw IllegalStateException("找不到这个学生的答卷编号")

        var emitted = 0
        // 政史地不一定排在列表第 7/8/9 位，按科目名映射学校编码，避免顺序不同就取不到。
        val subjectCode = when (subject.trim()) {
            "语文" -> 1
            "数学" -> 2
            "英语" -> 3
            "物理" -> 4
            "化学" -> 5
            "生物" -> 6
            "政治" -> 7
            "历史" -> 8
            "地理" -> 9
            else -> subjectIndex + 1
        }
        for (page in 1..MAX_PAGES) {
            val code = codeBase + "%02d".format(subjectCode) + paper + "%02d".format(page)
            val url = "/TPTQ/ShowImage.aspx?testImageCode=$code" +
                "&studentCode=$studentCode&imageCount=$MAX_PAGES" +
                "&CouseText=${enc(subject)}&ClassName=${enc(className)}"
            val bytes = c.getBytes(url)
            if (!isJpeg(bytes)) break
            emit(bytes)
            emitted++
        }
        if (emitted == 0) {
            throw IllegalStateException("这个科目没有找到答题卡（当前内置的是期中考试模板）")
        }
    }.flowOn(Dispatchers.IO)

    /** 用一张现成的 BrowseTestImage 地址校准模板（换考试时用）。 */
    fun setTemplateFromSample(url: String): Boolean {
        val code = Regex("[?&]testImageCode=([0-9A-Za-z]+)", RegexOption.IGNORE_CASE)
            .find(url)?.groupValues?.get(1) ?: return false
        if (code.length < 26) return false
        codeBase = code.substring(0, 18)
        paper = code.substring(20, 24)
        return true
    }

    /**
     * 内置模板：按「年级名 + 考试名」匹配，目前收录高一期中与高三 11 月月考。
     * 两场考试只有前 18 位不同（学校+日期/考试段），卷型都是 0003。
     */
    fun applyBuiltin(gradeLabel: String, examLabel: String): String {
        val grade = gradeLabel.trim()
        val exam = examLabel.trim()
        val hit = when {
            grade.contains("高一") && exam.contains("期中") -> BUILTIN_GRADE1_MIDTERM
            grade.contains("高三") && (exam.contains("十一月") || exam.contains("11月")) ->
                BUILTIN_GRADE3_NOVEMBER
            else -> null
        }
        if (hit == null) return "默认（高一期中）"
        codeBase = hit.first
        paper = hit.second
        return hit.third
    }

    fun setTemplate(base: String, paper: String) {
        if (base.length == 18 && paper.length == 4) {
            codeBase = base
            this.paper = paper
        }
    }

    fun resetTemplate() {
        codeBase = DEFAULT_BASE
        paper = DEFAULT_PAPER
    }

    val templateBase: String get() = codeBase
    val templatePaper: String get() = paper

    fun reset() {
        client = null
        userId = null
    }

    private fun studentNumber(
        c: SchoolClient,
        uid: String,
        gradeCode: String,
        query: String,
    ): String? {
        if (query.isBlank()) return null
        val url = "/TPTQ/Handler/StudentPinyinHandler.ashx?userID=$uid" +
            "&gradeCode=${enc(gradeCode)}&rom=${System.nanoTime()}&q=${enc(query)}"
        val text = c.getText(url)
        return Regex("\"SchoolNumber\"\\s*:\\s*\"([0-9A-Fa-f]+)\"")
            .find(text)?.groupValues?.get(1)
    }

    private fun isJpeg(bytes: ByteArray): Boolean =
        bytes.size > 4 && bytes[0] == 0xFF.toByte() && bytes[1] == 0xD8.toByte()

    private fun enc(value: String): String = URLEncoder.encode(value, "UTF-8")

    private companion object {
        const val DEFAULT_BASE = "436001215126010402"
        const val DEFAULT_PAPER = "0003"
        const val MAX_PAGES = 8

        val BUILTIN_GRADE1_MIDTERM = Triple("436001215126010402", "0003", "高一期中")
        val BUILTIN_GRADE3_NOVEMBER = Triple("436001215126010616", "0003", "高三 11 月月考")
    }
}

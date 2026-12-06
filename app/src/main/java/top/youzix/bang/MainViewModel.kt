package top.youzix.bang

import android.app.Application
import android.content.ContentValues
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import top.youzix.bang.data.AccountStore
import top.youzix.bang.data.AnswerSheetRepository
import top.youzix.bang.data.AppTheme
import top.youzix.bang.data.CloudAccount
import top.youzix.bang.data.CloudClient
import top.youzix.bang.data.CloudDevice
import top.youzix.bang.data.CloudException
import top.youzix.bang.data.DemoData
import top.youzix.bang.data.Grade
import top.youzix.bang.data.GradeRepository
import top.youzix.bang.data.Meta
import top.youzix.bang.data.ProfileResponse
import top.youzix.bang.data.ResultCache
import top.youzix.bang.data.SchoolClient
import top.youzix.bang.data.SettingsStore
import top.youzix.bang.data.Sheet
import top.youzix.bang.data.Student
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import java.io.BufferedOutputStream
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.withContext
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

enum class Phase { Gate, Main }

data class UiState(
    val phase: Phase = Phase.Gate,
    val meta: Meta? = null,
    val sheet: Sheet? = null,
    val grade: String = "",
    val exam: String = "",
    val clazz: String = "",
    val query: String = "",
    val expanded: Set<String> = emptySet(),
    val busy: Boolean = false,
    val error: String? = null,
    val gateError: String? = null,
    val demo: Boolean = false,
    val cloud: Boolean = false,
    val account: CloudAccount? = null,
    val devices: List<CloudDevice> = emptyList(),
    val syncMessage: String? = null,
    val answerBound: Boolean = false,
    val answerError: String? = null,
    val schoolBound: Boolean = false,
    val schoolError: String? = null,
    val answerTemplate: String = "",
)

data class AnswerTarget(
    val studentNo: String,
    val studentName: String,
    val subjectIndex: Int,
    val subject: String,
    val className: String,
)

data class AnswerState(
    val target: AnswerTarget? = null,
    val loading: Boolean = false,
    val pages: List<ByteArray> = emptyList(),
    val error: String? = null,
)

data class ZipExportResult(
    val ok: Boolean,
    val message: String,
)

class MainViewModel(application: Application) : AndroidViewModel(application) {

    private val repo = GradeRepository()
    private var answerRepo = AnswerSheetRepository()
    private val settingsStore = SettingsStore(application)
    private val accountStore = AccountStore(application)
    private val cache = ResultCache(application)
    private val cloud = CloudClient()
    private var restoreStarted = false
    private var schoolRepo: GradeRepository? = null
    private var schoolMeta: Meta? = null
    private var cloudMeta: Meta? = null

    val settings = settingsStore.state
    val savedQq: String
        get() = accountStore.savedQq

    val savedSchoolLink: String
        get() = settingsStore.schoolLink

    private val _state = MutableStateFlow(UiState())
    val state: StateFlow<UiState> = _state.asStateFlow()

    private val _answer = MutableStateFlow(AnswerState())
    val answer: StateFlow<AnswerState> = _answer.asStateFlow()

    init {
        // 启动即尝试上一次保存的分析链接；已登录 QQ 时由云端流程自动重绑。
        val savedLink = settingsStore.schoolLink
        if (accountStore.token == null && savedLink.isNotBlank()) {
            submitLink(savedLink)
        }
    }

    private var requestId = 0
    private var answerRequestId = 0
    private var answerJob: Job? = null

    // ── 入口 ─────────────────────────────────────────────
    /** 门禁统一入口：数字当 QQ，链接当成绩链接。 */
    /** 云笺 OAuth 登录入口（浏览器打开，回调走 yizhongbang:// 深链）。 */
    val oauthStartUrl: String
        get() = BuildConfig.CLOUD_BASE_URL.trimEnd('/') + "/oauth/start?device=" +
            java.net.URLEncoder.encode(accountStore.deviceId, "UTF-8")

    /** OAuth 回调：服务端已换好令牌，这里只负责落盘并加载资料。 */
    fun completeOAuth(uri: android.net.Uri?) {
        val token = uri?.getQueryParameter("token") ?: return
        val qq = uri.getQueryParameter("qq").orEmpty()
        accountStore.saveSession(token, qq)
        _state.update { it.copy(busy = true, cloud = true, gateError = null) }
        viewModelScope.launch {
            try {
                val profile = cloud.profile(token)
                applyRemoteSettings(token, profile)
                if (profile.account.status == "active") {
                    openCloud(token, profile)
                } else {
                    _state.update { it.copy(busy = false) }
                    showCloudAccount(profile)
                }
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, gateError = friendly(e)) }
            }
        }
    }

    fun enter(input: String) {
        val text = input.trim()
        when {
            text.isEmpty() -> _state.update { it.copy(gateError = "输入 QQ 号或成绩分析链接") }
            text.matches(Regex("\\d{5,12}")) -> loginCloud(text)
            text.startsWith("http://") || text.startsWith("https://") -> submitLink(text)
            else -> _state.update { it.copy(gateError = "QQ 号是 5—12 位数字；链接以 http 开头") }
        }
    }

    fun loginCloud(qq: String) {
        if (_state.value.busy) return
        val clean = qq.trim()
        if (!clean.matches(Regex("\\d{5,12}"))) {
            _state.update { it.copy(gateError = "请输入 5—12 位 QQ 号") }
            return
        }
        _state.update { it.copy(busy = true, gateError = null, cloud = true) }
        viewModelScope.launch {
            try {
                val login = cloud.login(clean, accountStore.deviceId, accountStore.deviceName)
                accountStore.saveSession(login.token, clean)
                _state.update { it.copy(account = login.account, cloud = true) }
                val profile = cloud.profile(login.token)
                applyRemoteSettings(login.token, profile)
                if (profile.account.status == "active") {
                    openCloud(login.token, profile)
                } else {
                    showCloudAccount(profile)
                }
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, gateError = friendly(e)) }
            }
        }
    }

    fun restoreCloudSession(manual: Boolean = false) {
        if (_state.value.busy || (!manual && restoreStarted)) return
        restoreStarted = true
        val token = accountStore.token
        if (token == null) {
            _state.update { it.copy(cloud = savedQq.isNotBlank()) }
            return
        }
        _state.update { it.copy(busy = true, gateError = null, cloud = true) }
        viewModelScope.launch {
            try {
                val profile = cloud.profile(token)
                applyRemoteSettings(token, profile)
                if (profile.account.status == "active") {
                    openCloud(token, profile)
                } else {
                    showCloudAccount(profile)
                }
            } catch (e: Exception) {
                if (e is CloudException && e.httpCode == 401) accountStore.clearSession()
                _state.update {
                    it.copy(
                        busy = false,
                        account = if (e is CloudException && e.httpCode == 401) null else it.account,
                        gateError = friendly(e),
                    )
                }
                val saved = settingsStore.schoolLink
                if (saved.isNotBlank()) submitLink(saved)
            }
        }
    }

    private fun showCloudAccount(profile: ProfileResponse) {
        _state.update {
            it.copy(
                phase = Phase.Gate,
                busy = false,
                cloud = true,
                account = profile.account,
                devices = profile.devices,
                gateError = profile.statusError ?: "账号当前不可用，请稍后重试",
            )
        }
    }

    private suspend fun openCloud(token: String, profile: ProfileResponse) {
        repo.open(cloud.scoreEntryUrl(), cloud.baseUrl, token)
        val meta = runCatching { repo.meta() }.getOrElse { cache.readMeta() ?: throw it }
        cache.writeMeta(meta)
        cloudMeta = meta
        // 成绩走服务器缓存；答题卡直接连一中，等用户补一条教师链接。
        answerRepo = AnswerSheetRepository { SchoolClient() }
        val merged = mergeMeta(meta, schoolMeta) ?: meta
        _state.update {
            it.copy(
                meta = merged,
                demo = false,
                cloud = true,
                account = profile.account,
                devices = profile.devices,
                busy = false,
                phase = Phase.Main,
                gateError = null,
                error = null,
                answerBound = schoolRepo != null && schoolMeta != null,
                answerError = if (schoolRepo != null) null else "答题卡直连一中：在设置里补一条教师链接",
                schoolBound = schoolRepo != null,
            )
        }
        // 先恢复保存的链接，再选考试：selectFirst 会把 busy 置 true，
        // 放到后面会被 bindSchoolLink 的 busy 守卫直接挡掉。
        val savedLink = settingsStore.schoolLink
        if (schoolRepo == null && savedLink.isNotBlank()) {
            bindSchoolLink(savedLink)
        }
        selectFirst(merged)
    }

    private suspend fun applyRemoteSettings(token: String, profile: ProfileResponse) {
        if (profile.prefs.isEmpty()) {
            cloud.saveProfile(token, settingsStore.exportPrefs())
            return
        }
        val themeName = (profile.prefs["theme"] as? JsonPrimitive)?.contentOrNull
        settingsStore.applyRemote(
            theme = themeName?.let { name -> runCatching { AppTheme.valueOf(name) }.getOrNull() },
            dynamicColor = (profile.prefs["dynamic_color"] as? JsonPrimitive)
                ?.contentOrNull?.toBooleanStrictOrNull(),
            amoled = (profile.prefs["amoled"] as? JsonPrimitive)
                ?.contentOrNull?.toBooleanStrictOrNull(),
        )
    }

    fun submitLink(url: String) {
        if (_state.value.busy) return
        if (url.isBlank()) {
            _state.update { it.copy(gateError = "先把成绩链接粘进来") }
            return
        }
        _state.update { it.copy(busy = true, gateError = null) }
        viewModelScope.launch {
            try {
                val session = repo.open(url)
                val meta = runCatching { repo.meta() }.getOrElse { cache.readMeta() ?: throw it }
                cache.writeMeta(meta)

                answerRepo.reset()
                var answerBound = false
                var answerError: String? = null
                val answerSheetUrl = session.answerSheetUrl
                if (answerSheetUrl != null) {
                    try {
                        answerRepo.bind(answerSheetUrl)
                        answerBound = true
                    } catch (e: Exception) {
                        answerError = friendly(e)
                    }
                } else {
                    answerError = "成绩页里没有找到「试卷分析」入口，请换成「成绩分析」那条链接"
                }

                _state.update {
                    it.copy(
                        meta = meta,
                        demo = false,
                        cloud = false,
                        account = null,
                        devices = emptyList(),
                        syncMessage = null,
                        busy = false,
                        phase = Phase.Main,
                        answerBound = answerBound,
                        answerError = answerError,
                    )
                }
                selectFirst(meta)
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, gateError = friendly(e)) }
            }
        }
    }

    /**
     * 云端模式下补一条教师链接：
     * - 答题卡从此直连一中（快），不再经过服务器；
     * - 服务器没有的考试由这条链接现查现用，不回写服务器。
     */
    fun bindSchoolLink(url: String) {
        val clean = url.trim()
        if (_state.value.busy) return
        if (clean.isBlank()) {
            _state.update { it.copy(schoolError = "先把成绩分析链接粘进来") }
            return
        }
        settingsStore.schoolLink = clean
        _state.update { it.copy(busy = true, schoolError = null, gateError = null) }
        viewModelScope.launch {
            try {
                val school = GradeRepository()
                val session = school.open(clean)
                val meta = school.meta()
                val entry = session.answerSheetUrl
                    ?: throw IllegalStateException("链接里没有「试卷分析」入口，请换成成绩分析那条")
                val sheets = AnswerSheetRepository { SchoolClient() }
                sheets.bind(entry)
                schoolRepo = school
                schoolMeta = meta
                settingsStore.schoolLink = clean
                answerRepo = sheets
                val merged = mergeMeta(cloudMeta, meta) ?: meta
                _state.update {
                    it.copy(
                        busy = false,
                        meta = merged,
                        schoolBound = true,
                        schoolError = null,
                        answerBound = true,
                        answerError = null,
                    )
                }
                applyTemplateFor(_state.value.grade, _state.value.exam)
                loadSheet()
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, schoolError = friendly(e)) }
            }
        }
    }

    private fun applyTemplateFor(gradeValue: String, examValue: String) {
        val grade = _state.value.meta?.grades?.firstOrNull { it.value == gradeValue }
        val exam = grade?.exams?.firstOrNull { it.value == examValue }
        val label = answerRepo.applyBuiltin(grade?.label.orEmpty(), exam?.label.orEmpty())
        _state.update { it.copy(answerTemplate = label) }
    }

    fun loadDemo() {
        if (_state.value.busy) return
        viewModelScope.launch {
            try {
                val payload = DemoData.load(getApplication<Application>())
                _state.update {
                    it.copy(
                        phase = Phase.Main,
                        meta = payload.meta,
                        sheet = payload.sheet.copy(cached = true, at = System.currentTimeMillis()),
                        demo = true,
                        cloud = false,
                        account = null,
                        devices = emptyList(),
                        syncMessage = null,
                        answerBound = false,
                        grade = payload.meta.grades.firstOrNull()?.value ?: "",
                        exam = payload.meta.grades.firstOrNull()?.exams?.firstOrNull()?.value ?: "",
                        clazz = payload.meta.grades.firstOrNull()?.classes?.firstOrNull()?.value ?: "",
                        gateError = null,
                        error = null,
                    )
                }
            } catch (e: Exception) {
                _state.update { it.copy(gateError = "示例数据加载失败：${e.message}") }
            }
        }
    }

    private fun selectFirst(meta: Meta) {
        val grade = meta.grades.firstOrNull { it.exams.isNotEmpty() && it.classes.isNotEmpty() }
            ?: meta.grades.firstOrNull()
        if (grade == null) {
            _state.update { it.copy(error = "这个账号没有可查的年级") }
            return
        }
        _state.update {
            it.copy(
                grade = grade.value,
                exam = grade.exams.firstOrNull()?.value ?: "",
                clazz = grade.classes.firstOrNull()?.value ?: "",
                sheet = null,
            )
        }
        loadSheet()
    }

    // ── 取数 ─────────────────────────────────────────────
    fun loadSheet(force: Boolean = false) {
        val snapshot = _state.value
        if (snapshot.exam.isEmpty() || snapshot.clazz.isEmpty()) {
            _state.update { it.copy(error = "这个年级暂时没有考试数据", sheet = null, busy = false) }
            return
        }
        val id = ++requestId
        _state.update { it.copy(busy = true, error = null) }
        viewModelScope.launch {
            val preferSchool = !hasExam(cloudMeta, snapshot.grade, snapshot.exam) &&
                hasExam(schoolMeta, snapshot.grade, snapshot.exam)
            val cacheKey = "${snapshot.grade}|${snapshot.exam}|${snapshot.clazz}"
            if (!force) {
                cache.readSheet(cacheKey)?.let { hit ->
                    if (id == requestId) {
                        _state.update { it.copy(sheet = hit.copy(cached = true), busy = true) }
                    }
                }
            }
            try {
                val sheet = try {
                    if (preferSchool) {
                        (schoolRepo ?: repo).sheet(snapshot.grade, snapshot.exam, snapshot.clazz, force)
                    } else {
                        repo.sheet(snapshot.grade, snapshot.exam, snapshot.clazz, force)
                    }
                } catch (e: Exception) {
                    val fallback = schoolRepo
                    if (!preferSchool && fallback != null) {
                        fallback.sheet(snapshot.grade, snapshot.exam, snapshot.clazz, force)
                    } else {
                        throw e
                    }
                }
                if (id != requestId) return@launch
                cache.writeSheet(cacheKey, sheet)
                applyTemplateFor(snapshot.grade, snapshot.exam)
                _state.update { it.copy(sheet = sheet, busy = false, expanded = emptySet()) }
            } catch (e: Exception) {
                if (id != requestId) return@launch
                val hint = if (schoolRepo == null) {
                    "服务器没有这场考试，可在设置里补一条教师链接"
                } else {
                    friendly(e)
                }
                _state.update { it.copy(busy = false, error = hint, sheet = null) }
            }
        }
    }

    private fun hasExam(meta: Meta?, grade: String, exam: String): Boolean =
        meta?.grades?.firstOrNull { it.value == grade }?.exams?.any { it.value == exam } == true

    private fun mergeMeta(primary: Meta?, extra: Meta?): Meta? {
        if (primary == null) return extra
        if (extra == null) return primary
        val grades = LinkedHashMap<String, Grade>()
        primary.grades.forEach { grades[it.value] = it }
        extra.grades.forEach { grade ->
            val current = grades[grade.value]
            grades[grade.value] = if (current == null) grade else current.copy(
                exams = (current.exams + grade.exams).distinctBy { it.value },
                classes = (current.classes + grade.classes).distinctBy { it.value },
            )
        }
        return primary.copy(grades = grades.values.toList())
    }

    fun refresh() {
        val current = _state.value
        if (current.demo) {
            loadDemo()
            return
        }
        if (current.busy) return
        _state.update { it.copy(busy = true, error = null) }
        viewModelScope.launch {
            try {
                val meta = mergeMeta(repo.meta(force = true), schoolMeta)
                    ?: repo.meta()
                val grade = meta.grades.firstOrNull { it.value == current.grade }
                    ?: meta.grades.firstOrNull { it.exams.isNotEmpty() && it.classes.isNotEmpty() }
                    ?: meta.grades.firstOrNull()
                if (grade == null) throw IllegalStateException("这个账号没有可查的年级")
                val exam = grade.exams.firstOrNull { it.value == current.exam }?.value
                    ?: grade.exams.firstOrNull()?.value ?: ""
                val clazz = grade.classes.firstOrNull { it.value == current.clazz }?.value
                    ?: grade.classes.firstOrNull()?.value ?: ""
                _state.update {
                    it.copy(meta = meta, grade = grade.value, exam = exam, clazz = clazz)
                }
                loadSheet(force = true)
            } catch (e: Exception) {
                _state.update { it.copy(busy = false, error = friendly(e)) }
            }
        }
    }

    fun selectGrade(value: String) {
        if (_state.value.demo) return
        val grade = _state.value.meta?.grades?.firstOrNull { it.value == value } ?: return
        _state.update {
            it.copy(
                grade = value,
                exam = grade.exams.firstOrNull()?.value ?: "",
                clazz = grade.classes.firstOrNull()?.value ?: "",
                sheet = null,
                expanded = emptySet(),
            )
        }
        loadSheet()
    }

    fun selectExam(value: String) {
        if (_state.value.demo) return
        _state.update { it.copy(exam = value, sheet = null, expanded = emptySet()) }
        loadSheet()
    }

    fun selectClass(value: String) {
        if (_state.value.demo) return
        _state.update { it.copy(clazz = value, sheet = null, expanded = emptySet()) }
        loadSheet()
    }

    fun grade(): Grade? = _state.value.meta?.grades?.firstOrNull { it.value == _state.value.grade }

    // ── 界面状态 ─────────────────────────────────────────
    fun setQuery(query: String) = _state.update { it.copy(query = query) }

    fun toggleExpanded(no: String) {
        val current = _state.value.expanded
        _state.update {
            it.copy(expanded = if (current.contains(no)) current - no else current + no)
        }
    }

    fun logout() {
        requestId++
        answerRequestId++
        answerJob?.cancel()
        answerJob = null
        _answer.value = AnswerState()
        val token = accountStore.token
        accountStore.clearSession()
        answerRepo.reset()
        answerRepo = AnswerSheetRepository()
        schoolRepo = null
        schoolMeta = null
        cloudMeta = null
        settingsStore.schoolLink = ""
        _state.value = UiState(phase = Phase.Gate, cloud = false)
        viewModelScope.launch {
            if (token != null) runCatching { cloud.logout(token) }
            repo.reset()
        }
    }

    fun openAnswerSheet(student: Student, subjectIndex: Int) {
        val snapshot = _state.value
        val sheet = snapshot.sheet ?: return
        val subject = sheet.subjects.getOrNull(subjectIndex) ?: return
        val target = AnswerTarget(
            studentNo = student.no,
            studentName = student.name,
            subjectIndex = subjectIndex,
            subject = subject,
            className = sheet.meta?.className ?: "",
        )
        answerJob?.cancel()
        val id = ++answerRequestId
        if (!snapshot.answerBound) {
            _answer.value = AnswerState(
                target = target,
                error = "还没有教师链接：在设置里补一条成绩分析链接后即可看答题卡。",
            )
            return
        }
        _answer.value = AnswerState(target = target, loading = true)
        answerJob = viewModelScope.launch {
            try {
                answerRepo.loadPages(
                    gradeCode = snapshot.grade,
                    studentNo = student.no,
                    studentName = student.name,
                    subject = subject,
                    subjectIndex = subjectIndex,
                    className = target.className,
                ).collect { bytes ->
                    if (id == answerRequestId) {
                        // 取到一页就先显示一页，剩下的继续在后台下载。
                        _answer.update { it.copy(pages = it.pages + bytes) }
                    }
                }
                if (id == answerRequestId) {
                    _answer.update { it.copy(loading = false) }
                }
            } catch (e: kotlinx.coroutines.CancellationException) {
                throw e
            } catch (e: Exception) {
                if (id == answerRequestId) {
                    // 已经拿到的页不清掉，只把错误提示挂上去。
                    _answer.update { it.copy(loading = false, error = friendly(e)) }
                }
            }
        }
    }

    fun switchAnswerSubject(subjectIndex: Int) {
        val target = _answer.value.target ?: return
        if (target.subjectIndex == subjectIndex) return
        val student = _state.value.sheet?.students?.firstOrNull { it.no == target.studentNo } ?: return
        openAnswerSheet(student, subjectIndex)
    }

    fun closeAnswerSheet() {
        answerRequestId++
        answerJob?.cancel()
        answerJob = null
        _answer.value = AnswerState()
    }

    fun retryAnswerSheet() {
        val target = _answer.value.target ?: return
        val student = _state.value.sheet?.students?.firstOrNull { it.no == target.studentNo } ?: return
        openAnswerSheet(student, target.subjectIndex)
    }

    suspend fun exportAllAnswerSheets(): ZipExportResult {
        val target = _answer.value.target
            ?: return ZipExportResult(false, "还没有打开答题卡")
        val sheet = _state.value.sheet
            ?: return ZipExportResult(false, "成绩还没加载好")
        val subjects = sheet.subjects
        if (subjects.isEmpty()) return ZipExportResult(false, "这个年级没有科目")
        val gradeCode = _state.value.grade

        return withContext(Dispatchers.IO) {
            if (Build.VERSION.SDK_INT < 29) {
                return@withContext ZipExportResult(false, "Android 10 以下暂不支持压缩包导出")
            }
            val resolver = getApplication<Application>().contentResolver
            val safeName = target.studentName.replace(Regex("[\\\\/:*?\"<>|]"), "_")
            val displayName = "答题卡_${safeName}_全部科目.zip"
            val values = ContentValues().apply {
                put(MediaStore.MediaColumns.DISPLAY_NAME, displayName)
                put(MediaStore.MediaColumns.MIME_TYPE, "application/zip")
                put(
                    MediaStore.MediaColumns.RELATIVE_PATH,
                    Environment.DIRECTORY_DOWNLOADS + "/一中帮",
                )
                put(MediaStore.MediaColumns.IS_PENDING, 1)
            }
            val uri = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: return@withContext ZipExportResult(false, "无法在下载目录创建压缩包")

            var pageCount = 0
            val failed = mutableListOf<String>()
            try {
                resolver.openOutputStream(uri)?.use { output ->
                    ZipOutputStream(BufferedOutputStream(output)).use { zip ->
                        subjects.forEachIndexed { index, subject ->
                            var subjectPages = 0
                            try {
                                answerRepo.loadPages(
                                    gradeCode = gradeCode,
                                    studentNo = target.studentNo,
                                    studentName = target.studentName,
                                    subject = subject,
                                    subjectIndex = index,
                                    className = target.className,
                                ).collect { bytes ->
                                    val page = subjectPages + 1
                                    val entryName = "${safePart(subject)}/第${"%02d".format(page)}页.jpg"
                                    zip.putNextEntry(ZipEntry(entryName))
                                    zip.write(bytes)
                                    zip.closeEntry()
                                    subjectPages += 1
                                    pageCount += 1
                                }
                            } catch (e: Exception) {
                                // 这个科目取不到就继续导出其他科目。
                            }
                            if (subjectPages == 0) failed += subject
                        }

                        val time = SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.CHINA)
                            .format(Date())
                        val readme = buildString {
                            appendLine("一中帮 · 答题卡导出")
                            appendLine("学生：${target.studentName}")
                            appendLine("班级：${target.className}")
                            appendLine("导出时间：$time")
                            appendLine()
                            appendLine("目录说明：每个科目一个文件夹，里面是按页保存的 JPEG。")
                            appendLine("科目：${subjects.joinToString("、")}")
                            appendLine("成功导出：${subjects.size - failed.size} 科，共 $pageCount 页")
                            if (failed.isNotEmpty()) {
                                appendLine("未导出：${failed.joinToString("、")}")
                            }
                        }
                        zip.putNextEntry(ZipEntry("README.txt"))
                        zip.write(readme.toByteArray(Charsets.UTF_8))
                        zip.closeEntry()
                    }
                } ?: error("无法写入压缩包")

                if (pageCount == 0) {
                    resolver.delete(uri, null, null)
                    return@withContext ZipExportResult(false, "没有取到任何答题卡")
                }

                values.clear()
                values.put(MediaStore.MediaColumns.IS_PENDING, 0)
                resolver.update(uri, values, null, null)
                val suffix = if (failed.isEmpty()) "" else "，${failed.size} 科未取到"
                ZipExportResult(
                    true,
                    "已保存 ${subjects.size - failed.size} 科 / $pageCount 页到下载目录$suffix",
                )
            } catch (e: Exception) {
                runCatching { resolver.delete(uri, null, null) }
                ZipExportResult(false, e.message ?: "导出压缩包失败")
            }
        }
    }

    private fun safePart(text: String): String =
        text.replace(Regex("[\\\\/:*?\"<>|]"), "_").ifBlank { "未命名" }

    fun setTheme(theme: AppTheme) {
        settingsStore.setTheme(theme)
        pushSettings()
    }

    fun setDynamicColor(enabled: Boolean) {
        settingsStore.setDynamicColor(enabled)
        pushSettings()
    }

    fun setAmoled(enabled: Boolean) {
        settingsStore.setAmoled(enabled)
        pushSettings()
    }

    private fun pushSettings() {
        if (!_state.value.cloud) return
        val token = accountStore.token ?: return
        viewModelScope.launch {
            try {
                cloud.saveProfile(token, settingsStore.exportPrefs())
            } catch (e: Exception) {
                _state.update { it.copy(syncMessage = "同步失败：${friendly(e)}") }
            }
        }
    }

    fun syncNow() {
        val token = accountStore.token ?: return
        if (!_state.value.cloud) return
        _state.update { it.copy(syncMessage = "正在同步…") }
        viewModelScope.launch {
            try {
                cloud.saveProfile(token, settingsStore.exportPrefs())
                val profile = cloud.profile(token)
                _state.update {
                    it.copy(
                        account = profile.account,
                        devices = profile.devices,
                        syncMessage = "已同步 · " + SimpleDateFormat("HH:mm", Locale.CHINA).format(Date()),
                    )
                }
            } catch (e: Exception) {
                _state.update { it.copy(syncMessage = "同步失败：${friendly(e)}") }
            }
        }
    }

    private fun friendly(e: Exception): String {
        val text = e.message ?: return "网络不太顺，稍后重试"
        return when {
            text.contains("timeout", ignoreCase = true) -> "连接服务器超时了"
            text.contains("Unable to resolve host", ignoreCase = true) -> "解析不到服务器，检查一下网络"
            else -> text
        }
    }
}

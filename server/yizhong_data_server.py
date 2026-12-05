#!/usr/bin/env python3
"""一中帮「本地数据源」服务端 v2：账号系统 + 只读归档接口。

账号模型（按「注册想法摘要」）：
  - 身份 = QQ 号；一个 QQ 可绑定多台设备；设备码由 App 首次启动生成（UUID），长期不变
  - 登录：POST /api/auth/login (qq, device, name) -> 为该设备签发通行证 token（服务端只存哈希）
  - 新 QQ 默认直接激活；每次数据请求带 X-Yz-Token，管理页可封禁或调整数据范围
  - 范围：all = 看全年级；self = 只看自己（需绑定考号）
  - 跨设备：/api/account/profile 存一份偏好 JSON，换设备登录自动带回
  - 头像：直接用 QQ 官方 qlogo 接口（App 端加载）
GAS 形状接口（供 App 原解析逻辑复用）：
  /SSQ/ScoreSearch/StudentScoreNotice.aspx  GET 下拉页 / POST(btnExport) 成绩单 HTML
  /TPTQ/Handler/StudentPinyinHandler.ashx   q=考号|姓名 -> [{"SchoolNumber": hex}]
  /TPTQ/ShowImage.aspx                      -> JPEG
管理页：/admin/  （管理员口令登录，Cookie 会话）
"""
import hashlib, json, os, pathlib, re, secrets, shutil, sqlite3, subprocess, sys, threading, time, urllib.parse, urllib.request, http.cookies
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(os.environ.get("YZ_DATA_ROOT", "/opt/score-data/城固一中/2026-2027学年上学期/高一期中考试"))
KEY = os.environ.get("YZ_KEY", "")                       # 旧固定密钥：仅本机可用，外部已停用
PORT = int(os.environ.get("YZ_PORT", "8080"))
ADMIN_PW = os.environ.get("YZ_ADMIN_PW", "")
DB_PATH = os.environ.get("YZ_DB", "/opt/score-data/accounts.db")
DEFAULT_STATUS = os.environ.get("YZ_DEFAULT_STATUS", "active")   # active | pending（仅自定义部署）
DEFAULT_SCOPE = os.environ.get("YZ_DEFAULT_SCOPE", "all")         # all | self
TOKEN_TTL = int(os.environ.get("YZ_TOKEN_TTL_DAYS", "90")) * 86400
GRADE_CODE, GRADE_NAME, EXAM_CODE, EXAM_NAME = "04", "高一", "02", "期中考试"
LOCAL = ("127.0.0.1", "::1")
AVATAR = "https://q.qlogo.cn/headimg_dl?dst_uin={qq}&spec=640&img_type=jpg"
MAX_BODY_BYTES = 64 * 1024
MAX_PREFS_BYTES = 4096
ALLOWED_PREFS = {"theme", "dynamic_color", "amoled"}
SITE_ROOT = os.environ.get("YZ_SITE_ROOT", "").strip()
PUBLIC_SITE_FILES = {
    "/": "index.html",
    "/index.html": "index.html",
    "/styles.css": "styles.css",
    "/app.js": "app.js",
    "/assets/icon.png": "assets/icon.png",
    "/assets/fonts/noto-sans-sc.woff2": "assets/fonts/noto-sans-sc.woff2",
    "/assets/fonts/OFL.txt": "assets/fonts/OFL.txt",
}
PUBLIC_SITE_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".png": "image/png",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}


def public_site_file(path):
    """只公开白名单中的官网文件，不开放目录浏览或任何成绩档案。"""
    relative = PUBLIC_SITE_FILES.get(path)
    if not SITE_ROOT or not relative:
        return None
    path = pathlib.Path(SITE_ROOT) / relative
    return path if path.is_file() else None


# ───────────────────────── 归档数据 ─────────────────────────
def safe_name(n):
    n = re.sub(r'[\\/:*?"<>|\s]+', "", n or "")
    return n[:12] or "无名"


def archive_specs():
    """主目录保持原配置；其他考试用 JSON 数组追加，互不改写原始档案。"""
    specs = [{
        "root": ROOT,
        "grade_code": GRADE_CODE,
        "grade_name": GRADE_NAME,
        "exam_code": EXAM_CODE,
        "exam_name": EXAM_NAME,
    }]
    raw = os.environ.get("YZ_EXTRA_ARCHIVES", "").strip()
    if not raw:
        return specs
    configured = json.loads(raw)
    if not isinstance(configured, list):
        raise ValueError("YZ_EXTRA_ARCHIVES 必须是 JSON 数组")
    for item in configured:
        if not isinstance(item, dict):
            raise ValueError("YZ_EXTRA_ARCHIVES 的每一项必须是对象")
        specs.append({
            "root": pathlib.Path(item["root"]),
            "grade_code": str(item["grade_code"]),
            "grade_name": str(item["grade_name"]),
            "exam_code": str(item["exam_code"]),
            "exam_name": str(item["exam_name"]),
        })
    return specs


class Archive:
    """一场考试的一份只读归档，学生索引和答题卡索引均按场隔离。"""

    def __init__(self, root, grade_code, grade_name, exam_code, exam_name):
        self.root = pathlib.Path(root)
        self.grade_code = grade_code
        self.grade_name = grade_name
        self.exam_code = exam_code
        self.exam_name = exam_name
        with open(self.root / "manifest.json", encoding="utf-8") as f:
            manifest = json.load(f)
        self.classes = [(c["代码"] or c["班级"], c["班级"]) for c in manifest["班级"]]
        with open(self.root / "scores.json", encoding="utf-8") as f:
            self.students = json.load(f)["学生"]
        self.by_no, self.by_name, self.no_of = {}, {}, {}
        for student in self.students:
            hit = (student["班级"], student["姓名"])
            self.by_no[str(student["考号"])] = hit
            self.by_name.setdefault(student["姓名"], []).append(hit)
            self.no_of[hit] = str(student["考号"])
        self.student_of = {}
        index_path = self.root / "sheets_index.json"
        if index_path.exists():
            with open(index_path, encoding="utf-8") as f:
                for record in json.load(f)["记录"]:
                    self.student_of[record["studentCode"]] = (record["班级"], record["姓名"])
        self.code_of = {value: key for key, value in self.student_of.items()}
        self.sheets = self.root / "试卷"
        self.raw = self.root / "raw"

    def class_label(self, code):
        for value, name in self.classes:
            if value == code or name == code:
                return name
        return None

    def class_html(self, label, only_no=None):
        path = self.raw / f"{label}.html"
        if not path.exists():
            return None
        html = path.read_text(encoding="utf-8")
        if not only_no:
            return html
        # 第 0 个表是搜索表单，其余每生一表；按位次行的考号格定位。
        tables = list(re.finditer(r"<table\b[^>]*>[\s\S]*?</table>", html, re.I))
        if len(tables) < 2:
            return None
        keep = [tables[0]]
        for table in tables[1:]:
            if re.search(r">\s*%s\s*<" % re.escape(only_no), table.group(0)):
                keep.append(table)
                break
        if len(keep) == 1:
            return None
        return html[:tables[0].start()] + "".join(t.group(0) for t in keep) + html[keep[-1].end():]

    def sheet_path(self, student_code, subject, page):
        hit = self.student_of.get(student_code)
        if not hit:
            return None
        clazz, name = hit
        path = self.sheets / clazz / f"{safe_name(name)}_{student_code[:8]}" / f"{subject}_第{page}面.jpg"
        return path if path.exists() and path.stat().st_size > 1000 else None


class Data:
    def __init__(self):
        self.lock = threading.Lock()
        self.reload()

    def reload(self):
        with self.lock:
            self.archives = [Archive(**spec) for spec in archive_specs()]
            identities = [(a.grade_code, a.exam_code) for a in self.archives]
            if len(identities) != len(set(identities)):
                raise ValueError("归档的年级代码和考试代码组合不能重复")
            self.by_no, self.by_name, self.no_of = {}, {}, {}
            self.student_of, self.code_of = {}, {}
            self.student_count = 0
            for archive in self.archives:
                self.student_count += len(archive.students)
                for number, (clazz, name) in archive.by_no.items():
                    reference = (archive, clazz, name)
                    self.by_no.setdefault(number, reference)
                    self.by_name.setdefault(name, []).append(reference)
                    self.no_of[reference] = number
                for code, (clazz, name) in archive.student_of.items():
                    reference = (archive, clazz, name)
                    self.student_of[code] = reference
                    self.code_of[reference] = code

    def get_archive(self, grade_code="", exam_code=""):
        for archive in self.archives:
            if grade_code and archive.grade_code != grade_code:
                continue
            if exam_code and archive.exam_code != exam_code:
                continue
            return archive
        return None

    def visible_archives(self, scope=None, student_no=""):
        if scope != "self":
            return self.archives
        return [archive for archive in self.archives if student_no in archive.by_no]

    def find_student(self, query, grade_code=""):
        if not query:
            return None
        for archive in self.archives:
            if grade_code and archive.grade_code != grade_code:
                continue
            hit = archive.by_no.get(query) or (archive.by_name.get(query, [None])[0])
            if hit:
                return (archive, hit[0], hit[1])
        return None

    def sheet_path(self, student_code, subject, page):
        reference = self.student_of.get(student_code)
        if not reference:
            return None
        return reference[0].sheet_path(student_code, subject, page)


DATA = Data()


# ───────────────────────── 账号库 ─────────────────────────
class DB:
    def __init__(self, path):
        self.path = path; self.lock = threading.Lock()
        with self._c() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS accounts(id INTEGER PRIMARY KEY, qq TEXT UNIQUE NOT NULL, role TEXT DEFAULT 'user',
                status TEXT DEFAULT 'pending', scope TEXT DEFAULT 'all', student_no TEXT DEFAULT '', note TEXT DEFAULT '',
                created_at INTEGER, last_seen INTEGER);
            CREATE TABLE IF NOT EXISTS devices(id INTEGER PRIMARY KEY, device TEXT NOT NULL, account_id INTEGER NOT NULL,
                name TEXT DEFAULT '', token_hash TEXT UNIQUE NOT NULL, created_at INTEGER, last_seen INTEGER, revoked INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, at INTEGER, account_id INTEGER, qq TEXT, action TEXT, target TEXT, ip TEXT);
            CREATE TABLE IF NOT EXISTS profiles(account_id INTEGER PRIMARY KEY, blob TEXT DEFAULT '');
            """)
            c.commit()

    @contextmanager
    def _c(self):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        try:
            yield c
        finally:
            c.close()

    def q(self, sql, *a, one=False):
        with self.lock, self._c() as c:
            r = c.execute(sql, a).fetchall()
            return (r[0] if r else None) if one else r

    def x(self, sql, *a):
        with self.lock, self._c() as c:
            c.execute(sql, a); c.commit()

    def audit(self, account, action, target="", ip=""):
        qq = account["qq"] if account else None
        aid = account["id"] if account else None
        self.x("INSERT INTO audit(at, account_id, qq, action, target, ip) VALUES(?,?,?,?,?,?)", int(time.time()), aid, qq, action, str(target)[:120], ip)

    def login(self, qq, device, name, ip):
        """同一 QQ 的设备注册与换证在一个事务里完成，原始 token 不落库。"""
        token = secrets.token_hex(32)
        with self.lock, self._c() as c:
            c.execute("BEGIN IMMEDIATE")
            acc = c.execute("SELECT * FROM accounts WHERE qq=?", (qq,)).fetchone()
            created = acc is None
            ts = now()
            if created:
                c.execute("INSERT INTO accounts(qq, status, scope, created_at, last_seen) VALUES(?,?,?,?,?)",
                          (qq, DEFAULT_STATUS, DEFAULT_SCOPE, ts, ts))
                acc = c.execute("SELECT * FROM accounts WHERE qq=?", (qq,)).fetchone()
            if acc["status"] == "banned":
                c.execute("INSERT INTO audit(at, account_id, qq, action, target, ip) VALUES(?,?,?,?,?,?)",
                          (ts, acc["id"], qq, "login_denied", "banned", ip))
                c.commit()
                return acc, None
            # 同一物理设备改绑 QQ 时，旧通行证同时失效。
            c.execute("DELETE FROM devices WHERE device=?", (device,))
            c.execute("INSERT INTO devices(device, account_id, name, token_hash, created_at, last_seen) VALUES(?,?,?,?,?,?)",
                      (device, acc["id"], name, sha(token), ts, ts))
            c.execute("INSERT INTO audit(at, account_id, qq, action, target, ip) VALUES(?,?,?,?,?,?)",
                      (ts, acc["id"], qq, "register" if created else "login", f"{name} {device[:8]}", ip))
            c.commit()
            return acc, token


DB = DB(DB_PATH)


def sha(s): return hashlib.sha256(s.encode()).hexdigest()


def now(): return int(time.time())


_RATE_LOCK = threading.Lock()
_RATE = {}


def allow_request(key, limit=12, window=60):
    """进程级滑动窗口限流，限制登录与口令尝试，不影响正常取图。"""
    ts = time.time()
    with _RATE_LOCK:
        if len(_RATE) > 4096:
            _RATE.clear()
        hits = [hit for hit in _RATE.get(key, []) if ts - hit < window]
        if len(hits) >= limit:
            _RATE[key] = hits
            return False
        hits.append(ts)
        _RATE[key] = hits
        return True


# ───────────────────────── HTML 片段 ─────────────────────────
def page_select(sel=None, scope=None, student_no=""):
    """按当前年级和考试生成下拉框；切换后只暴露这一场考试的班级。"""
    sel = sel or {}
    archives = DATA.visible_archives(scope, student_no)
    grades = []
    for archive in archives:
        item = (archive.grade_code, archive.grade_name)
        if item not in grades:
            grades.append(item)
    requested_grade = sel.get("GradeList", "")
    grade_code = requested_grade if any(code == requested_grade for code, _ in grades) else (grades[0][0] if grades else "")
    candidates = [archive for archive in archives if archive.grade_code == grade_code]
    requested_exam = sel.get("ddlTestType", "")
    archive = next((a for a in candidates if a.exam_code == requested_exam), candidates[0] if candidates else None)

    classes = archive.classes if archive else []
    if archive and scope == "self":
        hit = archive.by_no.get(student_no)
        classes = [(code, name) for code, name in classes if hit and name == hit[0]]
    requested_class = sel.get("ddlClass", "")
    class_code = next((code for code, name in classes if requested_class in (code, name)), classes[0][0] if classes else "")

    def options(items, selected):
        return "".join(
            f'<option value="{http_escape(value)}"{" selected" if value == selected else ""}>{http_escape(label)}</option>'
            for value, label in items
        )

    grade_opts = options(grades, grade_code)
    exam_opts = options([(a.exam_code, a.exam_name) for a in candidates], archive.exam_code if archive else "")
    class_opts = options(classes, class_code)
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>城固一中 成绩综合分析系统 - 本地数据源</title></head><body>
<form method="post" action="StudentScoreNotice.aspx" id="form1">
<input type="hidden" name="__VIEWSTATE" value="local" /><input type="hidden" name="__EVENTVALIDATION" value="" />
<input type="text" name="txtStuCode" value="" /><input type="text" name="hiddenUserID" value="local" />
学校：<select name="ddlSchool" id="ddlSchool"><option value="4360012151">城固一中</option></select>
年级：<select name="GradeList" id="GradeList">{grade_opts}</select>
考试：<select name="ddlTestType" id="ddlTestType">{exam_opts}</select>
班级：<select name="ddlClass" id="ddlClass">{class_opts}</select>
<input type="submit" name="btnSearch" value="查询" /><input type="submit" name="btnExport" value="导出Excel" />
</form></body></html>"""


def http_escape(s): return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


# ───────────────────────── 管理后台扩展：运维数据 ─────────────────────────
START_TS = time.time()
_QQ_LOCK = threading.Lock()
_QQ_CACHE = {}                     # qq -> (nickname, cached_ts)
_QQ_TTL = 7 * 86400
_REL_LOCK = threading.Lock()
_REL_CACHE = {"ts": 0, "data": []}
_UP_LOCK = threading.Lock()
_UP_CACHE = {"ts": 0, "sha": "", "date": ""}


def qq_nicknames(qqs):
    """批量取 QQ 昵称（QQ 空间公开接口，GBK 编码），带进程内缓存，失败静默。"""
    need = [q for q in qqs if q and (q not in _QQ_CACHE or now() - _QQ_CACHE[q][1] > _QQ_TTL)]
    if need:
        with _QQ_LOCK:
            try:
                url = "https://r.qzone.qq.com/fcg-bin/cgi_get_portrait.fcg?uins=" + ",".join(need[:60])
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://user.qzone.qq.com/"})
                raw = urllib.request.urlopen(req, timeout=6).read().decode("gbk", "replace")
                for m in re.finditer(r'"(\d{5,12})":\["[^"]*","([^"]*)"', raw):
                    _QQ_CACHE[m.group(1)] = (m.group(2), now())
            except Exception:
                pass
            for q in need:
                _QQ_CACHE.setdefault(q, ("", now()))
    return {q: _QQ_CACHE.get(q, ("", 0))[0] for q in qqs if q}


def github_releases():
    """GitHub 发行版（带 5 分钟缓存）：给后台展示最新版本与 APK 包。"""
    with _REL_LOCK:
        if now() - _REL_CACHE["ts"] < 300 and _REL_CACHE["data"]:
            return _REL_CACHE["data"]
    try:
        req = urllib.request.Request(
            "https://api.github.com/repos/Youzix-Star/yizhong-bang/releases?per_page=8",
            headers={"User-Agent": "yizhong-admin", "Accept": "application/vnd.github+json"})
        rows = json.load(urllib.request.urlopen(req, timeout=8))
        out = []
        for r in rows:
            apk = next((a for a in r.get("assets", []) if a["name"].lower().endswith(".apk")), None)
            out.append({
                "tag": (r.get("tag_name") or "").lstrip("v"), "name": r.get("name") or r.get("tag_name"),
                "published_at": r.get("published_at"), "notes": (r.get("body") or "")[:400], "url": r.get("html_url"),
                "apk": {"name": apk["name"], "size": apk["size"], "downloads": apk["download_count"],
                        "url": apk["browser_download_url"]} if apk else None,
            })
        _REL_CACHE.update(ts=now(), data=out)
    except Exception:
        pass
    return _REL_CACHE["data"]


def repo_server_commit():
    """仓库里 server/yizhong_data_server.py 的最新提交（1 分钟缓存）。"""
    with _UP_LOCK:
        if now() - _UP_CACHE["ts"] < 60:
            return _UP_CACHE["sha"], _UP_CACHE["date"]
        try:
            req = urllib.request.Request(
                "https://api.github.com/repos/Youzix-Star/yizhong-bang/commits?path=server/yizhong_data_server.py&per_page=1",
                headers={"User-Agent": "yizhong-admin"})
            c = json.load(urllib.request.urlopen(req, timeout=8))[0]
            _UP_CACHE.update(ts=now(), sha=c["sha"], date=c["commit"]["committer"]["date"])
        except Exception:
            pass
        return _UP_CACHE["sha"], _UP_CACHE["date"]


def run_priv(*cmd, timeout=25):
    """以 sudo 跑白名单内的系统命令（依赖 /etc/sudoers.d/yizhong-admin）。"""
    try:
        r = subprocess.run(["sudo", "-n"] + list(cmd), capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stdout or r.stderr).strip()
    except Exception as exc:
        return False, str(exc)


def _sys(args):
    """跑只读系统命令取输出，环境不具备（无 systemctl 等）时静默返回空。"""
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=6).stdout.strip()
    except Exception:
        return ""


def _read_text(name):
    try:
        return pathlib.Path("/opt/score-data", name).read_text(errors="replace").strip()
    except Exception:
        return ""


def read_update_status():
    """自动更新守护的全量状态（只读，不含敏感值）。"""
    sha, date = repo_server_commit()
    baseline, baseline_time = _read_text(".auto_update_state"), _read_text(".auto_update_time")
    reconciled = "RECONCILED=yes" in _read_text("auto_update.env")
    timer = _sys(["systemctl", "is-active", "yizhong-update.timer"])
    log = [l for l in _read_text("auto_update.log").splitlines() if l.strip()][-15:]
    try:
        st = pathlib.Path("/opt/score-data/yizhong_data_server.py").stat()
        deployed = {"size": st.st_size, "mtime": int(st.st_mtime)}
    except Exception:
        deployed = None
    return {"timer": timer, "reconciled": reconciled,
            "baseline": {"sha": baseline[:12], "time": baseline_time},
            "repo": {"sha": (sha or "")[:12], "time": date},
            "pending": bool(sha and baseline and sha != baseline),
            "deployed": deployed, "log": log}


def list_backups():
    """部署备份目录清单（新→旧，前 30 条）。"""
    root = pathlib.Path("/opt/score-data/backups")
    out = []
    try:
        for p in sorted(root.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)[:30]:
            st = p.stat()
            size = st.st_size if p.is_file() else sum(f.stat().st_size for f in p.rglob("*") if f.is_file())
            out.append({"name": p.name, "dir": p.is_dir(), "size": size, "mtime": int(st.st_mtime)})
    except Exception:
        pass
    return out


def server_info():
    """服务器与服务健康数据。"""
    up = int(time.time() - START_TS)
    try:
        disk = shutil.disk_usage("/opt/score-data"); disk_total, disk_free = disk.total, disk.free
    except Exception:
        disk_total = disk_free = 0
    mem_total = mem_avail = 0
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"): mem_total = int(line.split()[1]) * 1024
                elif line.startswith("MemAvailable:"): mem_avail = int(line.split()[1]) * 1024
    except Exception:
        pass
    try:
        load1 = round(os.getloadavg()[0], 2)
    except Exception:
        load1 = 0
    svc = _sys(["systemctl", "is-active", "yizhong-data"])
    return {"uptime": up, "load": load1, "disk_total": disk_total, "disk_free": disk_free,
            "mem_total": mem_total, "mem_avail": mem_avail, "service": svc,
            "archives": [{"grade": a.grade_name, "exam": a.exam_name, "students": len(a.students), "classes": len(a.classes)} for a in DATA.archives]}




ADMIN_HTML = r"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>一中帮 · 管理后台</title>
<style>
:root{
  --bg:#f6f7fb;--surface:#ffffff;--surface2:#eef1f8;--surface3:#e3e7f1;--fg:#1a1c20;--fg2:#5d6370;--outline:#c9ced9;
  --pri:#0b57d0;--on-pri:#fff;--pri-c:#d9e4ff;--on-pri-c:#04275c;
  --ok:#146c2e;--ok-c:#c9f0d3;--warn:#8a5300;--warn-c:#ffe2a8;--bad:#b3261e;--bad-c:#ffdad6;
  --shadow:0 1px 2px rgba(15,20,40,.06),0 2px 8px rgba(15,20,40,.05);--r:16px;
}
[data-theme=dark]{
  --bg:#0f1116;--surface:#191d25;--surface2:#232836;--surface3:#2e3444;--fg:#e6e8ee;--fg2:#a6acbb;--outline:#3c4252;
  --pri:#a8c7ff;--on-pri:#062e6b;--pri-c:#1a4fa0;--on-pri-c:#d9e4ff;
  --ok:#7bd88f;--ok-c:#1b4d2a;--warn:#ffcf8a;--warn-c:#5c3d00;--bad:#ffb3ae;--bad-c:#601410;
  --shadow:0 1px 2px rgba(0,0,0,.4),0 2px 10px rgba(0,0,0,.3);
}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.55 -apple-system,"PingFang SC","MiSans","HarmonyOS Sans","Segoe UI",Roboto,sans-serif;transition:background .25s,color .25s}
svg{fill:currentColor;flex:none}
/* ── 顶栏 ── */
.topbar{position:sticky;top:0;z-index:20;display:flex;align-items:center;gap:10px;height:60px;padding:0 16px;background:color-mix(in srgb,var(--surface) 88%,transparent);backdrop-filter:blur(14px);border-bottom:1px solid color-mix(in srgb,var(--outline) 40%,transparent)}
.topbar h1{font-size:17px;font-weight:600;margin:0;letter-spacing:.2px}
.topbar .sp{flex:1}
.iconbtn{width:40px;height:40px;border-radius:50%;border:0;background:transparent;color:var(--fg2);display:grid;place-items:center;cursor:pointer;transition:background .15s}
.iconbtn:hover{background:var(--surface2);color:var(--fg)}
/* ── 标签页 ── */
.tabs{position:sticky;top:60px;z-index:19;display:flex;gap:4px;padding:8px 12px 0;overflow-x:auto;background:color-mix(in srgb,var(--bg) 92%,transparent);backdrop-filter:blur(12px);scrollbar-width:none}
.tabs::-webkit-scrollbar{display:none}
.tab{flex:none;display:flex;align-items:center;gap:7px;padding:11px 18px;border:0;border-radius:999px;background:transparent;color:var(--fg2);font:500 14px/1 inherit;cursor:pointer;transition:.18s}
.tab svg{width:19px;height:19px}
.tab.on{background:var(--pri-c);color:var(--on-pri-c)}
/* ── 布局 ── */
main{max-width:1080px;margin:0 auto;padding:14px 14px calc(40px + env(safe-area-inset-bottom))}
.grid{display:grid;gap:12px}
.grid.stats{grid-template-columns:repeat(auto-fill,minmax(148px,1fr))}
.grid.two{grid-template-columns:repeat(auto-fit,minmax(330px,1fr))}
@media(max-width:360px){.grid.two{grid-template-columns:1fr}}
/* ── 卡片 ── */
.card{background:var(--surface);border-radius:var(--r);box-shadow:var(--shadow);padding:16px;margin-bottom:12px}
.card h2{display:flex;align-items:center;gap:8px;font-size:15px;font-weight:600;margin:0 0 12px}
.card h2 svg{width:19px;height:19px;color:var(--pri)}
.card h2 .sp{flex:1}
.sub{color:var(--fg2);font-size:12.5px}
/* ── 数据卡 ── */
.stat .num{font-size:30px;font-weight:700;letter-spacing:-.5px;font-variant-numeric:tabular-nums}
.stat .num small{font-size:15px;color:var(--fg2);font-weight:500}
.stat .lbl{color:var(--fg2);font-size:12.5px;margin-top:2px}
.stat.warn .num{color:var(--warn)}.stat.bad .num{color:var(--bad)}.stat.ok .num{color:var(--ok)}
/* ── 按钮 ── */
.btn{display:inline-flex;align-items:center;justify-content:center;gap:7px;height:38px;padding:0 18px;border-radius:999px;border:0;font:500 13.5px/1 inherit;cursor:pointer;transition:.15s;white-space:nowrap}
.btn svg{width:17px;height:17px}
.btn.filled{background:var(--pri);color:var(--on-pri)}.btn.filled:hover{filter:brightness(1.08)}
.btn.tonal{background:var(--pri-c);color:var(--on-pri-c)}
.btn.outline{background:transparent;color:var(--pri);border:1px solid color-mix(in srgb,var(--pri) 55%,transparent)}
.btn.danger{background:var(--bad-c);color:var(--bad)}
.btn.ghost{background:transparent;color:var(--fg2)}
.btn:disabled{opacity:.45;cursor:default;pointer-events:none}
.btn.sm{height:32px;padding:0 13px;font-size:12.5px}
/* ── 徽章 ── */
.chip{display:inline-flex;align-items:center;gap:4px;height:24px;padding:0 10px;border-radius:8px;font-size:12px;font-weight:500;white-space:nowrap}
.chip.ok{background:var(--ok-c);color:var(--ok)}.chip.warn{background:var(--warn-c);color:var(--warn)}
.chip.bad{background:var(--bad-c);color:var(--bad)}.chip.pri{background:var(--pri-c);color:var(--on-pri-c)}
.chip.dim{background:var(--surface2);color:var(--fg2)}
/* ── 输入 ── */
.field{display:flex;align-items:center;gap:8px;height:44px;padding:0 14px;border-radius:14px;background:var(--surface2);border:1px solid transparent;transition:.15s}
.field:focus-within{border-color:var(--pri);background:var(--surface)}
.field svg{width:19px;height:19px;color:var(--fg2)}
.field input{flex:1;min-width:0;border:0;background:transparent;color:var(--fg);font:inherit;outline:0}
.field input::placeholder{color:var(--fg2)}
/* ── 开关（MD3）── */
.switch{position:relative;width:52px;height:32px;flex:none;cursor:pointer}
.switch input{opacity:0;position:absolute;inset:0;margin:0;cursor:pointer}
.switch .tr{position:absolute;inset:0;border-radius:999px;background:var(--surface3);border:2px solid var(--outline);transition:.22s}
.switch .th{position:absolute;top:6px;left:6px;width:20px;height:20px;border-radius:50%;background:var(--outline);transition:.22s;display:grid;place-items:center}
.switch input:checked~.tr{background:var(--pri);border-color:var(--pri)}
.switch input:checked~.th{left:24px;width:24px;height:24px;top:4px;background:var(--on-pri)}
/* ── 用户行 ── */
.urow{display:flex;gap:12px;padding:13px 0;border-top:1px solid color-mix(in srgb,var(--outline) 35%,transparent)}
.urow:first-of-type{border-top:0;padding-top:4px}
.urow img{width:46px;height:46px;border-radius:50%;background:var(--surface2);object-fit:cover;flex:none}
.urow .m{flex:1;min-width:0}
.urow .n{font-weight:600;font-size:14.5px;display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.urow .qq{color:var(--fg2);font-size:12.5px;font-variant-numeric:tabular-nums}
.urow .meta{color:var(--fg2);font-size:12px;margin-top:3px}
.urow .acts{display:flex;gap:7px;flex-wrap:wrap;margin-top:9px}
/* ── 键值行 ── */
.kv{display:flex;justify-content:space-between;gap:12px;padding:9px 0;border-top:1px solid color-mix(in srgb,var(--outline) 30%,transparent);font-size:13.5px}
.kv:first-of-type{border-top:0}
.kv b{font-weight:600;text-align:right;word-break:break-all;font-variant-numeric:tabular-nums}
.kv span{color:var(--fg2);flex:none}
/* ── 表格 ── */
.tblwrap{overflow-x:auto;border-radius:12px}
table{width:100%;border-collapse:collapse;font-size:12.5px;min-width:560px}
th{color:var(--fg2);font-weight:500;text-align:left;padding:8px 10px;border-bottom:1px solid var(--outline);position:sticky;top:0;background:var(--surface)}
td{padding:8px 10px;border-bottom:1px solid color-mix(in srgb,var(--outline) 30%,transparent);word-break:break-all;vertical-align:top}
/* ── 日志框 ── */
.logbox{background:var(--surface2);border-radius:12px;padding:12px 14px;font:12px/1.7 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;max-height:280px;overflow:auto;white-space:pre-wrap;word-break:break-all;color:var(--fg2)}
.logbox .t{color:var(--fg);opacity:.65}
/* ── 进度条 ── */
.bar{height:8px;border-radius:999px;background:var(--surface3);overflow:hidden;margin-top:6px}
.bar i{display:block;height:100%;border-radius:999px;background:var(--pri)}
.bar i.ok{background:var(--ok)}.bar i.warn{background:var(--warn)}.bar i.bad{background:var(--bad)}
/* ── 对话框 ── */
.scrim{position:fixed;inset:0;z-index:50;background:rgba(0,0,0,.42);display:grid;place-items:center;padding:24px;opacity:0;pointer-events:none;transition:.18s}
.scrim.show{opacity:1;pointer-events:auto}
.dlg{width:min(400px,100%);background:var(--surface);border-radius:28px;padding:24px;box-shadow:0 12px 40px rgba(0,0,0,.3);transform:scale(.94);transition:.18s}
.scrim.show .dlg{transform:scale(1)}
.dlg h3{margin:0 0 8px;font-size:18px;font-weight:600}
.dlg p{margin:0 0 22px;color:var(--fg2);font-size:13.5px;line-height:1.6}
.dlg .row{display:flex;gap:10px;justify-content:flex-end}
/* ── 小吃条 ── */
#toast{position:fixed;left:50%;bottom:calc(28px + env(safe-area-inset-bottom));transform:translate(-50%,80px);z-index:60;background:var(--fg);color:var(--bg);padding:11px 20px;border-radius:12px;font-size:13.5px;box-shadow:0 6px 24px rgba(0,0,0,.28);transition:.25s;max-width:86vw}
#toast.show{transform:translate(-50%,0)}
/* ── 登录 ── */
#login{min-height:100vh;display:grid;place-items:center;padding:24px}
#login .box{width:min(380px,100%);background:var(--surface);border-radius:28px;box-shadow:var(--shadow);padding:32px 26px;text-align:center}
#login .logo{width:64px;height:64px;border-radius:20px;background:var(--pri-c);color:var(--on-pri-c);display:grid;place-items:center;margin:0 auto 14px}
#login .logo svg{width:32px;height:32px}
#login h1{font-size:21px;margin:0 0 4px}
#login .sub{margin-bottom:22px}
#login .field{margin-bottom:12px;text-align:left}
.empty{text-align:center;color:var(--fg2);padding:26px 0;font-size:13px}
.mono{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}
.sec{font-size:12.5px;font-weight:600;color:var(--fg2);letter-spacing:.4px;margin:20px 4px -4px;text-transform:uppercase}
</style></head><body>

<div id="login" hidden><div class="box">
  <div class="logo"><svg viewBox="0 0 24 24"><path d="M12 1 3 5v6c0 5.55 3.84 10.74 9 12 5.16-1.26 9-6.45 9-12V5l-9-4zm0 10.99h7c-.53 4.12-3.28 7.79-7 8.94V12H5V6.3l7-3.11v8.8z"/></svg></div>
  <h1>一中帮 · 管理后台</h1><div class="sub">账号 · 更新 · 发行版 · 服务器</div>
  <form id="loginform"><div class="field"><svg viewBox="0 0 24 24"><path d="M18 8h-1V6c0-2.76-2.24-5-5-5S7 3.24 7 6v2H6c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V10c0-1.1-.9-2-2-2zm-6 9c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2zM9 8V6c0-1.66 1.34-3 3-3s3 1.34 3 3v2H9z"/></svg>
  <input type="password" id="pw" placeholder="管理口令" autocomplete="current-password"></div>
  <button class="btn filled" style="width:100%" type="submit">进入后台</button>
  <div class="sub" id="loginmsg" style="margin:10px 0 0;min-height:18px"></div></form>
</div></div>

<div id="shell" hidden>
  <header class="topbar">
    <h1>一中帮 · 管理后台</h1><span class="sp"></span>
    <button class="iconbtn" id="themebtn" title="切换深浅色"><svg width="21" height="21" viewBox="0 0 24 24" id="themeicon"></svg></button>
    <button class="iconbtn" id="refbtn" title="刷新"><svg width="21" height="21" viewBox="0 0 24 24"><path d="M17.65 6.35C16.2 4.9 14.21 4 12 4c-4.42 0-7.99 3.58-7.99 8s3.57 8 7.99 8c3.73 0 6.84-2.55 7.73-6h-2.08c-.82 2.33-3.04 4-5.65 4-3.31 0-6-2.69-6-6s2.69-6 6-6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/></svg></button>
    <button class="iconbtn" id="outbtn" title="退出"><svg width="21" height="21" viewBox="0 0 24 24"><path d="M17 7l-1.41 1.41L18.17 11H8v2h10.17l-2.58 2.58L17 17l5-5zM4 5h8V3H4c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h8v-2H4V5z"/></svg></button>
  </header>
  <nav class="tabs" id="tabs"></nav>
  <main id="view"></main>
</div>

<div class="scrim" id="scrim"><div class="dlg">
  <h3 id="dgtitle"></h3><p id="dgdesc"></p><input id="dgin" style="display:none;width:100%;height:44px;border-radius:12px;border:1px solid var(--outline);background:var(--surface2);color:var(--fg);padding:0 14px;font:inherit;margin-bottom:18px;outline:0">
  <div class="row"><button class="btn ghost" id="dgno">取消</button><button class="btn filled" id="dgyes">确定</button></div>
</div></div>
<div id="toast"></div>

<script>
"use strict";
const $=s=>document.querySelector(s), esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const I={
 dash:'<svg viewBox="0 0 24 24"><path d="M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z"/></svg>',
 users:'<svg viewBox="0 0 24 24"><path d="M16 11c1.66 0 2.99-1.34 2.99-3S17.66 5 16 5c-1.66 0-3 1.34-3 3s1.34 3 3 3zm-8 0c1.66 0 2.99-1.34 2.99-3S9.66 5 8 5C6.34 5 5 6.34 5 8s1.34 3 3 3zm0 2c-2.33 0-7 1.17-7 3.5V19h14v-2.5c0-2.33-4.67-3.5-7-3.5zm8 0c-.29 0-.62.02-.97.05 1.16.84 1.97 1.97 1.97 3.45V19h6v-2.5c0-2.33-4.67-3.5-7-3.5z"/></svg>',
 up:'<svg viewBox="0 0 24 24"><path d="M17 1.01 7 1c-1.1 0-2 .9-2 2v18c0 1.1.9 2 2 2h10c1.1 0 2-.9 2-2V3c0-1.1-.9-1.99-2-1.99zM17 19H7V5h10v14zm-4-6h3l-4-4-4 4h3v4h2v-4z"/></svg>',
 rel:'<svg viewBox="0 0 24 24"><path d="M23 12l-2.44-2.79.34-3.69-3.61-.82-1.89-3.2L12 2.96 9.09 5.5l-3.61.82.34 3.69L3 12l2.44 2.79-.34 3.69 3.61.82L12 21.04l2.91-2.53 3.61-.82-.34-3.69L23 12zm-12.91 4.72-3.8-3.81 1.48-1.48 2.32 2.33 5.85-5.87 1.48 1.48-7.33 7.35z"/></svg>',
 srv:'<svg viewBox="0 0 24 24"><path d="M20 13H4c-.55 0-1 .45-1 1v6c0 .55.45 1 1 1h16c.55 0 1-.45 1-1v-6c0-.55-.45-1-1-1zM7 19c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2zM20 3H4c-.55 0-1 .45-1 1v6c0 .55.45 1 1 1h16c.55 0 1-.45 1-1V4c0-.55-.45-1-1-1zM7 9c-1.1 0-2-.9-2-2s.9-2 2-2 2 .9 2 2-.9 2-2 2z"/></svg>',
 audit:'<svg viewBox="0 0 24 24"><path d="M19 3h-4.18C14.4 1.84 13.3 1 12 1c-1.3 0-2.4.84-2.82 2H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-7 0c.55 0 1 .45 1 1s-.45 1-1 1-1-.45-1-1 .45-1 1-1zm7 16H5V5h2v3h10V5h2v14z"/></svg>',
 search:'<svg viewBox="0 0 24 24"><path d="M15.5 14h-.79l-.28-.27C15.41 12.59 16 11.11 16 9.5 16 5.91 13.09 3 9.5 3S3 5.91 3 9.5 5.91 16 9.5 16c1.61 0 3.09-.59 4.23-1.57l.27.28v.79l5 4.99L20.49 19l-4.99-5zm-6 0C7.01 14 5 11.99 5 9.5S7.01 5 9.5 5 14 7.01 14 9.5 11.99 14 9.5 14z"/></svg>',
};
const TABS=[["overview","概览",I.dash],["users","用户",I.users],["update","自动更新",I.up],["releases","发行版",I.rel],["server","服务器",I.srv],["audit","审计",I.audit]];
let TAB="overview", NICKS={}, DATA_CACHE={};
const api=async(p,o)=>{const r=await fetch(p,{method:o?"POST":"GET",headers:{"Content-Type":"application/json"},body:o?JSON.stringify(o):undefined});
 if(r.status===401){showLogin();throw new Error("未登录")}
 const j=await r.json().catch(()=>({}));if(!r.ok||j.error)throw new Error(j.message||j.error||("HTTP "+r.status));return j};
const fmtB=b=>b>=1<<30?(b/(1<<30)).toFixed(1)+" GB":b>=1<<20?(b/(1<<20)).toFixed(1)+" MB":(b/1024).toFixed(0)+" KB";
const fmtT=s=>s>=86400?Math.floor(s/86400)+" 天 "+Math.floor(s%86400/3600)+" 时":s>=3600?Math.floor(s/3600)+" 时 "+Math.floor(s%3600/60)+" 分":Math.floor(s/60)+" 分 "+(s%60)+" 秒";
const dt=ts=>ts?new Date(ts*1000).toLocaleString("zh-CN",{hour12:false}):"—";
const iso=t=>t?new Date(t).toLocaleString("zh-CN",{hour12:false}):"—";
let toastTimer;const toast=m=>{const t=$("#toast");t.textContent=m;t.classList.add("show");clearTimeout(toastTimer);toastTimer=setTimeout(()=>t.classList.remove("show"),2600)};
const ask=(title,desc,danger)=>new Promise(res=>{const s=$("#scrim");$("#dgin").style.display="none";$("#dgtitle").textContent=title;$("#dgdesc").textContent=desc;
 const y=$("#dgyes");y.textContent="确定";y.className="btn "+(danger?"danger":"filled");s.classList.add("show");
 $("#dgno").onclick=()=>{s.classList.remove("show");res(false)};
 y.onclick=()=>{s.classList.remove("show");res(true)}});
const askInput=(title,desc,value)=>new Promise(res=>{const s=$("#scrim"),i=$("#dgin");
 $("#dgtitle").textContent=title;$("#dgdesc").textContent=desc;i.style.display="block";i.value=value||"";
 const y=$("#dgyes");y.textContent="保存";y.className="btn filled";s.classList.add("show");setTimeout(()=>i.focus(),90);
 $("#dgno").onclick=()=>{s.classList.remove("show");i.style.display="none";res(null)};
 y.onclick=()=>{const v=i.value.trim();s.classList.remove("show");i.style.display="none";res(v)}});
const stat=(n,l,cls="",icon="")=>`<div class="card stat ${cls}"><div class="num">${n}</div><div class="lbl">${l}</div></div>`;
const chip=(txt,cls)=>`<span class="chip ${cls}">${esc(txt)}</span>`;

/* ── 登录/壳 ── */
function showLogin(){$("#shell").hidden=true;$("#login").hidden=false;$("#pw").focus()}
$("#loginform").onsubmit=async e=>{e.preventDefault();const m=$("#loginmsg");
 try{await api("/admin/api/login",{pw:$("#pw").value});$("#login").hidden=true;$("#shell").hidden=false;$("#pw").value="";boot()}catch(err){m.textContent="口令不对，或尝试太频繁";$("#pw").select()}};
$("#outbtn").onclick=async()=>{await api("/admin/api/logout",{});showLogin()};
$("#refbtn").onclick=()=>{DATA_CACHE={};render()};
$("#themebtn").onclick=()=>{const cur=document.documentElement.dataset.theme||"";
 const next=cur==="dark"?"light":cur==="light"?"":"dark";document.documentElement.dataset.theme=next;
 try{next?localStorage.setItem("yz-theme",next):localStorage.removeItem("yz-theme")}catch(e){}drawTheme()};
function drawTheme(){const dark=document.documentElement.dataset.theme==="dark"||( !document.documentElement.dataset.theme&&matchMedia("(prefers-color-scheme:dark)").matches);
 $("#themeicon").innerHTML=dark?'<path d="M12 3c-4.97 0-9 4.03-9 9s4.03 9 9 9 9-4.03 9-9c0-.46-.04-.92-.1-1.36-.98 1.37-2.58 2.26-4.4 2.26-2.98 0-5.4-2.42-5.4-5.4 0-1.81.89-3.42 2.26-4.4-.44-.06-.9-.1-1.36-.1z"/>':'<path d="M12 7c-2.76 0-5 2.24-5 5s2.24 5 5 5 5-2.24 5-5-2.24-5-5-5zm9 5h-2.07c-.44-3.59-3.34-6.49-6.93-6.93V3h-2v2.07C6.41 5.51 3.51 8.41 3.07 12H1v2h2.07c.44 3.59 3.34 6.49 6.93 6.93V23h2v-2.07c3.59-.44 6.49-3.34 6.93-6.93H23v-2h.01z"/>'}
try{const t=localStorage.getItem("yz-theme");if(t)document.documentElement.dataset.theme=t}catch(e){}

function drawTabs(){$("#tabs").innerHTML=TABS.map(([id,label,icon])=>`<button class="tab ${id===TAB?"on":""}" data-tab="${id}">${icon}${label}</button>`).join("");
 $("#tabs").querySelectorAll(".tab").forEach(b=>b.onclick=()=>{TAB=b.dataset.tab;location.hash=TAB;drawTabs();render()})}

async function render(){const v=$("#view");v.innerHTML=`<div class="empty">加载中…</div>`;
 try{await ({overview:rOverview,users:rUsers,update:rUpdate,releases:rReleases,server:rServer,audit:rAudit})[TAB](v)}catch(e){v.innerHTML=`<div class="card"><div class="empty">${esc(e.message||"加载失败")}</div></div>`}}

/* ── 概览 ── */
async function rOverview(v){const d=await api("/admin/api/overview");const s=d.server,u=d.update;
 v.innerHTML=`<div class="grid stats">${stat(d.accounts,"账号总数","")+stat(d.pending,"待审核",d.pending?"warn":"")+stat(d.banned,"已封禁",d.banned?"bad":"")+stat(d.devices,"在线设备")+stat(d.active_today,"今日活跃","ok")+stat(d.today,"今日请求")}</div>
 <div class="grid two" style="margin-top:12px">
  <div class="card"><h2>${I.srv}服务状态${chip(s.service==="active"?"运行中":"异常",s.service==="active"?"ok":"bad")}<span class="sp"></span><button class="btn sm tonal" onclick="go('server')">详情</button></h2>
   <div class="kv"><span>已运行</span><b>${fmtT(s.uptime)}</b></div>
   <div class="kv"><span>系统负载</span><b>${s.load}</b></div>
   <div class="kv"><span>磁盘剩余</span><b>${fmtB(s.disk_free)} / ${fmtB(s.disk_total)}</b></div>
   <div class="kv"><span>内存可用</span><b>${fmtB(s.mem_avail)} / ${fmtB(s.mem_total)}</b></div></div>
  <div class="card"><h2>${I.up}自动更新${chip(u.timer==="active"?"守护中":"已暂停",u.timer==="active"?"ok":"warn")}${u.pending?chip("有新提交待部署","pri"):""}<span class="sp"></span><button class="btn sm tonal" onclick="go('update')">管理</button></h2>
   <div class="kv"><span>线上版本基线</span><b class="mono">${u.baseline.sha||"—"}</b></div>
   <div class="kv"><span>基线时间</span><b>${iso(u.baseline.time)}</b></div>
   <div class="kv"><span>仓库最新</span><b class="mono">${u.repo.sha||"—"}${u.repo.sha&&u.repo.sha!==u.baseline.sha?' <span class="chip pri">待部署</span>':""}</b></div>
   <div class="kv"><span>追平开关</span><b>${u.reconciled?"已打开":"待命"}</b></div></div>
 </div>
 <div class="card"><h2>${I.rel}最新发行版<span class="sp"></span><button class="btn sm tonal" onclick="go('releases')">全部</button></h2>
  ${d.latest_release&&d.latest_release.tag?`<div class="kv"><span>APP 版本</span><b>v${esc(d.latest_release.tag)}</b></div>
  <div class="kv"><span>发布时间</span><b>${iso(d.latest_release.published_at)}</b></div>
  <div class="kv"><span>安装包</span><b>${esc(d.latest_release.apk?d.latest_release.apk.name:"无")} · ${d.latest_release.apk?fmtB(d.latest_release.apk.size):""}</b></div>`:'<div class="empty">暂时取不到 GitHub 数据</div>'}</div>`}
window.go=t=>{TAB=t;location.hash=t;drawTabs();render();window.scrollTo(0,0)};

/* ── 用户 ── */
async function rUsers(v){v.innerHTML=`<div class="field" style="margin-bottom:12px">${I.search}<input id="usearch" placeholder="搜索 QQ / 昵称 / 姓名 / 考号"></div>
 <div class="card"><h2>${I.users}账号列表<span class="sp"></span><span class="sub" id="ucount"></span></h2><div id="ulist"><div class="empty">加载中…</div></div></div>
 <div class="card"><h2>直接添加账号</h2><div class="field"><svg viewBox="0 0 24 24"><path d="M19 13h-6v6h-2v-6H5v-2h6V5h2v6h6v2z"/></svg><input id="newqq" placeholder="输入 QQ 号，直接添加并激活" inputmode="numeric"></div><div class="sub" id="newmsg" style="margin-top:8px;min-height:16px"></div></div>`;
 const accs=await api("/admin/api/accounts");
 const nicks=await api("/admin/api/qqinfo?qqs="+accs.map(a=>a.qq).join(",")).catch(()=>({}));
 const list=$("#ulist");let show=accs;
 const draw=()=>{$("#ucount").textContent=show.length+" 个账号";if(!show.length){list.innerHTML='<div class="empty">还没有人登录过</div>';return}
  list.innerHTML=show.map(a=>{const nick=nicks[a.qq]||"";
   const label=nick||a.note||"";
   return `<div class="urow" data-qq="${esc(a.qq)}" data-note="${esc(a.note||"")}"><img src="https://q1.qlogo.cn/g?b=qq&nk=${esc(a.qq)}&s=100" onerror="this.style.visibility='hidden'">
   <div class="m"><div class="n">${label?esc(label):'<span class="sub">未命名</span>'} ${nick?'<span class="chip dim">昵称</span>':(a.note?'<span class="chip dim">备注</span>':'')} ${chip({pending:"待审核",active:"正常",banned:"已封禁"}[a.status]||a.status,{pending:"warn",active:"ok",banned:"bad"}[a.status]||"dim")}
   ${a.role==="admin"?chip("管理员","pri"):''}${chip(a.scope==="self"?"只看自己"+(a.student_no?" · "+esc(a.student_no):" · 未绑考号"):"看全年级",a.scope==="self"?"pri":"dim")}</div>
   <div class="qq">QQ ${esc(a.qq)}${a.student_name?' · 学生 '+esc(a.student_name):""}</div>
   <div class="meta">设备 ${a.devices} 台 · 注册 ${dt(a.created_at)} · 最近 ${a.last_seen?dt(a.last_seen):"—"}</div>
   ${a.scope==="self"?`<div class="field" style="height:38px;margin-top:8px"><input data-bindq placeholder="输入姓名或考号绑定" value="${esc(a.student_name||"")}"><button class="btn sm tonal" data-bind>绑定</button></div><div class="sub" data-bindres style="margin-top:4px"></div>`:""}
   <div class="acts">
    ${a.status==="pending"?`<button class="btn sm filled" data-act="activate">通过</button>`:""}
    ${a.status!=="banned"?`<button class="btn sm outline" data-act="ban">封禁</button>`:`<button class="btn sm filled" data-act="activate">解封</button>`}
    <button class="btn sm ghost" data-act="${a.scope==="self"?"scope_all":"scope_self"}">${a.scope==="self"?"改为看全年级":"改为只看自己"}</button>
    <button class="btn sm ghost" data-act="${a.role==="admin"?"unadmin":"admin"}">${a.role==="admin"?"取消管理员":"设为管理员"}</button>
    <button class="btn sm ghost" data-act="kick">注销设备</button>
    <button class="btn sm ghost" data-notebtn>备注</button></div></div></div>`}).join("");
  list.querySelectorAll("[data-act]").forEach(b=>b.onclick=async()=>{const qq=b.closest(".urow").dataset.qq;
   try{await api("/admin/api/account",{qq,action:b.dataset.act});toast("已操作");rUsers(v)}catch(e){toast(e.message)}});
  list.querySelectorAll("[data-notebtn]").forEach(b=>b.onclick=async()=>{const row=b.closest(".urow");
   const v=await askInput("设置备注","给这个账号起个名字方便识别（40字内，留空清除）",row.dataset.note);
   if(v===null)return;
   try{await api("/admin/api/account",{qq:row.dataset.qq,action:"note",text:v});toast("备注已保存");rUsers(v)}catch(e){toast(e.message)}});
  list.querySelectorAll("[data-bind]").forEach(b=>b.onclick=async()=>{const row=b.closest(".urow");const qq=row.dataset.qq;
   try{const j=await api("/admin/api/account",{qq,action:"bind",q:row.querySelector("[data-bindq]").value.trim()});toast("已绑定 "+j.name);setTimeout(()=>rUsers(v),500)}catch(e){row.querySelector("[data-bindres]").textContent=e.message}})};
 draw();
 $("#usearch").oninput=e=>{const q=e.target.value.trim().toLowerCase();
  show=q?accs.filter(a=>(a.qq+(nicks[a.qq]||"")+(a.note||"")+(a.student_name||"")+(a.student_no||"")).toLowerCase().includes(q)):accs;draw()};
 $("#newqq").onkeydown=async e=>{if(e.key!=="Enter")return;const qq=e.target.value.trim();if(!qq)return;
  try{await api("/admin/api/account",{qq,action:"activate"});toast("已添加并激活");rUsers(v)}catch(err){$("#newmsg").textContent=err.message}}}

/* ── 自动更新 ── */
async function rUpdate(v){const [u,bk]=await Promise.all([api("/admin/api/update/status"),api("/admin/api/update/backups")]);
 v.innerHTML=`<div class="card"><h2>${I.up}仓库自动更新
   <span class="sp"></span><label class="switch"><input type="checkbox" id="utimer" ${u.timer==="active"?"checked":""}><span class="tr"></span><span class="th"></span></label></h2>
  <div class="sub" style="margin:-6px 0 8px">每 5 分钟检查一次 GitHub 仓库，服务器代码有新提交时自动备份并部署，失败自动回滚。</div>
  <div class="kv"><span>守护定时器</span><b>${chip(u.timer==="active"?"运行中":"已暂停",u.timer==="active"?"ok":"warn")}</b></div>
  <div class="kv"><span>追平开关</span><b>${u.reconciled?"已打开（仓库即真相源）":"待命（仓库落后线上）"}</b></div>
  <div class="kv"><span>线上版本基线</span><b class="mono">${u.baseline.sha||"—"}</b></div>
  <div class="kv"><span>基线时间</span><b>${iso(u.baseline.time)}</b></div>
  <div class="kv"><span>仓库最新提交</span><b class="mono">${u.repo.sha||"—"}${u.pending?' <span class="chip pri">待部署</span>':""}</b></div>
  <div class="kv"><span>线上部署文件</span><b>${u.deployed?fmtB(u.deployed.size)+" · "+dt(u.deployed.mtime):"—"}</b></div>
  <div style="display:flex;gap:10px;margin-top:14px;flex-wrap:wrap"><button class="btn filled" id="ucheck">立即检查更新</button></div></div>
 <div class="card"><h2>最近日志</h2><div class="logbox" id="ulog">${u.log.length?u.log.map(l=>esc(l)).join("\n"):"（暂无日志，守护静默运行中）"}</div></div>
 <div class="card"><h2>部署备份<span class="sp"></span><span class="sub">每次自动部署前自动备份源码+账号库</span></h2>
  ${bk.length?`<div class="tblwrap"><table><thead><tr><th>备份</th><th>大小</th><th>时间</th></tr></thead><tbody>${bk.map(b=>`<tr><td>${esc(b.name)}${b.dir?' <span class="chip dim">目录</span>':""}</td><td>${fmtB(b.size)}</td><td>${dt(b.mtime)}</td></tr>`).join("")}</tbody></table></div>`:'<div class="empty">还没有备份</div>'}</div>`;
 $("#utimer").onchange=async e=>{const on=e.target.checked;
  if(!on&&!await ask("暂停自动更新？","暂停后仓库更新不会自动部署到服务器，需要手动恢复。",false)){e.target.checked=true;return}
  try{const r=await api("/admin/api/update/timer",{on});toast(r.timer==="active"?"守护已开启":"守护已暂停")}catch(err){toast(err.message)}rUpdate(v)};
 $("#ucheck").onclick=async()=>{const b=$("#ucheck");b.disabled=true;b.textContent="检查中…";
  try{const r=await api("/admin/api/update/check",{});toast(r.status&&r.status.pending?"检查完成：有新提交，已触发部署":"检查完成：已是最新");rUpdate(v)}catch(e){toast("检查失败："+e.message);b.disabled=false;b.textContent="立即检查更新"}}}

/* ── 发行版 ── */
async function rReleases(v){const rs=await api("/admin/api/releases");
 if(!rs.length){v.innerHTML='<div class="card"><div class="empty">暂时取不到 GitHub 数据，稍后再试</div></div>';return}
 const l=rs[0];
 v.innerHTML=`<div class="card"><h2>${I.rel}最新版本<span class="sp"></span>${chip("v"+esc(l.tag),"pri")}</h2>
  <div class="kv"><span>版本名称</span><b>${esc(l.name)}</b></div>
  <div class="kv"><span>发布时间</span><b>${iso(l.published_at)}</b></div>
  ${l.apk?`<div class="kv"><span>安装包</span><b>${esc(l.apk.name)}</b></div><div class="kv"><span>大小 / 下载</span><b>${fmtB(l.apk.size)} · ${l.apk.downloads} 次</b></div>`:""}
  ${l.notes?`<div class="logbox" style="margin-top:10px;max-height:160px">${esc(l.notes)}</div>`:""}
  <div style="display:flex;gap:10px;margin-top:14px;flex-wrap:wrap">
   ${l.apk?`<a class="btn filled" href="${esc(l.apk.url)}" target="_blank" rel="noopener">下载 APK</a>`:""}
   <a class="btn tonal" href="${esc(l.url)}" target="_blank" rel="noopener">打开发行页</a></div></div>
 <div class="card"><h2>历史版本</h2><div class="tblwrap"><table><thead><tr><th>版本</th><th>发布时间</th><th>安装包</th><th>下载</th></tr></thead>
  <tbody>${rs.slice(1).map(r=>`<tr><td><a href="${esc(r.url)}" target="_blank" rel="noopener" style="color:var(--pri)">v${esc(r.tag)}</a></td><td>${iso(r.published_at)}</td><td>${r.apk?fmtB(r.apk.size):"—"}</td><td>${r.apk?r.apk.downloads:"—"}</td></tr>`).join("")}</tbody></table></div></div>`}

/* ── 服务器 ── */
async function rServer(v){const [s,logs]=await Promise.all([api("/admin/api/server/info"),api("/admin/api/server/logs").catch(()=>({lines:[]}))]);
 const dp=s.disk_total?Math.round((s.disk_total-s.disk_free)/s.disk_total*100):0, mp=s.mem_total?Math.round((s.mem_total-s.mem_avail)/s.mem_total*100):0;
 v.innerHTML=`<div class="grid stats">${stat(fmtT(s.uptime).split(" ")[0],"<span style='font-size:15px'>已运行 "+fmtT(s.uptime)+"</span>")+stat(s.load,"系统负载",s.load>2?"warn":"")+stat(dp+"%","磁盘使用",dp>85?"bad":dp>70?"warn":"ok")+stat(mp+"%","内存使用",mp>85?"bad":"")}</div>
 <div class="card" style="margin-top:12px"><h2>${I.srv}数据服务${chip(s.service==="active"?"运行中":"异常",s.service==="active"?"ok":"bad")}</h2>
  <div class="kv"><span>磁盘</span><b>${fmtB(s.disk_free)} 可用 / 共 ${fmtB(s.disk_total)}</b></div><div class="bar"><i class="${dp>85?"bad":dp>70?"warn":"ok"}" style="width:${dp}%"></i></div>
  <div class="kv" style="margin-top:8px"><span>内存</span><b>${fmtB(s.mem_avail)} 可用 / 共 ${fmtB(s.mem_total)}</b></div><div class="bar"><i class="${mp>85?"bad":mp>70?"warn":"ok"}" style="width:${mp}%"></i></div></div>
 <div class="card"><h2>数据归档</h2>${s.archives.map(a=>`<div class="kv"><span>${esc(a.grade)} · ${esc(a.exam)}</span><b>${a.classes} 个班 · ${a.students} 名学生</b></div>`).join("")||'<div class="empty">无</div>'}</div>
 <div class="card"><h2>服务日志<span class="sp"></span><button class="btn sm tonal" onclick="render()">刷新</button></h2>
  <div class="logbox">${logs.lines.length?logs.lines.map(esc).join("\n"):"（暂无日志）"}</div></div>
 <div class="card"><h2 style="color:var(--bad)">危险操作</h2>
  <div class="sub" style="margin-bottom:12px">重启数据服务会断开所有正在查询的用户连接（约 3 秒），管理页也需要重新登录。</div>
  <button class="btn danger" id="srestart">重启数据服务</button></div>`;
 $("#srestart").onclick=async()=>{if(!await ask("重启数据服务？","所有用户的查询会中断几秒，确认继续？",true))return;
  try{await api("/admin/api/server/restart",{});toast("正在重启…")}catch(e){toast(e.message)}}}

/* ── 审计 ── */
async function rAudit(v){const rows=await api("/admin/api/audit");
 const name={login:"登录",register:"注册",logout:"退出",sheet:"查看成绩单",image:"查看答卷图",login_denied:"登录被拒",
  admin_activate:"管理·激活",admin_ban:"管理·封禁",admin_scope_all:"管理·改全年级",admin_scope_self:"管理·改只看自己",
  admin_admin:"管理·设管理员",admin_unadmin:"管理·取消管理员",admin_kick:"管理·注销设备",admin_bind:"管理·绑定学生",
  admin_note:"管理·改备注",admin_update_check:"管理·检查更新",admin_update_timer_on:"管理·开启守护",admin_update_timer_off:"管理·暂停守护",admin_restart:"管理·重启服务"};
 v.innerHTML=`<div class="card"><h2>${I.audit}最近操作<span class="sp"></span><button class="btn sm tonal" onclick="render()">刷新</button></h2>
  ${rows.length?`<div class="tblwrap"><table><thead><tr><th>时间</th><th>QQ</th><th>动作</th><th>对象</th><th>IP</th></tr></thead><tbody>
  ${rows.map(x=>`<tr><td>${dt(x.at)}</td><td>${esc(x.qq||"—")}</td><td>${esc(name[x.action]||x.action)}</td><td>${esc(x.target||"")}</td><td class="mono">${esc(x.ip||"")}</td></tr>`).join("")}</tbody></table></div>`:'<div class="empty">暂无记录</div>'}</div>`}

/* ── 启动 ── */
async function boot(){drawTabs();const h=location.hash.replace("#","");TAB=TABS.some(t=>t[0]===h)?h:"overview";drawTabs();render()}
drawTheme();
(async()=>{try{const r=await fetch("/admin/api/me");if(r.ok){$("#login").hidden=true;$("#shell").hidden=false;boot()}else showLogin()}catch(e){showLogin()}})();
</script></body></html>
"""



# ───────────────────────── HTTP ─────────────────────────
class H(BaseHTTPRequestHandler):
    server_version = "yizhong-local/2.2"
    admin_sessions = set()

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self, fmt, *args):
        sys.stdout.write("%s %s %s\n" % (time.strftime("%H:%M:%S"), self.client_address[0], fmt % args)); sys.stdout.flush()

    def _send(self, code, body, ctype="text/html; charset=utf-8", extra=None):
        if isinstance(body, (dict, list)): body = json.dumps(body, ensure_ascii=False); ctype = "application/json; charset=utf-8"
        if isinstance(body, str): body = body.encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.end_headers(); self.wfile.write(body)

    def _query(self):
        values = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query, keep_blank_values=True, max_num_fields=64)
        return {k: v[0] for k, v in values.items()}

    def _body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("Content-Length 不正确")
        if n < 0 or n > MAX_BODY_BYTES: raise ValueError("请求体过大")
        raw = self.rfile.read(n) if n else b""
        ct = (self.headers.get("Content-Type") or "").lower()
        if "json" in ct:
            try:
                value = json.loads(raw.decode("utf-8") or "{}")
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ValueError("JSON 格式不正确")
            if not isinstance(value, dict): raise ValueError("JSON 顶层必须是对象")
            return value
        values = urllib.parse.parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True, max_num_fields=64)
        return {k: v[0] for k, v in values.items()}

    def _is_local(self): return self.client_address[0] in LOCAL

    def _token_account(self):
        """按通行证找账号；本机可用旧密钥代替（视为管理员）。返回 (account_row, device_row, error_json)"""
        tok = self.headers.get("X-Yz-Token", "")
        if tok:
            if not re.fullmatch(r"[0-9a-fA-F]{64}", tok):
                return None, None, {"error": "unauthorized", "message": "通行证格式不正确，请重新登录"}
            dev = DB.q("SELECT * FROM devices WHERE token_hash=? AND revoked=0", sha(tok), one=True)
            if not dev or (dev["created_at"] + TOKEN_TTL < now()): return None, None, {"error": "unauthorized", "message": "登录已失效，请重新登录"}
            acc = DB.q("SELECT * FROM accounts WHERE id=?", dev["account_id"], one=True)
            if not acc: return None, None, {"error": "unauthorized", "message": "账号不存在"}
            DB.x("UPDATE devices SET last_seen=? WHERE id=?", now(), dev["id"]); DB.x("UPDATE accounts SET last_seen=? WHERE id=?", now(), acc["id"])
            if acc["status"] == "banned": return acc, dev, {"error": "banned", "message": "这个账号已被封禁"}
            if acc["status"] != "active": return acc, dev, {"error": "pending", "message": "QQ %s 已登记，等待管理员审核" % acc["qq"]}
            if acc["scope"] == "self" and not acc["student_no"]: return acc, dev, {"error": "unbound", "message": "账号已通过，但还没绑定考号，请联系管理员"}
            return acc, dev, None
        if self._is_local() and KEY and self.headers.get("X-Yz-Key") == KEY:
            return {"id": 0, "qq": "local", "role": "admin", "status": "active", "scope": "all", "student_no": "", "note": ""}, None, None
        return None, None, {"error": "unauthorized", "message": "请先登录"}

    def do_GET(self): self._route(self._query())

    def do_POST(self):
        try:
            self._route(self._body())
        except ValueError as exc:
            self._send(400, {"error": "bad_request", "message": str(exc)})

    def _route(self, p):
        path = urllib.parse.urlsplit(self.path).path
        if self.command == "GET":
            site_file = public_site_file(path)
            if site_file:
                content_type = PUBLIC_SITE_TYPES.get(site_file.suffix, "application/octet-stream")
                return self._send(200, site_file.read_bytes(), content_type)
        if path == "/health":
            return self._send(200, {"ok": True, "classes": sum(len(a.classes) for a in DATA.archives), "students": DATA.student_count})
        # ── 账号 API ──
        if path == "/api/auth/login": return self._login(p)
        if path == "/api/auth/logout": return self._logout(p)
        if path == "/api/account/profile": return self._profile(p)
        # ── 管理页 ──
        if path.startswith("/admin"): return self._admin(path, p)
        # ── 数据接口（需通行证）──
        acc, dev, err = self._token_account()
        if err: return self._send(401 if err["error"] in ("unauthorized",) else 403, err)
        scope = acc["scope"] if acc["id"] else "all"; student_no = acc["student_no"] if acc["id"] else ""
        if path.endswith("/Default.aspx"):
            return self._send(200, '<!DOCTYPE html><html><head><meta charset="utf-8"></head><body><a href="/SSQ/ScoreSearch/StudentScoreNotice.aspx">成绩查询</a></body></html>', extra={"Set-Cookie": "sy=2026; path=/, tr=1; path=/"})
        if path == "/SSQ/ScoreSearch/StudentScoreNotice.aspx":
            if "btnExport" in p:
                archive = DATA.get_archive(p.get("GradeList", ""), p.get("ddlTestType", ""))
                label = archive.class_label(p.get("ddlClass", "")) if archive else None
                if archive and scope == "self":
                    hit = archive.by_no.get(student_no)
                    label = hit[0] if hit and (label is None or label == hit[0]) else None
                html = archive.class_html(label, student_no if scope == "self" else None) if archive and label else None
                if html:
                    target = f"{archive.grade_name}/{archive.exam_name}/{label}" + ("(self)" if scope == "self" else "")
                    DB.audit(acc, "sheet", target, self.client_address[0]); return self._send(200, html)
                return self._send(404, "<html><body>没有这个班的成绩单</body></html>")
            return self._send(200, page_select(p, scope if acc["id"] else None, student_no))
        if path == "/TPTQ/teacher/SeletedAnswerSheet.aspx":
            return self._send(200, '<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>学生答卷查询（本地数据源）</body></html>')
        if path == "/TPTQ/Handler/StudentPinyinHandler.ashx":
            q = (p.get("q") or "").strip()
            grade_code = p.get("gradeCode", "")
            reference = None
            if scope == "self":
                for archive in DATA.visible_archives(scope, student_no):
                    if grade_code and archive.grade_code != grade_code:
                        continue
                    hit = archive.by_no.get(student_no)
                    if hit and q in (student_no, hit[1]):
                        reference = (archive, hit[0], hit[1])
                        break
            elif q:
                reference = DATA.find_student(q, grade_code)
            code = reference[0].code_of.get((reference[1], reference[2])) if reference else None
            return self._send(200, [{"SchoolNumber": code}] if code else [])
        if path == "/TPTQ/ShowImage.aspx":
            code, sc, subject = p.get("testImageCode", ""), p.get("studentCode", ""), p.get("CouseText", "")
            reference = DATA.student_of.get(sc)
            if scope == "self":
                own = reference[0].by_no.get(student_no) if reference else None
                if not own or (reference[1], reference[2]) != own:
                    return self._send(403, "<html><body>forbidden</body></html>")
            try: page = int(code[-2:])
            except ValueError: page = 1
            f = DATA.sheet_path(sc, subject, page)
            if f:
                DB.audit(acc, "image", f"{sc}/{subject}/{page}", self.client_address[0]); return self._send(200, f.read_bytes(), "image/jpeg")
            return self._send(404, "<html><body>no image</body></html>")
        return self._send(404, "not found", "text/plain")

    # ── 登录 / 退出 / 资料 ──
    def _login(self, p):
        if self.command != "POST": return self._send(405, {"error": "method_not_allowed", "message": "请使用 POST"})
        if not allow_request("login:" + self.client_address[0]):
            return self._send(429, {"error": "rate_limited", "message": "尝试太频繁，请一分钟后再试"})
        qq = str(p.get("qq", "")).strip()
        device = str(p.get("device", "")).strip()
        name = str(p.get("name", "")).strip()[:40]
        if not re.fullmatch(r"\d{5,12}", qq):
            return self._send(400, {"error": "bad_qq", "message": "QQ 号格式不对"})
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", device):
            return self._send(400, {"error": "bad_device", "message": "设备码不对"})
        acc, token = DB.login(qq, device, name, self.client_address[0])
        if token is None:
            return self._send(403, {"error": "banned", "message": "这个 QQ 已被封禁"})
        return self._send(200, {"token": token, "account": self._acc_json(acc)})

    def _logout(self, p):
        if self.command != "POST": return self._send(405, {"error": "method_not_allowed", "message": "请使用 POST"})
        tok = self.headers.get("X-Yz-Token", "")
        if re.fullmatch(r"[0-9a-fA-F]{64}", tok):
            DB.x("UPDATE devices SET revoked=1 WHERE token_hash=?", sha(tok))
            dev = DB.q("SELECT account_id FROM devices WHERE token_hash=?", sha(tok), one=True)
            if dev: DB.audit({"id": dev["account_id"], "qq": ""}, "logout", "", self.client_address[0])
        return self._send(200, {"ok": True})

    def _profile(self, p):
        if self.command not in ("GET", "POST"):
            return self._send(405, {"error": "method_not_allowed"})
        acc, dev, err = self._token_account()
        if err and err["error"] not in ("pending", "unbound"):
            return self._send(401 if err["error"] == "unauthorized" else 403, err)
        if self.command == "GET":
            row = DB.q("SELECT blob FROM profiles WHERE account_id=?", acc["id"], one=True) if acc["id"] else None
            try:
                blob = json.loads(row["blob"]) if row and row["blob"] else {}
            except (json.JSONDecodeError, TypeError):
                blob = {}
            devices = []
            if acc["id"]:
                rows = DB.q("SELECT id, name, created_at, last_seen FROM devices WHERE account_id=? AND revoked=0 AND created_at+?>? ORDER BY last_seen DESC",
                            acc["id"], TOKEN_TTL, now())
                devices = [{"name": r["name"], "created_at": r["created_at"], "last_seen": r["last_seen"],
                            "current": bool(dev and r["id"] == dev["id"])} for r in rows]
            return self._send(200, {"account": self._acc_json(acc), "prefs": blob, "devices": devices,
                                    "status_error": err["message"] if err else None})
        raw = p.get("prefs")
        if not isinstance(raw, dict): return self._send(400, {"error": "bad_prefs", "message": "prefs 必须是对象"})
        if any(k not in ALLOWED_PREFS for k in raw):
            return self._send(400, {"error": "bad_prefs", "message": "包含不支持的设置项"})
        blob = {}
        for key, value in raw.items():
            value = str(value).strip()
            if key == "theme" and value not in ("System", "Light", "Dark"):
                return self._send(400, {"error": "bad_prefs", "message": "主题值不正确"})
            if key in ("dynamic_color", "amoled") and value.lower() not in ("true", "false"):
                return self._send(400, {"error": "bad_prefs", "message": "开关值不正确"})
            blob[key] = value.lower() if key != "theme" else value
        encoded = json.dumps(blob, ensure_ascii=False)
        if len(encoded.encode("utf-8")) > MAX_PREFS_BYTES:
            return self._send(413, {"error": "prefs_too_large", "message": "同步内容过大"})
        if acc["id"]:
            DB.x("INSERT INTO profiles(account_id, blob) VALUES(?,?) ON CONFLICT(account_id) DO UPDATE SET blob=excluded.blob", acc["id"], encoded)
        return self._send(200, {"ok": True})

    @staticmethod
    def _acc_json(a):
        if not a or not a["id"]: return {"qq": "本机", "role": "admin", "status": "active", "scope": "all", "student_no": "", "avatar": ""}
        return {"qq": a["qq"], "role": a["role"], "status": a["status"], "scope": a["scope"], "student_no": a["student_no"], "note": a["note"], "avatar": AVATAR.format(qq=a["qq"])}

    # ── 管理页 ──
    def _admin(self, path, p):
        if path == "/admin/" or path == "/admin":
            return self._send(200, ADMIN_HTML)
        sid = (http.cookies.SimpleCookie(self.headers.get("Cookie"))).get("sid")
        authed = bool(sid and sid.value in H.admin_sessions)
        if path == "/admin/api/login" and self.command == "POST":
            if not allow_request("admin:" + self.client_address[0], limit=8):
                return self._send(429, {"error": "rate_limited", "message": "尝试太频繁，请一分钟后再试"})
            if not ADMIN_PW or not secrets.compare_digest(str(p.get("pw", "")), ADMIN_PW):
                time.sleep(0.6); return self._send(401, {"error": "bad_pw"})
            sid = secrets.token_hex(24); H.admin_sessions.add(sid)
            return self._send(200, {"ok": True}, extra={"Set-Cookie": f"sid={sid}; HttpOnly; Path=/admin; Max-Age=7200; SameSite=Strict"})
        if path == "/admin/api/me": return self._send(200 if authed else 401, {"ok": authed})
        if not authed: return self._send(401, {"error": "unauthorized"})
        if path == "/admin/api/logout" and sid: H.admin_sessions.discard(sid.value); return self._send(200, {"ok": True})
        if path == "/admin/api/accounts":
            rows = DB.q("""SELECT a.*, (SELECT COUNT(*) FROM devices d WHERE d.account_id=a.id AND d.revoked=0) AS devices FROM accounts a ORDER BY created_at DESC""")
            out = []
            for r in rows:
                d = dict(r)
                reference = DATA.by_no.get(d.get("student_no") or "")
                d["student_name"] = reference[2] if reference else ""
                out.append(d)
            return self._send(200, out)
        if path == "/admin/api/audit":
            return self._send(200, [dict(r) for r in DB.q("SELECT * FROM audit ORDER BY id DESC LIMIT 200")])
        if path == "/admin/api/stats":
            g = lambda sql: DB.q(sql, one=True)[0]
            return self._send(200, {"accounts": g("SELECT COUNT(*) FROM accounts"), "pending": g("SELECT COUNT(*) FROM accounts WHERE status='pending'"), "banned": g("SELECT COUNT(*) FROM accounts WHERE status='banned'"),
                                    "devices": g("SELECT COUNT(*) FROM devices WHERE revoked=0"), "today": g("SELECT COUNT(*) FROM audit WHERE at>=%d" % (now() - 86400))})
        if path == "/admin/api/account" and self.command == "POST":
            qq = re.sub(r"\D", "", str(p.get("qq", ""))); action = str(p.get("action", ""))
            acc = DB.q("SELECT * FROM accounts WHERE qq=?", qq, one=True)
            if not acc and action == "activate":
                DB.x("INSERT INTO accounts(qq, status, scope, created_at, last_seen) VALUES(?,?,?,?,?)", qq, "active", DEFAULT_SCOPE, now(), now()); acc = DB.q("SELECT * FROM accounts WHERE qq=?", qq, one=True)
            if not acc: return self._send(404, {"error": "账号不存在"})
            if action == "activate": DB.x("UPDATE accounts SET status='active' WHERE id=?", acc["id"])
            elif action == "ban": DB.x("UPDATE accounts SET status='banned' WHERE id=?", acc["id"]); DB.x("UPDATE devices SET revoked=1 WHERE account_id=?", acc["id"])
            elif action == "scope_all": DB.x("UPDATE accounts SET scope='all' WHERE id=?", acc["id"])
            elif action == "scope_self": DB.x("UPDATE accounts SET scope='self' WHERE id=?", acc["id"])
            elif action == "admin": DB.x("UPDATE accounts SET role='admin', status='active' WHERE id=?", acc["id"])
            elif action == "unadmin": DB.x("UPDATE accounts SET role='user' WHERE id=?", acc["id"])
            elif action == "kick": DB.x("UPDATE devices SET revoked=1 WHERE account_id=?", acc["id"])
            elif action == "note": DB.x("UPDATE accounts SET note=? WHERE id=?", str(p.get("text", ""))[:40], acc["id"])
            elif action == "bind":
                q = str(p.get("q", "")).strip()
                hit = DATA.find_student(q)
                if not hit: return self._send(404, {"error": "没找到这个学生（输考号或姓名）"})
                no = DATA.no_of.get(hit)
                DB.x("UPDATE accounts SET scope='self', student_no=?, note=? WHERE id=?", no, hit[2], acc["id"])
                DB.audit(acc, "admin_bind", f"{hit[0].grade_name}/{hit[2]} {no}", self.client_address[0]); return self._send(200, {"ok": True, "name": hit[2], "no": no})
            else: return self._send(400, {"error": "unknown action"})
            DB.audit(acc, "admin_" + action, "", self.client_address[0]); return self._send(200, {"ok": True})
        # ── 管理后台 v2：运维扩展 ──
        if path == "/admin/api/overview":
            g = lambda sql: DB.q(sql, one=True)[0]
            return self._send(200, {
                "accounts": g("SELECT COUNT(*) FROM accounts"),
                "pending": g("SELECT COUNT(*) FROM accounts WHERE status='pending'"),
                "banned": g("SELECT COUNT(*) FROM accounts WHERE status='banned'"),
                "devices": g("SELECT COUNT(*) FROM devices WHERE revoked=0"),
                "today": g("SELECT COUNT(*) FROM audit WHERE at>=%d" % (now() - 86400)),
                "active_today": g("SELECT COUNT(DISTINCT account_id) FROM audit WHERE at>=%d AND account_id>0" % (now() - 86400)),
                "server": server_info(), "update": read_update_status(),
                "latest_release": (github_releases() or [{}])[0]})
        if path == "/admin/api/qqinfo":
            qqs = [q for q in re.split(r"[^\d]+", str(p.get("qqs", ""))) if q][:60]
            return self._send(200, qq_nicknames(qqs))
        if path == "/admin/api/update/status": return self._send(200, read_update_status())
        if path == "/admin/api/update/backups": return self._send(200, list_backups())
        if path == "/admin/api/update/check" and self.command == "POST":
            ok, msg = run_priv("systemctl", "start", "yizhong-update.service")
            if ok: time.sleep(1.5)
            DB.audit(None, "admin_update_check", "ok" if ok else msg[:100], self.client_address[0])
            return self._send(200 if ok else 500, {"ok": ok, "message": msg, "status": read_update_status()})
        if path == "/admin/api/update/timer" and self.command == "POST":
            on = str(p.get("on", "")).lower() in ("1", "true", "yes")
            if on: ok, msg = run_priv("systemctl", "enable", "--now", "yizhong-update.timer")
            else: ok, msg = run_priv("systemctl", "disable", "--now", "yizhong-update.timer")
            DB.audit(None, "admin_update_timer_" + ("on" if on else "off"), "ok" if ok else msg[:100], self.client_address[0])
            timer = _sys(["systemctl", "is-active", "yizhong-update.timer"])
            return self._send(200 if ok else 500, {"ok": ok, "message": msg, "timer": timer})
        if path == "/admin/api/releases": return self._send(200, github_releases())
        if path == "/admin/api/server/info": return self._send(200, server_info())
        if path == "/admin/api/server/logs":
            out = _sys(["journalctl", "-u", "yizhong-data", "-n", "100", "--no-pager"])
            if not out.strip():
                ok, out = run_priv("journalctl", "-u", "yizhong-data", "-n", "100", "--no-pager")
            return self._send(200, {"lines": out.splitlines()[-100:]})
        if path == "/admin/api/server/restart" and self.command == "POST":
            DB.audit(None, "admin_restart", "", self.client_address[0])
            threading.Timer(0.8, lambda: run_priv("systemctl", "restart", "yizhong-data.service")).start()
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "not found"})


if __name__ == "__main__":
    if not ADMIN_PW: print("!! YZ_ADMIN_PW 未设置，管理页无法登录", flush=True)
    if not (ROOT / "scores.json").exists(): sys.exit(f"数据目录不对: {ROOT}")
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H); srv.daemon_threads = True
    print(f"[yizhong-data] v2 listening on :{PORT} root={ROOT} default_status={DEFAULT_STATUS} default_scope={DEFAULT_SCOPE} accounts={DB.q('SELECT COUNT(*) FROM accounts', one=True)[0]}", flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass

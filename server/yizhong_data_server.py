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
import hashlib, json, os, pathlib, re, secrets, sqlite3, sys, threading, time, urllib.parse, http.cookies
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


# ───────────────────────── 归档数据 ─────────────────────────
def safe_name(n):
    n = re.sub(r'[\\/:*?"<>|\s]+', "", n or "")
    return n[:12] or "无名"


class Data:
    def __init__(self):
        self.lock = threading.Lock(); self.reload()

    def reload(self):
        with self.lock:
            m = json.load(open(ROOT / "manifest.json", encoding="utf-8"))
            self.classes = [(c["代码"] or c["班级"], c["班级"]) for c in m["班级"]]
            students = json.load(open(ROOT / "scores.json", encoding="utf-8"))["学生"]
            self.by_no, self.by_name, self.no_of = {}, {}, {}
            for s in students:
                self.by_no[str(s["考号"])] = (s["班级"], s["姓名"])
                self.by_name.setdefault(s["姓名"], []).append((s["班级"], s["姓名"]))
                self.no_of[(s["班级"], s["姓名"])] = str(s["考号"])
            self.student_of = {}
            ip = ROOT / "sheets_index.json"
            if ip.exists():
                for r in json.load(open(ip, encoding="utf-8"))["记录"]:
                    self.student_of[r["studentCode"]] = (r["班级"], r["姓名"])
            self.code_of = {v: k for k, v in self.student_of.items()}
            self.sheets = ROOT / "试卷"
            self.raw = ROOT / "raw"
            self._raw_cache = {}

    def class_label(self, code):
        for c, n in self.classes:
            if c == code or n == code: return n
        return None

    def class_html(self, label, only_no=None):
        f = self.raw / f"{label}.html"
        if not f.exists(): return None
        html = f.read_text(encoding="utf-8")
        if not only_no: return html
        # 只看自己：第 0 个表是搜索表单，其余每生一表；按位次行的考号格定位
        tables = list(re.finditer(r"<table\b[^>]*>[\s\S]*?</table>", html, re.I))
        if len(tables) < 2: return html
        keep = [tables[0]]
        for t in tables[1:]:
            if re.search(r">\s*%s\s*<" % re.escape(only_no), t.group(0)):
                keep.append(t); break
        if len(keep) == 1: return None
        return html[:tables[0].start()] + "".join(t.group(0) for t in keep) + html[keep[-1].end():]

    def sheet_path(self, student_code, subject, page):
        hit = self.student_of.get(student_code)
        if not hit: return None
        cls, name = hit
        p = self.sheets / cls / f"{safe_name(name)}_{student_code[:8]}" / f"{subject}_第{page}面.jpg"
        return p if p.exists() and p.stat().st_size > 1000 else None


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
    sel = sel or {}
    classes = DATA.classes
    cls_sel = sel.get("ddlClass", "")
    if scope == "self":
        hit = DATA.by_no.get(student_no)
        classes = [(c, n) for c, n in classes if hit and n == hit[0]] or classes[:1]
        cls_sel = classes[0][0]
    opts = "".join(
        f'<option value="{c}"{" selected" if (c == cls_sel or n == cls_sel) or (not cls_sel and i == 0) else ""}>{n}</option>'
        for i, (c, n) in enumerate(classes)
    )
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>城固一中 成绩综合分析系统 - 本地数据源</title></head><body>
<form method="post" action="StudentScoreNotice.aspx" id="form1">
<input type="hidden" name="__VIEWSTATE" value="local" /><input type="hidden" name="__EVENTVALIDATION" value="" />
<input type="text" name="txtStuCode" value="" /><input type="text" name="hiddenUserID" value="local" />
学校：<select name="ddlSchool" id="ddlSchool"><option value="4360012151">城固一中</option></select>
年级：<select name="GradeList" id="GradeList"><option value="{GRADE_CODE}" selected>{GRADE_NAME}</option></select>
考试：<select name="ddlTestType" id="ddlTestType"><option value="{EXAM_CODE}" selected>{EXAM_NAME}</option></select>
班级：<select name="ddlClass" id="ddlClass">{opts}</select>
<input type="submit" name="btnSearch" value="查询" /><input type="submit" name="btnExport" value="导出Excel" />
</form></body></html>"""


def http_escape(s): return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


ADMIN_HTML = r"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>一中帮 · 本地数据源管理</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--fg:#1b1d21;--sub:#7a7f87;--pri:#3482ff;--ok:#2bb673;--warn:#e6a23c;--bad:#e5484d;--line:#eceef1}
@media(prefers-color-scheme:dark){:root{--bg:#0f1113;--card:#181a1e;--fg:#e8eaed;--sub:#9aa0a6;--line:#26292e}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,"PingFang SC","MiSans","HarmonyOS Sans",Segoe UI,Roboto,sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:16px 14px 60px}h1{font-size:20px;margin:8px 0 2px}.sub{color:var(--sub);font-size:13px}
.card{background:var(--card);border-radius:18px;padding:14px 16px;margin-top:14px;box-shadow:0 1px 2px rgba(0,0,0,.04)}
.row{display:flex;align-items:center;gap:12px;padding:10px 0;border-top:1px solid var(--line)}.row:first-child{border-top:0}
.row img{width:42px;height:42px;border-radius:50%;background:var(--line);flex:none}.row .m{flex:1;min-width:0}.row .m b{font-weight:600}.row .m small{display:block;color:var(--sub);font-size:12px;word-break:break-all}
.tag{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;margin-left:6px;vertical-align:1px}.t-pending{background:rgba(230,162,60,.15);color:var(--warn)}.t-active{background:rgba(43,182,115,.15);color:var(--ok)}.t-banned{background:rgba(229,72,77,.15);color:var(--bad)}.t-admin{background:rgba(52,130,255,.15);color:var(--pri)}.t-self{background:rgba(52,130,255,.12);color:var(--pri)}
button,select,input[type=password],input[type=text],input[type=search]{font:inherit;border:1px solid var(--line);background:transparent;color:var(--fg);border-radius:12px;padding:7px 12px}
button{cursor:pointer;background:var(--pri);color:#fff;border:0}button.ghost{background:transparent;color:var(--pri);border:1px solid var(--pri)}button.danger{background:var(--bad)}button.small{padding:4px 10px;font-size:13px}
input{width:100%}form.inline{display:flex;gap:8px;align-items:center}form.inline input{flex:1}
.actions{display:flex;gap:8px;flex-wrap:wrap;margin-top:6px}.actions form{display:flex;gap:6px;align-items:center}
table{width:100%;border-collapse:collapse;font-size:13px}td,th{padding:6px 4px;border-top:1px solid var(--line);text-align:left;vertical-align:top;word-break:break-all}
.hint{color:var(--sub);font-size:12px;margin-top:6px}.sec{font-size:13px;color:var(--sub);margin:18px 4px -6px}
</style></head><body><div class="wrap">
<h1>一中帮 · 本地数据源管理</h1><div class="sub">城固一中 高一期中 · 1496 人 · 账号 / 设备 / 审计</div>
<div id="app"><div class="card">加载中…</div></div>
</div>
<script>
const $=(h)=>{const d=document.createElement('div');d.innerHTML=h;return d.firstElementChild};
async function api(p,o){const r=await fetch(p,{method:o?'POST':'GET',headers:{'Content-Type':'application/json'},body:o?JSON.stringify(o):undefined});if(r.status===401){showLogin();throw new Error('unauthorized')}const j=await r.json().catch(()=>({}));if(!r.ok||j.error)throw new Error(j.error||('HTTP '+r.status));return j}
function showLogin(){const c=$(`<div class="card"><b>管理员登录</b><form class="inline" style="margin-top:10px"><input type="password" id="pw" placeholder="管理口令"><button>进入</button></form><div class="hint" id="msg"></div></div>`);c.querySelector('form').onsubmit=async(e)=>{e.preventDefault();try{await api('/admin/api/login',{pw:c.querySelector('#pw').value});render()}catch(err){c.querySelector('#msg').textContent='口令不对'}return false};document.getElementById('app').replaceChildren(c)}
async function render(){
 let accs,audit,stats;
 try{[accs,audit,stats]=await Promise.all([api('/admin/api/accounts'),api('/admin/api/audit'),api('/admin/api/stats')])}catch(e){return}
 const app=document.getElementById('app');app.replaceChildren();
 app.appendChild($(`<div class="card"><b>总览</b><div class="hint">账号 ${stats.accounts} · 待审核 ${stats.pending} · 设备 ${stats.devices} · 已封 ${stats.banned} · 今日请求 ${stats.today}</div>
   <form class="inline" id="mk" style="margin-top:10px"><input type="text" id="qq" placeholder="直接添加 QQ 号（跳过审核，可选）" inputmode="numeric"><button>添加并激活</button></form><div class="hint" id="mkmsg"></div></div>`));
 app.querySelector('#mk').onsubmit=async(e)=>{e.preventDefault();const q=app.querySelector('#qq').value.trim();try{await api('/admin/api/account',{qq:q,action:'activate'});render()}catch(err){app.querySelector('#mkmsg').textContent=err.message}return false};
 app.appendChild($(`<div class="sec">账号（点“通过”后对方刷新即可用）</div>`));
 const list=$('<div class="card"></div>');
 if(!accs.length)list.appendChild($('<div class="hint">还没有人登录过</div>'));
 for(const a of accs){
   const r=$(`<div class="row"><img src="https://q.qlogo.cn/headimg_dl?dst_uin=${a.qq}&spec=100&img_type=jpg" onerror="this.style.visibility='hidden'"><div class="m"><b>${a.qq}</b>
     <span class="tag t-${a.status}">${{pending:'待审核',active:'正常',banned:'已封'}[a.status]}</span>${a.role==='admin'?'<span class="tag t-admin">管理员</span>':''}<span class="tag ${a.scope==='self'?'t-self':''}">${a.scope==='self'?'只看自己'+(a.student_no?' · '+a.student_no):' · 未绑考号'):'看全年级'}</span>
     <small>设备 ${a.devices} 台 · 注册 ${new Date(a.created_at*1000).toLocaleString('zh-CN')} · 最近 ${a.last_seen?new Date(a.last_seen*1000).toLocaleString('zh-CN'):'—'}</small>
     <form class="inline" data-bind style="margin-top:6px;${a.scope==='self'?'':'display:none'}"><input type="search" data-q placeholder="输入姓名或考号绑定" value="${a.student_name||a.note||''}"><button class="ghost small" type="button" data-dobind>绑定</button></form>
     <div class="hint" data-res></div></div>
     <div class="actions">
       ${a.status==='pending'?'<form><button data-act="activate">通过</button></form>':''}
       ${a.status!=='banned'?'<form><button class="ghost" data-act="ban">封禁</button></form>':'<form><button class="ghost" data-act="activate">解封</button></form>'}
       <form><button class="ghost" data-act="${a.scope==='self'?'scope_all':'scope_self'}">${a.scope==='self'?'改为看全年级':'改为只看自己'}</button></form>
       <form><button class="ghost" data-act="${a.role==='admin'?'unadmin':'admin'}">${a.role==='admin'?'取消管理员':'设为管理员'}</button></form>
       <form><button class="ghost" data-act="kick">注销设备</button></form>
     </div></div>`);
   r.querySelectorAll('button[data-act]').forEach(b=>b.onclick=async()=>{try{await api('/admin/api/account',{qq:a.qq,action:b.dataset.act});render()}catch(err){alert(err.message)}});
   const bind=r.querySelector('[data-dobind]');if(bind)bind.onclick=async()=>{const q=r.querySelector('[data-q]').value.trim();const res=r.querySelector('[data-res]');try{const j=await api('/admin/api/account',{qq:a.qq,action:'bind',q:q});res.textContent='已绑定：'+j.name+'（'+j.no+'）';setTimeout(render,600)}catch(err){res.textContent=err.message}};
   list.appendChild(r);
 }
 app.appendChild(list);
 app.appendChild($(`<div class="sec">最近操作</div>`));
 const tb=$('<div class="card" style="padding:6px 12px"></div>');tb.appendChild($('<table><thead><tr><th>时间</th><th>QQ</th><th>动作</th><th>对象</th><th>IP</th></tr></thead><tbody>'+
   audit.map(x=>`<tr><td>${new Date(x.at*1000).toLocaleString('zh-CN')}</td><td>${x.qq||'—'}</td><td>${x.action}</td><td>${x.target||''}</td><td>${x.ip||''}</td></tr>`).join('')+'</tbody></table>'));
 app.appendChild(tb);
 app.appendChild($(`<div class="hint" style="margin:14px 4px"><a href="#" id="lo" style="color:var(--pri)">退出管理页</a></div>`));app.querySelector('#lo').onclick=async(e)=>{e.preventDefault();await fetch('/admin/api/logout',{method:'POST'});showLogin()};
}
(async()=>{try{await fetch('/admin/api/me');render()}catch(e){showLogin()}})();
</script></body></html>"""


# ───────────────────────── HTTP ─────────────────────────
class H(BaseHTTPRequestHandler):
    server_version = "yizhong-local/2.1"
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
        if path == "/health":
            return self._send(200, {"ok": True, "classes": len(DATA.classes), "students": len(DATA.by_no)})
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
                label = DATA.class_label(p.get("ddlClass", "")) or (DATA.by_no.get(student_no, ("", ""))[0] if scope == "self" else None)
                html = DATA.class_html(label, student_no if scope == "self" else None) if label else None
                if html:
                    DB.audit(acc, "sheet", label + ("(self)" if scope == "self" else ""), self.client_address[0]); return self._send(200, html)
                return self._send(404, "<html><body>没有这个班的成绩单</body></html>")
            return self._send(200, page_select(p, scope if acc["id"] else None, student_no))
        if path == "/TPTQ/teacher/SeletedAnswerSheet.aspx":
            return self._send(200, '<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>学生答卷查询（本地数据源）</body></html>')
        if path == "/TPTQ/Handler/StudentPinyinHandler.ashx":
            q = (p.get("q") or "").strip(); code = None
            if scope == "self":
                hit = DATA.by_no.get(student_no)
                if hit and (q == student_no or q == hit[1]): code = DATA.code_of.get(hit)
            elif q:
                hit = DATA.by_no.get(q) or (DATA.by_name.get(q, [None])[0])
                if hit is None:
                    for no, v in DATA.by_no.items():
                        if q == no or q in v: hit = v; break
                code = DATA.code_of.get(hit) if hit else None
            return self._send(200, [{"SchoolNumber": code}] if code else [])
        if path == "/TPTQ/ShowImage.aspx":
            code, sc, subject = p.get("testImageCode", ""), p.get("studentCode", ""), p.get("CouseText", "")
            if scope == "self":
                mine = DATA.code_of.get(DATA.by_no.get(student_no))
                if not mine or sc != mine: return self._send(403, "<html><body>forbidden</body></html>")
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
                d = dict(r); d["student_name"] = DATA.by_no.get(d.get("student_no") or "", ("", ""))[1]; out.append(d)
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
            elif action == "bind":
                q = str(p.get("q", "")).strip()
                hit = DATA.by_no.get(q) or (DATA.by_name.get(q, [None])[0])
                if not hit: return self._send(404, {"error": "没找到这个学生（输考号或姓名）"})
                no = DATA.no_of.get(hit)
                DB.x("UPDATE accounts SET scope='self', student_no=?, note=? WHERE id=?", no, hit[1], acc["id"])
                DB.audit(acc, "admin_bind", f"{hit[1]} {no}", self.client_address[0]); return self._send(200, {"ok": True, "name": hit[1], "no": no})
            else: return self._send(400, {"error": "unknown action"})
            DB.audit(acc, "admin_" + action, "", self.client_address[0]); return self._send(200, {"ok": True})
        return self._send(404, {"error": "not found"})


if __name__ == "__main__":
    if not ADMIN_PW: print("!! YZ_ADMIN_PW 未设置，管理页无法登录", flush=True)
    if not (ROOT / "scores.json").exists(): sys.exit(f"数据目录不对: {ROOT}")
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), H); srv.daemon_threads = True
    print(f"[yizhong-data] v2 listening on :{PORT} root={ROOT} default_status={DEFAULT_STATUS} default_scope={DEFAULT_SCOPE} accounts={DB.q('SELECT COUNT(*) FROM accounts', one=True)[0]}", flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass

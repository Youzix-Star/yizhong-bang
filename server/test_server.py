#!/usr/bin/env python3
"""离线接口回归：只使用虚构数据，不读取生产数据库或学生档案。"""
import concurrent.futures
import hashlib
import http.client
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import urllib.parse

from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
checks = []


def ok(condition, name):
    if not condition:
        raise AssertionError(name)
    checks.append(name)


with tempfile.TemporaryDirectory(prefix="test-fixture-", dir=ROOT) as temporary:
    base = Path(temporary)
    data = base / "data"
    (data / "raw").mkdir(parents=True)
    (data / "试卷" / "测试班" / "测试学生_ABCDEF12").mkdir(parents=True)
    (data / "manifest.json").write_text(json.dumps({"班级": [{"代码": "01", "班级": "测试班"}]}), encoding="utf-8")
    (data / "scores.json").write_text(json.dumps({"学生": [{"考号": "TEST001", "班级": "测试班", "姓名": "测试学生"}]}), encoding="utf-8")
    (data / "sheets_index.json").write_text(json.dumps({"记录": [{"studentCode": "ABCDEF123456", "班级": "测试班", "姓名": "测试学生"}]}), encoding="utf-8")
    (data / "raw" / "测试班.html").write_text(
        "<html><body><table><tr><td>表单</td></tr></table><table><tr><td>TEST001</td><td>测试学生</td></tr></table></body></html>",
        encoding="utf-8",
    )
    (data / "试卷" / "测试班" / "测试学生_ABCDEF12" / "语文_第1面.jpg").write_bytes(b"\xff\xd8" + b"0" * 1200 + b"\xff\xd9")
    database = base / "accounts.db"
    os.environ.update({
        "YZ_DATA_ROOT": str(data),
        "YZ_DB": str(database),
        "YZ_DEFAULT_SCOPE": "all",
        "YZ_KEY": "test-master-key",
        "YZ_ADMIN_PW": "test-admin-password",
    })
    # 不显式设置状态，验证源码默认值就是注册即激活。
    os.environ.pop("YZ_DEFAULT_STATUS", None)
    spec = importlib.util.spec_from_file_location("yizhong_server_under_test", ROOT / "yizhong_data_server.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.H)
    server.daemon_threads = True
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method, path, payload=None, token=None, raw=None, form=None, headers=None):
        request_headers = dict(headers or {})
        body = raw
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        if form is not None:
            body = urllib.parse.urlencode(form).encode("utf-8")
            request_headers["Content-Type"] = "application/x-www-form-urlencoded"
        if token:
            request_headers["X-Yz-Token"] = token
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        connection.request(method, path, body=body, headers=request_headers)
        response = connection.getresponse()
        content = response.read()
        content_type = response.getheader("Content-Type", "")
        status = response.status
        connection.close()
        if "json" in content_type:
            return status, json.loads(content.decode("utf-8"))
        return status, content

    try:
        status, health = request("GET", "/health")
        ok(status == 200 and health == {"ok": True, "classes": 1, "students": 1}, "健康检查")
        ok(request("GET", "/api/account/profile")[0] == 401, "拒绝无通行证访问")
        ok(request("POST", "/api/auth/login", {"qq": "abc10001", "device": "device-test-0000"})[0] == 400, "严格校验 QQ")
        ok(request("POST", "/api/auth/login", raw=b"{bad json", headers={"Content-Type": "application/json"})[0] == 400, "拒绝非法 JSON")
        ok(request("POST", "/api/auth/login", raw=b"x" * (module.MAX_BODY_BYTES + 1), headers={"Content-Type": "application/json"})[0] == 400, "限制请求体大小")

        status, first = request("POST", "/api/auth/login", {"qq": "10001", "device": "device-test-0001", "name": "测试平板"})
        ok(status == 200 and len(first["token"]) == 64 and first["account"]["avatar"].startswith("https://"), "首设备注册")
        first_token = first["token"]
        status, second = request("POST", "/api/auth/login", {"qq": "10001", "device": "device-test-0002", "name": "测试手机"})
        second_token = second["token"]
        ok(status == 200 and second_token != first_token, "同 QQ 第二设备")
        connection = sqlite3.connect(database)
        try:
            hashes = [row[0] for row in connection.execute("SELECT token_hash FROM devices")]
        finally:
            connection.close()
        ok(first_token not in hashes and second_token not in hashes and hashlib.sha256(first_token.encode()).hexdigest() in hashes, "令牌只存哈希")

        status, profile = request("GET", "/api/account/profile", token=first_token)
        ok(status == 200 and len(profile["devices"]) == 2 and sum(d["current"] for d in profile["devices"]) == 1, "多设备列表与本机标记")
        prefs = {"theme": "Dark", "dynamic_color": "true", "amoled": "false"}
        ok(request("POST", "/api/account/profile", {"prefs": prefs}, token=second_token)[0] == 200, "第二设备保存设置")
        _, other_profile = request("GET", "/api/account/profile", token=first_token)
        ok(other_profile["prefs"] == prefs, "第一设备读取同步设置")
        ok(request("POST", "/api/account/profile", {"prefs": {"theme": "Bad"}}, token=second_token)[0] == 400, "拒绝非法主题")
        ok(request("POST", "/api/account/profile", {"prefs": {"unexpected": "x"}}, token=second_token)[0] == 400, "拒绝未知同步字段")
        ok(request("GET", "/api/account/profile", token="invalid")[0] == 401, "拒绝非法令牌")

        status, body = request("GET", "/SSQ/ScoreSearch/StudentScoreNotice.aspx", token=first_token)
        ok(status == 200 and "高一".encode() in body, "原成绩元数据接口")
        status, body = request("POST", "/SSQ/ScoreSearch/StudentScoreNotice.aspx", form={"ddlClass": "01", "btnExport": "导出Excel"}, token=first_token)
        ok(status == 200 and "TEST001".encode() in body, "原成绩导出表单接口")
        status, body = request("GET", "/TPTQ/Handler/StudentPinyinHandler.ashx?q=TEST001", token=first_token)
        ok(status == 200 and body[0]["SchoolNumber"] == "ABCDEF123456", "原答题卡索引接口")
        query = urllib.parse.urlencode({"testImageCode": "TEST01", "studentCode": "ABCDEF123456", "CouseText": "语文"})
        status, body = request("GET", "/TPTQ/ShowImage.aspx?" + query, token=first_token)
        ok(status == 200 and body.startswith(b"\xff\xd8"), "原答题卡图片接口")
        ok(request("GET", "/SSQ/ScoreSearch/StudentScoreNotice.aspx", headers={"X-Yz-Key": "test-master-key"})[0] == 200, "旧本机密钥兼容")

        ok(request("POST", "/api/auth/logout", token=first_token)[0] == 200, "首设备退出")
        ok(request("GET", "/api/account/profile", token=first_token)[0] == 401, "退出令牌立即失效")
        ok(request("GET", "/api/account/profile", token=second_token)[0] == 200, "退出不影响其他设备")
        status, changed = request("POST", "/api/auth/login", {"qq": "10002", "device": "device-test-0002", "name": "测试手机"})
        ok(status == 200 and request("GET", "/api/account/profile", token=second_token)[0] == 401, "设备改绑后旧令牌失效")

        module.DEFAULT_STATUS = "pending"
        _, pending = request("POST", "/api/auth/login", {"qq": "10003", "device": "device-test-0003", "name": "待审核设备"})
        status, pending_profile = request("GET", "/api/account/profile", token=pending["token"])
        ok(status == 200 and pending_profile["status_error"] and request("GET", "/SSQ/ScoreSearch/StudentScoreNotice.aspx", token=pending["token"])[0] == 403, "待审核可读状态不可取数据")
        module.DEFAULT_STATUS = "active"

        def concurrent_login(index):
            return request("POST", "/api/auth/login", {"qq": "10004", "device": f"device-concurrent-{index}", "name": f"设备{index}"})

        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
            responses = list(executor.map(concurrent_login, range(3)))
        ok(all(response[0] == 200 for response in responses), "并发设备注册")
        _, concurrent_profile = request("GET", "/api/account/profile", token=responses[0][1]["token"])
        ok(len(concurrent_profile["devices"]) == 3, "并发注册无重复或丢失")

        # 登录限流放在最后，避免影响其他用例。
        last_status = 0
        for index in range(14):
            last_status, _ = request("POST", "/api/auth/login", {"qq": "10005", "device": f"device-rate-{index:04d}"})
        ok(last_status == 429, "登录基础限流")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

print(f"SERVER_TEST_OK {len(checks)} checks")
for item in checks:
    print("  ✓ " + item)

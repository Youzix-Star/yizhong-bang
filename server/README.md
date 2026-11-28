# 城固一中 高一期中 成绩+答卷 归档
- 范围：2026-2027 上学期 期中考试，高一 25 班 1496 人
- 成绩：城固一中/2026-2027学年上学期/高一期中考试/scores.csv|json（来源 SSQ 成绩通知单导出页，raw/ 留底 25 个 HTML，xls/ 为原导出文件）
- 答卷：同目录 试卷/<班级>/<姓名_studentCode8>/<科目>_第N面.jpg，共 13447 份 / 26894 页，1600 宽 q70 压缩，8.1GB；索引 sheets_index.json|csv
- 抓取：fetch_scores.py / fetch_sheets.py（TPTQ 列表 + ShowImage），2026-11-28 17:33 ~ 11-29 01:2x，零失败
- 接口：`yizhong-data.service`（`:8080`），源码 `yizhong_data_server.py`。

## 账号接口

- `POST /api/auth/login`：提交 `qq`、随机 `device` 和设备名称，返回当前设备的 `token`。
- `GET /api/account/profile`：读取账号、设备列表和同步设置；`POST` 保存主题等外观设置。
- App 数据请求使用 `X-Yz-Token`；旧的 `X-Yz-Key` 仅保留给服务器本机管理请求，不能写入 APK。
- 新账号默认直接激活并可查询（`YZ_DEFAULT_STATUS=active`、`YZ_DEFAULT_SCOPE=all`），无需管理员审核；管理入口 `/admin/` 仅用于后续封禁或调整权限范围。QQ 号绑定不等于官方 OAuth 或 QQ 所有权验证。
- 部署更新前备份源码，并用 SQLite 在线备份 `accounts.db`；不要删除 WAL 文件来代替备份。

## 回归

```bash
python3 test_server.py
```

测试在 `server/` 下建立并清理虚构数据，不读取生产数据库。当前覆盖 27 项账号、同步、权限和旧接口检查。

# 错误与问题记录

> 开发/调试中遇到的错误与解决方法存档，按日期倒序排列。已解决的标注【已解决】。
> 历史条目 E1、E2 从发布包 `anda_release_20261126.zip` 的 `docs/mistake.md` 合并保留；新条目继续向后追加，不覆盖旧记录。

| # | 日期 | 错误/问题 | 状态 | 索引 |
| - | ---- | --------- | ---- | ---- |
| 7 | 2026-11-27 | 一行命令中 `raise SystemExit(...) if not user else None` 报 `TypeError: exceptions must derive from BaseException` | 【已解决】 | [E7](#e7-2026-11-27--条件表达式中-raise-导致-typeerror已解决) |
| 6 | 2026-11-27 | PowerShell 安全删除守卫阻止删除临时验证脚本 `test/_tmp_user_config_check.py` | 【待处理】 | [E6](#e6-2026-11-27--安全删除守卫阻止删除临时脚本待处理) |
| 5 | 2026-11-27 | 从 `test/` 目录直接运行临时脚本报 `ModuleNotFoundError: No module named 'Backend'` | 【已解决】 | [E5](#e5-2026-11-27--临时脚本路径导致-backend-模块找不到已解决) |
| 4 | 2026-11-27 | `.venv` 解释器与二进制扩展 ABI 不一致，启动报 `ImportError: cannot import name 'ArgsKwargs' from 'pydantic_core._pydantic_core'` | 【已解决】 | [E4](#e4-2026-11-27--venv-解释器与二进制扩展版本不一致已解决) |
| 3 | 2026-11-26 | FastAPI 路由导入验证失败：`ModuleNotFoundError: No module named 'fastapi'` | 【已解决】 | [E3](#e3-2026-11-26--fastapi-路由导入验证失败) |
| 2 | 2026-11-24 | PowerShell 5 内联 `python -c "..."` 含嵌套双引号被吞，报 `SyntaxError: unterminated string literal` | 【已解决】 | [E2](#e2-2026-11-24--powershell-5-内联-python--c-嵌套引号被吞已解决) |
| 1 | 2026-11-24 | `agent_ai.html` 为混合行尾（CRLF 为主 + 少量 LF），Edit 工具对部分多行代码块匹配 "String not found" | 【已解决】 | [E1](#e1-2026-11-24--agent_aihtml-混合行尾导致-edit-匹配失败已解决) |

---

## E7：2026-11-27 · 条件表达式中 `raise` 导致 `TypeError`【已解决】

**现象**：执行一行 Python 命令时写：

```python
raise SystemExit('Test account not found') if not user else None
```

报 `TypeError: exceptions must derive from BaseException`。

**根因**：`raise X if cond else None` 会先求值条件表达式，用户存在时表达式结果为 `None`，等价于 `raise None`，因此报错。

**解决**：改用普通语句，或把 `raise` 放在条件分支中：

```python
if not user:
    raise SystemExit('Test account not found')
```

本次写库命令已按此方式修正并成功执行。

---

## E6：2026-11-27 · 安全删除守卫阻止删除临时脚本【待处理】

**现象**：执行

```powershell
Remove-Item -LiteralPath "D:\Program Files (x86)\Trae_project\Anda\test\_tmp_user_config_check.py" -Force
```

被安全守卫拦截，报 `[safe-delete][SAFE_DELETE_BULK_GUARD_ERROR] bulk delete guard blocked deletion`。

**影响**：临时验证脚本 `test/_tmp_user_config_check.py` 仍留在工作区；不影响项目运行。

**处理建议**：由用户在确认该文件仅为临时验证脚本后手动删除，或在允许删除的环境/权限下重试。

---

## E5：2026-11-27 · 临时脚本路径导致 `Backend` 模块找不到【已解决】

**现象**：执行 `python test/_tmp_user_config_check.py` 报 `ModuleNotFoundError: No module named 'Backend'`。

**根因**：Python 把脚本所在目录 `test/` 作为 `sys.path[0]`，项目根目录没有进入模块搜索路径。

**解决**：在临时脚本顶部加入：

```python
import os
import sys
sys.path.insert(0, os.getcwd())
```

---

## E4：2026-11-27 · `.venv` 解释器与二进制扩展版本不一致【已解决】

**现象**：在虚拟环境执行 `python -m Backend.app` 启动后端时报错：

```text
ImportError: cannot import name 'ArgsKwargs' from 'pydantic_core._pydantic_core' (unknown location)
```

**诊断**：

- `.\.venv\Scripts\python.exe -V` → `Python 3.12.10`，64 位；
- `pip show pydantic pydantic-core fastapi` → `pydantic 2.14.1` / `pydantic_core 2.50.1` / `fastapi 0.159.1`；
- 检查 `.venv\Lib\site-packages\pydantic_core` → 只有 `_pydantic_core.cp311-win_amd64.pyd`，没有 cp312 扩展；
- `pip check` → `pydantic_core`、`charset-normalizer`、`httptools`、`lxml`、`pillow`、`PyYAML`、`SQLAlchemy`、`websockets` 均提示 `not supported on this platform`。

**根因**：虚拟环境里的解释器已是 Python 3.12，但 `site-packages` 中仍保留 Python 3.11 的原生扩展（`.pyd` 文件带 `cp311` 标签），ABI 不匹配导致导入失败。

**解决**：用当前解释器强制重装所有不兼容包，禁用缓存以确保下载 cp312 wheel：

```powershell
& ".\.venv\Scripts\python.exe" -m pip install --force-reinstall --no-cache-dir --no-input -r requirements.txt pydantic pydantic-core charset-normalizer httptools lxml pillow PyYAML SQLAlchemy websockets
```

**验证**：

- `pip check` → `No broken requirements found.`
- `from Backend.app import app` → 导入成功；`app.openapi()['paths']` 包含 `/auth/delete_account`。
- `python -m Backend.app` → 启动成功；`GET http://127.0.0.1:8000/health` → `{"message":"ok"}`。

**预防**：升级/更换 Python 后不要复用旧的 `.venv`，重建虚拟环境再 `pip install -r requirements.txt`；启动后端时优先显式使用 `.venv\Scripts\python.exe`，避免系统 Python 与虚拟环境混用。

---

## E3：2026-11-26 · FastAPI 路由导入验证失败

- **场景**：执行 `python -c "from Backend.app import app; print([r.path for r in app.routes if getattr(r, 'path', '').startswith('/auth')])"`，验证新增 `/auth/delete_account` 路由是否注册成功。
- **错误信息**：`ModuleNotFoundError: No module named 'fastapi'`
- **影响**：当前 Python 解释器未安装项目依赖，无法直接导入 FastAPI 应用；不影响本次源码改动，Python 语法检查和前端脚本语法检查均已通过。
- **状态**：已解决。已在 `.venv` 中安装依赖并完成验证；2026-11-27 又修复了 E4 的 cp311/cp312 ABI 不匹配问题。
- **解决方法**：在项目根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -c "from Backend.app import app; print([r.path for r in app.routes if getattr(r, 'path', '').startswith('/auth')])"
```

---

## E2：2026-11-24 · PowerShell 5 内联 `python -c` 嵌套引号被吞【已解决】

**现象**：`python -c "... conn.execute(\"SELECT ...\").fetchone() ..."` 传给 python 后变成 `conn.execute(" SELECT ... key=schema\)`，报 `SyntaxError: unterminated string literal`。

**根因**：PowerShell 5 对双引号字符串内的 `\"` 转义处理与 bash 不一致，嵌套双引号在传递过程中被剥掉。

**解决**：多行验证逻辑不要内联，用 Write 写临时脚本文件（如 `test/_tmp_xxx.py`）再执行，验证完删除。

---

## E1：2026-11-24 · `agent_ai.html` 混合行尾导致 Edit 匹配失败【已解决】

**现象**：对 `Frontend/pages/agent_ai.html` 做多行 Edit 时反复报 "String to replace not found"，但 Read 显示内容完全一致。

**根因**：文件行尾混杂——主体 CRLF（1539 处）+ 少量 LF（6 处，多为历次工具插入的行）。多行 `old_string` 跨越不同行尾风格的行时精确匹配失败。

**解决**：改用 PowerShell 按行号读取/拼接/写回完成删除；后续若频繁编辑该文件，可统一行尾（如 `dos2unix` 或 VSCode 右下角切换后全选重存）一次治愈。

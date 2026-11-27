# 错误与问题记录

> 开发/调试中遇到的错误与解决方法存档，按日期倒序排列。已解决的标注【已解决】。
> 历史条目 E1、E2 从发布包 `anda_release_20261126.zip` 的 `docs/mistake.md` 合并保留；新条目继续向后追加，不覆盖旧记录。

| # | 日期 | 错误/问题 | 状态 | 索引 |
| - | ---- | --------- | ---- | ---- |
| 15 | 2026-11-27 | 课表识别逻辑耦合、校验过宽且提示词规则不足 | 【已解决】 | [E15](#e15-2026-11-27--课表识别架构与提示词不足已解决) |
| 14 | 2026-11-27 | 课表 OCR 测试样例构造时替换未真正增加单元格 | 【已解决】 | [E14](#e14-2026-11-27--课表测试样例构造错误已解决) |
| 13 | 2026-11-27 | 提醒测试脚本路径层级与 mock 返回类型错误 | 【已解决】 | [E13](#e13-2026-11-27--提醒测试脚本错误已解决) |
| 12 | 2026-11-27 | 提醒时间格式校验过宽且提示词规则覆盖不足 | 【已解决】 | [E12](#e12-2026-11-27--提醒时间校验与提示词不足已解决) |
| 11 | 2026-11-27 | 设置页技能折叠面板与知识库卡片贴边，出现视觉重叠 | 【已解决】 | [E11](#e11-2026-11-27--设置页折叠面板布局重叠已解决) |
| 10 | 2026-11-27 | FastAPI 默认 `/docs` 与业务文档接口冲突，文档中心显示“文档列表读取失败” | 【已解决】 | [E10](#e10-2026-11-27--fastapi-默认-docs-路由冲突已解决) |
| 9 | 2026-11-27 | 数据库迁移验证命令中 PowerShell 引号与 SQLAlchemy 2.x 参数绑定使用错误 | 【已解决】 | [E9](#e9-2026-11-27--数据库迁移验证命令错误已解决) |
| 8 | 2026-11-27 | 删除自定义模型后，对应的 API Key 配置项仍残留（实现错误） | 【已解决】 | [E8](#e8-2026-11-27--删除自定义模型后-api-key-残留已解决) |
| 7 | 2026-11-27 | 一行命令中 `raise SystemExit(...) if not user else None` 报 `TypeError: exceptions must derive from BaseException` | 【已解决】 | [E7](#e7-2026-11-27--条件表达式中-raise-导致-typeerror已解决) |
| 6 | 2026-11-27 | PowerShell 安全删除守卫阻止删除临时验证脚本 `test/_tmp_user_config_check.py` | 【待处理】 | [E6](#e6-2026-11-27--安全删除守卫阻止删除临时脚本待处理) |
| 5 | 2026-11-27 | 从 `test/` 目录直接运行临时脚本报 `ModuleNotFoundError: No module named 'Backend'` | 【已解决】 | [E5](#e5-2026-11-27--临时脚本路径导致-backend-模块找不到已解决) |
| 4 | 2026-11-27 | `.venv` 解释器与二进制扩展 ABI 不一致，启动报 `ImportError: cannot import name 'ArgsKwargs' from 'pydantic_core._pydantic_core'` | 【已解决】 | [E4](#e4-2026-11-27--venv-解释器与二进制扩展版本不一致已解决) |
| 3 | 2026-11-26 | FastAPI 路由导入验证失败：`ModuleNotFoundError: No module named 'fastapi'` | 【已解决】 | [E3](#e3-2026-11-26--fastapi-路由导入验证失败) |
| 2 | 2026-11-24 | PowerShell 5 内联 `python -c "..."` 含嵌套双引号被吞，报 `SyntaxError: unterminated string literal` | 【已解决】 | [E2](#e2-2026-11-24--powershell-5-内联-python--c-嵌套引号被吞已解决) |
| 1 | 2026-11-24 | `agent_ai.html` 为混合行尾（CRLF 为主 + 少量 LF），Edit 工具对部分多行代码块匹配 "String not found" | 【已解决】 | [E1](#e1-2026-11-24--agent_aihtml-混合行尾导致-edit-匹配失败已解决) |

---

## E15：2026-11-27 · 课表识别架构与提示词不足【已解决】

**现象**：课表 OCR 基线测试 29 项中 15 项失败，包括逻辑耦合、无统一评估入口、代码围栏残留、无表格文本被放行、OCR/VLM 提示词规则不足。

**根因**：

- 清洗、归一化、校验、模型调用集中在 `image_understand`，纯逻辑不可独立测试；
- `validate_table_alignment()` 对无表格文本返回 True；
- `sanitize_ocr_output()` 只剥离围栏前缀，不处理尾部 ```；
- HTML 与 VLM JSON 输出没有统一评估入口；
- 提示词缺少“先数表头列数”“不要合并单元格”等明确规则。

**解决**：

- 新增 `tool/course_ocr.py`，抽出纯逻辑并提供 `evaluate_table`、`evaluate_schedule_json`、`evaluate_output`；
- `image_understand` 保留兼容包装，主流程改用统一评估；
- 修复围栏剥离与无表格放行问题；
- 优化 `AI/prompt.json` 中 OCR 与 VLM 提示词。

**验证**：最终测试 29/29 通过，详见 `test/course_orc/doc/results_final.json`。

---

## E14：2026-11-27 · 课表测试样例构造错误【已解决】

**现象**：基线测试中“非空多余单元格不应被删除”用例实际得到 `[8,8,8]`，与预期不一致。

**根因**：构造样例时替换字符串的单元格数量与原片段相同，没有真正增加一个单元格；后续又把额外单元格插在中间，尾随空 td 被正常清理后仍看不出差异。

**解决**：把额外非空单元格放到行尾，并确保替换后该行由 8 列变为 9 列，再验证归一化不会误删非空内容。

**验证**：修正后基线结果与最终结果均稳定生成。

---

## E13：2026-11-27 · 提醒测试脚本错误【已解决】

**现象**：初次执行 `test/reminder/doc/test_reminder_accuracy.py` 时报：

- `ModuleNotFoundError: No module named 'Backend'`；
- 修正路径后又报 `AttributeError: 'types.SimpleNamespace' object has no attribute 'get'`。

**根因**：

- 脚本位于 `test/reminder/doc/`，项目根目录应为 `parents[3]`，初版误写为 `parents[2]`；
- mock 的 `model_router.chat` 返回了 `SimpleNamespace`，而 `set_tool` 期望返回 dict 类型的 message。

**解决**：

- 将 `sys.path` 修正为 `Path(__file__).resolve().parents[3]`；
- mock 返回改为 `{"content": json.dumps(payload, ensure_ascii=False)}`。

**验证**：测试脚本成功执行并输出 `results_initial.json`。

---

## E12：2026-11-27 · 提醒时间校验与提示词不足【已解决】

**现象**：初始测试 39 项中 10 项失败：

- `24:00`、`12:60`、`99:99`、`2026-02-30 10:00` 被时间格式校验接受；
- 提示词缺少上午/下午/晚上映射、相对时间向上取整、重复提醒限制、X月X日识别、多事项澄清、提醒内容去噪等规则。

**根因**：

- `_check_time()` 仅做正则匹配，没有校验小时/分钟范围和日期真实性；
- `REMIND_PROMPT` 规则分散在示例和简短说明中，没有形成完整可执行规则集。

**解决**：

- `_check_time()` 对 `HH:MM` 增加小时 0~23、分钟 0~59 校验；对日期时间使用 `datetime.strptime` 校验；
- 重写 `REMIND_PROMPT`，按输出约束、字段定义、时间规则、内容规则与示例组织；新增 10 条时间规则和 6 条内容规则。

**验证**：优化后测试结果 `39/39` 通过，详见 `test/reminder/doc/results_final.json`。

---

## E11：2026-11-27 · 设置页折叠面板布局重叠【已解决】

**现象**：技能工具管理折叠面板与下方知识库管理卡片贴边，视觉上出现重叠/挤压。

**根因**：

- 折叠面板只设置了 `margin-top`，没有设置 `margin-bottom`，下方卡片也没有上边距，导致两块区域紧贴。
- 折叠面板没有沿用 `.card` 的阴影和内边距；展开后的 `h3`、`p` 仍使用浏览器默认样式，与周围卡片排版不一致。

**解决**：

- 折叠面板改为 `margin: 0 0 16px`，补齐卡片间距。
- 增加与 `.card` 一致的边框、圆角和阴影。
- 展开态标题栏增加底部分隔线与背景色。
- 为折叠区内部 `p`、`h3` 补充与设置页一致的字体、颜色、行高和间距。

**验证**：设置页 JavaScript `node --check` 通过；样式结构与间距配置已确认。

---

## E10：2026-11-27 · FastAPI 默认 `/docs` 路由冲突【已解决】

**现象**：文档中心页面显示“正在读取文档… / 文档列表读取失败”；直接请求后端 `/docs` 返回的是 Swagger UI 的 HTML 页面，不是文档 JSON。

**根因**：FastAPI 默认将 Swagger UI 挂载在 `/docs`，且该路由先于业务路由注册；文档系统也使用 `/docs` 作为列表接口，路径冲突导致前端拿到 HTML，JSON 解析失败。

**解决**：

- 在 `Backend/app.py` 创建 FastAPI 时指定 `docs_url="/api-docs"`、`redoc_url="/api-redoc"`，把 Swagger 页面移走。
- 业务接口继续使用 `/docs` 与 `/docs/{slug}`。
- 前端请求封装增加“非 JSON 内容”和“网络失败”的明确提示，避免只显示笼统错误。

**验证**：`GET /docs` 返回 `application/json`，`code=0`，文档数量为 1；`docs_viewer.js` 通过 `node --check`。

---

## E9：2026-11-27 · 数据库迁移验证命令错误【已解决】

**现象**：验证 user_knowledge_entry 表是否创建时，内联命令先后报 `SyntaxError: '(' was never closed` 和 `sqlalchemy.exc.ArgumentError: List argument must consist only of dictionaries`。

**根因**：

- PowerShell 双引号包裹的 python -c 中又写了未转义的双引号，导致 Python 字符串提前闭合。
- SQLAlchemy 2.x 的 execute(text(...), params) 应以字典传命名参数，传位置元组不符合当前版本要求。

**解决**：

- 内联命令里统一使用单引号包 Python 字符串，避免与 PowerShell 双引号冲突。
- 使用命名参数字典：`text('SELECT name FROM sqlite_master WHERE type=:t AND name=:n')` 配合 `{'t':'table','n':'user_knowledge_entry'}`。

**验证**：重新执行后确认 system_kb_enabled 字段存在、user_knowledge_entry 表已创建。

---

## E8：2026-11-27 · 删除自定义模型后 API Key 残留【已解决】

**现象**：从模型列表删除自定义模型 my-qwen 后，“自定义模型 · my-qwen / 已配置 / 留空保持原值，输入则覆盖”的 API Key 配置项仍然留在设置页。

**根因**：这是实现错误，不是用户操作问题。

- 前端删除按钮只从 `modelConfig.models` 中过滤模型，没有同步移除 `modelConfig.api_keys` 与 `pendingEnvValues` 中对应的 Key。
- 后端 `save_config()` 合并用户密钥时，没有根据新旧 `custom_models` 清理已被删除模型专属的 Key。

**解决**：

- 前端删除自定义模型时，检查是否还有其他模型共用该 `api_key_env`；没有则同步移除 Key 输入框和待保存值。
- 后端保存配置时对比删除前后的自定义模型 Key 集合，清理已删除模型专属的 Key；内置服务 Key 和与模型无关的用户配置保留。
- 多个自定义模型共用同一个 Key 时，最后一个模型删除后才清理。

**验证**：Python 语法检查、设置页 JavaScript `node --check`、用户配置单测均通过；删除自定义模型并保存后对应 Key 被移除，无关 Key 保留。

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

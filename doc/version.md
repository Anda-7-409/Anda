# 版本迭代记录

> 维护约定：新版本追加到“版本记录”顶部，不覆盖历史条目。旧文档未使用正式版本号，历史部分按“日期/阶段”保留；来源为发布包 `anda_release_20261126.zip` 中的 `docs/` 归档。

***

## 版本记录

### 2026-11-27 · 模型成本敏感度评分与问卷上线

#### 本次内容

- `user_model_config` 新增 `cost_sensitivity` 字段（0~10，默认 0）与旧库迁移。
- 新增 `/settings/cost-sensitivity` 查询/保存接口，并注入模型路由上下文。
- 设置页“隐私与数据”新增：
  - 成本敏感度滑块（0~10，默认 0）；
  - 成本容忍度问卷弹窗（1~10），保存后同步滑块。
- `AI/models.json` 所有模型新增 `price` 元数据，默认 0；自定义模型支持填写价格。
- `model_router` 评分升级为：
  - `score = 0.87 × A + 0.13 × S − λ × P`
  - `λ = s × 0.05`
  - `P = min(10, price / 15 × 10)`
- `s=0` 时公式退化为原 `0.87 × A + 0.13 × S`，与现行代码逐位一致。
- 新增 `test/model_ability_weight/test_cost_sensitivity.py`：
  - 14 条单元断言（含 P 饱和分支）；
  - 46 点 × `s ∈ {0,4,5,10}` 三维回放。

#### 验证结果

- 单元断言：14/14 PASS。
- 翻盘阈值样例：`s=0/4` 不翻盘，`s=5/10` 翻盘，与阈值 `s>4.35` 一致。
- 三维回放：`s=0` 零翻盘；翻盘数随敏感度单调不减；`s=10` 发生 39 次翻盘。
- Python 语法、JSON 格式、设置页 JavaScript `node --check` 均通过。
- 数据库迁移、接口注册、默认值与钳位均验证通过。
- 相关错误记录：`doc/mistake.md` E40。

#### 上线结论

- 测试已完成，**可以宣布上线**。
- 默认 `s=0` 用户行为不变；只有主动填写问卷或调整滑块后才会启用成本偏好。

***

### 2026-11-27 · 模型新增成本权重

#### 本次内容

- `AI/models.json` 中所有系统内置模型新增 `ability_weights.cost = 0`，数值越高代表价格越贵。
- `model_config_service._KNOWN_ABILITIES` 增加 `cost`，设置页模型列表会显示“成本（越高越贵）”权重项。
- 设置接口对内置模型与自定义模型均补齐 `cost = 0` 默认值。
- 成本权重仅作为价格标记，不参与模型候选排序；`chain("cost")` 为空。
- 更新自定义模型弹窗的能力权重示例，加入 `cost:0`。

#### 验证结果

- 后端 Python 语法检查通过。
- 设置页 JavaScript `node --check` 通过。
- 16 个内置模型成本权重全部为 0。
- 自定义模型未提供成本权重时默认补 0。
- 现有 `vision`/`chat` 候选链保持不变。

***

### 2026-11-27 · 设置页新增答题引导模式

#### 本次内容

- 在设置页“隐私与数据”区域新增“答题引导模式”开关，默认勾选，按账号持久化。
- `user_privacy` 表新增 `guidance_mode` 字段，默认 `true`，并提供旧库迁移。
- `/privacy/config` 与 `/privacy/consent` 支持读取和设置 `guidance_mode`；该开关不参与数据授权 `consent_at` 判断。
- 请求中间件把 `guidance_mode` 注入模型路由上下文。
- `AI/prompt.json` 新增 `orchestrator.guidance_mode`：答题类问题先给思路和部分过程，用户明确确认后才给完整答案。
- `orchestrator` 的系统提示词按开关动态拼接引导规则；关闭时不注入。

#### 验证结果

- Python 语法检查通过。
- 设置页 JavaScript `node --check` 通过。
- 数据库迁移后 `user_privacy` 包含 `guidance_mode` 字段。
- 无记录时默认 `guidance_mode=true`；单独关闭/开启可独立保存且不改变 `consent_at`。
- 开启时系统提示词包含答题引导规则，关闭时不包含；未登录默认按开启处理。
- `/privacy/config`、`/privacy/consent` 接口正常注册。

***

### 2026-11-27 · 三项隐私授权改为真正独立

#### 本次内容

- 修复“匿名统计是另外两项总开关”的设计错误：任意一项授权开启即写入统计事件，只写用户明确授权的列。
- `StatsEvent` 新增 `stats_consented` 字段并补旧库迁移；`summary()` 仅用该字段为真的行计算对话量趋势、工具 Top 5、模型命中分布，知识库反馈与降级卡片仍按各自字段统计。
- 汇总新增 `stats_total`，避免只有子授权数据时前端误判为空。
- 同步更新 `隐私与数据授权三项说明.md`，移除“总开关”表述，说明三项互不为前提。
- 相关错误记录见 `doc/mistake.md` E39。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 三项授权关系 | 匿名统计是总开关 | 三项彼此独立，勾选即生效 |
| 只勾搜索/降级 | 不写入任何数据 | 写入对应授权字段，不计入匿名统计卡片 |
| 汇总隔离 | 无 | `stats_consented` 字段区分 |
| 空状态判断 | 只看 `total` | 新增 `stats_total`，避免误判 |

#### 验证结果

- 仅搜索授权：写入 `stats_consented=False, kb_hit=True, search_fallback=True`；仅降级授权：写入 `degraded=True`；三项全关不写入。
- 汇总验证：`stats_total=0`，但反馈与降级卡片分别有数据，隔离正确。
- Python 语法检查通过。

***

### 2026-11-27 · 新增管理控制台与隐私三项授权文档

#### 本次内容

- 新增 `doc/管理控制台操作文档.md`：说明管理员进入方式、权限校验、五类统计卡片口径、数据来源字段、状态提示与常见问题排查。
- 新增 `doc/隐私与数据授权三项说明.md`：逐项说明匿名统计、搜索反馈共建、降级故障上报的采集范围、前置条件、不采集内容、控制台对应关系与撤回方式，并明确匿名统计是另外两项的总开关。
- `doc/docs_index.json` 注册两份文档：控制台操作文档设为仅登录可见（`public: false`），隐私三项说明设为公开（`public: true`）。
- 文档中如实描述了当前实现口径：统计不保存提问原文；搜索反馈共建只写布尔标记；降级上报只写布尔标记与 provider 分类。
- 补充“首用对话框：数据与改进计划”章节，说明新用户首次进入工作台的三项 opt-in、默认全不勾、可稍后再选、只询问一次与随时撤回。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 文档中心文档数 | 2 | 4 |
| 管理控制台说明 | 无 | 独立操作文档，登录后可见 |
| 三项隐私授权说明 | 仅在设置页有一行小字 | 独立详细文档，公开可见 |
| 统计口径描述 | 散落在代码与页面提示 | 集中、按实现如实说明 |

#### 验证结果

- `docs_index.json` 格式合法；`doc_service` 验证公开列表 3 份、登录后列表 4 份，两份新文档读取成功，未登录读取控制台文档被拒绝。

***

### 2026-11-27 · 清除设置页原生弹窗导致的预览报错

#### 本次内容

- 设置页“删除自定义技能”从浏览器原生 `confirm()` 改为页面内确认弹窗 `#tool-delete-dialog`，删除中禁用按钮、失败在弹窗内反馈。
- 设置页已无 `alert()` / `confirm()` / `prompt()` 调用；内嵌预览里 CodeBuddy 会注入原生 alert 覆盖脚本，原生弹窗会触发 `getBoundingClientRect` 空引用报错。
- 相关错误记录见 `doc/mistake.md` E38。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 删除技能确认 | 原生 `confirm()` | 页面内 `<dialog>` 确认弹窗 |
| 预览控制台 | `getBoundingClientRect` 空引用报错 | 重新加载后 0 条 error |
| 设置页原生弹窗 | 1 处 | 0 处 |

#### 验证结果

- 设置页内联 JavaScript `node --check` 通过；全局搜索确认无原生弹窗调用。
- IDE 内置浏览器重新打开设置页，控制台 error 计数为 0。

***

### 2026-11-27 · 自定义技能表单补充字段说明

#### 本次内容

- 设置页“新增自定义技能”弹窗由裸输入框改为带标签、说明和示例的表单：技能名称、请求方式、接口地址、技能描述、API Key、超时时间、请求体模板、启用状态均标注用途。
- 重点解释原先看不懂的 `15`：明确为“超时时间（秒）”，1~60 秒、默认 15，超过时间没响应即判失败，并给出普通查询与复杂任务建议值。
- 补充调用契约说明：安答把任务放进 `task` 参数；POST 放在请求体、GET 拼到 URL；API Key 作为 `Authorization: Bearer` 发送；请求体模板会自动附加 `task`。
- 所有字段 ID 保持不变，新增/编辑/删除逻辑无需修改。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 字段呈现 | 只有 placeholder，没有标签 | 每项有标题 + 用途说明 |
| 超时时间 | 一个数字框显示 `15` | “超时时间（秒）”，说明范围 1~60、默认 15 及取值建议 |
| 调用方式 | 用户看不懂怎么传参 | 顶部与字段旁说明 `task` 参数、GET/POST 差异 |
| 请求体模板 | 只写“JSON，如 …” | 说明固定参数与自动附加的 `task`，附完整示例 |
| 字段 ID / 接口 | 原样 | 完全不变 |

#### 验证结果

- 设置页内联 JavaScript `node --check` 通过；表单所需字段 ID 全部存在。

***

### 2026-11-27 · 优化对话输入框下方按钮 UI

#### 本次内容

- `Frontend/pages/agent_ai.html`：左下角定位/上传按钮收进统一胶囊工具组，改为圆角方形并补齐 hover / active / 键盘焦点态。
- 发送按钮改为与全站一致的蓝紫渐变，加入发送图标、`Ctrl + Enter` 快捷键提示、生成中旋转 loading 状态与文案切换。
- 移动端隐藏快捷键提示并压缩发送按钮宽度，避免拥挤。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 工具按钮 | 两个散落的 34px 蓝色圆形按钮 |  grouped 胶囊容器 + 36px 圆角按钮，悬停/按下/焦点反馈完整 |
| 发送按钮 | 34px 三段渐变 + 厚重阴影，纯文字「发送 ✧」 | 40px 蓝紫渐变 + ➤ 图标，生成中显示 spinner 与「生成中」 |
| 快捷键提示 | 只在 textarea placeholder 里 | 按钮旁常驻 `Ctrl + Enter` 提示（移动端隐藏） |
| 键盘可达性 | 无焦点样式 | `:focus-visible` 焦点环 |

#### 验证结果

- 页面内联 JS 语法、HTML 标签配对、`git diff --check` 均通过；按钮 ID 与事件绑定保持不变。

***

### 2026-11-27 · 修复开发代理缺失导致的统计接口异常提示

#### 本次内容

- 记录问题到 `doc/mistake.md` E37（Vite 未代理 `/stats`、`/privacy`，接口返回 HTML 被误判为统计异常）。
- `Frontend/vite.config.js`：dev proxy 补充 `/privacy`、`/stats` → `http://localhost:8000`。
- `Frontend/pages/stats.html`：识别 `Content-Type: text/html` 响应，给出「统计接口未连通」的明确配置提示，替代笼统的异常文案。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| `/stats`、`/privacy` 开发代理 | 未配置，5173 返回 index.html | 转发到 8000 后端 |
| HTML 响应 | `res.json()` 得到 `{}`，显示「统计数据暂不可用」 | 明确提示「统计接口未连通」及修复方法 |
| 首用同意弹窗/隐私开关 | 开发环境被 HTML 响应卡住 | 随 `/privacy` 代理恢复 |

#### 验证结果

- `curl localhost:5173/stats/summary`、`/privacy/config` 均返回后端 401 JSON（不再是 HTML）。
- 页面 JS 语法检查通过。

***

### 2026-11-27 · 控制台错误提示优化与工作台切换按钮

#### 本次内容

- 记录三个已解决问题到 `doc/mistake.md` E34–E36（管理员登录落点、错误提示笼统、无法切回控制台）。
- `Frontend/pages/stats.html`：错误提示改为分类状态卡片（网络 / 401 / 403 / 5xx / 异常 / 空数据），提供「重新加载」「返回工作台」「重新登录」等操作；空数据为正常空态而非错误。
- `Frontend/index.html`：登录时缓存 `is_admin`；`Frontend/pages/agent_ai.html`：管理员常驻 `🖥️ 控制台` 切换按钮，先用缓存立即显示、再以 `/stats/accessible` 复核；401 时清除缓存。
- `Frontend/pages/settings.html`：注销/退出清理 `is_admin` 缓存，避免账号切换后残留管理员标记。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 控制台错误提示 | 统一「统计加载失败」，像未完成项目 | 六种分类状态卡片，文案完整并带操作入口 |
| 空数据 | 与故障混在一起 | 正常空态「还没有统计数据」 |
| 返回控制台 | 无入口，需重新登录 | 工作台顶栏常驻「🖥️ 控制台」按钮，仅管理员可见 |
| 管理员缓存 | 无 | 登录写入、退出/401/注销清除，并由服务端复核 |

#### 验证结果

- 四个页面内联 JS 语法检查通过；关键字段与按钮绑定已核对（登录缓存、按钮显隐、状态提示分支）。

***

### 2026-11-27 · 管理员登录直达管理控制台

#### 本次内容

- `Backend/config.py`：新增统一 `ADMIN_USER_ID` 解析（未设置时为 `None`，非法值安全忽略）。
- `Backend/service/auth_service.py`：新增 `is_admin(user)` 统一判定；`login()` 在登录结果中返回 `is_admin`。
- `Backend/routes/auth.py`：`POST /auth/login` 与 `GET /auth/me` 响应体新增 `is_admin` 字段。
- `Backend/routes/stats.py`：鉴权改用 `auth_service.is_admin()`，与登录判定同源，避免两处规则不一致。
- `Frontend/index.html`：登录成功后按 `is_admin` 分流——管理员进 `./pages/stats.html` 管理控制台，普通用户进 `./pages/agent_ai.html` AI 工作台。
- `Frontend/pages/stats.html`：标题与页眉改为「管理控制台」，明确这是管理员界面而非聊天工作台。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 管理员登录落点 | 统一跳 AI 工作台 `agent_ai.html` | 管理员跳管理控制台 `stats.html`；普通用户不变 |
| 角色信息来源 | 前端需再调 `/stats/accessible` 判断 | 登录响应直接带 `is_admin`，无需额外请求 |
| 管理员判定 | `stats.py` 与登录各自解析 | `auth_service.is_admin()` 单一实现 |
| 控制台返回 | — | 控制台保留「← 返回工作台」按钮，管理员仍可使用 AI 功能 |

#### 验证结果

- 6 项自测通过：登录响应带 `is_admin=true`、`/auth/login` 与 `/auth/me` 均含该字段、普通用户为 false、普通用户入口隐藏且 `summary` 返回 403。
- 登录页与控制台页内联 JS 语法检查通过；后端全量编译通过。

***

### 2026-11-27 · 新增默认管理员账号 admin

#### 本次内容

- `Backend/models/user.py`：新增 `is_admin` 布尔字段；`Backend/database.py` 的旧库迁移补齐该列（默认 0）。
- `Backend/config.py`：新增 `ADMIN_USERNAME` / `ADMIN_PASSWORD` / `ADMIN_EMAIL` 环境变量，默认值分别为 `admin` / `Anda@admin` / `admin@anda.local`。
- `Backend/service/auth_service.py`：新增 `ensure_default_admin()`，在 `init_db()` 中调用；首次启动自动建**已激活**的管理员，重复启动不覆盖用户改过的密码；同名账号已存在时只补齐管理员标记与激活状态。
- `Backend/routes/stats.py`：管理统计鉴权由「`ADMIN_USER_ID` 默认 1」改为「`user.is_admin` 为准，`ADMIN_USER_ID` 仅作显式环境变量覆盖（兼容旧部署）」。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 管理员身份 | 靠 `ADMIN_USER_ID`（未配置时默认用户 1） | 数据库 `user.is_admin`；可用 `ADMIN_USER_ID` 显式覆盖 |
| 默认账号 | 无，需自行注册并激活 | 首次启动自动建 `admin`，密码 `Anda@admin`，无需邮箱激活 |
| 重启影响 | — | 不重置已有 admin 密码；只补齐标记/激活状态 |
| 登录 | 普通注册需邮件激活 | `admin` 直接登录即可访问统计页 |

#### 验证结果

- 11 项内存库自测全部通过：建号、哈希存储、默认邮箱、重复启动不覆盖密码、admin 登录、管理员/普通用户统计鉴权 200/403、旧库 `is_admin` 列迁移。
- 现有 `Data/app.db` 中 `admin`（user_id=5）已激活且为管理员，密码校验 `Anda@admin` 通过。
- 安全提示：默认密码写入配置默认值，部署后请通过环境变量 `ADMIN_PASSWORD` 覆盖或在设置页改密码。

***

### 2026-11-27 · 新增管理统计层与用户同意机制

#### 本次内容

- 依据 [docs/CodeBuddy实施规格_统计层与同意机制.md](../docs/CodeBuddy实施规格_统计层与同意机制.md) 实现第一至七部分（第八部分「引导模式」为第二优先级，本次未做）。
- 新增 `Backend/models/user_privacy.py`、`Backend/models/stats_event.py`；`Backend/database.py` 注册建表，旧库首次启动自动补齐两张表。
- 新增 `Backend/service/user_privacy_service.py`（默认全关、逐项更新、首次选择写 `consent_at`）与 `Backend/service/stats_service.py`（写入门控 + 五个聚合 + provider 脱敏）。
- 新增 `Backend/routes/privacy.py`（`GET /privacy/config`、`POST /privacy/consent`）、`Backend/routes/stats.py`（`GET /stats/summary` 管理员 403、`GET /stats/accessible`），并在 `Backend/app.py` 挂载。
- `Backend/service/agent_service.py`：`chat` / `chat_stream` 在 orchestrator 完成后各写一行 `StatsEvent`，流式路径在 `finally` 中落库，统计异常不影响对话。
- `Frontend/pages/agent_ai.html`：首用「数据与改进计划」弹窗（默认全不勾，后端 `consent_at` 判重，只弹一次）+ 管理员「📊 统计」入口。
- `Frontend/pages/settings.html`：新增独立「隐私与数据」分组，三个开关逐项保存、即时生效；失败回滚勾选状态。
- 新增 `Frontend/pages/stats.html`：管理员统计页，纯 SVG 折线 + CSS 柱状图，无第三方图表库。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 数据采集 | 无任何统计记录 | 默认关闭；用户显式勾选后才写，每次会话一行 |
| 对话内容 | 聊天记录直存 `chat_message` | 统计表只有 tools_used / provider / 三个布尔字段，无对话文本 |
| 模型展示 | 无统计展示 | 非内置 provider 前缀统一显示「自定义」，真实 model_id 不进入统计页 |
| 知识库 | 无反馈采集 | 仅系统库命中计入；个人知识库命中不采集 |
| 统计入口 | 无 | 仅管理员可见；`/stats/summary` 非管理员返回 403 |
| 用户选择 | 无记录 | `consent_at` 记录首次选择，首用弹窗不再重复出现 |

#### 验证结果

- 24 项内存库自测全部通过：默认零写入、开关即时启停、三个字段独立门控、个人知识库排除、自定义 provider 脱敏、管理员 403、chat/chat_stream 均只写一行、聚合无对话文本。
- `.venv` 下 `Backend` 全量编译通过，应用导入成功并注册 `/privacy/*`、`/stats/*` 路由；三个页面内联 JS 语法与 HTML 标签配对均通过检查。
- 环境注意：系统 `python` 无项目依赖，验证须用 `.venv\Scripts\python.exe`（见 `doc/mistake.md` E3）。

***

### 2026-11-27 · 新增 Termux 精简部署版

#### 本次内容

- 新增 `termux/` 目录：面向 Android Termux 的部署包，FastAPI 直接托管前端静态页面，不再需要 Node/Vite 与双进程。
- `termux/Backend/app.py`：在所有 API 路由之后挂载静态目录 `/`，监听 `0.0.0.0`，端口由 `PORT` 配置（默认 8000）。
- `termux/Backend/routes/settings.py`、`termux/Frontend/pages/settings.html`：解除对 `Backend/test/` 题库的依赖，能力测试降级为明确提示（见 `doc/mistake.md` E33）。
- 新增 `termux/setup.sh`、`termux/start.sh`、`termux/README.md`；内置知识库 `Data/Knowledge.db`，业务库首次启动自动创建。
- 移除测试/实验目录、构建产物、`__pycache__`、开发库与未使用的 `python-dotenv` 依赖。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 部署形态 | 后端 8000 + Vite 5173 双进程 | 单端口 8000，后端托管静态页面 |
| 手机端依赖 | 需要 Node/npm | 只需 Python + pip |
| 目录体积 | 完整项目（含 `node_modules`、`test/`、实验数据） | `termux/` 约 6 MB |
| 模型能力测试 | 依赖 `test/` 题库的自动评测 | 精简为提示，请在电脑版测试后填权重 |
| 业务数据 | 携带开发库 `app.db` | 首次启动自动建库 |

#### 验证结果

- 52 个 Python 文件语法检查通过；应用导入成功（15 条路由 + 静态挂载）。
- TestClient 端到端：`/`、`/health`、`/pages/agent_ai.html`、`/assets/style.css`、`/docs/privacy-policy` 均返回 200。
- `setup.sh`、`start.sh` 为 LF 行尾，可直接在 Termux 中 `bash` 执行。

***

### 2026-11-27 · 修复设置页手动删除课程无效

#### 本次内容

- 课表“删”按钮不再依赖浏览器原生 `confirm()`：新增页面内确认弹窗 `#course-delete-dialog`，明确提示删除的是每周循环课程，确认后才发请求。
- 删除请求期间按钮禁用并显示“删除中…”，失败时在弹窗内显示具体原因；遇到 404（课程已被别处删除）自动刷新课表保持一致。
- 删除成功后重置编辑态、刷新表格并显示成功提示。
- 相关错误记录见 `doc/mistake.md` E32。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 删除确认 | 浏览器原生 `confirm()` | 页面内 `<dialog>` 确认弹窗 |
| 点击“删” | 内嵌浏览器可能静默返回 false，毫无反应 | 稳定弹出安答风格确认框 |
| 失败反馈 | 只写主卡片消息，容易被忽略 | 弹窗内显示原因，404 自动刷新 |
| 请求状态 | 按钮无变化 | 禁用 + “删除中…” |

#### 验证结果

- 设置页内联 JavaScript `node --check` 通过。
- 课表删除分支不再包含 `confirm(` 调用；原生确认仅剩自定义技能删除一处，不在本次范围。

***

### 2026-11-27 · 修复图片写课表时只显示今日课表快照

#### 本次内容

- `Backend/service/agent_service.py`：`_build_user_block()` 增加 `include_schedule` 参数；读图场景（本次引用图片且请求涉及图片内容）不再注入“今日课表（星期五）”快照，只保留提醒等必要数据。
- 普通场景的数据快照提示词补充约束：快照是数据库旧数据，图片内容只以 `image_understand` 返回为准，禁止用快照代替图片识别结果。
- `AI/prompt.json`：新增 `orchestrator.image_result_block`，图片预读结果用专用提示词回填，明确禁止只取其中一天，并要求把识别结果里所有星期、节次、课程逐一调用 `schedule_add`。
- `AI/orchestrator.py`：图片预读的回填改用上述专用提示词。
- 相关错误记录见 `doc/mistake.md` E31。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 读图时注入内容 | 今日课表快照 + 图片引用提示并存 | 只留图片引用提示，不再注入今日课表 |
| 图片结果回填 | 通用“工具执行结果” | 专用提示词，声明为唯一可信来源 |
| 写课表范围 | 模型容易只写今天/某一天 | 明确要求所有星期、所有节次逐一写入 |
| 普通对话快照 | 无来源说明 | 标明是数据库旧数据，不得冒充识别结果 |

#### 验证结果

- 用临时课程验证：普通模式注入“今日课表”与课程；读图模式不注入“今日课表”与课程，但仍保留图片引用提示。
- 真实图片引用验证：读图场景的 `ref_block` 不含今日课表，且包含 `image_understand` 使用说明。
- Python 语法与 `prompt.json` 格式检查通过。

***

### 2026-11-27 · 修复引用图片未触发图片理解与课表写入

#### 本次内容

- `AI/prompt.json`：`orchestrator.sys_fc` 新增第 6 条规则——本次上传/引用图片且请求涉及图片内容（含“添加吧”“重新编写课程表”等简略指令）时，必须先调用 `image_understand` 获取真实识别结果，再据此回答或继续写操作；新增 `agent_service.ref_image`，替代含糊的“内容未注入”提示。
- `Backend/service/agent_service.py`：图片引用改用 `ref_image` 提示；扩充 `image_understand` 的工具描述与关键词（加入“课表/课程表/添加吧/重新编写”），并从其 `exclude` 中移除“课表”，修好关键词兜底被自身排除规则挡住的问题。
- `AI/orchestrator.py`：FC 的 `task` 参数说明改为“信息在图片/文件里时先调工具读取，不要直接追问”；`run()` / `run_stream()` 在 FC 循环前做图片预读，识别结果先回填，且在后续 FC 工具列表中移除 `image_understand` 防重复调用，让模型能基于真实 JSON 继续调用 `schedule_add`。
- 相关错误记录见 `doc/mistake.md` E30。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 图片引用提示 | “内容未注入，若问图片请基于工具结果回答” | 明确必须先调 `image_understand`，简略指令同样适用 |
| 系统提示词 | 只要求“能调工具就调” | 增加图片引用必须先读图、不得追问的硬规则 |
| 图片预读 | 完全依赖模型自觉 | 带图且涉及图片内容时确定性预读，结果回填后再 FC |
| 后续写课表 | 模型看不到识别结果，无法写 | 结果回填后 FC 工具列表保留 `schedule_add` |
| 关键词兜底 | `image_understand` 把“课表”列为排除项 | 移除该排除项并补充课表相关关键词 |

#### 验证结果

- Python 语法与 `prompt.json` 格式检查通过。
- 判定逻辑验证：带 `.png` 引用 + “重新编写课程表”触发预读；已调用过则不重复；无图片或非图片意图不触发。
- 调用链模拟验证：预读 `image_understand` → 回填结果 → FC 工具列表不含 `image_understand` 但含 `schedule_add` → 模型调用 `schedule_add`，`actions_taken` 为 `['image_understand', 'schedule_add']`。

***

### 2026-11-27 · 简化添加课程表单

#### 本次内容

- 课表“添加课程”表单由 6 个输入项精简为 5 个，顺序改为：课程名 → 星期 → 节次 → 教室（可选）→ 教师（可选）。
- 原来的“开始节次 / 结束节次”两个数字框合并为一个节次输入框，支持 `1-2`、`第1-2节`、`1至2`、`3`、`第3节` 等写法，内部统一解析为 `[start, end]`。
- 点击课表空格时，按当前分组预填星期与节次（如“1至2节”空格预填 `1-2`），不再分别填起止节次。
- 编辑课程时回填同一个节次输入框，提交仍复用原有新增/修改接口，数据口径不变。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 输入项数量 | 6（名称/星期/起/止/教师/教室） | 5（名称/星期/节次/教室/教师） |
| 节次录入 | 两个数字框 | 一个文本框，支持 `1-2` 或 `3` |
| 空格预填 | 只填开始节次 | 按分组填完整节次范围 |
| 后端接口 | POST / PUT | 不变 |

#### 验证结果

- 节次解析覆盖 `1-2`、`第1-2节`、`3`、`第3节`、`1至2`、`1~2`，非法输入返回提示。
- 设置页内联 JavaScript `node --check` 通过；旧字段 `course-start` / `course-end` 已无残留引用。

***

### 2026-11-27 · 校正规课表默认作息与默认分组

#### 本次内容

- 默认作息改为用户指定口径：1~2 节 8:00-9:35、3~4 节 10:00-11:35、5~6 节 14:00-15:35、7~8 节 16:00-17:35、9~11 节 18:30-21:00、12 节 21:05-21:35。
- 默认分组方式改为预设分组 `1-2 / 3-4 / 5-6 / 7-8 / 9-11 / 12`，新增 `preset` 模式并在前端下拉框与“恢复默认”中同步。
- 修复自定义分组中单个节次（如 `12`）无法解析的问题，分组统一归一化为 `[start, end]` 二元组。
- 前端“恢复默认”使用与后端一致的默认时间数组。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 3~4 节默认时间 | 9:50-11:25 | 10:00-11:35 |
| 5~6 节默认时间 | 11:40-13:15 | 14:00-15:35 |
| 7~8 节默认时间 | 13:30-15:05 | 16:00-17:35 |
| 9~12 节默认时间 | 15:20-18:45 | 18:30-21:00 / 21:05-21:35（12 节单独） |
| 默认分组 | 每 2 节一组（9-10、11-12） | 预设 1-2/3-4/5-6/7-8/9-11/12 |
| 单节分组解析 | `12` 解析失败并回退 | 归一化为 `[12,12]` |

#### 验证结果

- 默认分组时间输出依次为 8:00至9:35、10:00至11:35、14:00至15:35、16:00至17:35、18:30至21:00、21:05至21:35。
- 前端 `node --check` 通过；相关错误记录见 `doc/mistake.md` E29。

***

### 2026-11-27 · 课表自定义作息与分组显示

#### 本次内容

- 新增 `Backend/models/schedule_config.py` 与 `Backend/service/schedule_config_service.py`：按用户保存 12 节课起止时间、节次分组方式、显示字段；默认作息为 8:00 起、每节 40 分钟、间隔 15 分钟，“1至2节”显示 8:00至9:35。
- 新增 `GET/PUT /settings/schedule-config`，保存时校验时间格式、结束晚于开始、分组范围 1~12。
- 课表表格改为按分组展示：左侧默认显示“1至2节”“3至4节”等分组标签及对应时间段，每组一行；课程按开始节次落在对应星期与分组内。
- 显示设置面板支持逐节修改起止时间、选择每 N 节一组或自定义分组（如 `1-3,4-6,7-9,10-12`）、切换教师/教室/节次/时间段是否显示，并提供“恢复默认”。
- `ics_service` 与 `schedule_service.add_tool` 的节次→钟点换算改为读取用户自定义作息，日历订阅与对话添加课表保持一致。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 左侧行标签 | 第1节 / 08:00 | 1至2节 / 8:00至9:35（可配置） |
| 分组方式 | 固定每节一行 | 默认 2 节一组，支持 1/2/3/4 节及自定义 |
| 作息时间 | 8:00 起每节 60 分钟、课长 45 分钟 | 8:00 起每节 40 分钟、间隔 15 分钟，可逐节修改 |
| 显示内容 | 固定显示教师/教室 | 教师、教室、节次、时间段可分别开关 |
| ICS 订阅时间 | 固定公式 | 使用用户自定义作息 |

#### 验证结果

- Python 语法检查通过；两个新接口已在 OpenAPI 注册。
- 端到端验证：默认配置返回 `1至2节 = 8:00至9:35`；保存自定义分组 `1-3,4-6,7-9,10-12` 与关闭教师显示后读取一致；恢复默认成功。
- ICS 订阅验证：第 1~2 节课程导出 `DTSTART:…T080000` / `DTEND:…T093500`。
- 设置页内联 JavaScript `node --check` 通过。

***

### 2026-11-27 · 设置页新增课表手动管理

#### 本次内容

- `Backend/service/schedule_service.py` 新增 `update_course()`：按 `user_id + course_id` 校验归属，修改课程名、教师、教室、星期与节次，并校验星期 1~7、节次 1~12、结束节次不早于开始节次。
- `Backend/routes/schedule.py` 新增 `PUT /schedule/courses/{course_id}`，与原有新增/删除接口同口径返回。
- 设置页新增可折叠“课表设置”卡片（默认收起）：课程名、星期、起止节次、教师、教室表单，支持新增、编辑、删除，编辑时按钮变为“保存修改”并提供“取消编辑”。
- 课表改为表格展示：横向从左到右周一至周日，纵向第 1~12 节（含上课时间），课程落在对应星期与起始节次格子里；点击空格可直接预填星期与节次。
- 课程数据按现有接口实时读取；删除前二次确认，操作反馈直接显示在卡片内。改动写入同一张 `course` 表，自动同步工作台课表、对话查询与 ICS 订阅。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 课表修改方式 | 仅对话 FC 添加 / 删除 | 设置页可手动新增、编辑、删除 |
| 课程更新接口 | 无 | `PUT /schedule/courses/{course_id}` |
| 设置页卡片数 | 6 | 7（课表设置默认折叠） |
| 课表展示 | 课程条目列表 | 周一→周日 × 1~12 节表格 |
| 数据口径 | `course` 表 | 不变，工作台与日历订阅自动同步 |

#### 验证结果

- Python 语法检查通过；`PUT /schedule/courses/{course_id}` 已在 OpenAPI 注册。
- 端到端验证：新增 → 修改（名称/教师/教室/星期/节次全部更新）→ 列表核对 → 删除，均返回 `code=0`。
- 设置页内联 JavaScript `node --check` 通过。

***

### 2026-11-27 · 设置页卡片统一可折叠

#### 本次内容

- `Frontend/pages/settings.html` 中账号信息、模型配置、知识库管理、退出登录、注销账号 5 个 `<section class="card">` 改为 `<details class="card section-collapsible">`，内容统一包进 `.collapsible-body`。
- 原“技能工具管理”折叠区补齐 `card` 类，六个卡片样式与交互完全一致；全部默认折叠，点击标题栏展开。
- 新增 `.card.section-collapsible` 样式覆盖，避免 `.card` 与折叠区的 padding 叠加；“注销账号”红标题在 `<summary>` 中保持红色。
- 所有内部元素 ID 保持不变，设置页既有 JS 无需改动。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 可折叠卡片数 | 1（技能工具） | 6（全部设置卡片） |
| 默认状态 | 技能收起、其余常展开 | 6 个卡片全部默认折叠 |
| 卡片结构 | `<section class="card">` + `<details class="section-collapsible">` 混用 | 统一 `<details class="card section-collapsible">` |
| 内部 ID / JS | 原样 | 完全保留，无需修改 |

#### 验证结果

- 页面内 6 个折叠卡片均不带 `open` 属性，全部默认收起；`<summary>` 与 `</details>` 配对完整。
- 设置页内联 JavaScript `node --check` 通过；所有被 JS 引用的 ID 均存在。

***

### 2026-11-27 · 添加模型弹窗集成能力权重自动测试

#### 本次内容

- 新增 `Backend/test/test_model_ability.py`：可独立 CLI 运行、也可作为模块调用的轻量化能力测试脚本，默认每项能力 4 次自适应请求，输出 0~10 的权重参考值；命中 `test/results/raw.csv` 已有实测数据时零请求。
- 新增 `POST /settings/models/ability-test`：SSE 流式返回 `start / ability_start / item / ability_done / done / error` 事件，API Key 只在本次请求内存传递，不落库、不回显。
- 设置页“添加模型”弹窗的能力权重输入框后新增“不知道/不清楚能力水平？点击测试”链接。
- 点击链接弹出二次确认弹窗，明确提示可能消耗 Token，并提供 chat / tool_use / code / reasoning 四项能力复选框。
- 确认后按顺序测试并实时显示“正在测试：日常对话（第 2/4 题）…”等进度；完成后把结果合并进 `#custom-abilities`，未勾选的能力保留原值。
- 测试期间禁止关闭弹窗，避免误操作中断；失败项给出明确提示，不影响其他能力继续测试。
- 测试完成后的按钮状态：左侧为“重新测试”（按当前表单与已选能力重跑），右侧为“返回”（关闭弹窗并保留已填入的权重）；测试未成功时仍显示“取消 / 开始测试”。
- 修复设置页 `<dialog class="form-dialog">` 未居中：全局 `* { margin: 0 }` 覆盖了浏览器默认的 `margin: auto`，显式补上 `position: fixed; inset: 0; margin: auto`，新增模型、能力测试、技能弹窗均居中显示。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 能力权重填写 | 只能手动输入 `chat:8,tool_use:7` | 可手动填写，也可一键测试自动回填 |
| 测试脚本位置 | 仅 `test/test_model_ability_least/output/` 命令行脚本 | 新增 `Backend/test/test_model_ability.py`，后端可直接调用 |
| 测试进度 | 无 | SSE 实时显示当前能力与题号 |
| 测试成本提示 | 无 | 二次确认弹窗提示 Token 消耗，能力可勾选 |
| 权重口径 | 0~100 手动填 | 实测 Q × 10，保留一位小数（如 `chat:9.2`） |
| 完成后按钮 | 取消 / 开始测试 | 重新测试（左） / 返回（右） |
| 弹窗位置 | 贴左上角 | 水平垂直居中 |

#### 验证结果

- Python 语法与模块导入通过；设置页内联 JavaScript `node --check` 通过。
- `/settings/models/ability-test` 已在 FastAPI OpenAPI 中注册。
- SSE 回放验证：缓存路径返回 `chat:8.8,tool_use:2.9`，零请求。
- 真实模型验证：`Qwen/Qwen3.5-4B` chat 项 4 次请求，逐题进度事件完整，回填文本 `chat:9.2`。

***

### 2026-11-27 · 设置页模型启用状态同步修复

#### 本次内容

- 修复 `Backend/service/user_model_config_service.py` 的 `get_view()`：内置模型启用状态现在同时取决于 `models.json` 的基础开关和用户级禁用列表。
- 设置页模型列表的勾选框与“启用中/已禁用”徽标现在与后端文件一一对应。
- 相关错误记录见 `doc/mistake.md` E27。

#### 验证结果

- `/settings/models` 返回与 `AI/models.json` 的 `enabled` 逐项比对：无差异。
- DeepSeek-OCR 与 PaddleOCR-VL-1.5 返回 `enabled=false`。
- 用户级单独禁用 `glm-4-flash` 仍生效。
- Python 语法检查通过。

***

### 2026-11-27 · 课表识别模型权重与路由修正

#### 本次内容

- 根据真实测试结果调整 `AI/models.json`：
  - `Qwen/Qwen3.5-4B`：`vision` 提升到 10，新增 `ocr=9`，保持启用；
  - `deepseek-ai/DeepSeek-OCR`：禁用；
  - `PaddlePaddle/PaddleOCR-VL-1.54` 替换为 `PaddlePaddle/PaddleOCR-VL-1.5`，降低为 `ocr=3`、`vision=2` 并禁用。
- 修复 `AI/model_router.py` 中内置模型 `enabled=false` 被用户禁用列表覆盖的问题；现在候选链必须同时满足文件启用且不在用户禁用列表中。
- 相关错误记录见 `doc/mistake.md` E26。

#### 验证结果

- `AI/models.json` JSON 格式检查通过。
- `Backend.app` 导入正常。
- 重载后 `vision` 候选链：`Qwen/Qwen3.5-4B`、`glm-4.6V-Flash`。
- 重载后 `ocr` 候选链：仅 `Qwen/Qwen3.5-4B`。
- DeepSeek-OCR 与 PaddleOCR-VL-1.5 均不再进入候选链。

***

### 2026-11-27 · 三款 SiliconFlow 模型课表识别真实测试

#### 本次内容

- 按用户资料，对 `Qwen/Qwen3.5-4B`、`deepseek-ai/DeepSeek-OCR`、`PaddlePaddle/PaddleOCR-VL-1.5` 进行真实 API 调用测试。
- 新增固定课表样图、标准答案、生成脚本和真实模型调用脚本，统一归档到 `test/course_orc/doc`。
- 新增 `ocr_markdown`、`ocr_simple` 两个提示词变体用于对照测试。
- `tool/course_ocr.py` 新增 Markdown 表格转 HTML，`evaluate_output` 支持 HTML、Markdown、JSON 自动识别。
- 新增 `rescore_live.py`，可在不重复调用 API 的情况下重新评分。
- `run_live_test.py` 支持 `--models`、`--prompts`、`--prefix` 参数，便于按模型补充测试。
- 12 组真实调用均返回 HTTP 200；结果写入 `live_results.json`、`qwen_results.json` 等文件。

#### 测试结论

- Qwen3.5-4B：四种提示词全部 28/28 单元格正确，课程名与教室全部命中，建议作为课表识别优先候选。
- DeepSeek-OCR：四种提示词均无法输出可解析课表，出现退化重复文本，不建议接入。
- PaddleOCR-VL-1.5：仅严格 HTML 提示词通过格式评估，但单元格拆分严重、课程名命中 2/8、教室 0/8、耗时约 165 秒，不建议直接替换现有视觉模型。
- 0.7143 准确率仅表示 20 个空单元格判空正确，8 个有课单元格全部错误，不能视为有效识别率。
- 注意：项目 `AI/models.json` 当前仍配置 `PaddlePaddle/PaddleOCR-VL-1.54`；本次按用户指定版本 1.5 直连 SiliconFlow 测试。

#### 验证结果

- 真实模型调用：12/12 返回 HTTP 200。
- 提示词变体：4 种 × 3 模型全部记录。
- 详细结果与建议：`test/course_orc/doc/06_真实模型测试结果.md`。
- 相关错误记录：`doc/mistake.md` E23、E24。

***

### 2026-11-27 · 工作台三栏可拖拽布局

#### 本次内容

- `Frontend/pages/agent_ai.html` 三栏宽度改为 CSS 变量驱动，左栏与中栏之间、中栏与右栏之间各加一条竖向拖拽分隔条。
- 左栏“文件管理器 / 历史对话”、右栏“今日日程 / 提醒”各加一条横向拖拽分隔条，可调整上下两块的高度。
- 拖拽使用 Pointer Events + `setPointerCapture`，拖动中锁定文本选择，支持方向键微调（16px 一档），分隔条带 `aria-label` 与 `role="separator"`。
- 布局写入 `localStorage` 的 `anda_workbench_layout_v1`（宽度用 px、上下比例用 %），刷新后恢复；窗口尺寸变化时对显示值重新钳制，不改写用户偏好。
- 顶部新增“↺ 布局”按钮，一键恢复默认宽度与比例。
- 中栏被挤窄时自动隐藏状态灯、标题省略；手机端（≤768px）分隔条与重置按钮隐藏，左右栏仍按抽屉方式显示。
- 补齐中栏 `.chat-input` 缺失的闭合 `</div>`，修正此前依赖浏览器自动纠正的结构问题。
- 本次遇到的两个问题见 `doc/mistake.md` E21、E22。

#### 改动对照

| 项目 | 优化前 | 优化后 |
| --- | --- | --- |
| 三栏宽度 | 固定 280 / 自适应 / 320 | 可拖拽调整，范围受中栏最小 360px 约束 |
| 上下分栏 | 固定 45% / 50% | 可拖拽调整，两块面板均不少于 120px |
| 刷新后布局 | 不保存 | 保存到 localStorage，刷新自动恢复 |
| 窗口缩放 | 固定宽度可能挤爆中栏 | 显示值自动钳制，中栏始终保持可用宽度 |
| 恢复默认 | 无入口 | 顶栏“↺ 布局”一键复位 |
| 手机端 | 左右栏抽屉 | 保持不变，并隐藏桌面端分隔条 |
| 键盘/无障碍 | 无 | 分隔条可聚焦，方向键微调，附 aria 标签 |

#### 涉及文件

- `Frontend/pages/agent_ai.html`：布局 CSS 变量、四条分隔条、拖拽与持久化脚本、重置按钮、结构修正。
- `doc/mistake.md`：新增 E21、E22。

#### 验证结果

- 页面内联 JavaScript `vm.Script` 语法检查：4 段全部通过。
- HTML 标签配对检查：无未闭合/错配标签。
- 浏览器实测（Vite 5173，工作台页面）：默认/自定义布局刷新后一致；左、右分隔条拖拽与边界回弹正常；上下分栏最小高度 120px 生效；重置按钮回到 280/320/45%/50%；控制台无错误。

#### 使用方式

1. 桌面端拖动三栏之间的竖条调整左右宽度，拖动左右栏内的横条调整上下高度。
2. 也可聚焦分隔条后用方向键微调；布局自动保存，刷新页面后保持。
3. 拖乱了点顶栏“↺ 布局”即可恢复默认。

***

### 2026-11-27 · 轻量化模型能力与能力水平测试（最小 token）

#### 本次内容

- 新增 `test/test_model_ability_least/` 测试归档：开发期 `dev_adaptive.py` 校准/回放脚本、`dev_bank.json`、`dev_sweep.json`。
- 在 `test/test_model_ability_least/output/` 产出最终脚本 `test_model_ability_least.py`、题库 `item_bank.json`、验证报告 `validation.json`。
- 采用「两级成本策略」：命中 `test/results/raw.csv` 实测数据直接复用（零 token）；无数据时走自适应测试，按校准题库难度选择最能区分当前能力的题。
- 定位调整为用户参照用途，不追求极致精度：默认题数由 8 降为 4，时间与 token 约减半，留一回放 MAE 0.1142（约 1.1 个等级分）；需要更准可用 `--k 8` / `--k 10`。
- 用 1704 条实测记录（25 个模型×能力组）做留一模型离线回放寻优，确定成本敏感系数 beta=1.0；提供 `validate` / `calibrate` / `measure` 三个子命令与 `--max-requests` 预算。
- 新脚本用 AST 解析工具描述，规避 `test/run_eval.py` 三引号正则失效问题，详见 `doc/mistake.md` E18。
- 相关开发期错误记录见 `doc/mistake.md` E19、E20。

#### 改动对照

| 项目 | 原全量测试 | 轻量化测试 |
| --- | --- | --- |
| 请求量 | 90 题 × 3 轮 = 270 次 | 命中缓存 0 次；无缓存默认 16 次 |
| 估计口径 | 单轮样本均值 | 难度修正估计 + 95% 置信区间 + 能力等级 |
| 选题方式 | 固定全量 | 按当前能力自适应选最大信息题，短题优先 |
| 题库 | 无 | `item_bank.json`（90 题难度/通过率/成本） |
| 精度（留一回放） | 全量实测为参照 | 默认 4 题 MAE 0.1142；8 题 0.0845，10 题 0.0635 |
| 复用数据精度 | — | 前两轮 → 第三轮 MAE 0.0405 |

#### 验证结果

- `validate`：零 token 回放，4/6/8/10 题 MAE 分别为 0.1142 / 0.1051 / 0.0845 / 0.0635。
- `measure --model mimo9b:latest --abilities chat,tool_use`：命中缓存，0 请求、0 token，输出与全量实测一致。
- `measure --model Qwen/Qwen3.5-4B --abilities chat --fresh`（默认 4 题）：实网自适应链路通过，返回 Q、置信区间、请求数与 token 明细。
- 全部请求失败时返回明确错误，不再误报「不具备」能力等级。

***

### 2026-11-27 · 模型能力权重分比回放测试与优化

#### 本次内容

- 新增 `test/model_ability_weight/` 测试归档：回放脚本、`doc/01_测试方案.md`、`02_优化与结果.md`、`03_自动回放报告.md`。
- 用 `test/results/raw.csv` 的 9164 条实测记录回放 0.50~0.95 分比，在三种等待分口径下统计灾难性首选次数与 `tool_use` 质量下限。
- 将综合排序分比由「0.7 质量 + 0.3 速度」优化为「0.87 质量 + 0.13 速度」；同步后端配置视图默认值与 README、答辩手册口径。
- 0.90 及以上会把成功率仅 10% 的 `glm-4.7-flash` 推到 `chat` 首选，0.85~0.89 为安全区间；推荐值取中点 0.87。
- 相关错误记录见 `doc/mistake.md` E16、E17。

#### 改动对照

| 项目 | 优化前 | 优化后 |
| --- | --- | --- |
| 质量/速度分比 | 0.70 / 0.30 | 0.87 / 0.13 |
| 灾难性首选（12 组） | 3 | 2 |
| tool_use 质量下限 | 30%（`glm-4.7-flash`） | 93%（`Qwen/Qwen3.5-4B`） |
| 线上探活口径首选链 | 基线 | 无回归，四能力完全一致 |
| 分比依据 | 答辩口径“质量为主” | 实测回放 + 失效拐点 0.90 |

#### 验证结果

- 回放测试脚本：7 项断言全部通过（退出码 0）。
- 相关 Python 文件语法检查通过。
- 残留问题：`models.json` 质量分未计入调用成功率，归一化速度口径下 `chat` 仍可能优先低成功率模型，需后续引入可靠性修正。

***

### 2026-11-27 · 课表 OCR 准确度测试与架构优化

#### 本次内容

- 新增 `test/course_orc/doc/` 测试归档，包含测试脚本、优化前后结果和完整说明文档。
- 新增 `tool/course_ocr.py`，把课表清洗、归一化、校验与统一评估从 `image_understand` 中拆出。
- `image_understand` 保留兼容接口，主流程改用 `course_ocr.evaluate_output`，并输出具体校验失败原因。
- 修复 markdown 代码围栏尾部残留、无表格文本被误放行的问题。
- 优化 `AI/prompt.json` 中 `image_understand.ocr_transcribe` 与 `image_understand.vlm_schedule`：
  - 先数清表头列数；
  - 不要合并单元格；
  - 空 td 与 null 规则；
  - 逐行/逐列自查。
- 测试结果从优化前 `14/29` 提升至优化后 `29/29`。
- 相关错误记录见 `doc/mistake.md` E14、E15。

#### 验证结果

- Python 语法检查：通过。
- `AI/prompt.json` 格式检查：通过。
- 初始测试：29 项，14 通过，15 失败。
- 最终测试：29 项，29 通过，0 失败。

***

### 2026-11-27 · 提醒功能准确度测试与提示词优化

#### 本次内容

- 新增 `test/reminder/doc/` 测试归档目录，包含测试脚本、优化前后结果和完整说明文档。
- 新增自动化测试脚本 `test_reminder_accuracy.py`，覆盖时间格式、触发窗口、解析入库、提示词覆盖、通知内容和课前提醒边界。
- 修复 `_check_time()` 时间校验漏洞：拒绝 `24:00`、`12:60`、`99:99`、不存在日期等非法输入。
- 重写 `REMIND_PROMPT`：补充 12 小时制、相对时间向上取整、跨天、X月X日、重复提醒限制、多事项澄清和内容去噪规则。
- 测试结果从优化前 `29/39` 提升至优化后 `39/39`。
- 相关错误记录见 `doc/mistake.md` E12、E13。

#### 验证结果

- 初始测试：39 项，29 通过，10 失败。
- 最终测试：39 项，39 通过，0 失败。
- 测试脚本退出码为 0，最终逐项结果写入 `results_final.json`。

***

### 2026-11-27 · 修复技能与知识库卡片重叠

#### 本次内容

- 修复技能工具管理折叠面板与知识库管理卡片贴边的问题。
- 折叠面板补充 `margin-bottom: 16px`，与设置页其他卡片保持相同间距。
- 折叠面板改用与 `.card` 一致的边框、圆角、阴影和展开态分隔线。
- 统一折叠区内部标题和说明文字的字体、颜色、行高与间距。
- 详见 `doc/mistake.md` E11。

#### 验证结果

- 设置页 JavaScript `node --check`：通过。
- 折叠面板样式与相邻卡片间距配置已确认。

***

### 2026-11-27 · 设置页 UI 布局优化

#### 本次内容

- 模型配置区新增“添加模型”按钮，自定义模型填写改为弹窗表单，保留原有字段和暂存逻辑。
- 技能工具管理区改为默认收起的折叠面板，用户点击标题栏后展开或收起。
- 技能区新增“添加技能”按钮，自定义技能填写/编辑改为弹窗表单；编辑按钮会打开同一弹窗并回填数据。
- 弹窗支持右上角关闭、取消按钮、点击遮罩关闭和 Esc 关闭；提交成功后自动关闭。
- 补充统一弹窗样式、折叠面板样式和响应式宽度，保持与设置页整体风格一致。
- 未改变任何已有接口和表单 ID，后端保存逻辑不受影响。

#### 验证结果

- 设置页 JavaScript `node --check`：通过。
- 结构检查：添加模型/添加技能按钮、两个弹窗、技能折叠面板均已就位。
- 响应式检查：弹窗宽度使用 `min(560px, calc(100vw - 32px))`，小屏下自动适配。

***

### 2026-11-27 · 用户级技能工具管理

#### 本次内容

- 新增 `user_tool_config` 表，按用户保存默认技能禁用列表与自定义技能配置。
- 新增 `Backend/service/user_tool_config_service.py`，支持默认技能启停、自定义技能新增、编辑、启停和删除。
- `AI/orchestrator.py` 增加用户工具上下文：Function Calling 与关键词兜底只暴露当前用户启用的技能。
- 自定义技能采用 HTTP GET/POST 调用方式；安答会把任务文本作为 `task` 参数发送，支持可选 API Key、请求体模板和超时时间。
- 新增设置页接口：技能列表、默认技能切换、自定义技能增改删与启停。
- 设置页新增“技能工具管理”卡片，分区展示默认技能和自定义技能，并提供即时状态反馈。
- 未登录访问技能接口返回 401；所有技能配置按 `user_id` 隔离。

#### 验证结果

- Python 语法解析：通过。
- 设置页 JavaScript `node --check`：通过。
- OpenAPI：已注册 5 个技能管理接口。
- 用户隔离验证：用户 1 禁用默认技能并添加自定义技能后，不影响用户 2。
- 路由验证：禁用后的默认技能不再进入候选工具，启用的自定义技能进入候选工具。
- 自定义工具调用验证：请求体中正确合并配置模板与 `task` 参数。
- 权限验证：未登录访问 `/settings/tools` 返回 401。

***

### 2026-11-27 · 新增隐私协议与注册同意机制

#### 本次内容

- 新增 `doc/隐私协议.md`，协议版本 v1.0，覆盖数据收集范围、使用目的、存储保护、第三方共享、用户权利、服务条款和协议更新机制。
- 在 `doc/docs_index.json` 登记“安答隐私协议与用户服务条款”为公开文档，文档中心可随时查阅。
- 注册页在提交前展示协议正文与版本号，必须勾选同意后才能注册；未提供同意时后端也会拒绝注册。
- 用户表新增 `agreement_accepted_at`、`agreement_version` 字段，注册时记录用户同意时间和协议版本。
- 后端注册接口校验 `agreement_accepted` 与 `agreement_version`，版本号以文档清单为准，避免页面展示版本与记录版本不一致。
- 注册页提供“查看完整协议与文档中心”入口，便于用户阅读全文。

#### 验证结果

- Python 语法解析：通过。
- 注册页模块脚本与普通脚本 `node --check`：通过。
- 协议文档接口：可读取，版本号为 1.0。
- 注册校验：未勾选同意被拒绝；勾选同意后注册成功。
- 同意记录：用户表中的协议版本与同意时间写入成功。
- 数据库迁移：实际用户表已新增两个同意记录字段。

***

### 2026-11-27 · 修复文档中心 `/docs` 路由冲突

#### 本次内容

- FastAPI Swagger UI 从 `/docs` 迁移到 `/api-docs`，ReDoc 迁移到 `/api-redoc`。
- 业务文档接口继续使用 `GET /docs`、`GET /docs/{slug}`。
- 前端请求封装增加非 JSON 响应与网络失败的具体提示。
- 详见 `doc/mistake.md` E10。

#### 验证结果

- `GET /docs` 返回 `application/json`，`code=0`，文档数量为 1。
- `docs_viewer.js` 通过 `node --check`。

***

### 2026-11-27 · 接入文档系统与工作台查看入口

#### 本次内容

- 新增 `doc/docs_index.json` 作为文档清单，统一登记文档标题、分类、描述、源文件、图标和公开规则。
- 新增 `Backend/service/doc_service.py` 与 `GET /docs`、`GET /docs/{slug}` 接口；仅按清单白名单读取 `doc/` 下的 Markdown 文件，防止路径穿越。
- 权限规则：清单中 `public=true` 的文档无需登录即可查看；`public=false` 的文档需登录后才可见。当前“安答用户帮助”为公开文档。
- 新增文档中心页面 `Frontend/pages/docs.html`：支持文档列表、分类展示、关键词搜索和正文阅读。
- 新增共享渲染脚本 `Frontend/assets/docs_viewer.js` 与样式 `Frontend/assets/docs.css`，文档中心与工作台抽屉使用同一渲染逻辑和同一接口。
- 工作台顶部新增“📚 文档”按钮，点击后在**当前页面打开文档抽屉**，无需跳转到新页面。
- 登录页新增“用户帮助”入口，设置页新增“文档中心”入口。
- `doc/用户帮助.md` 仍为唯一内容源；两处展示都从 `/docs/{slug}` 实时读取，修改源文件即可同步更新。

#### 入口与展示方式

| 位置 | 入口 | 展示方式 |
| --- | --- | --- |
| 工作台顶部 | “📚 文档”按钮 | 当前页面右侧抽屉，点击文档标签切换内容 |
| 文档中心 | 登录页“用户帮助”、设置页“文档中心” | 左侧文档列表 + 搜索 + 右侧正文 |
| 公共文档 | 无需登录 | 登录页与文档中心均可查看 |
| 登录可见文档 | 登录后可见 | 未登录时接口返回需要登录提示 |

#### 验证结果

- Python 语法解析：通过。
- 共享文档脚本 `node --check`：通过。
- OpenAPI：已注册 `/docs`、`/docs/{slug}`。
- 公开访问验证：未登录可读取“安答用户帮助”文档内容。
- 文档清单验证：仅公开文档出现在未登录列表中。

***

### 2026-11-27 · 新增用户帮助文档

#### 本次内容

- 新增 `doc/用户帮助.md`，面向非技术用户提供安答使用帮助。
- 文档包含术语说明、快速定位表、常见问题分类、通用故障排查流程、技术支持方式与反馈信息要求。
- 常见问题按登录与账号、页面与对话、模型与 API Key、知识库、图片与文档、课表/提醒/日历分类。
- 每个问题统一包含现象描述、可能原因和解决步骤。
- 明确反馈时应提供的信息与不应提供的敏感信息，保持术语统一。

#### 验证结果

- 文档结构检查：包含用户要求的全部章节。

***

### 2026-11-27 · 重写 Function Calling 工具简介

#### 本次内容

- 重写 `Backend/service/agent_service.py` 中全部 14 个工具的 `desc` 字段。
- 每个工具说明统一为五段式：功能、调用条件与示例、task 输入要求、输出结果、排除/易混淆场景。
- 强化 `AI/orchestrator.py` 的通用 `task` 参数说明：必须包含工具所需具体参数，信息不足时不得编造，应先追问。
- 重点澄清 knowledge 工具会按用户开关检索系统知识库与个人知识库，避免与 web_search、课表/提醒工具混淆。

#### 验证结果

- Python 语法解析：通过。
- 工具注册检查：14 个工具均包含完整五段式说明。

***

### 2026-11-27 · 设置页新增知识库管理

#### 本次内容

- 新增用户知识库表 `user_knowledge_entry`，按 user_id 保存个人知识条目及向量。
- `user_model_config` 新增 `system_kb_enabled`，支持每个用户独立启用/禁用安工大知识库。
- 设置页新增“知识库管理”卡片：系统库开关、个人条目创建入口、条目列表和删除操作。
- `knowledge` 工具按用户配置决定是否检索系统知识库，并合并个人知识库命中结果。
- 新增接口：GET /settings/knowledge、POST /settings/knowledge/system、POST /settings/knowledge/entries、DELETE /settings/knowledge/entries/{entry_id}。
- 个人条目新增时自动向量化；检索时按余弦相似度排序，与系统知识库共用阈值。

#### 验证结果

- Python 语法解析：通过。
- 设置页 JavaScript node --check：通过。
- OpenAPI 已注册 4 个知识库接口。
- 用户隔离验证：用户 1 添加的条目不会出现在用户 2；系统库开关互不影响。
- 检索与删除验证：个人条目可被检索，删除后条目数归零。
- 数据库迁移验证：system_kb_enabled 字段与 user_knowledge_entry 表均已落地。

***

### 2026-11-27 · 修复删除自定义模型后密钥残留

#### 本次内容

- 前端删除自定义模型时，同步移除该模型对应的 API Key 输入框与待保存密钥。
- 后端保存配置时对比新旧自定义模型，自动清理已被删除模型专属的环境变量密钥。
- 内置服务密钥（如 GLM_API_KEY、SILICONFLOW_API_KEY）和与模型无关的用户配置项不会被误删。
- 若多个自定义模型共用同一个环境变量名，只有在最后一个使用它的模型被删除后才会清理。

#### 验证结果

- Python 语法解析：通过。
- 设置页 JavaScript node --check：通过。
- 用户配置验证：删除自定义模型并保存后，对应 Key 被移除；无关 Key 保留。

***

### 2026-11-27 · 设置页隐藏专用模型检测状态

#### 本次内容

- 设置页只对具备 `chat` 能力的模型显示检测状态。
- OCR / Vision / 翻译 / 文生图 / 向量等专用模型不再显示“未检测”徽标，避免用户误以为系统异常。
- 检测逻辑保持不变：仍只对文本模型发送 1-token 请求，首次保存自动检测和手动检测机制不变。

#### 验证结果

- 设置页 JavaScript `node --check`：通过。

***

### 2026-11-27 · 取消非文本模型特殊检测

#### 本次内容

- 按用户要求撤销上一版“按能力分类的模型检测”，不再对 OCR / Vision / 翻译 / 文生图 / 向量模型发送特殊请求。
- `probe_down()` 恢复为仅对具备 `chat` 能力且配置了 Key 的模型发送 1-token 文本 chat 请求。
- 保留“用户首次保存配置自动检测一次 + 设置页手动触发 + 按用户保存结果并参与排序”的机制。
- 设置页移除检测方式说明和能力标签，恢复“可用 / 不可用 / 未检测”的简单展示。
- 上一版能力分流记录保留，不覆盖历史版本信息。

#### 改动对照

| 项目 | 上一版 | 当前版本 |
| --- | --- | --- |
| 检测范围 | 5 类能力分流检测 | 仅 `chat` 能力模型 |
| OCR / 向量 / 生图模型 | 发专用请求 | 跳过，显示未检测 |
| 检测结果字段 | 含 ability / probe_kind / probe_label | 恢复基础字段 |
| 设置页展示 | 显示检测方式 | 只显示可用状态 |
| 触发机制 | 首次保存 + 手动 | 不变 |

#### 验证结果

- Python 语法解析：通过。
- 设置页 JavaScript `node --check`：通过。
- 分流测试：仅 `chat` 能力模型被探活，文生图 / 向量 / 视觉 / 翻译专用模型均被跳过。
- 请求体验证：只发送 `model / messages / max_tokens` 的 1-token 文本请求。

***

### 2026-11-27 · 按能力分类的模型可用性检测

#### 本次内容

- 模型探活不再统一使用文本 chat 请求，改为按能力自动选择最小化检测方式：
  - 文本 / 推理 / 工具调用 / 数学等：1-token chat 请求；
  - OCR / Vision：带 1×1 小图的 chat 请求；
  - 翻译：短句翻译请求；
  - 文生图：生成 1 张 256×256 小图；
  - 向量：提交 1 条短文本到 embeddings 端点。
- 新增 `_probe_target()`：按模型权重最高的可检测能力选择检测类型，避免 OCR、向量、生图模型被误判。
- 检测结果新增 `ability`、`probe_kind`、`probe_label` 字段，并继续按用户保存到 `probe_state` 与 `calling_times`。
- 设置页新增检测方式说明，并在每个模型的状态徽标上显示“文本 / 翻译 / 视觉/OCR / 文生图 / 向量”。
- 无法用现有轻量请求检测的能力（如纯 ASR）会被跳过，不误报为不可用。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 探活请求 | 所有模型都发 1-token chat | 按能力分流为 5 类请求 |
| OCR/Vision 模型 | 可能被文本请求误判可用 | 用带小图的 chat 请求检测 |
| 翻译模型 | 只测文本接口 | 用短句翻译检测 |
| 文生图模型 | 用 chat 请求检测，语义错误 | 调用 images/generations 检测 |
| 向量模型 | 用 chat 请求检测，语义错误 | 调用 embeddings 检测 |
| 页面展示 | 只显示可用/不可用 | 同时显示检测方式与能力 |

#### 验证结果

- Python 语法解析：通过。
- 设置页 JavaScript `node --check`：通过。
- 内置模型映射验证：
  - DeepSeek-OCR / PaddleOCR-VL → `ocr/vision`
  - Hunyuan-MT → `translation`
  - Kolors / CogView → `image`
  - bge-m3 → `embedding`
- 分流请求验证：5 类 probe_kind 均正确生成对应 payload，且响应解析通过。

***

### 2026-11-27 · 模型可用性检测改为按需触发

#### 本次内容

- 停用 `AI/health.py` 的后台定时探活线程，服务启动不再自动检测模型。
- 每个用户首次保存模型配置时自动执行一次可用性检测，结果保存到该用户的 `user_model_config` 中。
- 检测结果包含可用状态、耗时、错误信息和排序分；排序分写入用户级 `calling_times`，直接影响该用户的模型候选链顺序。
- 新增 `POST /settings/models/probe`，供用户在设置页手动触发检测。
- 设置页新增“模型可用性检测”按钮、最近检测时间、每个模型的可用/不可用/未检测状态。
- `user_model_config` 表新增 `probe_state`、`calling_times`、`probed_at` 字段，并加入旧库迁移。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 触发方式 | 服务启动后每 5 分钟自动探活 | 首次保存配置自动一次 + 用户手动点击 |
| 检测范围 | 全局内置模型 | 当前用户启用的模型（含自定义模型） |
| 结果存储 | 进程内全局变量，重启丢失 | 按用户存数据库 |
| 排序依据 | 全局 `Calling_time` | 用户级 `calling_times` |
| 页面反馈 | 只能在 `/health` 看 | 设置页显示检测时间与逐模型状态 |

#### 涉及文件

- `Backend/app.py`：移除启动时的后台探活线程。
- `AI/health.py`：改为兼容入口，不再启动线程。
- `AI/model_router.py`：`probe_down()` 返回检测结果；排序读取用户级分数；`status()` 读取用户级探活状态。
- `Backend/models/model_config.py`：新增探活结果字段。
- `Backend/database.py`：旧库字段迁移。
- `Backend/service/user_model_config_service.py`：首次保存自动探活、手动探活、结果持久化。
- `Backend/routes/settings.py`：新增 `/settings/models/probe`。
- `Frontend/pages/settings.html`：新增检测按钮与结果展示。

#### 验证结果

- Python 语法解析：通过。
- 设置页 JavaScript `node --check`：通过。
- OpenAPI：已注册 `/settings/models/probe`。
- 首次保存自动探活：调用 1 次并写入 `probe_state`、`calling_times`、`probed_at`。
- 第二次保存：不再自动探活。
- 手动探活：按钮接口触发一次新检测。
- 用户级排序分：上下文中的 `calling_times` 能覆盖全局分数。
- 数据库迁移：实际库已拥有 `probe_state`、`calling_times`、`probed_at` 三列。

***

### 2026-11-27 · 用户级模型配置（按 user_id 隔离）

#### 本次内容

- 纠正上一版“全局模型配置”的设计：模型启停、能力权重、自定义模型和 API Key 改为**每个用户独立保存**。
- 新增 `user_model_config` 表和 `Backend/service/user_model_config_service.py`，按 `user_id` 存储用户配置。
- 后端中间件解析 Bearer token，把当前用户的模型配置注入 `model_router` 的 `ContextVar`。
- `AI/model_router.py` 改为按请求上下文合并用户配置：禁用过滤、权重覆盖、自定义模型和 API Key 均按用户生效。
- `/settings/models` 与 `/settings/models/save` 改为读写当前用户配置；API Key 不再写入 `.env`，也不在页面回显。
- 设置页文案改为“仅本账号生效”。

#### 改动对照

| 项目 | 改动前（全局版） | 改动后（用户级） |
| --- | --- | --- |
| 配置范围 | 所有用户共享 | 按 `user_id` 隔离 |
| API Key | 写入 `.env` | 存用户配置表，仅当前账号可用 |
| 内置模型启停 | 重写 `models.json` | 用户级 `disabled_models` |
| 能力权重 | 重写 `models.json` | 用户级 `weight_overrides` |
| 自定义模型 | 全局 `models.json` | 用户级 `custom_models` |
| 生效方式 | 重写文件后热重载 | 每次请求按 token 注入用户上下文 |

#### 涉及文件

- `Backend/models/model_config.py`：新增用户配置表。
- `Backend/database.py`：初始化时加载新表。
- `Backend/service/user_model_config_service.py`：新增用户级配置读写服务。
- `Backend/service/model_config_service.py`：保留内置模型清单与校验，移除全局写文件逻辑。
- `Backend/service/auth_service.py`：新增 `resolve_session_user()`。
- `Backend/app.py`：新增请求中间件注入用户模型上下文。
- `Backend/routes/settings.py`：改为读写当前用户配置。
- `AI/model_router.py`：改为按用户上下文生效。
- `Frontend/pages/settings.html`：更新文案为“仅本账号生效”。

#### 验证结果

- Python 语法解析：通过。
- 设置页 JavaScript `node --check`：通过。
- OpenAPI：`/settings/models`、`/settings/models/save` 已注册。
- 临时 SQLite 验证：用户 1 的禁用、权重、自定义模型和 Key 均不影响用户 2。
- 路由上下文验证：用户 1 上下文读到自己的禁用/权重/Key/自定义模型；重置后恢复全局配置。
- 删除临时验证脚本时被安全守卫拦截，详见 `doc/mistake.md` E6。

#### 使用方式

1. 登录后在“设置 → 模型配置”中修改配置。
2. 所有修改只影响当前账号，不会写入 `.env` 或改动全局模型文件。
3. 保存后下一次请求即按新配置路由；API Key 只显示“已配置/未配置”。

***

### 2026-11-27 · 设置页：模型配置（启停 / API Key / 自定义模型 / 能力权重）

#### 本次内容

- 新增 `GET /settings/models` 与 `POST /settings/models/save`：读取模型配置、保存模型配置与 API Key。
- 新增 `Backend/service/model_config_service.py`：校验配置、原子写入 `AI/models.json` 和 `.env`，并同步刷新进程内环境变量；API Key 不回传明文。
- `AI/model_router.py` 增加 `enabled` 过滤与 `reload_models()`，保存配置后立即热重载，无需重启服务。
- 设置页新增模型管理区：API Key 填写、模型启停、能力权重编辑、自定义模型新增/删除。
- Vite 增加 `/settings` 代理。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 模型启停 | 只能在 `models.json` 手动删改 | 设置页勾选框启停；路由器按 `enabled` 过滤 |
| API Key | 需手工编辑 `.env` | 设置页输入后写入 `.env`，页面只显示“已配置/未配置” |
| 自定义模型 | 需手写 JSON | 表单填写 ID、model_name、endpoint、Key、能力权重即可添加 |
| 能力权重 | 只能改 JSON 文件 | 每个模型按能力逐项编辑（0~100） |
| 生效方式 | 改完需重启服务 | 保存后调用 `reload_models()` 立即生效 |

#### 涉及文件

- `Backend/routes/settings.py`：新增设置路由。
- `Backend/service/model_config_service.py`：新增配置读写服务。
- `Backend/app.py`：注册 `/settings` 路由。
- `AI/model_router.py`：支持 `enabled` 过滤与热重载。
- `Frontend/pages/settings.html`：新增模型管理 UI。
- `Frontend/vite.config.js`：新增 `/settings` 代理。

#### 验证结果

- Python 语法解析：通过。
- 设置页内联 JavaScript `node --check`（UTF-8）：通过。
- FastAPI OpenAPI：`/settings/models`、`/settings/models/save` 均已注册。
- 配置服务：`get_view()` 正常；样例模型校验通过。
- 用临时文件验证 `save_config()`：模型写入 `models.json`、API Key 写入 `.env` 均成功。
- 禁用过滤验证：禁用模型不会进入 `_chain()`；`status()` 中 `enabled` 正确返回 `False`。

#### 使用方式

1. 登录后在右上角点击“⚙ 设置”，进入“模型配置”。
2. 在“API Key 配置”中填写自己的 Key，点击“保存模型配置”写入 `.env`。
3. 取消勾选某个模型即可禁用它；滚轮展开模型可编辑各能力权重。
4. 在“新增自定义模型”中填写 OpenAI 兼容端点和能力权重，先“添加到列表”，再点“保存模型配置”。
5. 配置是全局的，会影响所有会话；API Key 不会在页面回显，只显示是否已配置。

***

### 2026-11-26 · 设置页：退出登录 / 注销账号

#### 本次内容

- 新增 `Frontend/pages/settings.html`：展示当前账号信息，支持退出登录与注销账号。
- 注销账号采用“账号密码校验 + 输入‘注销账号’确认文字”双重确认，防止误操作。
- 新增后端 `POST /auth/delete_account`：校验登录态和账号密码，清理聊天记录、课表、备忘、提醒、云盘文件及账号本身。
- `Frontend/pages/agent_ai.html` 顶部新增“⚙ 设置”入口。
- `Frontend/index.html` 支持 `?logout=1` 与 `?account=deleted` 登录页提示。

#### 改动对照

| 项目 | 改动前 | 改动后 |
| --- | --- | --- |
| 设置入口 | 工作台没有设置入口 | 工作台顶部有“⚙ 设置”按钮，跳转设置页 |
| 退出登录 | 页面内没有统一入口 | 设置页一键退出，调用 `/auth/logout` 并清理本地缓存 |
| 注销账号 | 无账号注销能力 | 设置页双重确认后调用 `/auth/delete_account` |
| 后端账号删除 | 无接口、无数据清理 | 新增接口，按 `user_id` 删除业务数据、用户记录和上传目录 |
| 登录页反馈 | 退出/注销后无提示 | 通过查询参数显示绿色成功提示 |

#### 涉及文件

- `Backend/routes/auth.py`：新增 `Delete_account_must` 与 `/auth/delete_account` 路由。
- `Backend/service/auth_service.py`：新增 `delete_account()`，含限流、密码校验、事务删除和文件清理。
- `Frontend/pages/settings.html`：新增设置页。
- `Frontend/pages/agent_ai.html`：新增设置入口样式、按钮和跳转逻辑。
- `Frontend/index.html`：新增退出/注销成功提示。
- `doc/mistake.md`：记录本次验证时遇到的环境依赖问题。

#### 验证结果

- Python 语法解析：通过。
- 设置页内联 JavaScript `node --check`：通过。
- FastAPI 路由导入验证：当前解释器未安装 `fastapi`，未能执行；详见 `doc/mistake.md`。

#### 补充验证（2026-11-27）

- 修复虚拟环境中 cp311/cp312 依赖 ABI 不一致后（详见 `doc/mistake.md` E4），重新验证：
  - `pip check` → `No broken requirements found.`
  - `from Backend.app import app` → 导入成功，OpenAPI 路径包含 `/auth/delete_account`。
  - `python -m Backend.app` → 启动成功；`GET /health` → `message: ok`。

#### 使用方式

1. 登录后在右上角点击“⚙ 设置”。
2. “退出登录”：直接结束当前会话并清理本地缓存。
3. “注销账号”：输入账号密码，并准确输入“注销账号”后确认。该操作不可逆。

***

## 历史版本信息（从发布包归档合并保留）

| 日期/阶段 | 版本/里程碑 | 关键信息 | 归档来源 |
| --- | --- | --- | --- |
| AI 端重写阶段 | `0c132ca` 整体重写 | 删除旧 `AI/`、`tool/`，改为“统一 provider + 能力权重路由 + 模型注册表”；Ollama 的 `/v1` 为 OpenAI 兼容端点，因此不再需要单独 `ollama.py`。 | `docs/PROJECT_SUMMARY.md` §五.1、`docs/refactoring.md` |
| 2026-11-01 | 文档校订与全量代码检查 | `contract.md` 校订为现状版；`Error_code_documentation.md` 升级为“拟人化 v2”；`plan.md` 由纯规划改为“规划 vs 实现现状”对照版；`PROJECT_SUMMARY.md` 成为反映当前真实状态的唯一总览文档。 | `docs/contract.md`、`docs/Error_code_documentation.md`、`docs/plan.md`、`docs/PROJECT_SUMMARY.md` |
| 2026-11-01 | 架构与功能现状 | 14 个 Agent 工具；Function Calling 主路径 + 关键词兜底 + 本地 Ollama 离线兜底；能力权重路由；`chat_message` 表作为跨设备历史与模型记忆单一真相源。 | `docs/PROJECT_SUMMARY.md` §二、§三、§四 |
| 2026-11-01 | 安全与并发问题清单 | 当时归档记录的问题包括：验证/重置 token 共用过期字段、缺少限流、健康检查空转、SQLite 未开 WAL、token 明文入库等。当前代码已部分修复（拆分 `verify_expires`/`reset_expires`、加入限流、开启 WAL、`session_token` 改存 SHA-256 摘要），以当前代码为准。 | `docs/PROJECT_SUMMARY.md` §六 |
| 2026-11-06 | 答辩/汇报材料定稿 | 基于全量代码检查 + 七轮内部模拟提问（70 题）整理；口径包含 14 工具、三级降级、0.7 质量 + 0.3 速度权重、Spearman ρ=-0.750、知识库阈值 0.56。 | `docs/校园知识库答辩问题.md`（发布包内文件名编码后显示异常） |
| 2026-11-24 | 开发工具问题修复 | E1：`agent_ai.html` 混合行尾导致 Edit 匹配失败；E2：PowerShell 5 内联 `python -c` 嵌套双引号被吞。两条均已解决，详见 `doc/mistake.md`。 | `docs/mistake.md` |
| 2026-11-26 | 发布包归档 | 生成 `anda_release_20261126.zip`，内含源码、`docs/` 文档、实验数据与前端公开文档。 | 项目根目录 `anda_release_20261126.zip` |

### 历史功能演进摘要

- **认证体系**：早期规划使用 bcrypt；实现改为 PBKDF2-HMAC-SHA256（12 万次迭代 + 随机盐 + `compare_digest`）。后续补充邮件激活、密码重置、限流与会话摘要存储。
- **记忆体系**：早期契约中的内存 `memory.recall/remember` 改为 `chat_history_service` + `app.db/chat_message`，支持跨设备同步。
- **路由体系**：早期关键词路由容易误触发（上传图片占位文本中的“提醒”触发 `reminder_set`）；后改为 Function Calling 主路径，关键词只做兜底。
- **模型权重**：glm-4.7-flash 因 429 频发加入 `stream_timeout:15` 与 `thinking`，星辰加入 `enable_thinking:true`，general 权重由 10 调为 5；依据为实测首块耗时与可用性。
- **部署形态**：开发期 Vite(5173) + FastAPI(8000)；生产规划为 `npm run build` 后由 FastAPI `StaticFiles` 单端口托管，公开域名 `anda.dpdns.org` 经 cloudflared 隧道访问。

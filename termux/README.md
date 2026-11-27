# 安答 · Termux 精简版

在 Android 的 Termux 中直接运行的版本。后端 FastAPI 同时托管前端静态页面与 API，**只需一个端口、零 Node 依赖**。

## 精简了什么

| 项目 | 原版 | Termux 版 |
| --- | --- | --- |
| 前端 | Vite 开发服务器（Node/npm，5173） | 纯静态文件由后端直接托管（8000） |
| 访问端口 | 后端 8000 + 前端 5173 | 单端口 8000 |
| 测试/实验 | `test/`、`docs/`、`Backend/test/` | 已移除 |
| 构建产物 | `node_modules/`、`package*.json`、`vite.config.js` | 已移除 |
| 运行数据 | 带开发库 `app.db`、日志、上传文件 | 不含业务库，首次启动自动创建；内置知识库 `Knowledge.db` |
| 缓存 | `__pycache__`、`*.pyc` | 已移除 |
| 依赖 | 含未使用的 `python-dotenv` | 已移除 |
| 模型能力测试 | 依赖 `test/` 题库的自动评测 | 精简为提示：请在电脑版测试后填权重 |
| 功能 | 全部 Agent 工具与页面 | **完整保留**（14 个工具、三栏界面、设置页等；仅能力测试降级） |

目录结构：

```
termux/
├── AI/          模型注册表、路由器、编排器、提示词
├── Backend/     FastAPI 主体（含静态托管出口）
├── Frontend/    静态页面与资源（index.html / pages / assets）
├── tool/        Agent 工具集
├── Data/        知识库 Knowledge.txt + Knowledge.db；业务库首次启动自动生成
├── doc/         用户帮助与隐私协议（供 /docs 接口读取）
├── setup.sh     依赖安装脚本
├── start.sh     启动脚本
└── .env.example 环境变量模板
```

## 安装与启动

把整个 `termux` 目录拷到 Termux 的家目录（例如 `$HOME/anda`），然后：

```bash
cd $HOME/anda
bash setup.sh
nano .env          # 至少填一个模型 Key，例如 GLM_API_KEY 或 SILICONFLOW_API_KEY
bash start.sh
```

> 没有模型 Key 时只能打开页面，对话会走离线兜底；手机上通常没有 Ollama，建议至少配置一个云端 Key。

访问方式：

- 手机本机：`http://127.0.0.1:8000`
- 同一 Wi-Fi 的其他设备：`http://手机IP:8000`（可在 Termux 执行 `ifconfig` 查看 IP）
- 公网访问（可选）：手机装 cloudflared 后执行 `cloudflared tunnel --url http://localhost:8000`，把生成的地址填入 `.env` 的 `FRONTEND_BASE_URL`，邮件重置链接才能指向公网入口。

## 后台运行与停止

```bash
nohup bash start.sh > Data/server.log 2>&1 &   # 后台启动
kill $(pgrep -f 'python -m Backend.app')       # 停止
```

`start.sh` 会自动调用 `termux-wake-lock` 防止息屏后服务被冻结。修改 `.env` 中 `PORT=` 可换端口（默认 8000），改完重启生效。

## 常见问题

- **pip 安装 SQLAlchemy 失败**：执行 `pkg install -y build-essential python-dev` 后重试 `python -m pip install -r requirements.txt`。
- **局域网打不开**：确认服务监听 `0.0.0.0`（`app.py` 已默认如此），手机与其他设备在同一 Wi-Fi，且没有防火墙阻断 8000 端口。
- **知识库答非所问**：修改 `Data/Knowledge.txt` 会自动触发重建，需要 `SILICONFLOW_API_KEY`（embedding 模型）；未修改时直接使用内置的 `Knowledge.db`。
- **忘记密码邮件发不出去**：`.env` 的 QQ 邮箱 SMTP 配置为空时是开发模式，链接只打印在终端日志里。

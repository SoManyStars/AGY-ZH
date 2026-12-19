# AGY-ZH｜Antigravity 上下文精修汉化工具

面向 Windows 版 **Google Antigravity**（当前适配 **v2.42.0**）的轻量化、可热更新、升级不失效、零破坏风险简体中文汉化补丁工具。

> **开源合规声明**：本仓库及发行包**不包含**任何 Google 专有文件（如 `app.asar` 或 `app.asar.bak`）。补丁会在你的本机以**只读方式**读取已安装的 Antigravity `app.asar`，在临时目录动态构建并校验后，经你主动运行脚本完成备份与替换。

---

## 核心特性

1. **三层解耦架构，兼顾覆盖率与零误伤**
   - **Layer 1（`dist/main.js`）**：本地回环（`127.0.0.1:0`）热重载 i18n 覆写服务，带严格的源地址白名单（防 SSRF）、2.5 秒超时与 `302` 自动回退机制；将 `/i18n/en.json` 无缝切换并合并为中文词库 + 内置精修词条 + 用户热改词典。
   - **Layer 2（`dist/preload.js`）**：超精简 DOM 补漏层，锁定 `<html lang="zh-CN">`（`MutationObserver` 防重置），仅收录 **168 条**多词硬编码界面短语（**0 个单词词条**，彻底杜绝代码/文本误伤），并对 `CODE`、`PRE`、`TEXTAREA`、`INPUT`、`contenteditable`、Monaco/CodeMirror/xterm、Markdown 正文等区域提供物理级免疫。
   - **Layer 3（全部 15 个核心本地 Electron 模块）**：基于语义锚点精准汉化原生菜单、托盘、右键菜单、窗口控制按钮、更新提示、WSL 向导与安全弹窗等，严格保留 `item.id`、`role`、`MenuUpdateStep`、`WINDOW_CONTROL_ACTIONS` 等全部功能标识符。

2. **开发者惯用中英混排风格**
   - 保留 `Agent`、`Subagent`、`Swarm`、`Skill`、`MCP`、`Hook`、`Sidecar`、`Diff`、`Commit`、`Prompt` 等常用专业术语，避免生硬机翻。

3. **毫秒级词条热更新（无需重新打包）**
   - 每次请求均从磁盘实时读取 `%APPDATA%\Antigravity\agy-zh-overrides.json`，修改保存后在 Antigravity 窗口按 **`Ctrl + R`** 即可立即生效。

4. **免 Python、免 Node.js 独立运行**
   - Release ZIP 内置 PyInstaller 单文件 `patch_agy.exe`，目标机器无需安装 Python；若未安装 Node.js，自动启用纯 Python JS 结构完整性校验（UTF-8、括号配对与关键标记检查）。

5. **原子校验与一键回滚**
   - **先构建校验、后关闭进程**；自动按版本创建 `app.asar.bak` + `app.asar.bak.version`；每次写入后执行 `fc /b` 二进制校验；支持双击 `restore-en.bat` 一键还原英文原版。

---

## 快速开始（独立免安装版）

1. 下载并解压发行包 `AGY-ZH-v2.42.0-win-x64.zip` 到任意目录（如 `D:\Tools\AGY-ZH\`）。
2. 双击运行 **`apply-zh.bat`**。
   - 脚本会自动检测安装目录（默认 `%LOCALAPPDATA%\Programs\antigravity`，也可通过环境变量 `AGY_INSTALL_DIR` 自定义）。
   - 自动在临时目录构建并校验补丁 → 关闭运行中的 Antigravity → 备份原版 `app.asar.bak` → 替换并校验 → 重新启动 Antigravity。
3. 完成后即可体验简体中文界面。

---

## 自定义词条热重载（`打开热改词典.bat`）

1. 双击运行 **`打开热改词典.bat`**。
   - 若 `%APPDATA%\Antigravity\agy-zh-overrides.json` 尚不存在，会自动从 `default_zh_overrides.json` 初始化（**绝不会覆盖你已有的修改**）。
   - 检测到 VS Code 时优先用 VS Code 打开，否则使用记事本打开。
2. 编辑 `overrides` 下对应词条的中文文本并保存：
   ```json
   {
     "overrides": {
       "4807029251384182382": "恢复以加载"
     }
   }
   ```
   - 以 `_` 开头的说明字段会被自动忽略。
   - 支持纯字符串（自动保留上游 `placeholders`）或 `{ "message": "...", "placeholders": {...} }` 对象格式。
3. **修改保存后，在 Antigravity 窗口按 `Ctrl + R` 即可热更新生效，无需重新打包！**

> 提示：如需临时禁用前端汉化，可在开发者工具控制台执行：
> ```js
> localStorage.setItem('agy_zh_disabled', '1')
> ```
> 或以环境变量 `AGY_ZH_DISABLED=1` 启动 Antigravity（可同时禁用主进程覆写与右键菜单翻译）。

---

## 抗自动更新启动器（`launch-agy-zh.bat`）

Antigravity 自动更新后会覆盖 `app.asar`。建议为 **`launch-agy-zh.bat`** 创建桌面快捷方式并用它启动：

- 已汉化且版本匹配（退出码 `0`）：**瞬间直接启动** Antigravity。
- 未汉化或刚自动更新（退出码 `2`）：自动调用 `apply-zh.bat --silent-launch` **静默重新打补丁并启动**。
- 其他异常：打印警告并回退启动原版，绝不阻塞日常使用。

---

## 恢复英文原版

双击运行 **`restore-en.bat`**，脚本会自动停止相关进程、将 `app.asar.bak` 还原为 `app.asar`、执行 `fc /b` 二进制校验并重新启动 Antigravity。

---

## 发行包文件清单

- `patch_agy.exe` — 独立打包的动态补丁与校验引擎（免 Python）
- `apply-zh.bat` — 一键动态构建、备份并应用汉化补丁
- `launch-agy-zh.bat` — 抗自动更新智能启动器
- `restore-en.bat` — 一键恢复英文原版
- `打开热改词典.bat` — 快速打开用户热重载词典
- `default_zh_overrides.json` — 内置默认上下文精修词典（400 条）
- `hardcoded_zh.json` — 精简多词硬编码兜底词典（168 条，0 单词）
- `README.md` / `LICENSE` — 说明文档与 MIT 许可证

---

## 从源码构建与测试

### 环境要求
- Python 3.12+（构建 EXE 需安装 `pyinstaller`）
- Node.js 20+（可选，用于运行 `node --check` 与自动化集成测试）

### 目录结构
```text
AGY-ZH/
├── data/
│   ├── default_zh_overrides.json   # 400 条默认精修覆写词典
│   └── hardcoded_zh.json           # 168 条多词硬编码词典
├── scripts/
│   ├── apply-zh.bat
│   ├── launch-agy-zh.bat
│   ├── restore-en.bat
│   └── 打开热改词典.bat
├── src/
│   └── patch_agy.py                # 可移植动态补丁引擎
├── tests/
│   └── test_portable.js            # 自动化回归测试套件
├── build_release.py                # 独立 EXE 与 ZIP 发行包构建脚本
├── LICENSE
└── README.md
```

### 常用命令（PowerShell）
```powershell
# 1. 安装 PyInstaller 并构建独立发行包 ZIP + SHA256
python -m pip install pyinstaller
python build_release.py

# 2. 源码模式检查当前安装状态（0=已汉化，2=未汉化/版本不匹配，1=错误）
python src\patch_agy.py --check-patched

# 3. 源码模式构建到临时路径并保留 staging 目录供测试
python src\patch_agy.py --output "$env:TEMP\agy_test.asar.zh" --staging "$env:TEMP\agy_test_staging"

# 4. 运行自动化测试套件
node tests\test_portable.js --staging "$env:TEMP\agy_test_staging"
```

---

## 常见问题

- **自定义安装路径怎么办？** 设置环境变量 `AGY_INSTALL_DIR` 指向 Antigravity 安装目录（包含 `Antigravity.exe` 和 `resources\app.asar` 的文件夹）。
- **没有安装 Node.js 可以使用吗？** 可以。补丁引擎检测到无 Node.js 时会自动切换为纯 Python 结构完整性校验，正常完成构建与校验。
- **会修改或损坏用户数据与项目代码吗？** 不会。补丁仅处理 Electron 资源包中的界面文案，且内置多层代码/编辑器/输入区物理免疫规则。

---

## 免责声明与开源许可

- 本项目为第三方社区开源工具，与 Google 或 Antigravity 官方无任何隶属关系。
- 本项目不分发任何 Google 专有二进制文件、源码或 `app.asar`。
- 请仅在你拥有合法使用权的本机 Antigravity 客户端上使用，并自行承担升级兼容性风险。
- 本项目基于 [MIT License](LICENSE) 开源。

# GitHub Sync 复用调研（2026-12-21）

## 基线

- 需求：本机桌面工具，连接 GitHub 仓库、新建仓库、上传文件 / 文件夹；令牌本机保存，不经第三方服务。
- 环境（本机实测）：Python 3.13（`python`，无 tkinter）、Python 3.14（`py`，含 tkinter 8.6、requests 2.34.2）、git 2.55、gh 2.101（已登录）、Node 22。无 PySide6、keyring。
- 约束：零第三方依赖优先，避免用户额外安装。

## 候选对照

| 候选 | 内容 | 适配判断 | 许可 | 证据层级 | 决定 |
|---|---|---|---|---|---|
| GitHub REST API（Git Data API） | 官方接口：blobs / trees / commits / refs，可把多个文件合并成一次提交 | 直接满足「上传文件/文件夹」，无需本机 Git | 官方服务 | 2 局部实测（只读接口实测通过；写接口用内存模拟验证） | **采用**（`requests` 直连） |
| GitHub CLI（gh） | 本机已登录，`gh auth token` 可取令牌 | 复用现有登录，免去手动建令牌 | MIT | 2 局部实测（`gh auth token` 取令牌成功，`--check` 通过） | **采用**（作为可选登录方式） |
| PyGithub/PyGithub | Python 封装库，7.8k star，2026-12 仍在维护 | 需额外 pip 安装；本项目只需 6 个接口，引入后收益有限 | LGPL-3.0 | 1 源码核查（未安装运行） | 不采用，保留为备选 |
| Windows DPAPI（ctypes） | 系统自带加密接口 | 令牌落盘加密，零依赖 | 系统组件 | 2 局部实测（加密保存 / 解密读取往返一致） | **采用** |
| GitHub Desktop 等完整客户端 | 功能全但体量大、需安装 | 与「轻量、可定制上传目录」的目标不匹配 | MIT | 4 未深入 | 不采用 |

## 已验证 / 未验证

- 已验证：`py -m py_compile` 通过；`--smoke` GUI 启动正常；`--check` 连接成功并列出仓库；`tests/test_upload_logic.py` 4 项通过（嵌套目录上传保留原文件、空仓库首次上传、覆盖单文件不影响同目录、文件夹递归下载）。离线测试抓出并修复了一个目录深度计算 bug（根目录与一级目录被当作同层）。
- 未验证：对真实仓库的写入（新建 / 上传 / 删除）。原因是在用户账号上创建仓库属于外部操作，未经许可未执行。可运行 `py github_sync.py --selftest` 完成端到端验证（会新建并删除一个临时私有仓库）。

## 证据说明

- PyGithub 仓库状态来自 `gh search repos`（2026-12-21），未固定 commit 阅读；仅作为候选对比，未复制其代码。

## 打包与安装（2026-12-21 追加）

- 复用 PyInstaller（GPL + 例外条款，允许打包自有程序）生成单文件 GitHubSync.exe（约 16 MB），打包时排除 PIL / pytest。
- 图标由 Pillow 程序化绘制（`tools/make_icon.py`），未使用图像生成服务。
- 安装脚本使用 Windows 自带组件创建快捷方式，不引入 Inno Setup / NSIS。
- 验证：exe `--smoke` 退出码 0；实际启动已安装的 exe 并截屏确认界面、自动连接、仓库列表正常（`assets/installed_exe.png`）。修复了高 DPI 下内容区溢出的布局问题。
- 说明：模拟安装时受沙箱限制，文件复制与快捷方式创建是通过与 `install.bat` 等价的步骤执行的，`install.bat` 本身未在沙箱内完整运行。

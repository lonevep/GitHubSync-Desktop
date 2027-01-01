# GitHub Sync

本地运行的 GitHub 仓库同步小工具：连接仓库、新建仓库、上传文件 / 文件夹、浏览与下载。无需安装 Git，也不依赖任何第三方服务或 Python 包。

## 启动

双击 `run.bat`，或在终端执行：

```bash
py github_sync.py
```

要求：Windows + Python（自带 tkinter）+ `requests`。本机已验证 `py`（Python 3.14）可用；注意 `python` 命令指向的 3.13 没有 tkinter，请用 `py`。

## 连接 GitHub（三选一）

| 方式 | 操作 |
|---|---|
| 复用本机 gh 登录 | 点击「使用 gh 登录」，自动读取 `gh auth token`（本机已登录时最省事） |
| 粘贴令牌 | 在 GitHub → Settings → Developer settings → Personal access tokens 创建令牌，粘贴后点「保存并连接」 |
| 清除 | 点「清除令牌」会删除本机保存的令牌 |

令牌权限建议：`repo`（读写仓库，必填）；如需运行自检再加 `delete_repo`。

令牌用 Windows DPAPI 加密后保存在 `%APPDATA%\GitHubSync\token.bin`，只有当前 Windows 账户能解密。

## 功能

1. **仓库列表**：列出你有权限的仓库，支持筛选；选中后点「连接选中仓库」或双击。
2. **新建仓库**：填写名称、描述，选择私有 / 公开、是否初始化 README，点「创建仓库」。
3. **上传文件 / 文件夹**：
   - 「上传到目录」留空 = 仓库根目录，也可填 `docs/v1` 之类的子目录（不存在会自动创建）。
   - 点「添加文件」或「添加文件夹」，每个文件对应一行「仓库内路径」，双击某行可单独修改。
   - 自动跳过 `.git`、`node_modules`、`__pycache__`、`.idea`、`.vscode`。
   - 点「开始上传」，所有文件合并成**一次提交**，同名文件会被覆盖，其他文件保持不变。
   - 单文件上限 100 MiB（GitHub 限制），超限的行会显示为红色。
4. **浏览与下载**：连接仓库后显示完整文件树，选中文件或文件夹点「下载选中」，目录会递归下载。
5. **删除 / 重命名 / 编辑**（在「浏览与下载」页）：
   - 「删除选中」：删除文件或整个文件夹，会弹出确认；删除作为一次提交记录，可在 GitHub 上恢复。
   - 「重命名 / 移动」：输入新的仓库内路径即可重命名，或移动到其他目录（包括尚不存在的目录）。目标路径已存在时会拒绝。
   - 「编辑文件」：1 MB 以内的文本文件可直接在程序内修改，保存后提交。图片等二进制文件需在本地修改后用「上传」覆盖。
6. **设置与关于**：显示当前版本号和最新发布版本号。打开该页时自动查询，也可点「检查更新」重新查询；有新版本时可点「打开发布页面」下载。

## 版本与更新检查

- 版本号写在 `github_sync.py` 的 `APP_VERSION`，显示在窗口标题、左侧导航底部和「设置与关于」页。
- 最新版本号读取自本软件自己的仓库 [`lonevep/GitHubSync-Desktop`](https://github.com/lonevep/GitHubSync-Desktop/releases) 中标记为 Latest 的 Release。每个已安装的版本查询的都是这个固定地址，所以发布新版本后，旧版本都能看到最新的版本号。
- 如果以后要换发布仓库，可在「设置与关于」页的「更新来源」里修改；只有从那个版本起的程序才会使用新地址。
- 发布新版本的步骤：
  1. 修改 `APP_VERSION`（例如改成 `1.2.0`）。
  2. 重新打包：`py -m PyInstaller --noconfirm --clean --onefile --windowed --name GitHubSync --icon assets/icon.ico --add-data "assets/icon.ico;assets" --exclude-module PIL --exclude-module pytest github_sync.py`
  3. 发布 Release，标签必须与版本号一致：
     ```bash
     gh release create v1.2.0 dist/GitHubSync.exe -R lonevep/GitHubSync-Desktop --title "GitHub Sync v1.2.0" --notes "更新说明"
     ```
- Release 的标签需要形如 `vX.Y.Z`，否则旧版本无法比较版本号。

## 命令行

```bash
py github_sync.py --check      # 只读：验证令牌并列出最近 5 个仓库
py github_sync.py --selftest   # 完整自检：新建临时私有仓库 -> 上传 -> 校验 -> 删除（需 delete_repo 权限）
py github_sync.py --smoke      # 启动界面后自动退出，用于安装检查
py github_sync.py --version    # 显示版本号
py github_sync.py --check-update  # 查询最新发布的版本号
py tests/test_upload_logic.py  # 离线测试（不访问网络）
py tests/test_version.py       # 版本号与更新检查的离线测试
```

## 说明

- 「离线」指程序在本机运行、令牌本机加密保存、不经过任何第三方服务器；与 GitHub 同步本身仍需要网络。
- 上传走 GitHub REST API（Git Data API：blob → tree → commit → ref），不需要本机安装 Git。
- 令牌只保存在本机，不会写进日志。
- HTTPS 连接使用 Windows 系统证书库验证（与浏览器、gh 的信任范围一致），因此开启 Watt Toolkit（Steam++）等 GitHub 加速器时也能连接。

## 文件

- `github_sync.py` — 主程序（单文件）
- `ghweb.py` — 模拟 GitHub 网页与 README 编辑器
- `run.bat` — 启动脚本
- `tests/test_upload_logic.py` — 上传 / 下载 / 删除 / 重命名的离线测试
- `tests/test_version.py` — 版本号与更新检查的离线测试
- `research/2026-12-21-github-sync-复用调研.md` — 复用调研记录

## README 创作与模拟 GitHub 网页

连接仓库后，在「仓库列表」页点「README 编辑器」或「模拟 GitHub 网页」，程序会在本机启动一个小型网站并在浏览器中打开（地址形如 `http://127.0.0.1:端口/`，只有本机可以访问）。

- **模拟 GitHub 网页**：按 github.com 仓库页的样式显示仓库名、公开 / 私有标记、Star / Fork 数、文件列表（文件夹在前）、最近一次提交信息，以及渲染后的 README。点文件夹可逐级进入，点文件可查看内容（代码带行号高亮，图片直接显示，Markdown 文件渲染显示）。
- **README 编辑器**：左侧写 Markdown，右侧实时显示 GitHub 风格的预览；有标题、粗体、代码块、表格等快捷按钮。仓库里已有 README 时会自动载入，没有时提供一个模板。
  - 「模板预设」：内置 7 套模板（项目主页、个人主页 Profile README、发布日志、教程 / 学习笔记、作品集 / 简历、使用文档、数据分析报告）。点「应用模板」后「确定」=替换全部内容，「取消」=追加到文末。模板里的账号信息会自动填成当前登录用户。
  - 「创意组件」：16 个现成组件，选中后点「插入组件」写到光标处——技术栈 / 社交 / 仓库信息徽章、技能图标墙、GitHub Stats / 连击 / 语言统计 / 成就奖杯卡片、打字机横幅、贪吃蛇动画、彩虹分割线、访客计数、居中自我介绍、折叠面板、双栏卡片、进度条技能。
  - 「保存到本地 README.md」：下载到本机。
  - 「提交到 main」：直接提交到当前仓库，路径框可以改成 `docs/README.md` 这样的子目录路径。
- 组件服务的可用性：shields.io 徽章、技能图标、打字机、连击卡、贡献热力图（ghchart）、Star History、访客计数在你所在网络可直接加载；`raw.githubusercontent.com` 的图片（如贪吃蛇）在本程序预览时自动经 GitHub API 代理加载，在 GitHub 网页上则由其官方代理显示。加载失败时会显示提示条。
- **个人主页**：顶栏或「仓库列表」页的「个人主页」按钮，仿 github.com 用户主页显示头像、昵称、简介、关注者、精选仓库卡片（按 Star 与最近更新排序），以及你自己的 Profile README（存放在与用户名同名的公开仓库里，没有时给出创建指引）。页面下方是「创意组件画廊」，每个组件都有渲染效果预览，点「插入到编辑器」直接写进编辑器。
- 页面里的 Issues、Pull requests、Watch 等按钮只是装饰，没有对应功能。

## 安装包与桌面版

- 安装包目录：`installer\GitHubSync-Setup\`，双击其中的 `install.bat` 即可安装到 `%LOCALAPPDATA%\GitHubSync`，并在桌面和开始菜单创建「GitHub Sync」快捷方式；`uninstall.bat` 可卸载（会保留已保存的令牌）。
- `GitHubSync.exe` 为单文件程序，也可以不安装直接运行；不需要本机安装 Python 或 Git。
- 桌面图标：`assets/icon.ico`（16–256 像素多尺寸），由 `tools/make_icon.py` 生成，可修改后重新运行。
- 重新打包：见 `installer\README.txt`。
- 界面：左侧导航（仓库列表 / 上传 / 浏览与下载 / 设置与关于）、卡片式布局、底部运行日志。

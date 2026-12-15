# 本地桌面软件

采用与本机“待办事项”“命令便签”相同的 Python + GTK 4 + libadwaita。
系统 Python 运行界面，仓库虚拟环境运行模板及 ROS / Docker 查询业务。
不使用浏览器运行时、不启动 HTTP 服务。

```bash
bash start-desktop.sh
```

启动默认显示模板库，并在后台检查环境；仅在必需环境未就绪时切换到配置页。
「环境与 CLI 配置」「VS Code 插件」位于侧栏底部。点击「一键配置」即可调用现有安装脚本：
检查运行库、配置 CLI 虚拟环境与依赖、添加 ros-cli / rdk-desktop 启动命令、配置 Bash / Zsh PATH 及应用菜单。
缺少系统依赖时通过 pkexec 调用固定的 apt-get 安装命令，由系统授权窗口处理密码，软件不读取或保存密码。
其余安装在用户目录进行，无需 sudo。安装日志与检查结果显示在页面中，已通过项目的细节和安装日志默认折叠，失败或取消授权可重试。
必需项目全部通过才能完成配置；ROS 2 / colcon 单独列为开发功能，不阻止模板浏览。

Ubuntu 22.04 使用 GTK 4.6 / libadwaita 1.1 的兼容布局；24.04 使用新版自适应控件。
22.04 完整系统尚未实测。在主界面无法加载 GTK 时，启动器先尝试通过系统授权安装依赖；
失败后会输出错误，并尝试打开本地浏览器诊断页。

「VS Code 插件」按钮展示 VSIX 所在路径、打开文件夹按钮与手动导入步骤。
安装桌面时会把已有的当前版本 VSIX 复制到 `~/.local/lib/robotics-devkit/extensions/`；
未附带时可以选择已有 VSIX，不会误报插件已安装。

完成状态保存为 `~/.config/robotics-devkit/setup.json`（遵循 XDG_CONFIG_HOME）；
可以随时从侧栏重新进入环境检测。命令行安装仍可使用 `bash setup.sh --desktop`。

已有 CLI 环境时只更新桌面：

```bash
bash desktop/scripts/install-local.sh
rdk-desktop
```

Ubuntu 运行库：`python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-markdown-it`，最低 GTK 4.6 / libadwaita 1.1。
Markdown 说明由 `python3-markdown-it` 解析并使用原生 GTK 控件展示。
无需 Node.js、npm、Rust、GTK 开发包。

`main.py` 是原生界面；`setup_support.py` 不依赖 GTK，负责启动检查与安装配置；
`rdk_cli/desktop_bridge.py` 通过独立进程复用 CLI 业务。
查询在后台线程执行，GTK 主线程只更新控件；ROS 环境不会污染界面进程。
模板库、添加导入、ROS 节点与带类型的话题列表、基础容器查看均保留。
详情随页面自然展开；界面不执行用户填写的任意 shell 命令。

界面使用橙色强调、中性灰工作区、圆角模板卡片和带图标的分组导航；亮暗主题共用布局。
样式集中在 `styles.py`，兼容旧版 GTK 的侧栏使用 libadwaita 1.1 自带的 Flap。
右上角可即时切换亮色 / 暗色，选择保存在
`~/.config/robotics-devkit/appearance.json`，重启后自动恢复；首次启动默认暗色。

窗口缩窄时导航自动收起，可用左上角按钮展开；模板列表与详情自动切为上下排列。
详情独立滚动，文件预览的长行在代码区内横向滚动，不撑宽整页。
窗口最小尺寸为 540 × 420，内容超出高度时可纵向滚动。
详情标签随宽度自动换行。提供 `preview_assets` 的机器人模板增加“模型预览”和“TF 树预览”，
支持图片缩放与打开原始 TF PDF；显示的是模板附带的验证快照，不是实时 ROS 状态。

验证：

```bash
rdk/.venv/bin/python -m pytest -q rdk/tests/test_desktop_install.py rdk/tests/test_desktop_bridge.py
/usr/bin/python3 -m unittest discover -s desktop/tests -p 'test_*.py'
```

桌面安装在 `~/.local/lib/robotics-devkit`，后端仍依赖仓库虚拟环境；移动仓库后重新注册。

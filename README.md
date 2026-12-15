# Robotics DevKit Platform

维护者：**VoVL773**。本地桌面软件负责模板管理与环境查看，CLI 负责创建项目。

首次使用可直接启动桌面：

```bash
bash start-desktop.sh
```

默认进入模板库并在后台检测环境，必需项目未就绪时才显示配置页。点击「一键配置」自动配置桌面依赖、CLI、终端 PATH 和应用菜单入口。缺少系统软件包时弹出系统密码授权窗口；
安装成功后自动重新检测，完成配置即可使用。VS Code 插件通过软件内「VS Code 插件」按钮查看随附 VSIX 及导入步骤。
当前支持 Ubuntu 22.04 / 24.04 对应的 GTK 运行库，22.04 完整系统尚未实测。
也可直接运行 `bash setup.sh --desktop` 完成命令行安装。

需要 Python 3.10+；首次安装 CLI 依赖需要网络。桌面使用系统 GTK ≥ 4.6 / libadwaita ≥ 1.1 运行库，不需要 Node.js 或 Rust。
安装后在应用菜单搜索 **Robotics DevKit**，也可运行 `rdk-desktop`。
这是本机试用安装：桌面程序保存在 `~/.local/lib/robotics-devkit`，Python 后端复用仓库内虚拟环境，仓库和虚拟环境需保留。
只安装 CLI 时使用 `bash setup.sh`。

桌面软件使用 Python + GTK 4 + libadwaita，窄窗口自动收起左侧导航：

- **模板库**：查看版本、说明、参数与源文件；机器人模板支持模型动图、可缩放的 TF 树预览和原始 PDF。可启停、评审发布、打开模板目录。
- **添加 / 导入**：新建草稿，导入本地目录、Git 仓库或注册表；已有版本不覆盖。
- **ROS 监看**：选择本机 Humble / Jazzy，切换节点或话题；话题显示类型（`ros2 topic list -t`），点击查看连接和 QoS，可手动刷新列表。
- **容器查看**：只读列出当前 Docker context 的容器，查看状态、挂载和端口。

CLI 与软件共用模板库。裸命令 `ros-cli` 进入项目创建向导，也支持脚本调用：

```bash
source /opt/ros/jazzy/setup.bash
ros-cli project create ros2-interfaces --name robot_interfaces --output ~/demo_ws/src \
  --ros-distro jazzy --param interface_types=msg_srv --param msg_name=RobotStatus --param srv_name=SetMode
```

内置 `ros2-cpp@1.1.0`、`ros2-python@1.1.0`、`ros2-interfaces@1.0.0` 和 `ros2-bajie-wave@1.0.0`。
八界模板提供整机模型与 RViz 自动挥臂示例，使用 `ros-cli project create ros2-bajie-wave --name bajie_demo --output ~/demo_ws/src` 生成。
模型来自[科沃斯八界开源模型仓库](https://gitcode.com/ecovacs-bajie/ecovacs-bajie-urdf)，归原作者及相应权利人所有；本项目添加可视化演示与模板集成。资源取用记录、改动及许可情况见[模型来源声明](templates/rdk_templates/ros2-bajie-wave-1.0/docs/MODEL_SOURCE.md)。
Python/C++ 模板保留 `ros2 pkg create` 原生骨架与默认测试，不生成演示节点或占位目录。
接口模板按所选 msg、srv、action 及名称生成文件与构建配置，字段自行填写。
旧模板、环境管理子命令保留兼容，从 CLI 主帮助隐藏；原 Textual 界面保留源码，默认不再启动。

- [快速上手](rdk/docs/quickstart.md)
- [模板管理](rdk/docs/template-management.md)
- [环境管理](rdk/docs/environments.md)
- [桌面开发](desktop/README.md)
- [目录结构](rdk/docs/dir_intro.md)

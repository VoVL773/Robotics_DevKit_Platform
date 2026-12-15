# 快速上手

## 本地安装

```bash
bash setup.sh --desktop
```

Python 3.10+；首次安装 CLI 依赖需要网络。桌面端使用系统 Python + GTK 4 + libadwaita。
Ubuntu 缺少运行库时安装 `python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-markdown-it`，不需要 GTK 开发包或前端构建工具。
从应用菜单打开 **Robotics DevKit**，或运行 `rdk-desktop`；只安装 CLI 使用 `bash setup.sh`。
已有 Python 环境，只更新及注册桌面软件时运行 `bash desktop/scripts/install-local.sh`。

桌面程序安装在 `~/.local/lib/robotics-devkit`，模板和 CLI 使用同一份存储。
本地版本的 Python 后端仍依赖仓库内 `.venv`；移动仓库后需要重新配置启动入口。
应用菜单启动无需终端；ROS 页可选本机已安装的 Humble / Jazzy。工作空间覆盖环境可先 source 后从终端启动。
容器暂只读查看，不提供删除、启动或停止。

## 创建项目

`ros-cli` 进入项目创建向导，模板编号输入 0 退出。`--help` 查看创建子命令，`--version` 查看版本。
命令行创建 ROS 项目仍需先加载对应发行版；已有项目不会覆盖。
旧 `template` / `env` / `theme` / `doctor` 子命令保留兼容，桌面管理为主要入口。

## 内置模板

| 名称 | 生成内容 | 运行环境 |
| --- | --- | --- |
| `ros2-cpp` | 原生 ament_cmake 骨架、默认 CMake 和测试 | Ubuntu 22.04 + Humble / Ubuntu 24.04 + Jazzy（模板 1.1） |
| `ros2-python` | 原生 ament_python 骨架、默认 setup.py 和测试 | Ubuntu 22.04 + Humble / Ubuntu 24.04 + Jazzy（模板 1.1） |
| `ros2-interfaces` | 按类型与名称生成接口文件及构建配置，字段自行填写 | Humble / Jazzy（模板 1.0） |
| `ros2-bajie-wave` | 完整模型与 RViz 挥臂演示、标准 Python 节点入口 | Jazzy 已验证 / Humble 未实测 |

C++ 与 Python 模板为 `1.1.0`，接口模板为 `1.0.0`。`ros2-cpp-package`、`ros2-cpp-template` 是 `ros2-cpp` 的别名，
`ros2-python-package` 是 `ros2-python` 的别名。P1 Robot Application、LeRobot Policy、Isaac Lab Task、
Robot Deployment 尚未发布，不列为可用模板。

## 创建 ROS 2 C++ 项目

先安装 ROS 2 Jazzy、colcon、rosdep，以及项目的 ROS 依赖。

```bash
source /opt/ros/jazzy/setup.bash
robot-cli project create ros2-cpp-package@1.1.0 \
  --name demo_cpp \
  --maintainer 'Robot Team' --maintainer-email team@example.com \
  --license Apache-2.0 --ros-distro jazzy \
  --output ~/demo_ws/src --git --ci
cd ~/demo_ws
rosdep install --from-paths src --ignore-src -r -y
colcon build --symlink-install --packages-select demo_cpp
source install/setup.bash
```

生成后是原生空包，不包含可运行节点。按生成的 README 添加自己的节点、依赖和安装规则后再运行。

```bash
colcon test --packages-select demo_cpp --event-handlers console_direct+
colcon test-result --verbose
```

Python 流程相同：将模板换成 `ros2-python@1.1.0`。
`--smoke-test` 可在生成后执行 colcon 构建、测试和结果检查；依赖必须预先安装，CLI 不自动运行 apt/rosdep。
Python/C++ 骨架的集成测试验证构建与默认测试；八界演示另外验证模型启动与关节通信。
`--git` 只初始化本地仓库；`--ci` 只生成工作流文件，不推送到远端。

## 选择是否生成示例代码

内置 Python/C++ 模板统一生成 `ros2 pkg create` 原生骨架，保留 setup.py、setup.cfg、
CMakeLists.txt、package.xml 和默认测试，不覆盖为精简版，也不预建 launch/config 空目录。
新增 Python 节点在 setup.py 的 entry_points → console_scripts 中注册；
新增 C++ 节点在 CMakeLists.txt 的 ament_package() 之前添加目标与安装规则。

八界模板默认保留完整模型与挥臂演示；setup.py 保留原生布局，只追加资源安装项和 arm_wave 入口。
接口模板按所选类型和名称生成接口文件与构建配置，字段由开发者填写。

其他模板继续支持 `--examples/--no-examples`。
模板可通过 `generation.examples: false` 固定使用骨架，并通过 `generation.skeleton` 声明追加文件。
未声明骨架时只生成 README 与通用空目录。生成记录 `.robot-cli.json` 保存实际使用的模式。

`.gitkeep` 是让 Git 记录空目录的约定文件，不是 ROS 2 构建文件；内置模板不再生成它。

## ROS 信息与容器查看

启动前在同一终端加载 ROS；查看工作空间自定义接口时也需加载该工作空间：

```bash
source /opt/ros/jazzy/setup.bash
# 使用自定义接口时：source ~/你的工作空间/install/setup.bash
rdk-desktop
```

ROS 查询继承当前终端的 Domain ID、RMW 及发现配置，使用短时直接发现，不启动 ROS daemon。
列表是发现结果，不代表节点进程健康；新节点未出现时可再刷新。
容器查看使用当前 Docker context，不会进入其他容器执行 ROS 查询，也不根据镜像名推测 ROS 版本。
没有加载 ROS 不影响模板管理和容器查看。Docker 未安装、权限不足或查询超时会显示具体错误。

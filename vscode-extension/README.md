# Robotics DevKit · ROS 2

将 Robotics DevKit 的原生工程模板带入 VS Code。当前为 **0.1.5 本地预览版**，尚未发布到扩展市场。

## 安装与打开

在 VS Code 的扩展视图右上角菜单选择 **从 VSIX 安装**，选择 `robotics-devkit-0.1.5.vsix`。

打开 ROS 2 工作空间根目录（包含 `src` 的目录），点击左侧机器人图标，然后点击「打开开发总览」。也可按 `Ctrl+Shift+P`，搜索 `Robotics DevKit`。

需要 Ubuntu 上的 ROS 2 Jazzy 或 Humble、Python 3.10+、colcon 和所用模板的依赖。扩展内置 Python 后端及公开模板，不需要安装本仓库的 CLI。

## 第一版功能

- **工程模板**：Python、C++、接口包、八界模型；使用原生 `ros2 pkg create` 创建包，再添加模板内容。Python/C++ 使用骨架，八界保留模型演示。
- **右键创建包**：在资源管理器右键目标文件夹 →「在此目录创建 ROS 2 软件包」，选择模板并填写名称，直接生成到该目录下，不再询问生成目录。
- **生成目录**：填写包名后，可使用默认 `src`、浏览目录或输入路径（支持新目录、`~`、相对工作空间路径）。所选目录是包的父目录，例如选择 `/home/me/robot_ws/src`，包名为 `chassis`，最终生成到 `/home/me/robot_ws/src/chassis`，不会多加一层 `src`。创建到当前工作空间之外时可在新窗口打开目标工作空间。
- **模板创建向导**：按模板 `parameters` 定义依次提问，支持默认值、枚举、别名提示、`when` 条件字段。接口类型可以单选或选择组合，字段由开发者填写。
- **注册已有 Python/C++ 节点**：右键 `.py` / `.cpp`（也支持 `.cc`、`.cxx`）文件 →「注册为 ROS 2 节点」；或右键包/模块目录从候选中选已有文件。静态检查 `rclpy.node.Node` 子类（含别名与本文件继承）或 `rclpy.create_node()`，要求可无参数调用的顶层 `main()`。Python 修改 `setup.py` 和 `package.xml`；C++ 检查 `int main(...)` 及 `rclcpp::Node` / `LifecycleNode` 类型，修改 `CMakeLists.txt` 和 `package.xml`，补充构建目标、安装规则、ROS 依赖和标准 include 路径。不覆盖已有源码；相同入口可重复检查并补依赖。检测覆盖所选文件直接导入的 ROS 接口包、已知工作空间包和安装于 `/opt/ros` 的同名 ROS 模块。第三方模块、动态导入、辅助文件中的依赖需核对后补充，预览会提示。C++ 还分析可定位的本地头文件；未包含的额外 `.cpp` 实现、第三方库链接及动态 CMake 需手动配置。检测不执行源码，也不保证运行时逻辑正确。
- **添加节点**：软件包右键 → 添加 ROS 2 节点。先预览源码、`setup.py` / `CMakeLists.txt`、`package.xml` 的前后内容，再应用并保存。保留原生入口位置和已有注释。
- **构建**：选包时执行 `colcon build --symlink-install --packages-up-to ...`，不选包则构建整个工作空间。
- **运行与 Launch**：从安装后的可执行入口或源码 Launch 文件中选择。Launch 文件需要已配置安装并完成构建。
- **ROS 查看**：手动刷新节点、话题，单击在专用只读面板中查看详情；复用同一面板，不创建 Untitled 文档，不提示保存。已移除话题持续 echo 终端入口。
- **终端任务**：构建和运行使用 VS Code Tasks，可在「终端 → 终止任务」中停止。

## 环境与远程开发

通过「选择 ROS 发行版与 Domain ID」切换环境。每次运行加载 `/opt/ros/<distro>/setup.bash` 与所选工作空间的 `install/local_setup.bash`。

设置项：

| 设置 | 默认值 | 说明 |
| --- | --- | --- |
| `roboticsDevkit.pythonPath` | `python3` | 推荐系统 `/usr/bin/python3` |
| `roboticsDevkit.rosDistro` | `jazzy` | 支持 jazzy / humble |
| `roboticsDevkit.domainId` | `0` | 范围 0～232 |

Remote SSH / WSL 应把扩展安装到远端，Python、ROS 和命令都在扩展宿主上执行。当前版本面向 Linux，未实测 Remote SSH / WSL。工作空间需要受信任。

## 模板扩展与当前边界

公开模板随 VSIX 打包，同时读取现有 `~/.local/share/robot-cli/templates` 中已发布且启用的个人模板。新增模板使用项目已有模板管理流程；修改 `template.json` 的 `parameters`、`enum`、`aliases`、`when` 即可改变向导，不需要为每个模板重写 TypeScript 页面。值的完整合法性由后端在创建前检查。

仅自动修改标准 `ament_python` / `ament_cmake` 节点包；动态 `setup.py`、接口包、混合包会提示手工处理。ROS 列表不自动轮询。此版不包含图形拓扑、调试器、RViz 内嵌、容器管理或自动安装依赖。八界 RViz 仍在外部窗口展示。

多根工作空间需先选择一个根目录；若要更换当前根目录，请重新打开对应工作空间。节点预览应用前请保存已有编辑；一次应用可通过 VS Code 撤销，已保存文件可用 Git 恢复。

## 开发与验证

```bash
npm ci
npm run compile
npm run bundle
npm run test:host
mkdir -p artifacts
npm run package
```

`test:host` 默认使用本机 `/usr/share/code/code` 和图形会话，在隔离的 `.test-profile`、`.test-workspace` 中验证激活、模板、注册命令、总览打开、节点修改和过期预览保护。后端测试位于 `rdk/tests/test_vscode_bridge.py`。

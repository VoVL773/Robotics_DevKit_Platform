---
name: rdk-robotics-assistant
description: Use when the user asks to inspect RDK templates, check ROS 2 development environments, plan or create ROS 2 / RDK projects, scan ROS workspaces, detect or preview ROS node registrations, or diagnose live ROS 2 nodes and topics via the rdk MCP server.
---

# RDK Robotics Assistant SOP

通过 `rdk` MCP 工具协助用户安全、规范地完成 ROS 2 项目生成、节点分析与只读运行态诊断。

## 核心原则

1. **只读优先，先预检后写入**：除 `rdk_create_project` 外，其余工具均为只读。任何磁盘创建或代码注册前，必须先执行预检或生成预览。
2. **禁止臆测模板参数与运行状态**：模板参数名、默认值与可用状态以 `rdk_list_templates` / `rdk_get_template_info` 返回为准；ROS 运行状态与环境体检以工具返回事实为准。
3. **尊重文件安全边界**：`rdk_create_project` 不会覆盖已存在目录；节点注册通过 `rdk_preview_node_registration` 展示变更前后内容，待用户确认后再讨论落地。

---

## 工作流 1：模板查询与项目创建

1. 调用 `rdk_list_templates` 获取已发布且启用的模板列表；若需确认具体参数、兼容性或 `next_steps`，调用 `rdk_get_template_info`。
2. 如用户要求或目标为 ROS 2 模板，可先调用 `rdk_env_doctor`（例如 `profile="ros2-jazzy-dev"` 配合 `template` 参数）确认宿主机或容器就绪情况。
3. 调用 `rdk_plan_project`（`check_host=False` 可先做参数与路径预检）验证 `template`、`name`、`output`、`parameters` 是否合法且不与已有目录冲突。
4. 将预检结果（模板版本、目标路径、完整参数、可选 `git`/`ci` 配置）向用户确认；用户确认后再调用 `rdk_create_project` 创建项目。
5. 创建完成后，向用户展示生成路径与工具返回的 `next_steps`。

---

## 工作流 2：工作空间扫描与节点注册预览

1. 调用 `rdk_scan_workspace` 获取工作空间根目录、全部 ROS 2 源码包及本机已安装的 ROS 发行版。
2. 对目标软件包调用 `rdk_node_candidates`（传入 `workspace` 以便识别同工作空间包依赖），找出可注册与不可注册的 Python/C++ 节点文件及原因。
3. 调用 `rdk_preview_node_registration` 生成改动预览：
   - 注册已有节点：`mode="register"`，传入 `package_path`、`source_path` 与可选 `name`、`workspace`。
   - 新建节点骨架预览：`mode="create"`，传入 `package_path` 与 `name`。
4. 将 `notes`、`changes`（文件路径与变更内容）和 `guards` 清晰呈现给用户；不擅自跳过预览直接改写包配置。

---

## 工作流 3：环境体检与只读 ROS 2 诊断

1. **环境体检**：调用 `rdk_env_doctor`（默认 `output_format="markdown"`），明确区分 `host_ready`（宿主机直接开发）与 `container_ready`（容器路线可用），并附上缺失项的修复建议。
2. **运行态快照**：调用 `rdk_ros_status`（必要时传入 `distro`、`workspace`、`domain` 或 `include_containers=true`），输出包含上下文、活跃节点、话题类型及告警的 Markdown 诊断摘要。
3. **节点 / 话题深挖**：针对用户关心的异常节点或话题，调用 `rdk_ros_detail`（`kind="node"` 或 `kind="topic"`），重点核对发布/订阅数量与 QoS 配置（可靠性、持久性等）。
4. 若工具返回 `isError: true`（例如尚未加载 ROS 2 或节点已退出），如实说明报错原因与工具提示的排查建议，不编造节点或话题状态。

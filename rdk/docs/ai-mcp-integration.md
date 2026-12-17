# Trae / Codex / WorkBuddy 接入 RDK MCP 与 Skill 指南

`rdk-mcp` 是 Robotics DevKit Platform 内置的轻量级 **stdio MCP Server**，基于 Python 标准库实现 JSON-RPC 2.0 协议，无任何额外运行时依赖，同时兼容换行分隔（NDJSON）与 `Content-Length` 帧头。

它直接复用 `template_store`、`project_service`、`vscode_bridge`、`inspection` 与 `environments/doctor`，为 AI 编程助手提供只读优先、安全可预览的 ROS 2 工程工具链。

---

## 1. 启动方式

完成 `rdk` 安装后（例如仓库 `bash setup.sh` 或 `pip install -e ./rdk`），可直接使用以下任一命令启动 stdio MCP Server：

- 已配置 PATH：`rdk-mcp`
- 指定仓库虚拟环境：`<仓库绝对路径>/rdk/.venv/bin/rdk-mcp`
- 模块方式启动：`<仓库绝对路径>/rdk/.venv/bin/python -m rdk_cli.mcp_server`

> **提示**：`rdk-mcp` 会将 JSON-RPC 协议报文专用于 `stdout`，并将子进程普通日志隔离到 `stderr`，不会破坏 MCP 客户端连接。

---

## 2. 客户端 MCP 配置示例

### Trae / WorkBuddy（通用 JSON `mcpServers` 格式）

在 MCP 设置中添加如下服务配置（若未将 `rdk/.venv/bin` 加入全局 PATH，请把 `command` 替换为虚拟环境绝对路径）：

```json
{
  "mcpServers": {
    "rdk": {
      "command": "rdk-mcp",
      "args": []
    }
  }
}
```

使用仓库虚拟环境的显式路径示例（推荐在未全局激活 venv 时使用）：

```json
{
  "mcpServers": {
    "rdk": {
      "command": "/path/to/Robotics_DevKit_Platform/rdk/.venv/bin/python",
      "args": ["-m", "rdk_cli.mcp_server"]
    }
  }
}
```

### Codex CLI（`~/.codex/config.toml` 或工作区配置）

```toml
[mcp_servers.rdk]
command = "rdk-mcp"
args = []
```

若使用仓库虚拟环境：

```toml
[mcp_servers.rdk]
command = "/path/to/Robotics_DevKit_Platform/rdk/.venv/bin/python"
args = ["-m", "rdk_cli.mcp_server"]
```

---

## 3. 安装配套 Skill（`SKILL.md`）

仓库内置了与 `rdk-mcp` 配套的 AI 操作手册：[`rdk/skills/rdk-robotics-assistant/SKILL.md`](../skills/rdk-robotics-assistant/SKILL.md)。

按所用客户端把该目录复制或软链接到对应的 skills 目录即可：

```bash
# 示例 1：放到 Codex 全局 skills 目录
mkdir -p ~/.codex/skills
ln -s "$(pwd)/rdk/skills/rdk-robotics-assistant" ~/.codex/skills/rdk-robotics-assistant

# 示例 2：放到通用 .agents/skills 目录（适配支持 .agents/skills 的客户端）
mkdir -p ~/.agents/skills
ln -s "$(pwd)/rdk/skills/rdk-robotics-assistant" ~/.agents/skills/rdk-robotics-assistant
```

在 Trae / WorkBuddy 中，也可通过「Skill / 规则导入」选择 `rdk/skills/rdk-robotics-assistant/SKILL.md`。

---

## 4. 暴露的 MCP 工具速查

| 工具名称 | 读写属性 | 复用底层模块 | 核心用途与关键参数 |
| --- | --- | --- | --- |
| `rdk_list_templates` | 只读 | `template_store` | 列出可用模板（可选 `include_all` 查看草稿/停用模板） |
| `rdk_get_template_info` | 只读 | `template_store` | 查询 `reference` 对应模板的元数据、参数及后续步骤 |
| `rdk_plan_project` | 只读 | `project_service` | 建项目前预检（校验参数、目标路径与可选宿主机环境），不写磁盘 |
| `rdk_create_project` | 写入 | `project_service` | 按模板创建项目（不覆盖已有目录，支持 `parameters`/`git`/`ci`/`include_examples`/`distro`） |
| `rdk_scan_workspace` | 只读 | `vscode_bridge` | 扫描 `workspace` 中的 ROS 2 源码包与本机可用 ROS 发行版 |
| `rdk_node_candidates` | 只读 | `vscode_bridge` | 静态检测 `package_path` 中可注册的 Python/C++ 节点文件与依赖 |
| `rdk_preview_node_registration` | 只读 | `vscode_bridge` | 预览注册已有节点（`mode="register"`）或新建节点（`mode="create"`）的文件改动，不修改磁盘 |
| `rdk_env_doctor` | 只读 | `environments/doctor` | 宿主机与容器环境体检（`profile`、可选 `template` 兼容校验），输出 Markdown/JSON 报告 |
| `rdk_ros_status` | 只读 | `inspection` | 采集 ROS 2 上下文、活跃节点与话题列表（可选 `distro`/`workspace`/`domain`/`include_containers`），输出 Markdown 诊断摘要 |
| `rdk_ros_detail` | 只读 | `inspection` | 查询单个 `node` 或 `topic` 详情（话题含 QoS 配置），输出 Markdown 诊断摘要 |

---

## 5. 典型对话用法示例

- **安全创建 ROS 2 项目**：
  > “先用 `rdk` 检查当前是否具备 `ros2-jazzy-dev` 环境，再查看 `ros2-python` 模板参数，在 `~/demo_ws/src` 预检创建名为 `arm_ctrl` 的包，确认后再创建。”
- **静态扫描与节点注册预览**：
  > “扫描 `~/demo_ws` 下有哪些 ROS 包，找出 `arm_ctrl` 里尚未注册的节点源文件，给我看注册修改预览（先别改文件）。”
- **只读 ROS 排障**：
  > “用 `ros2` 只读检查当前 `jazzy` 运行态，汇总活跃节点、话题类型，并查看 `/cmd_vel` 的 QoS 配置。”

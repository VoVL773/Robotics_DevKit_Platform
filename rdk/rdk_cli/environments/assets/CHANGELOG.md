# 开发环境版本记录

## 基线维护 — 2026-12-21

- Humble/Jazzy CPU 基线与 `--update-lock` 改为在 `apt.lock` 中只锁定顶级 APT 包名，不再写死 Ubuntu/ROS 软件源会频繁撤下的补丁小版本号，避免上游安全更新导致 CI 与首次构建反复失败。
- 继续严格锁定基础镜像 digest、ROS 公钥 SHA256 与 Python 依赖锁（`requirements.lock` / `framework.lock`）；镜像构建完成后仍会在 `/opt/robot-cli/dpkg.lock` 保存实际安装的完整 dpkg 版本清单以便审计。

## 基线维护 — 2026-12-15

- 刷新 Humble/Jazzy CPU 基线的 APT 事务锁，替换已从软件源撤下的版本，保留原基础镜像 digest。
- 增加 xacro，支持八界模型的无图形界面测试；后续显式更新锁时也会解析此依赖。
- 已有生成环境继续验证原锁；需要更新时显式执行 `robot-cli env configure <profile> --update-lock` 并审查差异。

## 1.0.0 — 2026-11-05

- ROS 2 Humble / Ubuntu 22.04 / Python 3.10 与 Jazzy / Ubuntu 24.04 / Python 3.12。
- CPU 配置及 NVIDIA GPU 配置；GPU 基线 CUDA 12.6.3、驱动至少 560.35.05。
- CLI 与测试依赖精确锁定；可选训练基线 torch 2.6.0 CPU / cu126。
- 基础镜像 digest、APT 完整事务版本、ROS 公钥 SHA256、CLI 源码 SHA256 写入环境锁。
- 构建后保存 dpkg/Python 清单和镜像 ID；更新锁需要显式 --update-lock，并记录历史。
- Isaac/Gazebo 不包含在基线中；GPU 配置需要目标硬件上的 env verify 验证。

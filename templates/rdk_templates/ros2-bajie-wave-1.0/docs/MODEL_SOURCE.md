# 八界模型来源与改动声明

- 原模型：科沃斯八界机器人（`ecovacs-bajie-urdf` / `bajie_robot`）。
- 原始模型仓库：[ecovacs-bajie/ecovacs-bajie-urdf](https://gitcode.com/ecovacs-bajie/ecovacs-bajie-urdf)。
- 模型及原始资源归原作者和相应权利人所有，Robotics DevKit 不将其作为原创模型，也不表示获得原作者背书。
- 本模板资源取自以下中转仓库；下列提交用于追溯当前副本，并非上述原仓库的提交号。
- 资源取用仓库：https://github.com/VoVL773/Demo-Preliminary-Round
- 参考提交：741c95ca6104a1dfae8924910db0cc06ff87a1cd
- 源路径：田佳鑫_王梦琪/src/ecovacs-bajie-urdf
- 原始包名：bajie_robot；原始维护者：alben <alben.cui@ecovacs.com>。
- 原始 package.xml 声明 Apache-2.0；上游 README 对许可的描述不一致，分发前请核对上游实际授权。
- 保留 STL、URDF/Xacro 的来源注释；本模板只参数化包路径，新增挥臂节点、Launch 和 RViz 配置。
- 仅为 RViz 可视化演示，不发送机械臂控制指令，不代表运动规划或实机安全轨迹。

## 许可核对记录（2026-11-27）

- 官方 [bajie_sdk 仓库](https://gitcode.com/ecovacs-bajie/bajie_sdk)页面标注 **Apache-2.0**。这是 SDK 仓库的许可信息。
- 当前查看的 `ecovacs-bajie-urdf` 仓库页面未提供明确的模型许可信息；尚未取得 SDK 许可覆盖本模板 URDF / STL 资源的明确依据。
- 原副本的 package.xml 许可记录与保留的上游 README 不一致，需结合原模型仓库的 LICENSE / NOTICE 或作者明确授权确认。
- 本项目的 Apache-2.0 不替代第三方模型授权。确认模型许可后，应随模型保留适用的许可证、版权声明及 NOTICE（如有），并保留本文件的改动记录。

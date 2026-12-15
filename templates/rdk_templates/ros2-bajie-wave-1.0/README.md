# {{package_name}}：八界机器人挥臂示例

使用八界整机 URDF/Xacro 与 STL 模型，在 RViz 中观察机械臂周期挥动。
仅发布可视化用的 `sensor_msgs/msg/JointState`，不启动硬件驱动或物理仿真。

## 模型来源与署名

本模板使用**科沃斯八界机器人**的开源模型，原始仓库为
[ecovacs-bajie/ecovacs-bajie-urdf](https://gitcode.com/ecovacs-bajie/ecovacs-bajie-urdf)。
模型、网格与原始描述资源归原作者及相应权利人所有，本项目不将其作为原创模型，也不表示获得原作者背书。
Robotics DevKit 添加了包路径参数化、挥臂演示节点、Launch / RViz 配置及预览资源。

资源取用仓库、参考提交、原始维护者与许可记录见 [模型来源与改动声明](docs/MODEL_SOURCE.md)，
保留的上游说明见 [UPSTREAM_README](docs/UPSTREAM_README.md)。
现有副本的 package.xml 与上游 README 许可记录不一致，尚不能据此确认模型的再分发授权；
本项目的 Apache-2.0 许可证不替代第三方模型的许可，模型使用与再分发应以原作者实际授权为准。

## 节点注册与资源安装

setup.py 保留 ros2 pkg create 的标准展开布局：在 `data_files` 中追加 launch、urdf、meshes 等资源；
在 `entry_points` → `console_scripts` 中注册 `arm_wave = {{package_name}}.wave_node:main`。
新增节点时在该列表中添加一行，并在对应 Python 模块中定义 main()。
setup.cfg、resource 标记、package.xml 的原始结构和默认测试均保留。

## 第一步：检查依赖并构建

```bash
source /opt/ros/{{ros_distro}}/setup.bash
cd ~/demo_ws
rosdep install --from-paths src --ignore-src -r -y
colcon build --symlink-install --packages-select {{package_name}}
source install/setup.bash
```

生成位置不是 `~/demo_ws/src` 时，把工作空间路径改为实际位置。

## 第二步：在 RViz 中挥动机械臂

在用于这个示例的终端中设置独立 ROS 通信域；后续查看 TF 的终端使用相同设置。

```bash
export ROS_DOMAIN_ID=73
export ROS_LOCALHOST_ONLY=1
ros2 launch {{package_name}} wave.launch.py period:=5.0
```

RViz 的 Fixed Frame 为 `base_footprint`，RobotModel 读取 `/robot_description`。
示例使用系统时间，`use_sim_time=false`，无需 `/clock`。
关闭演示请在启动终端按 Ctrl+C。

## 数据流

- `arm_wave` 每秒发布 30 次 `/joint_states`，消息带当前时间戳。
- `robot_state_publisher` 读取相同的模型和关节位置，发布 `/tf` 与 `/tf_static`。
- RViz 订阅模型和 TF，在 `base_footprint` 坐标系下绘制整机。
- `motion.py` 从 URDF 读取关节限位，生成连续的正弦动画；mimic 夹爪关节不重复发布。

关节值在位置限位内，不代表已通过碰撞检测或实机速度、力矩验证。
`lift_joint` 用米，机械臂转动关节用弧度。

## 第三步：生成实际运行中的 TF 树 PDF

保持演示运行，在另一个终端执行：

```bash
source /opt/ros/{{ros_distro}}/setup.bash
export ROS_DOMAIN_ID=73
export ROS_LOCALHOST_ONLY=1
mkdir -p ~/tf图
ros2 run tf2_tools view_frames --wait-time 5 -o ~/tf图/bajie_frames
xdg-open ~/tf图/bajie_frames.pdf
```

需要 `tf2_tools` 与 Graphviz 的 `dot`。这是监听 `/tf`、`/tf_static` 后生成的运行时快照，
包含发布者与频率信息。软件“TF 树预览”展示随模板附带的验证快照，
不代表当前电脑实时运行的 TF；修改模型或发布节点后需重新生成。

不打开 RViz 也可以发布 TF：

```bash
ros2 launch {{package_name}} wave.launch.py rviz:=false
```

## 验证

```bash
colcon test --packages-select {{package_name}} --event-handlers console_direct+
colcon test-result --verbose
```

测试覆盖各可动关节的位置限位、六轴关节完整性与夹爪 mimic 关系。
Jazzy 在本机验证；Humble 保留兼容配置，尚未实机验证。

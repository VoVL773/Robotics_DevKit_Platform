# {{package_name}}

由 {{template_id}}@{{template_version}} 创建，使用 ROS 2 {{ros_distro}}。

保留 `ros2 pkg create --build-type ament_cmake` 生成的默认文件、目录和测试。
没有演示节点，不预建 launch/config 等空目录，也不添加 .gitkeep。

新增节点时，在 `src/` 下创建 C++ 文件，在原生 CMakeLists.txt 的
`ament_package()` 之前添加目标和安装规则，例如：

```cmake
find_package(rclcpp REQUIRED)
add_executable(my_node src/my_node.cpp)
ament_target_dependencies(my_node rclcpp)
install(TARGETS my_node DESTINATION lib/${PROJECT_NAME})
```

同时在 package.xml 中添加 `<depend>rclcpp</depend>`。
需要 launch/config 时再创建目录并添加安装规则。

在工作空间根目录构建：

```bash
source /opt/ros/{{ros_distro}}/setup.bash
colcon build --symlink-install --packages-select {{package_name}}
source install/setup.bash
```

添加节点并构建后，使用 `ros2 run {{package_name}} my_node` 启动。

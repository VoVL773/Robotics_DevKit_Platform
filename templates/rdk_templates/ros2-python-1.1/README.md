# {{package_name}}

由 {{template_id}}@{{template_version}} 创建，使用 ROS 2 {{ros_distro}}。

保留 `ros2 pkg create --build-type ament_python` 生成的默认文件、目录和测试。
没有演示节点，不预建 launch/config 等空目录，也不添加 .gitkeep。

新增节点时，在 `{{package_name}}/` 下创建 Python 文件，并在原生 `setup.py` 的
`entry_points` → `console_scripts` 列表中添加入口，例如：

```python
entry_points={
    'console_scripts': [
        'my_node = {{package_name}}.my_node:main',
    ],
},
```

`my_node.py` 中需要定义 `main()`。节点使用 rclpy 时，在 package.xml 中添加
`<depend>rclpy</depend>`。需要 launch/config 时再创建目录，并在 setup.py 的 data_files 中添加安装项。

在工作空间根目录构建：

```bash
source /opt/ros/{{ros_distro}}/setup.bash
colcon build --symlink-install --packages-select {{package_name}}
source install/setup.bash
```

添加节点并构建后，使用 `ros2 run {{package_name}} my_node` 启动。

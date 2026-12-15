# {{package_name}}

ROS 2 {{ros_distro}} 接口包；本次选择 `{{interface_types}}`。

已按填写的名称生成所选接口，CMakeLists.txt 已登记文件，package.xml 已配置 rosidl 依赖。
只需在生成的 .msg / .srv / .action 文件中填写自己的字段。
srv 用一行 `---` 分隔请求和响应；action 用两行 `---` 分隔目标、结果、反馈。
新增、删除或重命名文件时，同步修改 CMakeLists.txt 的 interface_files。
引用其他包的类型时，需要同步补充 package.xml、find_package 和 DEPENDENCIES。

在工作空间根目录执行：

```bash
source /opt/ros/{{ros_distro}}/setup.bash
rosdep install --from-paths src --ignore-src -r -y
colcon build --symlink-install --packages-select {{package_name}}
source install/setup.bash
ros2 interface package {{package_name}}
```

生成的接口文件需由开发者填写字段后再构建。
修改接口后必须重新构建并 source。本包没有可执行节点。
业务包在 package.xml 中声明本包依赖，再导入相应接口。

cmake_minimum_required(VERSION 3.16)
project({{package_name}})

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
find_package(std_msgs REQUIRED)
find_package(action_msgs REQUIRED)

# 新增、删除或重命名接口时，同步修改这个列表。
set(interface_files)
set(interface_types "{{interface_types}}")
if(interface_types MATCHES "(^|_)msg(_|$)")
  list(APPEND interface_files "msg/{{msg_name}}.msg")
endif()
if(interface_types MATCHES "(^|_)srv(_|$)")
  list(APPEND interface_files "srv/{{srv_name}}.srv")
endif()
if(interface_types MATCHES "(^|_)action(_|$)")
  list(APPEND interface_files "action/{{action_name}}.action")
endif()

if(interface_files)
  rosidl_generate_interfaces(${PROJECT_NAME}
    ${interface_files}
    DEPENDENCIES std_msgs action_msgs
  )
endif()

ament_export_dependencies(rosidl_default_runtime)
ament_package()

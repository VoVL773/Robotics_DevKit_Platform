"""整机模型 + 自动挥臂 + 可选 RViz，不启动 Gazebo 或硬件驱动."""
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.conditions import IfCondition
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
import xacro


def generate_launch_description():
    share = Path(get_package_share_directory('{{package_name}}'))
    description = xacro.process_file(str(share / 'urdf/bajie_robot.urdf.xacro')).toxml()
    common = {'robot_description': description, 'use_sim_time': False}
    return LaunchDescription([
        DeclareLaunchArgument('rviz', default_value='true', description='是否启动 RViz'),
        DeclareLaunchArgument('period', default_value='5.0', description='挥臂周期，单位秒'),
        Node(package='robot_state_publisher', executable='robot_state_publisher',
             name='robot_state_publisher', parameters=[common], output='screen'),
        Node(package='{{package_name}}', executable='arm_wave', name='arm_wave',
             parameters=[common, {
                 'period': ParameterValue(LaunchConfiguration('period'), value_type=float),
             }],
             output='screen'),
        Node(package='rviz2', executable='rviz2', name='bajie_wave_rviz',
             arguments=['-d', str(share / 'rviz/wave.rviz')],
             parameters=[{'use_sim_time': False}],
             condition=IfCondition(LaunchConfiguration('rviz')),
             output='screen'),
    ])

from importlib import import_module
from pathlib import Path

from ament_index_python.packages import get_package_share_directory
import xacro

motion = import_module('{{package_name}}.motion')


def test_wave_moves_arm_inside_model_limits():
    share = Path(get_package_share_directory('{{package_name}}'))
    description = xacro.process_file(str(share / 'urdf/bajie_robot.urdf.xacro')).toxml()
    joints = motion.movable_joints(description)
    assert all('joint' + str(n) in joints for n in range(1, 7))
    assert 'arm_finger_joint2' not in joints  # mimic 关节由 robot_state_publisher 处理。
    poses = [motion.wave_positions(index / 30.0, joints) for index in range(300)]
    for pose in poses:
        assert all(joints[name][0] <= value <= joints[name][1] for name, value in pose.items())
    assert abs(poses[0]['joint6'] - poses[20]['joint6']) > 0.1

"""发布虚拟 JointState，由 robot_state_publisher 计算 TF；不控制真实机械臂."""
import math

import rclpy
from rclpy.node import Node
from sensor_msgs.msg import JointState

from .motion import movable_joints, wave_positions


class ArmWave(Node):
    def __init__(self):
        super().__init__('arm_wave')
        description = self.declare_parameter('robot_description', '').value
        self.period = float(self.declare_parameter('period', 5.0).value)
        rate = float(self.declare_parameter('rate', 30.0).value)
        if not math.isfinite(rate) or not 1.0 <= rate <= 120.0:
            raise ValueError('rate 必须在 1 到 120 Hz 之间')
        if not math.isfinite(self.period) or self.period <= 0:
            raise ValueError('period 必须是有限正数')
        self.joints = movable_joints(description)
        self.publisher = self.create_publisher(JointState, 'joint_states', 10)
        self.start = self.get_clock().now()
        self.create_timer(1.0 / rate, self.publish_pose)
        self.get_logger().info('RViz 挥臂演示：只发布虚拟关节状态，Ctrl+C 停止。')

    def publish_pose(self):
        now = self.get_clock().now()
        seconds = (now - self.start).nanoseconds / 1e9
        positions = wave_positions(seconds, self.joints, self.period)
        message = JointState()
        message.header.stamp = now.to_msg()
        message.name = list(positions)
        message.position = list(positions.values())
        self.publisher.publish(message)


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = ArmWave()
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        if node is not None:
            node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()

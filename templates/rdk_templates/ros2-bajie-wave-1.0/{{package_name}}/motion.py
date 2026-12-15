"""不依赖 ROS 的关节动画计算；输入秒数，输出限位内的关节位置."""
import math
import xml.etree.ElementTree as ET


def movable_joints(description):
    joints = {}
    for joint in ET.fromstring(description).findall('joint'):
        if joint.get('type') == 'fixed' or joint.find('mimic') is not None:
            continue
        limit = joint.find('limit')
        if joint.get('type') == 'continuous':
            bounds = (-math.pi, math.pi)
        else:
            bounds = (float(limit.get('lower')), float(limit.get('upper')))
        joints[joint.get('name')] = bounds
    return joints


def wave_positions(seconds, joints, period=5.0):
    if not math.isfinite(period) or period <= 0:
        raise ValueError('period 必须是有限正数')
    phase = 2.0 * math.pi * seconds / period
    requested = {
        'lift_joint': 0.12,
        'pitch_joint': 0.0,
        'joint1': 0.35 * math.sin(phase),
        'joint2': -0.45 + 0.15 * math.sin(phase),
        'joint3': 0.9 + 0.2 * math.sin(phase),
        'joint4': 0.2 * math.sin(phase),
        'joint5': -0.5 + 0.3 * math.sin(2.0 * phase),
        'joint6': 0.5 * math.sin(2.0 * phase),
        'arm_finger_joint1': 0.2 + 0.1 * math.sin(phase),
    }
    return {name: max(lower, min(upper, requested.get(name, 0.0)))
            for name, (lower, upper) in joints.items()}

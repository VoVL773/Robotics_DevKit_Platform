"""Jazzy integration: register existing Python/C++ nodes, build and observe them."""
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time


BACKEND = Path(__file__).resolve().parents[1] / 'backend'
ENV = dict(os.environ, PYTHONPATH=str(BACKEND), PYTHONDONTWRITEBYTECODE='1')


def request(action, **payload):
    result = subprocess.run(['/usr/bin/python3', '-m', 'rdk_cli.vscode_bridge'],
                            input=json.dumps({'action': action, 'payload': payload}),
                            capture_output=True, text=True, check=True, env=ENV, cwd='/tmp', timeout=120)
    data = json.loads(result.stdout)
    if not data['ok']:
        raise RuntimeError(data['error'])
    return data['result']


PYTHON = '''import rclpy
from rclpy.node import Node
from registration_interfaces.msg import State

class StatePublisher(Node):
    def __init__(self):
        super().__init__('registered_python')
        self.publisher = self.create_publisher(State, 'registered_python_state', 10)
        self.timer = self.create_timer(0.2, self.publish_state)
        self.get_logger().info('existing Python source running')

    def publish_state(self):
        message = State()
        message.error_code = 7
        self.publisher.publish(message)

def main(args=None):
    rclpy.init(args=args)
    node = StatePublisher()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, rclpy.executors.ExternalShutdownException):
        pass
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
'''
CPP = '''#include <memory>
#include "rclcpp/rclcpp.hpp"
#include "registration_interfaces/msg/state.hpp"
int main(int argc, char ** argv) {
  rclcpp::init(argc, argv);
  auto node = std::make_shared<rclcpp::Node>("registered_cpp");
  auto publisher = node->create_publisher<registration_interfaces::msg::State>("registered_cpp_state", 10);
  RCLCPP_INFO(node->get_logger(), "existing C++ source running");
  rclcpp::spin(node);
  rclcpp::shutdown();
  return 0;
}
'''

with tempfile.TemporaryDirectory(prefix='rdp-registration-') as directory:
    root = Path(directory)
    context = {'workspace': directory, 'distro': 'jazzy', 'domain': 179}
    request('create', **context, template='ros2-interfaces', name='registration_interfaces',
            parameters={'ros_distro': 'jazzy', 'interface_types': 'msg', 'msg_name': 'State'})
    (root / 'src/registration_interfaces/msg/State.msg').write_text('int32 error_code\n')
    for template, name, relative, code in [
        ('ros2-python', 'registration_python', 'registration_python/existing_node.py', PYTHON),
        ('ros2-cpp', 'registration_cpp', 'src/existing_node.cpp', CPP),
    ]:
        created = request('create', **context, template=template, name=name, parameters={'ros_distro': 'jazzy'})
        package = Path(created['path'])
        source = package / relative
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text(code)
        plan = request('plan_registration', package_path=str(package), source_path=str(source))
        for change in plan['changes']:
            Path(change['path']).write_text(change['after'])
        assert source.read_text() == code
        assert '<depend>registration_interfaces</depend>' in (package / 'package.xml').read_text()
        assert not request('plan_registration', package_path=str(package), source_path=str(source))['changes']
    build = subprocess.run(['bash', '-c', 'source /opt/ros/jazzy/setup.bash && colcon build --symlink-install'],
                           cwd=root, capture_output=True, text=True, timeout=180)
    print(build.stdout + build.stderr, flush=True)
    build.check_returncode()
    for package, node, log in [('registration_python', 'registered_python', 'existing Python source running'),
                               ('registration_cpp', 'registered_cpp', 'existing C++ source running')]:
        assert 'existing_node' in request('executables', **context, name=package)
        process = subprocess.Popen(['bash', '-c',
            'source /opt/ros/jazzy/setup.bash && source install/local_setup.bash && export ROS_DOMAIN_ID=179 && exec ros2 run "$1" existing_node',
            'rdp-integration', package], cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)
        try:
            time.sleep(2)
            snapshot = request('ros_snapshot', **context)
            assert '/' + node in snapshot['nodes'], snapshot
            assert ['/' + node + '_state', 'registration_interfaces/msg/State'] in snapshot['topics'], snapshot
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGINT)
            output = process.communicate(timeout=15)[0]
            print(output, flush=True)
        assert log in output and 'Traceback' not in output
    print('ROS REGISTRATION PASSED: existing Python/C++ sources unchanged, dependencies, idempotency, build, ros2 run, nodes/topics', flush=True)

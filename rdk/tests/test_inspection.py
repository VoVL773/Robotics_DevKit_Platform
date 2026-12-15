"""查询必须带消息类型，错误不可伪装成空列表，容器操作保持只读。"""
import json
import subprocess
from types import SimpleNamespace

import pytest

from rdk_cli import inspection


@pytest.fixture
def ros_environment(monkeypatch):
    monkeypatch.setenv('ROS_VERSION', '2')
    monkeypatch.setenv('ROS_DISTRO', 'jazzy')
    monkeypatch.setenv('ROS_DOMAIN_ID', '17')
    monkeypatch.setattr(inspection.shutil, 'which', lambda name: '/opt/ros/jazzy/bin/ros2')


def test_topic_types_and_multi_type_topics_are_preserved():
    topics = inspection.parse_topics('/cmd_vel [geometry_msgs/msg/Twist]\n'
                                     '/mixed [std_msgs/msg/Int32, std_msgs/msg/String]\n'
                                     'WARNING: discovery warning\n')
    assert topics == [('/cmd_vel', 'geometry_msgs/msg/Twist'),
                      ('/mixed', 'std_msgs/msg/Int32, std_msgs/msg/String')]


def test_ros_snapshot_uses_types_and_reports_partial_failure(monkeypatch, ros_environment):
    commands = []

    def query(command):
        commands.append(command)
        if command[1:3] == ['node', 'list']:
            raise inspection.InspectionError('节点查询超时')
        return '/cmd_vel [geometry_msgs/msg/Twist]'

    monkeypatch.setattr(inspection, 'query', query)
    snapshot = inspection.ros_snapshot()
    assert snapshot.topics == [('/cmd_vel', 'geometry_msgs/msg/Twist')]
    assert snapshot.nodes == []
    assert snapshot.errors == ['节点：节点查询超时']
    assert any(command[1:4] == ['topic', 'list', '-t'] for command in commands)
    assert all('--no-daemon' in command for command in commands)
    assert inspection.local_context()['domain'] == '17'


def test_unloaded_ros_has_actionable_error(monkeypatch):
    monkeypatch.delenv('ROS_VERSION', raising=False)
    with pytest.raises(inspection.InspectionError, match='source'):
        inspection.ros_snapshot()


def test_details_keep_original_qos_and_add_chinese_labels(monkeypatch, ros_environment):
    commands = []

    def query(command):
        commands.append(command)
        return 'Publisher count: 1\nNode name: controller\n  Reliability: RELIABLE'

    monkeypatch.setattr(inspection, 'query', query)
    detail = inspection.ros_detail('topic', '/cmd_vel')
    assert '--verbose' in commands[0]
    assert '发布者数量 (Publisher count): 1' in detail
    assert '可靠性 (Reliability): RELIABLE' in detail


@pytest.mark.parametrize('failure, expected', [
    (FileNotFoundError(), '未找到'),
    (subprocess.TimeoutExpired('docker', 10), '超时'),
])
def test_missing_command_and_timeout_are_not_empty_results(monkeypatch, failure, expected):
    def run(*args, **kwargs):
        raise failure
    monkeypatch.setattr(inspection.subprocess, 'run', run)
    with pytest.raises(inspection.InspectionError, match=expected):
        inspection.container_list()


def test_docker_permission_error_is_preserved(monkeypatch):
    monkeypatch.setattr(inspection.subprocess, 'run', lambda *a, **k:
                        SimpleNamespace(returncode=1, stdout='', stderr='permission denied: docker.sock'))
    with pytest.raises(inspection.InspectionError, match='permission denied'):
        inspection.container_list()


def test_container_view_includes_non_ros_stopped_containers_and_mounts(monkeypatch):
    identifier = 'a' * 64
    commands = []

    def query(command):
        commands.append(command)
        if command[1] == 'ps':
            return json.dumps(dict(ID=identifier, Names='database', Image='postgres', State='exited', Status='Exited (0)'))
        return json.dumps([dict(Id=identifier, Name='/database', Config=dict(Image='postgres'),
            State=dict(Status='exited', ExitCode=0), Mounts=[dict(Source='/data', Destination='/var/lib/data', RW=False)],
            NetworkSettings=dict(Ports={'5432/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '5433'}]}))])

    monkeypatch.setattr(inspection, 'query', query)
    assert inspection.container_list()[0]['Names'] == 'database'
    detail = inspection.container_detail(identifier)
    assert '状态：exited' in detail
    assert '/data → /var/lib/data（只读）' in detail
    assert '127.0.0.1:5433 → 5432/tcp' in detail
    assert [command[1] for command in commands] == ['ps', 'inspect']


def test_empty_docker_list_is_success(monkeypatch):
    monkeypatch.setattr(inspection, 'query', lambda command: '')
    assert inspection.container_list() == []

"""接口选择必须同时控制文件、构建清单和 CI，接口字段由开发者填写。"""
import xml.etree.ElementTree as ET

import pytest

from rdk_cli import template_store as store
from rdk_cli.project_service import ProjectRequest, create_project, prepare_project


CHOICES = ['msg', 'srv', 'action', 'msg_srv', 'msg_action', 'srv_action', 'msg_srv_action']


@pytest.mark.parametrize('selection', CHOICES)
def test_selected_interfaces_only(monkeypatch, tmp_path, selection):
    monkeypatch.setenv('ROBOT_CLI_TEMPLATE_HOME', str(tmp_path / 'store'))

    def ros_create(command, **kwargs):
        assert '--node-name' not in command
        (tmp_path / 'demo_interfaces').mkdir()

    monkeypatch.setattr('rdk_cli.project_service.subprocess.run', ros_create)
    plan = prepare_project(ProjectRequest('ros2-interfaces', 'demo_interfaces', str(tmp_path),
        parameters={'interface_types': selection, 'msg_name': 'Status', 'srv_name': 'Configure', 'action_name': 'Move'},
        ci=True), check_host=False)
    root = create_project(plan)
    for kind, name in [('msg', 'Status'), ('srv', 'Configure'), ('action', 'Move')]:
        assert (root / kind / f'{name}.{kind}').exists() == (kind in selection.split('_'))
    manifest = ET.parse(root / 'package.xml').getroot()
    assert manifest.findtext('member_of_group') == 'rosidl_interface_packages'
    assert manifest.findtext('buildtool_depend[.="rosidl_default_generators"]') == 'rosidl_default_generators'
    assert not (root / '.rdp').exists()
    assert not list(root.rglob('*node*'))
    assert any('填写已生成的接口文件' in step for step in plan.next_steps())
    for path in root.rglob('*'):
        if path.is_file():
            assert '{{' not in path.read_text()


@pytest.mark.parametrize('examples', [True, False])
@pytest.mark.parametrize('selection,expected', [('1', ['msg']), ('2', ['srv']), ('3', ['action']),
    ('12', ['msg', 'srv']), ('13', ['msg', 'action']), ('23', ['srv', 'action']),
    ('123', ['msg', 'srv', 'action'])])
def test_interface_placeholders_ignore_example_toggle(monkeypatch, tmp_path, examples, selection, expected):
    monkeypatch.setenv('ROBOT_CLI_TEMPLATE_HOME', str(tmp_path / 'store'))
    monkeypatch.setattr('rdk_cli.project_service.subprocess.run', lambda *a, **k: None)
    plan = prepare_project(ProjectRequest('ros2-interfaces', 'blank_interfaces', str(tmp_path),
        parameters={'interface_types': selection, 'msg_name': 'ChassisState'},
        include_examples=examples, ci=True), check_host=False)
    root = create_project(plan)
    assert plan.values['interface_types'] == '_'.join(expected)
    for kind in ('msg', 'srv', 'action'):
        files = list(root.rglob(f'*.{kind}'))
        assert len(files) == (1 if kind in expected else 0)
        assert (root / kind).exists() == (kind in expected)
        if files:
            content = files[0].read_text()
            assert 'TODO' in content
            assert content.count('---') == {'msg': 0, 'srv': 1, 'action': 2}[kind]
    if 'msg' in expected:
        assert (root / 'msg/ChassisState.msg').exists()
        assert '"msg/ChassisState.msg"' in (root / 'CMakeLists.txt').read_text()
    assert not plan.request.include_examples


def test_conditional_name_parameters():
    record = store.resolve('ros2-interfaces', usable=True)
    assert store.parameter_active(record['parameters']['msg_name'], {'interface_types': 'msg'})
    assert not store.parameter_active(record['parameters']['srv_name'], {'interface_types': 'msg'})
    assert store.parameter_active({'type': 'string'}, {})


@pytest.mark.parametrize('parameter,value', [('interface_types', 'all'), ('msg_name', '../Status'), ('srv_name', 'bad_name'), ('action_name', 'move')])
def test_invalid_interface_parameters_rejected_before_generation(tmp_path, parameter, value):
    with pytest.raises(store.TemplateError):
        prepare_project(ProjectRequest('ros2-interfaces', 'demo_interfaces', str(tmp_path),
            parameters={parameter: value}), check_host=False)
    assert not (tmp_path / 'demo_interfaces').exists()


def test_file_conditions_require_known_parameter():
    manifest = store.read_json(store.BUILTIN_ROOT / 'ros2-interfaces-1.0/template.json')
    manifest['generation']['file_conditions']['msg/{{msg_name}}.msg']['parameter'] = 'missing'
    with pytest.raises(store.TemplateError, match='未定义的参数'):
        store.validate_manifest(manifest)


def test_wizard_only_asks_selected_names_and_no_example_toggle(monkeypatch):
    from rdk_cli import wizard

    record = store.resolve('ros2-interfaces', usable=True)
    monkeypatch.setattr(store, 'inventory', lambda: [record])
    prompts = []
    answers = iter(['1', 'chassis_interfaces', 'VoVL773', 'dev@example.com', 'Apache-2.0',
                    'jazzy', '1', 'ChassisState', '.'])

    def prompt(label, **kwargs):
        prompts.append(str(label))
        answer = next(answers)
        return int(answer) if kwargs.get('type') is int else answer

    confirmations = []

    def confirm(label, **kwargs):
        confirmations.append(label)
        return label == '确认创建？'

    calls = []
    monkeypatch.setattr(wizard.typer, 'prompt', prompt)
    monkeypatch.setattr(wizard.typer, 'confirm', confirm)
    monkeypatch.setattr(wizard, 'project_create', lambda **kwargs: calls.append(kwargs))
    wizard.interactive_wizard(creation_only=True)
    assert len(prompts) == 9
    assert not any('服务名称' in label or '动作名称' in label for label in prompts)
    assert not any('示例' in label for label in confirmations)
    assert 'interface_types=msg' in calls[0]['param']
    assert 'msg_name=ChassisState' in calls[0]['param']


@pytest.mark.parametrize('field,bad', [('aliases', []), ('aliases', {'1': 'unknown'}),
    ('when', {'parameter': 'missing', 'values': ['msg']})])
def test_invalid_wizard_metadata_rejected(field, bad):
    manifest = store.read_json(store.BUILTIN_ROOT / 'ros2-interfaces-1.0/template.json')
    manifest['parameters']['msg_name'][field] = bad
    with pytest.raises(store.TemplateError):
        store.validate_manifest(manifest)

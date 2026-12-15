"""真实控件交互：切页查询、类型显示、点击详情，以及刷新时丢弃过期结果。"""
import asyncio
import time

import pytest
from textual.widgets import Button, DataTable, Input, RichLog, Select, Static, TabbedContent

from rdk_cli import inspection
from rdk_cli.tui import DevKitApp


@pytest.fixture(autouse=True)
def isolated_templates(directory_template):
    pass


async def wait_until(pilot, predicate):
    for _ in range(100):
        if predicate():
            return
        await pilot.pause(0.03)
    raise AssertionError('查询界面未完成更新')


@pytest.mark.parametrize('size', [(120, 42), (80, 24)])
def test_ros_page_shows_topic_types_and_clickable_details(monkeypatch, size):
    monkeypatch.setattr(inspection, 'ros_snapshot', lambda: inspection.RosSnapshot(
        ['/controller'], [('/cmd_vel', 'geometry_msgs/msg/Twist')], [], '12:00:00'))
    calls = []
    monkeypatch.setattr(inspection, 'ros_detail', lambda kind, name: calls.append((kind, name)) or '发布者数量：1')

    async def scenario():
        app = DevKitApp()
        async with app.run_test(size=size) as pilot:
            app.query_one('#tabs', TabbedContent).active = 'ros-tab'
            topics = app.query_one('#ros-entities', DataTable)
            await wait_until(pilot, lambda: topics.row_count == 1)
            assert str(topics.get_row_at(0)[1]) == 'geometry_msgs/msg/Twist'
            await pilot.click('#ros-entities', offset=(3, 2))
            await wait_until(pilot, lambda: bool(calls))
            assert calls[-1] == ('topic', '/cmd_vel')
            await wait_until(pilot, lambda: '发布者数量' in ''.join(line.text for line in app.query_one('#ros-detail', RichLog).lines))
            assert not topics.display
            assert app.query_one('#ros-detail').region.height >= size[1] - 12
            assert await pilot.click('#ros-back')
            await pilot.pause(0.25)
            assert topics.display
            app.query_one('#ros-filter', Input).value = 'Twist'
            await pilot.pause()
            assert topics.row_count == 1
            app.query_one('#ros-filter', Input).value = 'missing'
            await pilot.pause()
            assert topics.row_count == 0
            app.query_one('#ros-filter', Input).value = ''
            app.query_one('#ros-kind', Select).value = 'node'
            await pilot.pause()
            assert str(topics.get_row_at(0)[0]) == '/controller'
            topics.focus()
            await pilot.press('enter')
            await wait_until(pilot, lambda: calls[-1] == ('node', '/controller'))
            assert app.query_one('#ros-detail', RichLog).lines
            assert not app.query_one('#ros-entities').display
            assert app.query_one('#ros-detail').region.height > 0
            assert app.query_one('#ros-detail').region.bottom <= app.query_one('#job-status').region.y
            await pilot.press('escape')
            await pilot.pause()
            assert app.query_one('#ros-entities').display
            await pilot.click('#toggle-environment')
            await pilot.pause(0.25)
            assert not app.query_one('#ros-entities').display
            await pilot.click('#toggle-environment')
            await pilot.pause(0.25)
            assert app.query_one('#ros-entities').display
            assert await pilot.click('#refresh-ros')
            await wait_until(pilot, lambda: topics.row_count == 1)
    asyncio.run(scenario())


def test_container_list_and_inspect_are_available_without_ros(monkeypatch):
    identifier = 'a' * 64
    monkeypatch.delenv('ROS_VERSION', raising=False)
    monkeypatch.setattr(inspection, 'container_list', lambda: [dict(ID=identifier, Names='database', Image='postgres', State='exited', Status='Exited (0)', Ports='')])
    calls = []
    monkeypatch.setattr(inspection, 'container_detail', lambda key: calls.append(key) or '挂载：无')

    async def scenario():
        app = DevKitApp()
        async with app.run_test(size=(80, 24)) as pilot:
            app.query_one('#tabs', TabbedContent).active = 'containers-tab'
            table = app.query_one('#containers-table', DataTable)
            await wait_until(pilot, lambda: table.row_count == 1)
            assert str(table.get_row_at(0)[0]) == 'database'
            await pilot.click('#containers-table', offset=(3, 2))
            await wait_until(pilot, lambda: bool(calls))
            assert calls == [identifier]
            assert not any('删除' in str(button.label) for button in app.query(Button))
    asyncio.run(scenario())


def test_ros_failure_clears_old_data_and_remains_interactive(monkeypatch):
    def failed():
        raise inspection.InspectionError('当前终端未加载 ROS 2')
    monkeypatch.setattr(inspection, 'ros_snapshot', failed)

    async def scenario():
        app = DevKitApp()
        async with app.run_test() as pilot:
            table = app.query_one('#ros-entities', DataTable)
            table.add_row('/old', 'old/msg/Type')
            app.query_one('#tabs', TabbedContent).active = 'ros-tab'
            await wait_until(pilot, lambda: '未加载' in str(app.query_one('#ros-status', Static).render()))
            assert table.row_count == 0
            assert await pilot.click('#refresh-ros')
            await pilot.press('ctrl+l')
            assert app.query_one('#tabs', TabbedContent).active == 'logs-tab'
    asyncio.run(scenario())


@pytest.mark.parametrize('exit_key', ['f5', 'escape'])
def test_slow_query_does_not_block_ui_and_return_discards_detail(monkeypatch, exit_key):
    monkeypatch.setattr(inspection, 'ros_snapshot', lambda: inspection.RosSnapshot([], [], [], '12:00:00'))
    def slow(*args):
        time.sleep(0.4)
        return 'OLD_DETAIL'
    monkeypatch.setattr(inspection, 'ros_detail', slow)

    async def scenario():
        app = DevKitApp()
        async with app.run_test() as pilot:
            app.query_one('#tabs', TabbedContent).active = 'ros-tab'
            await pilot.pause()
            app.load_ros_detail('topic', '/old', app.ros_revision)
            await pilot.pause(0.05)
            await pilot.press(exit_key)
            await pilot.press('ctrl+l')
            assert app.query_one('#tabs', TabbedContent).active == 'logs-tab'
            await pilot.pause(0.5)
            assert not app.query_one('#ros-detail', RichLog).lines
    asyncio.run(scenario())


def test_project_directory_preview_matches_destination(tmp_path):
    async def scenario():
        app = DevKitApp()
        async with app.run_test() as pilot:
            app.query_one('#param-package_name', Input).value = 'demo'
            app.query_one('#output', Input).value = str(tmp_path / 'src')
            await pilot.pause()
            assert str(tmp_path / 'src/demo') in str(app.query_one('#project-destination', Static).render())
    asyncio.run(scenario())

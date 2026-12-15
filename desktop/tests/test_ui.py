"""真实 GTK 控件回归测试，需要图形会话和系统 PyGObject。"""
import importlib.util
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('devkit_gtk', Path(__file__).resolve().parents[1] / 'main.py')
ui = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui)


class RuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config = tempfile.TemporaryDirectory()
        cls.addClassCleanup(config.cleanup)
        config_patch = patch.object(ui.GLib, 'get_user_config_dir', return_value=config.name)
        config_patch.start()
        cls.addClassCleanup(config_patch.stop)
        style = ui.Adw.StyleManager.get_default()
        original_scheme = style.get_color_scheme()
        cls.addClassCleanup(style.set_color_scheme, original_scheme)
        cls.app = ui.Application()
        cls.app.set_application_id('com.vovl773.RoboticsDevKit.Tests')
        cls.app.register(None)

    def setUp(self):
        self.startup_checker = ui.Window.check_startup_environment
        self.startup_patch = patch.object(ui.Window, 'check_startup_environment')
        self.startup_patch.start()
        self.addCleanup(self.startup_patch.stop)
        self.mock = patch.object(ui, 'request', side_effect=self.backend)
        self.mock.start()
        self.window = ui.Window(self.app)
        self.pump(lambda: self.window.status.get_text() != '正在处理…')

    def tearDown(self):
        self.window.destroy()
        self.mock.stop()

    def backend(self, action, payload):
        if action == 'inventory':
            return []
        if action == 'ros_snapshot':
            return {'topics': [['/parameter_events', 'rcl_interfaces/msg/ParameterEvent'],
                               ['/rosout', 'rcl_interfaces/msg/Log']],
                    'nodes': ['/probe'], 'errors': [], 'timestamp': '12:00:00'}
        if action == 'ros_detail':
            return f"详情：{payload['name']}"
        raise RuntimeError('模拟查询失败')

    def pump(self, predicate):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            while ui.GLib.MainContext.default().pending():
                ui.GLib.MainContext.default().iteration(False)
            if predicate():
                return
            time.sleep(.01)
        self.fail('异步界面更新超时')

    def test_topic_types_remain_whole_and_selection_loads_details(self):
        self.window.show_page('ros')
        self.pump(lambda: self.window.status.get_text().startswith('更新于'))
        controls = self.window.page.get_first_child().get_next_sibling()
        rows = controls.get_next_sibling()
        self.assertEqual(rows.get_row_at_index(0).get_subtitle(), 'rcl_interfaces/msg/ParameterEvent')
        self.assertEqual(rows.get_row_at_index(1).get_subtitle(), 'rcl_interfaces/msg/Log')
        rows.select_row(rows.get_row_at_index(1))
        detail = self.window.page.get_last_child().get_buffer()
        self.pump(lambda: detail.get_text(detail.get_start_iter(), detail.get_end_iter(), True) == '详情：/rosout')

    def test_failed_query_allows_retry(self):
        self.window.show_page('containers')
        self.pump(lambda: self.window.status.get_text() == '模拟查询失败')
        controls = self.window.page.get_first_child().get_next_sibling()
        self.assertTrue(controls.get_sensitive())
        controls.get_last_child().emit('clicked')
        self.pump(lambda: self.window.status.get_text() == '模拟查询失败')
        self.assertTrue(controls.get_sensitive())

    def test_theme_selector_applies_and_restores_both_modes(self):
        style = ui.Adw.StyleManager.get_default()
        for selected, theme, scheme in [(0, 'light', ui.Adw.ColorScheme.FORCE_LIGHT),
                                         (1, 'dark', ui.Adw.ColorScheme.FORCE_DARK)]:
            self.window.theme_selector.set_selected(selected)
            self.assertEqual(style.get_color_scheme(), scheme)
            self.assertEqual(self.app.theme, theme)
            restored = ui.Application()
            self.assertEqual(restored.theme, theme)
            self.assertEqual(style.get_color_scheme(), scheme)

    def test_invalid_preferences_fall_back_to_dark(self):
        for contents in ['{broken', '[]', '{"theme": "unknown"}']:
            self.app.preferences_path.parent.mkdir(parents=True, exist_ok=True)
            self.app.preferences_path.write_text(contents, encoding='utf-8')
            self.assertEqual(ui.Application().theme, 'dark')

    def descendants(self, widget):
        yield widget
        child = widget.get_first_child()
        while child:
            yield from self.descendants(child)
            child = child.get_next_sibling()

    def find_button(self, title):
        return next(w for w in self.descendants(self.window.page)
                    if isinstance(w, ui.Gtk.Button) and w.get_label() == title)

    def test_first_run_waits_for_required_checks_and_one_click_installs(self):
        checks = [ui.setup_support.item('backend', 'CLI', False, '尚未安装')]
        with patch.object(ui.setup_support, 'inspect_environment', side_effect=lambda _: list(checks)), \
                patch.object(ui.setup_support, 'install', return_value='安装成功') as install:
            self.window.show_page('setup')
            self.pump(lambda: not self.window.setup_busy)
            self.assertFalse(self.find_button('返回模板库').get_sensitive())
            checks[0] = ui.setup_support.item('backend', 'CLI', True, '已安装')
            self.find_button('一键配置').emit('clicked')
            self.pump(lambda: not self.window.setup_busy)
            install.assert_called_once()
            self.assertTrue(self.find_button('返回模板库').get_sensitive())

    def test_first_window_shows_library_then_redirects_only_for_missing_core(self):
        self.window.destroy()
        checks = [ui.setup_support.item('backend', 'CLI', False, '尚未安装')]
        with patch.object(ui.Window, 'check_startup_environment', self.startup_checker), \
                patch.object(ui.setup_support, 'inspect_environment', return_value=checks):
            self.window = ui.Window(self.app)
            self.assertTrue(self.window.navigation['library'].has_css_class('suggested-action'))
            self.pump(lambda: self.window.environment_checked)
            self.assertTrue(self.window.navigation['setup'].has_css_class('suggested-action'))
            self.assertFalse(self.find_button('返回模板库').get_sensitive())

    def test_healthy_first_launch_stays_in_library_even_without_ros(self):
        self.window.destroy()
        checks = [ui.setup_support.item('backend', 'CLI', True, 'ready'),
                  ui.setup_support.item('ros', 'ROS', False, '未安装', required=False)]
        with patch.object(ui.Window, 'check_startup_environment', self.startup_checker), \
                patch.object(ui.setup_support, 'inspect_environment', return_value=checks):
            self.window = ui.Window(self.app)
            self.pump(lambda: self.window.environment_checked)
            self.assertTrue(self.window.navigation['library'].has_css_class('suggested-action'))

    def test_configuration_navigation_is_anchored_after_primary_pages(self):
        pages = list(self.window.navigation)
        self.assertEqual(pages[-2:], ['setup', 'vscode'])
        spacer = self.window.navigation['setup'].get_prev_sibling().get_prev_sibling()
        self.assertTrue(spacer.get_vexpand())

    def test_cancelled_authorization_can_retry_and_does_not_complete(self):
        checks = [ui.setup_support.item('backend', 'CLI', False, '尚未安装')]
        with patch.object(ui.setup_support, 'inspect_environment', return_value=checks), \
                patch.object(ui.setup_support, 'install', side_effect=ValueError('授权已取消')):
            self.window.show_page('setup')
            self.pump(lambda: not self.window.setup_busy)
            self.find_button('一键配置').emit('clicked')
            self.pump(lambda: not self.window.setup_busy)
            self.assertTrue(self.find_button('一键配置').get_sensitive())
            self.assertFalse(self.find_button('返回模板库').get_sensitive())
            self.assertTrue(any(isinstance(w, ui.Gtk.Label) and w.get_text() == '授权已取消'
                                for w in self.descendants(self.window.page)))

    def test_vscode_instructions_use_real_vsix_without_installing_it(self):
        self.window.show_page('vscode')
        self.assertTrue(self.find_button('打开 VSIX 所在文件夹').get_sensitive())
        self.assertTrue(any(isinstance(w, ui.Gtk.Label) and '从 VSIX 安装' in w.get_text()
                            for w in self.descendants(self.window.page)))

    def test_ubuntu22_layout_branch_and_picture_branch(self):
        self.window.destroy()
        with patch.object(ui, 'MODERN_ADW', False), patch.object(ui, 'CONTENT_FIT', False):
            self.window = ui.Window(self.app)
            self.pump(lambda: self.window.status.get_text() != '正在处理…')
            self.assertIsInstance(self.window.layout, ui.CompatibleSidebar)
            self.window.present()
            for width, collapsed, orientation in [(1200, False, ui.Gtk.Orientation.HORIZONTAL),
                                                   (640, True, ui.Gtk.Orientation.VERTICAL),
                                                   (1200, False, ui.Gtk.Orientation.HORIZONTAL)]:
                self.window.set_default_size(width, 820)
                workspace = self.window.page.get_last_child().get_child()
                self.pump(lambda: self.window.get_width() == width
                          and self.window.layout.get_collapsed() == collapsed
                          and workspace.get_orientation() == orientation)
            self.assertIsInstance(ui.image_preview('/nonexistent.png', '图'), ui.Gtk.Box)

    def test_library_resizes_without_page_overflow(self):
        info = {'record': {'name': 'demo', 'version': '1', 'maintainer': 'test',
                          'description': '示例', 'kind': 'ros2_cpp', 'ros_distro': ['jazzy'],
                          'dependencies': [], 'parameters': {}, 'status': 'published',
                          'enabled': True, 'builtin': True},
                'readme': '# 示例\n\n```bash\n' + 'x' * 400 + '\n```',
                'files': ['long.txt']}
        with patch.object(ui, 'request', return_value='x' * 400):
            self.window.template_detail(info)
            stack = self.window.detail.get_first_child().get_next_sibling().get_next_sibling().get_next_sibling()
            stack.set_visible_child_name('文件')
            preview_scroll = stack.get_visible_child().get_last_child()
            responsive = self.window.page.get_last_child()
            workspace = responsive.get_child()
            self.window.present()
            for width, collapsed, orientation in [
                    (1200, False, ui.Gtk.Orientation.HORIZONTAL),
                    (640, True, ui.Gtk.Orientation.VERTICAL),
                    (1200, False, ui.Gtk.Orientation.HORIZONTAL)]:
                self.window.set_default_size(width, 820)
                self.pump(lambda: self.window.get_width() == width
                          and self.window.layout.get_collapsed() == collapsed
                          and workspace.get_orientation() == orientation)
                adjustment = self.window.scroll.get_hadjustment()
                self.assertLessEqual(adjustment.get_upper(), adjustment.get_page_size() + 1)
            adjustment = preview_scroll.get_hadjustment()
            self.pump(lambda: adjustment.get_upper() > adjustment.get_page_size())

    def test_five_tabs_wrap_and_last_tab_remains_clickable(self):
        ui.clear(self.window.detail)
        stack = ui.Gtk.Stack()
        names = ['概览', '参数', '文件', '模型预览', 'TF 树预览']
        for name in names:
            stack.add_titled(ui.Gtk.Label(label=name), name, name)
        tabs = ui.wrapping_tabs(stack)
        self.window.detail.append(tabs)
        self.window.detail.append(stack)
        self.window.present()
        self.window.set_default_size(540, 700)
        self.pump(lambda: self.window.get_width() == 540 and tabs.get_width() > 0)
        children = []
        child = tabs.get_first_child()
        while child:
            children.append(child.get_child())
            child = child.get_next_sibling()
        self.assertEqual(len(children), 5)
        for toggle in children:
            valid, bounds = toggle.compute_bounds(tabs)
            self.assertTrue(valid)
            self.assertGreaterEqual(bounds.get_x(), 0)
            self.assertLessEqual(bounds.get_x() + bounds.get_width(), tabs.get_width() + 1)
            self.assertLessEqual(bounds.get_y() + bounds.get_height(), tabs.get_height() + 1)
        children[-1].emit('clicked')
        self.assertEqual(stack.get_visible_child_name(), 'TF 树预览')
        stack.set_visible_child_name('概览')
        self.assertTrue(children[0].get_active())

    def test_model_gif_animates_and_stops_when_hidden(self):
        path = Path(__file__).resolve().parents[2] / 'templates/rdk_templates/ros2-bajie-wave-1.0/.rdp/previews/model.gif'
        ui.clear(self.window.detail)
        view = ui.image_preview(str(path), '挥臂演示')
        self.window.detail.append(view)
        viewport = view.get_last_child().get_child()
        picture = viewport.get_child()
        self.window.present()
        self.pump(lambda: picture.get_mapped())
        first = picture.get_paintable().save_to_png_bytes().get_data()
        self.pump(lambda: picture.get_paintable().save_to_png_bytes().get_data() != first)
        view.set_visible(False)
        paused = picture.get_paintable()
        # 隐藏后分派主循环，确保动画计时器已移除。
        end = time.monotonic() + .15
        while time.monotonic() < end:
            while ui.GLib.MainContext.default().pending():
                ui.GLib.MainContext.default().iteration(False)
            time.sleep(.01)
        self.assertIs(picture.get_paintable(), paused)


class MarkdownTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ui.Gtk.init()

    def descendants(self, widget):
        yield widget
        child = widget.get_first_child()
        while child:
            yield from self.descendants(child)
            child = child.get_next_sibling()

    def test_markdown_is_formatted_and_template_placeholders_remain(self):
        view = ui.markdown_view('# {{package_name}}\n\n**构建** `colcon`\n\n- 项目一\n- 项目二\n\n```bash\ncd ~/demo_ws/src\n```')
        labels = [w for w in self.descendants(view) if isinstance(w, ui.Gtk.Label)]
        self.assertTrue(any(w.get_text() == '{{package_name}}' and w.has_css_class('title-2') for w in labels))
        self.assertTrue(any(w.get_text() == '构建 colcon' and '<b>' in w.get_label() for w in labels))
        self.assertTrue(any(w.get_text() == '•  项目一' for w in labels))
        code = next(w for w in labels if w.get_text() == 'cd ~/demo_ws/src')
        self.assertFalse(code.get_wrap())
        self.assertGreater(code.get_margin_start(), 0)

    def test_untrusted_html_is_text_and_unsafe_links_are_inactive(self):
        view = ui.markdown_view('[打开](file:///etc/passwd)\n\n<script>alert(1)</script>\n\nA & B')
        labels = [w for w in self.descendants(view) if isinstance(w, ui.Gtk.Label)]
        self.assertFalse(any('<a ' in w.get_label() for w in labels))
        self.assertTrue(any('<script>' in w.get_text() for w in labels))
        self.assertTrue(any(w.get_text() == 'A & B' for w in labels))


if __name__ == '__main__':
    unittest.main()

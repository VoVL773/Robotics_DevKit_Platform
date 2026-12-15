#!/usr/bin/python3
"""GTK 4 / libadwaita 界面；通过独立 Python 进程复用 CLI 业务。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading

import gi

gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('GdkPixbuf', '2.0')
from gi.repository import Adw, Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

sys.path.insert(0, str(Path(__file__).resolve().parent))
from markdown_view import code_block, markdown_view
import setup_support
import styles

APP_ID = 'com.vovl773.RoboticsDevKit'
BACKEND = str(setup_support.context(__file__)['backend'])
MUTATIONS = {'create_draft', 'import_template', 'publish', 'set_enabled'}
MODERN_ADW = hasattr(Adw, 'OverlaySplitView')
CONTENT_FIT = hasattr(Gtk, 'ContentFit')


def request(action, payload=None):
    result = subprocess.run([BACKEND, '-m', 'rdk_cli.desktop_bridge'],
                            input=json.dumps({'action': action, 'payload': payload or {}}),
                            capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or 'Python 后端异常退出')
    response = json.loads(result.stdout)
    if not response['ok']:
        raise RuntimeError(response['error'])
    return response['result']


def box(spacing=12, horizontal=False):
    return Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL if horizontal else Gtk.Orientation.VERTICAL, spacing=spacing)


def label(text, title=False, selectable=True):
    widget = Gtk.Label(label=str(text), xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                       selectable=selectable)
    if title:
        widget.add_css_class('title-2')
    return widget


def page_heading(title, subtitle, kicker):
    content = box(8)
    eyebrow = label(kicker, selectable=False)
    eyebrow.add_css_class('page-kicker')
    content.append(eyebrow)
    heading = label(title, selectable=False)
    heading.add_css_class('page-title')
    content.append(heading)
    note = label(subtitle, selectable=False)
    note.add_css_class('dim-label')
    content.append(note)
    return content


def button(text, callback):
    widget = Gtk.Button(label=text)
    widget.connect('clicked', lambda *_: callback())
    return widget


def clear(widget):
    while widget.get_first_child():
        widget.remove(widget.get_first_child())


def text_view():
    widget = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR)
    widget.set_vexpand(True)
    return widget


def image_preview(path, caption, open_pdf=None):
    """图片在自己的滚动区域内缩放，不改变详情页宽度。"""
    content = box(12)
    note = label(caption)
    note.add_css_class('dim-label')
    content.append(note)
    controls = box(8, True)
    controls.append(Gtk.Label(label='缩放'))
    zoom = Gtk.DropDown.new_from_strings(['适应窗口', '100%', '150%', '200%'])
    controls.append(zoom)
    if open_pdf:
        controls.append(button('打开原始 PDF', open_pdf))
    content.append(controls)
    picture = Gtk.Picture.new_for_filename(path)
    picture.set_can_shrink(True)
    if CONTENT_FIT:
        picture.set_content_fit(Gtk.ContentFit.CONTAIN)
    else:
        picture.set_keep_aspect_ratio(True)
    picture.set_alternative_text(caption)
    if Path(path).suffix.lower() == '.gif':
        animation = GdkPixbuf.PixbufAnimation.new_from_file(path)
        state = {'timer': None, 'iterator': None}
        def tick():
            iterator = state['iterator']
            if iterator.advance(None):
                picture.set_paintable(Gdk.Texture.new_for_pixbuf(iterator.get_pixbuf()))
            return GLib.SOURCE_CONTINUE
        def play(*_):
            state['iterator'] = animation.get_iter(None)
            picture.set_paintable(Gdk.Texture.new_for_pixbuf(state['iterator'].get_pixbuf()))
            if state['timer'] is None and not animation.is_static_image():
                state['timer'] = GLib.timeout_add(30, tick)
        def pause(*_):
            if state['timer'] is not None:
                GLib.source_remove(state['timer'])
                state['timer'] = None
            state['iterator'] = None
        picture.connect('map', play)
        picture.connect('unmap', pause)
    scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True, min_content_height=420)
    scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
    scroll.set_child(picture)
    content.append(scroll)
    def resize(*_):
        paintable = picture.get_paintable()
        if zoom.get_selected() == 0:
            picture.set_size_request(-1, -1)
        elif paintable:
            scale = [1.0, 1.0, 1.5, 2.0][zoom.get_selected()]
            picture.set_size_request(int(paintable.get_intrinsic_width() * scale),
                                     int(paintable.get_intrinsic_height() * scale))
    zoom.connect('notify::selected', resize)
    return content


def wrapping_tabs(stack):
    """按可用宽度换行，所有标签始终可见；保留键盘焦点与互斥选择。"""
    tabs = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=False,
                       min_children_per_line=1, max_children_per_line=5,
                       row_spacing=6, column_spacing=6)
    tabs.add_css_class('template-tabs')
    buttons = []
    pages = stack.get_pages()
    for index in range(pages.get_n_items()):
        page = pages.get_item(index)
        toggle = Gtk.ToggleButton(label=page.get_title(), hexpand=True)
        if buttons:
            toggle.set_group(buttons[0][0])
        name = page.get_name()
        toggle.connect('toggled', lambda widget, target=name:
                       stack.set_visible_child_name(target) if widget.get_active() else None)
        tabs.insert(toggle, -1)
        buttons.append((toggle, name))
    def sync(*_):
        for toggle, name in buttons:
            toggle.set_active(name == stack.get_visible_child_name())
    stack.connect('notify::visible-child-name', sync)
    sync()
    return tabs


class CompatibleSidebar(Gtk.Box):
    """libadwaita 1.1 自带的自适应侧栏，按内容最小宽度自动折叠。"""
    def __init__(self):
        super().__init__()
        self.flap = Adw.Flap(hexpand=True, vexpand=True)
        self.flap.set_fold_policy(Adw.FlapFoldPolicy.AUTO)
        self.flap.set_transition_type(Adw.FlapTransitionType.OVER)
        self.append(self.flap)
        self.compact = None
        self.add_tick_callback(self.resize)

    def resize(self, *_):
        width = self.get_width()
        if width > 0:
            compact = width < 950
            if compact != self.compact:
                self.compact = compact
                self.flap.set_fold_policy(Adw.FlapFoldPolicy.ALWAYS if compact else Adw.FlapFoldPolicy.AUTO)
                self.flap.set_reveal_flap(not compact)
        return GLib.SOURCE_CONTINUE

    def set_sidebar(self, widget):
        self.flap.set_flap(widget)

    def set_content(self, widget):
        self.flap.set_content(widget)

    def get_collapsed(self):
        return self.flap.get_folded()

    def get_show_sidebar(self):
        return self.flap.get_reveal_flap()

    def set_show_sidebar(self, shown):
        self.flap.set_reveal_flap(shown)


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='Robotics DevKit', default_width=1200, default_height=820)
        self.set_size_request(540, 420)
        self.set_icon_name(APP_ID)
        self.add_css_class('devkit-window')
        styles.apply(app.theme)
        self.generation = 0
        self.mutating = False
        self.setup_busy = False
        self.setup_context = setup_support.context(__file__)
        self.records = []
        self.info = None
        self.connect('close-request', self.close_requested)
        modern = MODERN_ADW
        toolbar = Adw.ToolbarView() if modern else box(0)
        header = Adw.HeaderBar()
        header.set_title_widget(Gtk.Label(label='Robotics DevKit', ellipsize=Pango.EllipsizeMode.END))
        header.set_centering_policy(Adw.CenteringPolicy.LOOSE)
        self.sidebar_toggle = Gtk.Button(icon_name='sidebar-show-symbolic', tooltip_text='显示 / 隐藏导航')
        header.pack_start(self.sidebar_toggle)
        self.environment_badge = label('正在检测环境', selectable=False)
        self.environment_badge.add_css_class('status-pill')
        header.pack_start(self.environment_badge)
        appearance = box(8, True)
        self.theme_selector = Gtk.DropDown.new_from_strings(['亮色', '暗色'])
        self.theme_selector.set_selected(1 if app.theme == 'dark' else 0)
        self.theme_selector.set_tooltip_text('切换界面亮色或暗色，自动记住选择')
        self.theme_selector.connect('notify::selected',
                                    lambda widget, *_: app.set_theme('dark' if widget.get_selected() == 1 else 'light'))
        appearance.append(self.theme_selector)
        header.pack_end(appearance)
        if modern:
            toolbar.add_top_bar(header)
        else:
            toolbar.append(header)
        self.set_content(toolbar)
        self.layout = Adw.OverlaySplitView(min_sidebar_width=205, max_sidebar_width=240) if modern else CompatibleSidebar()
        self.sidebar_toggle.connect('clicked', lambda *_: self.layout.set_show_sidebar(not self.layout.get_show_sidebar()))
        if modern:
            toolbar.set_content(self.layout)
        else:
            self.layout.set_vexpand(True)
            toolbar.append(self.layout)
        sidebar = box(6)
        sidebar.set_size_request(205, -1)
        sidebar.add_css_class('devkit-sidebar')
        for setter in ('set_margin_top', 'set_margin_bottom', 'set_margin_start', 'set_margin_end'):
            getattr(sidebar, setter)(0)
        brand = box(10, True)
        image = Gtk.Image.new_from_file(str(Path(__file__).with_name('app-icon.png')))
        image.set_pixel_size(36)
        brand.append(image)
        identity = box(3)
        brand_name = Gtk.Label(label='Robotics DevKit', xalign=0)
        brand_name.add_css_class('brand-name')
        identity.append(brand_name)
        caption = Gtk.Label(label='DEVELOPMENT KIT', xalign=0)
        caption.add_css_class('brand-caption')
        identity.append(caption)
        brand.append(identity)
        sidebar.append(brand)
        sidebar.append(Gtk.Separator())
        self.navigation = {}
        icons = {'library': 'view-grid-symbolic', 'import': 'folder-new-symbolic',
                 'ros': 'network-transmit-receive-symbolic', 'containers': 'package-x-generic-symbolic',
                 'setup': 'preferences-system-symbolic', 'vscode': 'application-x-addon-symbolic'}
        for name, page in [('模板库', 'library'), ('添加 / 导入', 'import'), ('ROS 监看', 'ros'),
                           ('容器查看', 'containers'), ('环境与 CLI 配置', 'setup'), ('VS Code 插件', 'vscode')]:
            if page in ('library', 'ros'):
                section = label('DEVELOPMENT' if page == 'library' else 'MONITORING', selectable=False)
                section.add_css_class('nav-section')
                sidebar.append(section)
            if page == 'setup':
                spacer = box(0)
                spacer.set_vexpand(True)
                sidebar.append(spacer)
                sidebar.append(Gtk.Separator())
            nav = button(name, lambda p=page: self.show_page(p))
            nav.add_css_class('nav-button')
            nav_content = box(12, True)
            nav_content.append(Gtk.Image(icon_name=icons[page], pixel_size=18))
            nav_content.append(Gtk.Label(label=name, xalign=0))
            nav.set_child(nav_content)
            nav.add_css_class('flat')
            self.navigation[page] = nav
            sidebar.append(nav)
        self.layout.set_sidebar(sidebar)
        right = box()
        right.set_hexpand(True)
        self.layout.set_content(right)
        if modern:
            compact = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 950px'))
            compact.add_setter(self.layout, 'collapsed', True)
            compact.add_setter(self.layout, 'show-sidebar', False)
            self.add_breakpoint(compact)
        self.status = label('', selectable=False)
        self.status.add_css_class('devkit-status')
        self.status.set_visible(False)
        self.status.connect('notify::label', lambda widget, *_: widget.set_visible(bool(widget.get_text())))
        self.status.set_margin_start(20)
        self.status.set_margin_end(20)
        right.append(self.status)
        # 整个内容页滚动；详情文本按内容自然展开，不塞进小型终端窗。
        self.scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        right.append(self.scroll)
        self.page = box(16)
        for setter in ('set_margin_top', 'set_margin_bottom', 'set_margin_start', 'set_margin_end'):
            getattr(self.page, setter)(24)
        self.scroll.set_child(self.page)
        self.show_page('library')
        self.check_startup_environment()

    def check_startup_environment(self):
        self.environment_checked = False
        generation = self.generation
        def finish(checks):
            self.environment_checked = True
            self.update_environment_badge(checks)
            if generation != self.generation:
                return False
            if any(not check['ok'] for check in checks if check['required']):
                self.show_page('setup', checks)
            return False
        def work():
            try:
                checks = setup_support.inspect_environment(self.setup_context)
            except Exception as error:
                checks = [setup_support.item('check', '环境检查', False, str(error))]
            GLib.idle_add(finish, checks)
        threading.Thread(target=work, daemon=True).start()

    def update_environment_badge(self, checks):
        ready = all(check['ok'] for check in checks if check['required'])
        self.environment_badge.set_text('软件环境已就绪' if ready else '环境需要配置')
        if ready:
            self.environment_badge.remove_css_class('warning')
        else:
            self.environment_badge.add_css_class('warning')

    def close_requested(self, *_):
        if self.mutating or self.setup_busy:
            self.status.set_text('操作正在进行，请完成后关闭。')
        return self.mutating or self.setup_busy

    def call(self, action, payload, done, settled=None):
        mutation = action in MUTATIONS
        if mutation and self.mutating:
            self.status.set_text('请等待当前模板操作完成。')
            return
        if mutation:
            self.mutating = True
        generation = self.generation
        self.status.set_text('正在处理…')
        def finish(value, error):
            if mutation:
                self.mutating = False
            if generation != self.generation:
                return False
            if settled:
                settled()
            self.status.set_text(str(error) if error else '')
            if not error:
                try:
                    done(value)
                except Exception as exc:
                    self.status.set_text(str(exc))
            return False
        def work():
            try:
                value = request(action, payload)
            except Exception as exc:
                GLib.idle_add(finish, None, exc)
            else:
                GLib.idle_add(finish, value, None)
        threading.Thread(target=work, daemon=True).start()

    def show_page(self, name, checks=None):
        if self.layout.get_collapsed():
            self.layout.set_show_sidebar(False)
        self.generation += 1
        self.status.set_text('')
        clear(self.page)
        for key, nav in self.navigation.items():
            if key == name:
                # flat 会去掉强调按钮的背景，却保留其浅色文字。
                nav.remove_css_class('flat')
                nav.add_css_class('suggested-action')
                nav.add_css_class('active')
            else:
                nav.remove_css_class('active')
                nav.remove_css_class('suggested-action')
                nav.add_css_class('flat')
        if name == 'library':
            self.library()
        elif name == 'import':
            self.import_page()
        elif name == 'setup':
            self.setup_page(checks)
        elif name == 'vscode':
            self.vscode_page()
        else:
            self.runtime_page(name)

    def setup_task(self, operation, done, controls, message='正在检测环境…', failed=None):
        if self.setup_busy or self.mutating:
            self.status.set_text('请等待当前操作完成。')
            return
        self.setup_busy = True
        generation = self.generation
        controls.set_sensitive(False)
        for nav in self.navigation.values():
            nav.set_sensitive(False)
        self.status.set_text(message)
        def finish(value, error):
            self.setup_busy = False
            controls.set_sensitive(True)
            for nav in self.navigation.values():
                nav.set_sensitive(True)
            if generation != self.generation:
                return False
            self.status.set_text('配置未完成，请查看下方日志。' if error and failed else str(error) if error else '')
            if error and failed:
                failed(str(error))
            if not error:
                try:
                    done(value)
                except Exception as exc:
                    self.status.set_text(str(exc))
            return False
        def work():
            try:
                result = operation()
            except Exception as exc:
                GLib.idle_add(finish, None, exc)
            else:
                GLib.idle_add(finish, result, None)
        threading.Thread(target=work, daemon=True).start()

    def setup_page(self, initial_checks=None):
        self.page.append(page_heading('环境与 CLI 配置', '检查运行依赖与启动入口，让开发工具随时就绪。', 'PREFERENCES'))
        summary = label('正在检查软件环境…')
        self.page.append(summary)
        controls = box(8, True)
        self.page.append(controls)
        results = box(12)
        self.page.append(results)
        log = box(8)
        self.page.append(log)
        finish = button('返回模板库', lambda: complete())
        finish.set_sensitive(False)
        def render(checks):
            clear(results)
            self.update_environment_badge(checks)
            required = [c for c in checks if c['required']]
            missing = sum(not c['ok'] for c in required)
            summary.set_text(f'{missing} 项需要配置，点击「一键配置」修复。' if missing else '软件环境已就绪，可以直接使用。')
            def rows(items):
                listing = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
                listing.add_css_class('boxed-list')
                for check in items:
                    row = Adw.ExpanderRow(title=check['title'], subtitle='已就绪' if check['ok'] else '需要配置')
                    icon = Gtk.Image(icon_name='emblem-ok-symbolic' if check['ok'] else 'dialog-warning-symbolic')
                    icon.add_css_class('success' if check['ok'] else 'warning')
                    row.add_prefix(icon)
                    details = box(8)
                    for setter in ('set_margin_top', 'set_margin_bottom', 'set_margin_start', 'set_margin_end'):
                        getattr(details, setter)(12)
                    details.append(label(check['detail']))
                    if check['commands']:
                        details.append(label('手动排查命令：'))
                        details.append(code_block('\n'.join(check['commands']), 'bash'))
                    row.add_row(details)
                    row.set_expanded(not check['ok'] and check['required'])
                    listing.append(row)
                return listing
            results.append(rows(required))
            optional = [c for c in checks if not c['required']]
            if optional:
                tools = Gtk.Expander(label='ROS 开发工具（可选）')
                tools.set_child(rows(optional))
                results.append(tools)
            finish.set_sensitive(not missing)
        def detect():
            finish.set_sensitive(False)
            self.setup_task(lambda: setup_support.inspect_environment(self.setup_context), render, controls)
        def installed(output):
            clear(log)
            details = Gtk.Expander(label='安装日志')
            details.set_child(code_block(output, 'text'))
            log.append(details)
            detect()
        def failed(output):
            clear(log)
            details = Gtk.Expander(label='配置未完成 · 查看错误日志', expanded=True)
            details.set_child(code_block(output, 'text'))
            log.append(details)
        def install():
            finish.set_sensitive(False)
            self.setup_task(lambda: setup_support.install(self.setup_context), installed, controls,
                            '正在安装 / 配置…若系统弹出授权窗口，请输入系统密码。首次安装可能需要几分钟。', failed)
        def complete():
            def save(checks):
                render(checks)
                setup_support.finish_setup(self.setup_context, checks)
                self.show_page('library')
            self.setup_task(lambda: setup_support.inspect_environment(self.setup_context), save, controls)
        install_button = button('一键配置', install)
        install_button.add_css_class('suggested-action')
        controls.append(install_button)
        controls.append(button('重新检测', detect))
        controls.append(finish)
        if initial_checks is None:
            detect()
        else:
            render(initial_checks)

    def vscode_page(self, selected=None):
        self.page.append(page_heading('连接 VS Code', '将模板、节点注册和构建运行带入编辑器。', 'INTEGRATIONS'))
        path = selected or setup_support.vsix_path(self.setup_context)
        if path:
            self.page.append(label('插件安装包：' + str(path)))
            self.page.append(button('打开 VSIX 所在文件夹',
                                    lambda: Gio.AppInfo.launch_default_for_uri(path.parent.as_uri(), None)))
        else:
            self.page.append(label('当前软件目录未附带 VSIX，请向软件提供者获取 Robotics DevKit 的 VSIX 安装包。'))
        self.page.append(label('第一步：打开 VS Code，点击左侧「扩展」（Ctrl+Shift+X）。\n'
                               '第二步：点击扩展视图右上角「…」→「从 VSIX 安装…」。\n'
                               '第三步：选择上面的 robotics-devkit-*.vsix 文件并安装。\n'
                               '第四步：按提示重载窗口，左侧出现 Robotics DevKit 图标即可使用。'))
        if path:
            self.page.append(label('也可以在终端安装：'))
            import shlex
            self.page.append(code_block('code --install-extension ' + shlex.quote(str(path)), 'bash'))
        def browse():
            chooser = Gtk.FileChooserNative(title='选择 Robotics DevKit VSIX', transient_for=self,
                                            action=Gtk.FileChooserAction.OPEN, accept_label='选择', cancel_label='取消')
            extension_filter = Gtk.FileFilter()
            extension_filter.set_name('VS Code 插件 (*.vsix)')
            extension_filter.add_pattern('*.vsix')
            chooser.add_filter(extension_filter)
            def chosen(dialog, response):
                if response == Gtk.ResponseType.ACCEPT and dialog.get_file():
                    candidate = Path(dialog.get_file().get_path())
                    if candidate.is_file() and candidate.suffix.lower() == '.vsix':
                        clear(self.page)
                        self.vscode_page(candidate)
                dialog.destroy()
            chooser.connect('response', chosen)
            chooser.show()
        self.page.append(button('选择已有 VSIX…', browse))
        self.page.append(button('返回环境与 CLI 配置', lambda: self.show_page('setup')))

    def library(self):
        self.page.append(page_heading('模板库', '从原生 ROS 2 骨架开始，构建你的下一个机器人项目。', 'YOUR DEVELOPMENT SPACE'))
        bar = box(horizontal=True)
        bar.add_css_class('template-toolbar')
        search = Gtk.SearchEntry(placeholder_text='搜索模板名称、类型或描述', hexpand=True)
        bar.append(search)
        bar.append(button('刷新', lambda: self.show_page('library')))
        add = button('导入模板', lambda: self.show_page('import'))
        add.add_css_class('suggested-action')
        bar.append(add)
        self.page.append(bar)
        workspace = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, vexpand=True)
        workspace.set_position(285)
        workspace.set_shrink_start_child(False)
        workspace.set_shrink_end_child(False)
        modern = MODERN_ADW
        responsive = Adw.BreakpointBin() if modern else Gtk.Frame()
        responsive.set_size_request(360, 520)
        responsive.set_child(workspace)
        self.page.append(responsive)
        left = Gtk.ScrolledWindow(min_content_width=220, min_content_height=240)
        workspace.set_resize_start_child(False)
        workspace.set_start_child(left)
        if modern:
            compact = Adw.Breakpoint.new(Adw.BreakpointCondition.parse('max-width: 700px'))
            compact.add_setter(workspace, 'orientation', Gtk.Orientation.VERTICAL)
            compact.add_setter(workspace, 'position', 180)
            compact.add_setter(left, 'min-content-height', 160)
            compact.add_setter(left, 'height-request', 180)
            responsive.add_breakpoint(compact)
        else:
            def resize(widget, *_):
                vertical = widget.get_width() < 700
                orientation = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
                if workspace.get_orientation() != orientation:
                    workspace.set_orientation(orientation)
                    workspace.set_position(180 if vertical else 285)
                    left.set_min_content_height(160 if vertical else 240)
                    left.set_size_request(-1, 180 if vertical else -1)
                return GLib.SOURCE_CONTINUE
            responsive.add_tick_callback(resize)
        self.template_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.template_list.add_css_class('template-list')
        self.template_list.connect('row-selected', self.select_template)
        left.set_child(self.template_list)
        self.detail = box(16)
        self.detail.set_margin_start(0)
        self.detail.set_margin_end(0)
        self.detail.set_hexpand(True)
        detail_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True, min_content_height=320)
        detail_scroll.add_css_class('template-detail')
        detail_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        detail_scroll.set_child(self.detail)
        workspace.set_end_child(detail_scroll)
        def populate(*_):
            clear(self.template_list)
            query = search.get_text().lower()
            for record in self.records:
                if query not in f"{record['name']} {record['description']} {record['kind']}".lower():
                    continue
                row = Gtk.ListBoxRow()
                content = box(6)
                for setter in ('set_margin_top', 'set_margin_bottom', 'set_margin_start', 'set_margin_end'):
                    getattr(content, setter)(14)
                title_row = box(10, True)
                template_icons = {'ros2-bajie-wave': 'applications-graphics-symbolic',
                                  'ros2-cpp': 'utilities-terminal-symbolic',
                                  'ros2-python': 'text-x-script-symbolic',
                                  'ros2-interfaces': 'network-workgroup-symbolic'}
                icon = Gtk.Image(icon_name=template_icons.get(record['name'], 'folder-symbolic'), pixel_size=20)
                icon.add_css_class('template-icon')
                title_row.append(icon)
                name = label(record['name'], selectable=False)
                name.set_wrap(False)
                name.set_hexpand(True)
                name.set_ellipsize(Pango.EllipsizeMode.END)
                name.add_css_class('heading')
                title_row.append(name)
                content.append(title_row)
                state = '草稿' if record['status'] == 'draft' else ('已启用' if record['enabled'] else '已停用')
                meta = label(f"{record['version']}  ·  {'内置' if record['builtin'] else '本地'}  ·  {state}", selectable=False)
                meta.add_css_class('dim-label')
                content.append(meta)
                desc = label(record['description'], selectable=False)
                desc.set_lines(2)
                desc.set_ellipsize(Pango.EllipsizeMode.END)
                desc.add_css_class('caption')
                content.append(desc)
                row.set_child(content)
                row.reference = f"{record['name']}@{record['version']}"
                self.template_list.append(row)
            self.template_list.select_row(self.template_list.get_row_at_index(0))
        search.connect('search-changed', populate)
        def loaded(records):
            self.records = records
            populate()
            print(f'[DevKit] 模板库已加载（{len(records)} 个版本）', flush=True)
        self.call('inventory', {}, loaded)

    def select_template(self, _, row):
        self.info = None
        clear(self.detail)
        if row:
            self.detail.append(label('正在读取模板…'))
            ref = row.reference
            self.call('template_info', {'reference': ref},
                      lambda info: self.template_detail(info) if self.template_list.get_selected_row() is row else None)

    def template_detail(self, info):
        self.info = info
        clear(self.detail)
        record = info['record']
        ref = f"{record['name']}@{record['version']}"
        self.detail.append(label(record['name'], True))
        meta = label(f"{record['version']}  ·  {record['maintainer']}")
        meta.add_css_class('dim-label')
        self.detail.append(meta)
        stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, vexpand=True,
                          vhomogeneous=False, hhomogeneous=False)
        overview = box(16)
        overview.append(label(record['description']))
        group = Adw.PreferencesGroup()
        for title, value in [('类型', record['kind']), ('ROS 发行版', ' / '.join(record['ros_distro']) or '不限定'), ('依赖', '、'.join(record['dependencies']) or '无')]:
            row = Adw.ActionRow(title=title)
            value_label = label(value)
            value_label.set_hexpand(True)
            value_label.set_xalign(1)
            value_label.set_margin_start(16)
            value_label.add_css_class('dim-label')
            row.add_suffix(value_label)
            group.add(row)
        overview.append(group)
        overview.append(label('创建项目'))
        project_name = 'robot_interfaces' if record['name'] == 'ros2-interfaces' else 'demo_robot'
        command = f"ros-cli project create {record['name']} \\\n  --name {project_name} \\\n  --output ~/demo_ws/src"
        overview.append(code_block(command, 'bash'))
        overview.append(label('模板说明'))
        if '{{' in info['readme']:
            hint = label('以下为模板原文，{{…}} 占位符会在创建项目时替换。')
            hint.add_css_class('dim-label')
            overview.append(hint)
        overview.append(markdown_view(info['readme']))
        parameters = box(12)
        group = Adw.PreferencesGroup(title='创建项目时可填写的参数')
        for key, spec in record['parameters'].items():
            row = Adw.ActionRow(title=spec.get('label') or key, subtitle=key)
            value = str(spec.get('default', '必填' if spec.get('required') else '可选'))
            if spec.get('enum'):
                row.set_subtitle(key + ' · 可选：' + ' / '.join(map(str, spec['enum'])))
            suffix = label(value)
            suffix.set_max_width_chars(24)
            row.add_suffix(suffix)
            group.add(row)
        parameters.append(group)
        file_page = box(12)
        files = Gtk.DropDown.new_from_strings(info['files'])
        file_page.append(files)
        preview = text_view()
        preview.set_wrap_mode(Gtk.WrapMode.NONE)
        preview_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True, min_content_height=320)
        preview_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        preview_scroll.set_child(preview)
        file_page.append(preview_scroll)
        for title, widget in [('概览', overview), ('参数', parameters), ('文件', file_page)]:
            stack.add_titled(widget, title, title)
        assets = info.get('previews', {})
        if assets.get('model'):
            caption = ('RViz 挥臂演示录制；动图自动循环播放，非当前实时 ROS 状态。'
                       if Path(assets['model']).suffix.lower() == '.gif' else 'RViz 模型验证截图，非当前实时 ROS 状态。')
            model = image_preview(assets['model'], caption)
            stack.add_titled(model, '模型预览', '模型预览')
        if assets.get('tf_tree'):
            tree = image_preview(assets['tf_tree'],
                '示例运行时生成的 TF 树快照，非当前实时 TF。可放大查看，或打开原始 PDF。',
                (lambda: self.call('open_preview_pdf', {'reference': ref}, lambda _: None)) if assets.get('tf_pdf') else None)
            stack.add_titled(tree, 'TF 树预览', 'TF 树预览')
        self.detail.append(wrapping_tabs(stack))
        self.detail.append(stack)
        self.detail.append(Gtk.Separator())
        actions = box(horizontal=True)
        actions.append(button('打开目录', lambda: self.call('open_template', {'reference': ref}, lambda _: None)))
        if record['status'] == 'published':
            actions.append(button('停用' if record['enabled'] else '启用', lambda: self.call('set_enabled', {'reference': ref, 'enabled': not record['enabled']}, lambda _: self.show_page('library'))))
        if record['status'] == 'draft' and not record['builtin']:
            reviewer = Gtk.Entry(placeholder_text='评审人', hexpand=True)
            actions.append(reviewer)
            actions.append(button('评审发布', lambda: self.call('publish', {'reference': ref, 'reviewer': reviewer.get_text()}, lambda _: self.show_page('library'))))
        self.detail.append(actions)
        def changed(*_):
            index = files.get_selected()
            if index < len(info['files']):
                def loaded(text):
                    if self.info is info and files.get_selected() == index:
                        preview.get_buffer().set_text(text)
                self.call('preview', {'reference': ref, 'file': info['files'][index]}, loaded)
        files.connect('notify::selected', changed)
        changed()

    def import_page(self):
        self.page.append(page_heading('添加 / 导入模板', '连接现有模板，或从一个新草稿开始。', 'TEMPLATE WORKSPACE'))
        mode = Gtk.DropDown.new_from_strings(['导入本地目录 / Git / 注册表', '新建草稿'])
        self.page.append(mode)
        form = box()
        form.add_css_class('card')
        form.add_css_class('form-panel')
        self.page.append(form)
        def render(*_):
            clear(form)
            fields = {}
            draft = mode.get_selected() == 1
            specs = [('name', '模板名称', ''), ('version', '版本', '0.1.0'), ('maintainer', '维护者', ''), ('kind', '类型（directory / ros2_python / ros2_cpp / ros2_bringup / pytorch）', 'directory')] if draft else [('source', '本地目录 / Git URL / 注册表引用', ''), ('ref', 'Git ref（可选）', ''), ('subdir', '仓库子目录', '.'), ('registry', '注册表路径或 URL（可选）', '')]
            for key, title, default in specs:
                form.append(label(title))
                entry = Gtk.Entry(text=default)
                fields[key] = entry
                form.append(entry)
            if not draft:
                def browse():
                    chooser = Gtk.FileChooserNative(title='选择模板目录', transient_for=self, action=Gtk.FileChooserAction.SELECT_FOLDER, accept_label='选择', cancel_label='取消')
                    def chosen(dialog, response):
                        if response == Gtk.ResponseType.ACCEPT and dialog.get_file():
                            fields['source'].set_text(dialog.get_file().get_path())
                        dialog.destroy()
                    chooser.connect('response', chosen)
                    chooser.show()
                form.append(button('选择本地目录…', browse))
            form.append(label('完成内容检查后，在模板库填写评审人并发布。'))
            form.append(button('创建草稿' if draft else '导入模板', lambda: self.call('create_draft' if draft else 'import_template', {key: entry.get_text() for key, entry in fields.items()}, lambda _: self.show_page('library'))))
        mode.connect('notify::selected', render)
        render()

    def runtime_page(self, name):
        ros = name == 'ros'
        self.page.append(page_heading('ROS 监看' if ros else '容器查看',
                                      '查看节点、话题和通信详情。' if ros else '查看容器状态、挂载与端口。', 'MONITORING'))
        controls = box(horizontal=True)
        controls.add_css_class('template-toolbar')
        distro = Gtk.DropDown.new_from_strings(['继承环境'] + [d for d in ('humble', 'jazzy') if (Path('/opt/ros') / d / 'setup.bash').is_file()])
        if distro.get_model().get_n_items() == 2:
            distro.set_selected(1)
        kind = Gtk.DropDown.new_from_strings(['话题（含消息类型）', '节点'])
        if ros:
            controls.append(distro)
            controls.append(kind)
        search = Gtk.SearchEntry(placeholder_text='搜索名称 / 类型', hexpand=True)
        controls.append(search)
        self.page.append(controls)
        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        rows.add_css_class('boxed-list')
        self.page.append(rows)
        self.page.append(label('详细信息', True))
        detail = text_view()
        self.page.append(detail)
        data = []
        busy = False
        serial = 0
        def ros_payload():
            selected = distro.get_selected_item().get_string()
            return {'distro': '' if selected == '继承环境' else selected}
        def populate(*_):
            nonlocal serial
            serial += 1
            clear(rows)
            detail.get_buffer().set_text('选择上方条目查看详情。')
            for key, title, subtitle in data:
                if search.get_text().lower() not in f'{title} {subtitle}'.lower():
                    continue
                row = Adw.ActionRow(title=title, subtitle=subtitle)
                row.key = key
                rows.append(row)
        def selected(_, row):
            nonlocal serial
            serial += 1
            token = serial
            if row is None:
                return
            detail.get_buffer().set_text('正在读取详情…')
            payload = {**ros_payload(), 'kind': 'topic' if kind.get_selected() == 0 else 'node', 'name': row.key} if ros else {'identifier': row.key}
            def loaded(text):
                if serial == token:
                    detail.get_buffer().set_text(text)
            self.call('ros_detail' if ros else 'container_detail', payload, loaded)
        rows.connect('row-selected', selected)
        search.connect('search-changed', populate)
        def refresh():
            nonlocal busy
            if busy:
                return
            busy = True
            # call() 统一处理错误；本页一次请求结束后可继续刷新。
            controls.set_sensitive(False)
            def loaded(result):
                nonlocal data
                if ros:
                    data = [(t[0], t[0], t[1]) for t in result['topics']] if kind.get_selected() == 0 else [(n, n, n.rsplit('/', 1)[0] or '/') for n in result['nodes']]
                    self.status.set_text('；'.join(result['errors']) or f"更新于 {result['timestamp']}")
                else:
                    data = [(c['ID'], c['Names'], f"{c['Image']} · {c['Status']}") for c in result]
                populate()
            # 无论请求成功失败，都恢复刷新按钮。
            def unlock():
                nonlocal busy
                busy = False
                controls.set_sensitive(True)
                return False
            self.call('ros_snapshot' if ros else 'container_list', ros_payload() if ros else {}, loaded, unlock)
        controls.append(button('刷新', refresh))
        kind.connect('notify::selected', lambda *_: refresh())
        distro.connect('notify::selected', lambda *_: refresh())
        refresh()


class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.preferences_path = Path(GLib.get_user_config_dir()) / 'robotics-devkit' / 'appearance.json'
        try:
            self.theme = json.loads(self.preferences_path.read_text(encoding='utf-8'))['theme']
        except (OSError, ValueError, KeyError, TypeError):
            self.theme = 'dark'
        if self.theme not in ('light', 'dark'):
            self.theme = 'dark'
        self.apply_theme()

    def apply_theme(self):
        scheme = Adw.ColorScheme.FORCE_DARK if self.theme == 'dark' else Adw.ColorScheme.FORCE_LIGHT
        Adw.StyleManager.get_default().set_color_scheme(scheme)
        styles.apply(self.theme)

    def set_theme(self, theme):
        self.theme = theme
        self.apply_theme()
        try:
            self.preferences_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.preferences_path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'theme': theme}) + '\n', encoding='utf-8')
            temporary.replace(self.preferences_path)
        except OSError as exc:
            print(f'[DevKit] 外观已切换，但无法保存设置：{exc}', file=sys.stderr)

    def do_activate(self):
        window = self.get_active_window()
        if window is None:
            window = Window(self)
        window.present()
        print('[DevKit] GTK 桌面窗口已显示', flush=True)


if __name__ == '__main__':
    sys.exit(Application().run(sys.argv))

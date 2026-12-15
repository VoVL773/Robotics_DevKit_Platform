"""桌面视觉样式：橙色强调、分组侧栏、圆角工作区；兼容 GTK 4.6。"""
from gi.repository import Gdk, Gtk

_provider = None

LIGHT = {
    'bg': '#f6f6f6', 'panel': '#ffffff', 'sidebar': '#fafafa', 'text': '#333333',
    'muted': '#707070', 'border': '#e3e3e3', 'hover': '#eeeeee', 'selected': '#fce9e2',
    'accent': '#c64613', 'accent_bg': '#e95420', 'accent_hover': '#d44817',
    'code': '#f3f3f3', 'shadow': 'rgba(0, 0, 0, 0.04)',
}
DARK = {
    'bg': '#242424', 'panel': '#303030', 'sidebar': '#292929', 'text': '#f2f2f2',
    'muted': '#b0b0b0', 'border': '#424242', 'hover': '#383838', 'selected': '#503429',
    'accent': '#ff956e', 'accent_bg': '#e95420', 'accent_hover': '#f06432',
    'code': '#282828', 'shadow': 'rgba(0, 0, 0, 0.12)',
}

CSS = '''
@define-color accent_bg_color $accent_bg;
@define-color accent_color $accent;
@define-color accent_fg_color #ffffff;
.devkit-window { background-color: $bg; color: $text; }
.devkit-window headerbar { background: $panel; box-shadow: none; border-bottom: 1px solid $border; }
.devkit-window .devkit-sidebar { background: $sidebar; padding: 16px; }
.devkit-window .brand-name { font-size: 16px; font-weight: 700; letter-spacing: -0.3px; }
.devkit-window .brand-caption { color: $muted; font-size: 10px; letter-spacing: 1.4px; }
.devkit-window .nav-section { color: $muted; font-size: 10px; font-weight: 700; letter-spacing: 1.6px; margin: 16px 10px 4px; }
.devkit-window .nav-button { padding: 12px; border: none; border-radius: 12px; background: transparent; box-shadow: none; color: $muted; font-weight: 500; }
.devkit-window .nav-button:hover { background: $hover; color: $text; }
.devkit-window .nav-button.active { background: $selected; color: $accent; font-weight: 700; }
.devkit-window .nav-button.active:hover { background: $selected; color: $accent; }
.devkit-window .page-title { font-size: 28px; font-weight: 700; letter-spacing: -0.6px; }
.devkit-window .page-kicker { color: $accent; font-size: 10px; font-weight: 700; letter-spacing: 1.8px; }
.devkit-window .dim-label { color: $muted; opacity: 1; }
.devkit-window .devkit-status { font-size: 11px; color: $muted; margin-top: 8px; }
.devkit-window button { border-radius: 10px; }
.devkit-window button.suggested-action { background: $accent_bg; color: white; border-color: transparent; box-shadow: none; }
.devkit-window button.suggested-action:hover { background: $accent_hover; }
.devkit-window .template-toolbar { background: $panel; border: 1px solid $border; border-radius: 16px; padding: 12px; }
.devkit-window entry, .devkit-window searchentry { border-radius: 10px; box-shadow: none; }
.devkit-window .template-list { background: transparent; padding: 2px; }
.devkit-window .template-list > row { background: $panel; border: 1px solid $border; border-radius: 16px; margin-bottom: 10px; box-shadow: 0 3px 12px $shadow; color: $text; }
.devkit-window .template-list > row:hover { background: $hover; }
.devkit-window .template-list > row:selected { background: $selected; border-color: $accent; color: $text; }
.devkit-window .template-list > row:selected .dim-label { color: $muted; }
.devkit-window .template-icon { background: $selected; color: $accent; border-radius: 10px; padding: 8px; }
.devkit-window .template-detail { background: $panel; border: 1px solid $border; border-radius: 20px; padding: 20px; }
.devkit-window .card, .devkit-window .boxed-list { border: 1px solid $border; border-radius: 16px; box-shadow: 0 3px 12px $shadow; background: $panel; }
.devkit-window .boxed-list > row { background: $panel; }
.devkit-window .boxed-list > row:hover { background: $hover; }
.devkit-window .code-card { background: $code; box-shadow: none; }
.devkit-window .form-panel { padding: 20px; }
.devkit-window .code-card label.monospace { font-size: 12px; }
.devkit-window .template-tabs > flowboxchild { padding: 0; }
.devkit-window .template-tabs button { background: $code; border: none; box-shadow: none; padding: 8px 12px; color: $muted; }
.devkit-window .template-tabs button:checked { background: $selected; color: $accent; }
.devkit-window .status-pill { border-radius: 20px; padding: 6px 12px; background: $selected; color: $accent; font-size: 11px; font-weight: 600; }
.devkit-window .status-pill.warning { background: alpha(@warning_color, 0.12); color: @warning_color; }
.devkit-window separator { background: $border; min-height: 1px; }
'''


def apply(theme):
    global _provider
    display = Gdk.Display.get_default()
    if display is None:
        return
    from string import Template
    if _provider is None:
        _provider = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(display, _provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    palette = DARK if theme == 'dark' else LIGHT
    stylesheet = Template(CSS).substitute(palette)
    if hasattr(_provider, 'load_from_string'):
        _provider.load_from_string(stylesheet)
    else:
        _provider.load_from_data(stylesheet.encode())

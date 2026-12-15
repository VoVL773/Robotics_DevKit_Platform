"""将 Markdown 转成 GTK 控件；不运行 HTML，也不加载远程图片。"""
import html
from urllib.parse import urlsplit

from markdown_it import MarkdownIt
from gi.repository import Gtk, Pango


def code_block(text, language=''):
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    card.add_css_class('card')
    card.add_css_class('code-card')
    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    for setter in ('set_margin_start', 'set_margin_end', 'set_margin_top'):
        getattr(header, setter)(8)
    caption = Gtk.Label(label=language or '命令', xalign=0, hexpand=True)
    caption.add_css_class('dim-label')
    header.append(caption)
    copy = Gtk.Button(label='复制')
    copy.add_css_class('flat')
    copy.connect('clicked', lambda widget: widget.get_clipboard().set(text))
    header.append(copy)
    card.append(header)
    code = Gtk.Label(label=text, xalign=0, yalign=0, selectable=True, wrap=False)
    code.add_css_class('monospace')
    for setter in ('set_margin_start', 'set_margin_end', 'set_margin_top', 'set_margin_bottom'):
        getattr(code, setter)(12)
    scroll = Gtk.ScrolledWindow(hexpand=True, propagate_natural_height=True)
    scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
    scroll.set_child(code)
    card.append(scroll)
    return card


def inline_markup(tokens):
    parts = []
    for token in tokens or []:
        kind = token.type
        escaped = html.escape(token.content, quote=True)
        if kind == 'text' or kind == 'html_inline':
            parts.append(escaped)
        elif kind == 'code_inline':
            parts.append(f'<tt>{escaped}</tt>')
        elif kind in {'softbreak', 'hardbreak'}:
            parts.append('\n')
        elif kind in {'strong_open', 'strong_close', 'em_open', 'em_close', 's_open', 's_close'}:
            parts.append({'strong_open':'<b>', 'strong_close':'</b>', 'em_open':'<i>',
                          'em_close':'</i>', 's_open':'<s>', 's_close':'</s>'}[kind])
        elif kind == 'link_open':
            href = token.attrGet('href') or ''
            # 本地模板中的链接不赋予任意 URI 协议的启动能力。
            if urlsplit(href).scheme.lower() in {'http', 'https', 'mailto'}:
                parts.append(f'<a href="{html.escape(href, quote=True)}">')
            else:
                parts.append('<span>')
        elif kind == 'link_close':
            # link_open 可能是普通 span，按生成的开启标签匹配。
            opening = next((p for p in reversed(parts) if p.startswith('<a ') or p == '<span>'), '<span>')
            parts.append('</a>' if opening.startswith('<a ') else '</span>')
        elif kind == 'image':
            parts.append(f'[图片：{escaped}]')
        else:
            parts.append(escaped)
    return ''.join(parts)


def markdown_view(text):
    content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    parser = MarkdownIt('commonmark', {'html': False}).enable('table')
    tokens = parser.parse(text)
    lists = []
    quote_depth = 0
    heading = 0
    item_start = False
    table = None
    row_index = -1
    column = 0
    table_header = False
    for token in tokens:
        kind = token.type
        if kind in {'bullet_list_open', 'ordered_list_open'}:
            lists.append(None if kind == 'bullet_list_open' else int(token.attrGet('start') or 1))
        elif kind in {'bullet_list_close', 'ordered_list_close'}:
            lists.pop()
        elif kind == 'list_item_open':
            item_start = True
        elif kind == 'heading_open':
            heading = int(token.tag[1:])
        elif kind == 'heading_close':
            heading = 0
        elif kind == 'blockquote_open':
            quote_depth += 1
        elif kind == 'blockquote_close':
            quote_depth -= 1
        elif kind in {'fence', 'code_block'}:
            block = code_block(token.content.rstrip('\n'), token.info.strip().split(' ')[0])
            block.set_margin_start(len(lists) * 16 + quote_depth * 16)
            content.append(block)
        elif kind == 'hr':
            content.append(Gtk.Separator())
        elif kind == 'table_open':
            table = Gtk.Grid(column_spacing=20, row_spacing=10, hexpand=True)
            row_index = -1
            content.append(table)
        elif kind == 'table_close':
            table = None
        elif kind == 'tr_open':
            row_index += 1
            column = 0
        elif kind == 'th_open':
            table_header = True
        elif kind == 'td_open':
            table_header = False
        elif kind == 'inline':
            markup = inline_markup(token.children)
            if lists and item_start:
                marker = '•' if lists[-1] is None else f'{lists[-1]}.'
                if lists[-1] is not None:
                    lists[-1] += 1
                markup = marker + '  ' + markup
                item_start = False
            widget = Gtk.Label(xalign=0, yalign=0, wrap=True, selectable=True,
                               wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=72)
            widget.set_markup(markup)
            if heading:
                widget.add_css_class('title-2' if heading <= 2 else 'heading')
                widget.set_margin_top(8)
            if quote_depth:
                widget.add_css_class('dim-label')
            widget.set_margin_start(max(0, len(lists) - 1) * 16 + quote_depth * 16)
            if table is not None:
                if table_header:
                    widget.add_css_class('heading')
                table.attach(widget, column, row_index, 1, 1)
                column += 1
            else:
                content.append(widget)
    return content

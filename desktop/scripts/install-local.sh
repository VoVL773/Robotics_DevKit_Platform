#!/usr/bin/env bash
# 使用系统已有的 GTK 运行库，无需前端构建工具。
set -euo pipefail
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)"
venv_dir="$repo_dir/rdk/.venv"
bin_dir="$HOME/.local/bin"
while (($#)); do
  case "$1" in
    --venv|--bin-dir)
      if (($# < 2)); then printf '%s 需要路径\n' "$1" >&2; exit 2; fi
      if [[ "$1" == --venv ]]; then venv_dir="$2"; else bin_dir="$2"; fi
      shift 2 ;;
    *) printf '未知选项：%s\n' "$1" >&2; exit 2 ;;
  esac
done
if ! /usr/bin/python3 -c "import markdown_it; import gi; gi.require_version('Gtk','4.0'); gi.require_version('Adw','1'); from gi.repository import Gtk, Adw"; then
  printf '缺少系统 GTK 运行库，Ubuntu 安装：sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-markdown-it\n' >&2
  exit 1
fi
"$venv_dir/bin/python" "$repo_dir/rdk/scripts/configure_desktop.py" --venv "$venv_dir" --bin-dir "$bin_dir"
if command -v update-desktop-database >/dev/null; then
  update-desktop-database "${XDG_DATA_HOME:-$HOME/.local/share}/applications"
fi
printf '在应用菜单搜索 Robotics DevKit，或运行 rdk-desktop。\n'

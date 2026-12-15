#!/usr/bin/env bash
# 首次启动无需预先创建 CLI 虚拟环境；在界面内点击一键配置。
set -euo pipefail
rdk_source_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
exec /usr/bin/python3 "$rdk_source_dir/desktop/setup_support.py" --launch "$@"

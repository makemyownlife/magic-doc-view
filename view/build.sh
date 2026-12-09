#!/usr/bin/env bash
# 构建 view 前端并把产物拷贝到 gateway/static/（gateway /static 路由 + /preview 模板的落点）。
# 用法：./build.sh          # 构建 + 拷贝
#       ./build.sh --dev    # 构建后顺带重启 gateway（等价于 cd view && ./build.sh && ../restart.sh）
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -d node_modules ]; then
  echo "==> 安装依赖（首次）"
  npm install
fi

echo "==> 构建"
npm run build

echo "==> 拷贝产物到 gateway/static/"
rm -rf ../gateway/static
mkdir -p ../gateway/static
cp -R dist/. ../gateway/static/
# gateway 的 /preview 读取的模板文件名固定为 preview.html（PREVIEW_TEMPLATE_PATH 默认值）
mv ../gateway/static/index.html ../gateway/static/preview.html

echo "==> 完成：$(ls ../gateway/static)"

if [ "${1:-}" = "--dev" ]; then
  echo "==> 重启 gateway"
  "$SCRIPT_DIR/../restart.sh"
fi

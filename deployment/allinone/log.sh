#!/bin/bash

# 查看 allinone 容器日志（Ctrl+C 退出跟踪，不影响容器运行）
#
# 用法:
#   ./log.sh            # 最近 100 行并跟踪
#   ./log.sh 500        # 最近 500 行并跟踪
#   ./log.sh -h         # 帮助

TAIL="${1:-100}"

case "$TAIL" in
    -h|--help|help)
        echo "用法: $0 [tail行数]  （默认 100 行）"
        exit 0
        ;;
esac

# 数字校验
if ! echo "$TAIL" | grep -qE '^[0-9]+$'; then
    echo "错误: 行数必须是数字，收到: $TAIL"
    exit 1
fi

if ! docker inspect doc-view-allinone > /dev/null 2>&1; then
    echo "容器 doc-view-allinone 不存在（服务可能还没启动过，先执行 ./start.sh）"
    exit 1
fi

echo "==> 跟踪 doc-view-allinone 日志（最近 $TAIL 行，Ctrl+C 退出）"
docker logs -f --tail "$TAIL" doc-view-allinone

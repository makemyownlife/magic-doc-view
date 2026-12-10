#!/usr/bin/env bash
# 停止 magic-doc-view 本地开发服务（gateway）
#
# 用法:
#   ./stop.sh              # 停止 gateway
#
# 停止策略：只杀本项目的 gateway 进程（target/debug/gateway）。
# 端口被其他进程占用时（如 allinone 容器的 Docker 端口转发）绝不按端口一律杀——
# 误杀 com.docker.backend 会把 Docker daemon 带崩。
# 对应 ./restart.sh stop，区别是本脚本不会启动任何服务、也不跟踪日志
# 结构参考 douyin-assistant/stop.sh
set -um

ROOT="$(cd "$(dirname "$0")" && pwd)"
GATEWAY_PORT=8094

log() { echo "[stop] $*"; }

usage() {
  echo "用法:"
  echo "  ./stop.sh                 # 停止 gateway"
}

# 判断进程是否为本脚本管理的本地 gateway（cargo run 的编译产物）
is_local_gateway() {
  ps -p "$1" -o command= 2>/dev/null | grep -q "target/debug/gateway"
}

stop_service() {
  local port="$GATEWAY_PORT" pids pid mine="" foreign=""
  pids="$(lsof -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null | sort -u)"
  for pid in $pids; do
    if is_local_gateway "$pid"; then
      mine="$mine $pid"
    else
      foreign="$foreign $pid"
    fi
  done
  if [ -n "$mine" ]; then
    log "停止 gateway (端口 $port, PID:$mine)"
    kill $mine 2>/dev/null
    sleep 1
    for pid in $mine; do
      kill -0 "$pid" 2>/dev/null && kill -9 "$pid" 2>/dev/null
    done
  elif [ -z "$foreign" ]; then
    log "gateway 未在运行 (端口 $port)"
  fi
  [ -n "$foreign" ] && log "⚠️ 端口 $port 另有其他进程占用 (PID:${foreign}，疑似 allinone 容器的端口转发)，不动它"
  # 兜底清理 gateway 二进制进程（cargo run 父进程会随子进程退出）
  pkill -f "target/debug/gateway" 2>/dev/null
  return 0
}

TARGET="${1:-all}"
case "$TARGET" in
  -h|--help|help)
    usage; exit 0 ;;
  all|gateway) ;;
  *)
    echo "未知目标: $TARGET"; usage; exit 1 ;;
esac

stop_service
log "已停止 ($TARGET)"

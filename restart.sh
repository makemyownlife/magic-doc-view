#!/usr/bin/env bash
# 一键重启 magic-doc-view 本地开发服务（gateway），并跟踪日志
#
# 用法:
#   ./restart.sh               # 重启 gateway，完成后跟踪日志
#   ./restart.sh gateway       # 同上（显式指定）
#   ./restart.sh log           # 不重启，直接跟踪日志
#   ./restart.sh stop          # 停止 gateway（不重启）
#
# Ctrl+C 退出日志跟踪，服务继续在后台运行
# 日志文件: .dev-logs/gateway.log
# 结构参考 douyin-assistant/restart.sh
set -um

# job control: 让每个后台服务独立进程组，Ctrl+C（SIGINT 发给前台进程组）不会误杀服务
ROOT="$(cd "$(dirname "$0")" && pwd)"
LOG_DIR="$ROOT/.dev-logs"
GATEWAY_DIR="$ROOT/gateway"
GATEWAY_PORT=8094
GATEWAY_HEALTH_PATH="/health"
WATCH_PIDS=()
mkdir -p "$LOG_DIR"

log() { echo "[restart] $*"; }

usage() {
  echo "用法:"
  echo "  ./restart.sh               # 重启 gateway 并跟踪日志"
  echo "  ./restart.sh gateway       # 同上（显式指定）"
  echo "  ./restart.sh log           # 只看日志，不重启"
  echo "  ./restart.sh stop          # 只停止，不重启"
}

# 判断进程是否为本脚本管理的本地 gateway（cargo run 的编译产物）
is_local_gateway() {
  ps -p "$1" -o command= 2>/dev/null | grep -q "target/debug/gateway"
}

# 停止本地 gateway：只杀本项目的 gateway 进程。
# 端口被其他进程占用时（如 allinone 容器的 Docker 端口转发，其宿主侧是
# com.docker.backend）绝不按端口一律杀——误杀它会把 Docker daemon 带崩。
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

# 启动前预检：端口若被非本地 gateway 的进程占用，启动必然 bind 失败，直接给出指引
ensure_port_startable() {
  local pids pid foreign=""
  pids="$(lsof -tiTCP:"$GATEWAY_PORT" -sTCP:LISTEN 2>/dev/null | sort -u)"
  for pid in $pids; do
    is_local_gateway "$pid" || foreign="$foreign $pid"
  done
  if [ -n "$foreign" ]; then
    log "❌ 端口 $GATEWAY_PORT 被其他进程占用 (PID:${foreign})，本地 gateway 无法启动"
    log "   多半是 allinone 容器在用 8094：docker stop doc-view-allinone 后重试，或直接走容器调试"
    exit 1
  fi
}

start_service() {
  log "启动 gateway (cargo run)..."
  ( cd "$GATEWAY_DIR" && nohup cargo run > "$LOG_DIR/gateway.log" 2>&1 & )
}

# 轮询端口直至 HTTP 可访问（供后台调用，结果行以 [restart] 前缀打印）
wait_http() {
  local name="$1" port="$2" timeout="$3" try=0 code
  while [ "$try" -lt "$timeout" ]; do
    code="$(curl -s -o /dev/null -w '%{http_code}' -m 2 "http://127.0.0.1:$port$GATEWAY_HEALTH_PATH" 2>/dev/null)"
    if [ -n "$code" ] && [ "$code" != "000" ]; then
      echo "[restart] ✅ $name 已就绪: http://localhost:$port$GATEWAY_HEALTH_PATH"
      return 0
    fi
    sleep 1
    try=$((try + 1))
  done
  echo "[restart] ❌ $name ${timeout}s 内未就绪，最近日志 ($LOG_DIR/$name.log):"
  tail -n 15 "$LOG_DIR/$name.log" 2>/dev/null
  return 1
}

# 跟踪日志；Ctrl+C 退出查看，服务继续后台运行
follow_logs() {
  touch "$LOG_DIR/gateway.log"
  log "跟踪日志 (Ctrl+C 退出查看，服务继续运行)..."
  ( tail -n 30 -f "$LOG_DIR/gateway.log" | sed 's/^/[gateway] /' ) &
  WATCH_PIDS+=($!)
  trap 'kill "${WATCH_PIDS[@]}" 2>/dev/null' EXIT
  wait
}

MODE="restart"
TARGET="gateway"
case "${1:-}" in
  ""|all|gateway)
    TARGET="gateway" ;;
  log|stop)
    MODE="$1"; TARGET="${2:-gateway}" ;;
  -h|--help|help)
    usage; exit 0 ;;
  *)
    echo "未知参数: $1"; usage; exit 1 ;;
esac

case "$MODE" in
  stop)
    stop_service
    ;;
  log)
    follow_logs
    ;;
  restart)
    stop_service
    ensure_port_startable
    start_service
    # 健康检查放后台跑，不阻塞日志跟踪（gateway 改动后需 cargo 编译，放宽超时）
    wait_http "gateway" "$GATEWAY_PORT" 90 &
    WATCH_PIDS+=($!)
    follow_logs
    ;;
esac

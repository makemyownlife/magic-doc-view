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

# 按端口停止服务：先 SIGTERM，1s 后仍存活则 SIGKILL
stop_by_port() {
  local name="$1" port="$2" pids
  pids="$(lsof -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null | sort -u)"
  if [ -n "$pids" ]; then
    log "停止 $name (端口 $port, PID: $(echo "$pids" | tr '\n' ' '))"
    kill $pids 2>/dev/null
    sleep 1
    pids="$(lsof -tiTCP:"$port" -sTCP:LISTEN 2>/dev/null | sort -u)"
    [ -n "$pids" ] && kill -9 $pids 2>/dev/null
  else
    log "$name 未在运行 (端口 $port)"
  fi
}

stop_service() {
  stop_by_port "gateway" "$GATEWAY_PORT"
  # 兜底清理 gateway 二进制进程（cargo run 父进程会随子进程退出）
  pkill -f "target/debug/doc-view-gateway" 2>/dev/null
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
    start_service
    # 健康检查放后台跑，不阻塞日志跟踪（gateway 改动后需 cargo 编译，放宽超时）
    wait_http "gateway" "$GATEWAY_PORT" 90 &
    WATCH_PIDS+=($!)
    follow_logs
    ;;
esac

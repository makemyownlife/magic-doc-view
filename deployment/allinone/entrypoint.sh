#!/bin/bash
# allinone 容器入口：探活 Redis → 启动 worker 与 gateway → 互为守护。
#
# 进程模型：
#   worker  —— 队列消费 + HTTP 直转（8095，仅容器内回环，不对外），cwd = /app/worker
#   gateway —— 对外 API（8094，唯一映射到宿主机的端口），cwd = /app/gateway
# 两个进程不互相调用，只通过 Redis 队列和共享产物目录 /data/preview 协作。
#
# 守护策略：任一子进程异常退出 → 转发 TERM 给另一个 → 容器整体退出（exit 1）
# → 由 compose 的 restart: unless-stopped 拉起，避免"半死不活"的服务状态。
# 收到外部 SIGTERM（docker stop / compose down）时转发给子进程后 exit 0。

set -um

GATEWAY_DIR="${GATEWAY_DIR:-/app/gateway}"
WORKER_DIR="${WORKER_DIR:-/app/worker}"
GATEWAY_BIN="${GATEWAY_BIN:-/app/bin/gateway}"
# 配置文件路径：compose 把现场配置挂载到这两个路径（镜像内也有默认副本）
GATEWAY_CONFIG="${GATEWAY_CONFIG_PATH:-/app/gateway/config.yaml}"
WORKER_CONFIG="${WORKER_CONFIG_PATH:-/app/worker/config.yaml}"
# Redis 等待上限（秒）：现场 Redis 比容器慢启动时留出余量
REDIS_WAIT_SECONDS="${REDIS_WAIT_SECONDS:-180}"
REDIS_RETRY_INTERVAL=3

GATEWAY_PID=""
WORKER_PID=""
SHUTTING_DOWN=0

log() {
    echo "[entrypoint] $*"
}

stop_children() {
    if [ -n "$WORKER_PID" ]; then
        kill -TERM "$WORKER_PID" 2>/dev/null || true
    fi
    if [ -n "$GATEWAY_PID" ]; then
        kill -TERM "$GATEWAY_PID" 2>/dev/null || true
    fi
}

on_signal() {
    SHUTTING_DOWN=1
    log "收到停止信号，转发给子进程"
    stop_children
}

trap on_signal TERM INT

# ---------------------------------------------------------------------------
# Redis 探活：从 worker 配置里读连接参数（单一事实来源），用容器内的 redis 库 ping。
# 退出码：0=通，1=连不上（可重试），2=配置读不了（配置本身有问题，不值得重试）
# ---------------------------------------------------------------------------
probe_redis() {
    WORKER_CONFIG="$WORKER_CONFIG" python - <<'PY'
import os
import sys

import yaml
import redis

path = os.environ["WORKER_CONFIG"]
try:
    with open(path, "r", encoding="utf-8") as f:
        raw = yaml.safe_load(f) or {}
except Exception as exc:
    print("读取 worker 配置失败 %s: %s" % (path, exc), file=sys.stderr)
    sys.exit(2)

r = raw.get("redis") or {}
host = r.get("host", "127.0.0.1")
port = int(r.get("port", 6379))
db = int(r.get("db", 10))
# 空密码表示无鉴权；redis-py 收到空串会当成"有密码"，必须转成 None
password = r.get("password") or None

try:
    client = redis.Redis(
        host=host,
        port=port,
        db=db,
        password=password,
        socket_connect_timeout=3,
        socket_timeout=3,
    )
    client.ping()
except Exception as exc:
    print("Redis 连接失败 %s:%s/%s: %s" % (host, port, db, exc), file=sys.stderr)
    sys.exit(1)

print("Redis 可用 %s:%s/%s" % (host, port, db))
PY
}

log "等待 Redis 就绪..."
waited=0
while : ; do
    # 收到外部停止信号（docker stop / compose down）时立即退出，
    # 否则 docker 会等满 stop_grace_period 再强杀，拖慢所有停容器操作
    if [ "$SHUTTING_DOWN" -eq 1 ]; then
        log "等待 Redis 期间收到停止信号，退出"
        exit 0
    fi
    probe_redis
    rc=$?
    if [ "$rc" -eq 0 ]; then
        break
    fi
    if [ "$rc" -eq 2 ]; then
        log "worker 配置不可读，终止启动（请检查挂载的 config/worker.yaml）"
        exit 1
    fi
    if [ "$waited" -ge "$REDIS_WAIT_SECONDS" ]; then
        log "等待 Redis 超时（${REDIS_WAIT_SECONDS}s），终止启动"
        exit 1
    fi
    log "Redis 未就绪，${REDIS_RETRY_INTERVAL} 秒后重试..."
    sleep "$REDIS_RETRY_INTERVAL"
    waited=$((waited + REDIS_RETRY_INTERVAL))
done

# ---------------------------------------------------------------------------
# 启动两个进程。cwd 决定各自的相对路径解析（config.yaml / logs / static / tmp）
# ---------------------------------------------------------------------------
log "启动 worker（cwd=${WORKER_DIR}）..."
(
    cd "$WORKER_DIR" || exit 1
    CONFIG_PATH="$WORKER_CONFIG" exec python main.py
) &
WORKER_PID=$!

log "启动 gateway（cwd=${GATEWAY_DIR}）..."
(
    cd "$GATEWAY_DIR" || exit 1
    CONFIG_PATH="$GATEWAY_CONFIG" exec "$GATEWAY_BIN"
) &
GATEWAY_PID=$!

log "worker pid=${WORKER_PID}，gateway pid=${GATEWAY_PID}"

# 轮询两个子进程：bash 会自动回收已退出的后台作业，因此 kill -0 可判定存活
while : ; do
    if ! kill -0 "$WORKER_PID" 2>/dev/null; then
        log "worker 进程已退出"
        break
    fi
    if ! kill -0 "$GATEWAY_PID" 2>/dev/null; then
        log "gateway 进程已退出"
        break
    fi
    sleep 2
done

stop_children
# 收尾：等两个子进程真正退出（worker 在途 LibreOffice 任务最长 300s）
wait "$WORKER_PID" 2>/dev/null || true
wait "$GATEWAY_PID" 2>/dev/null || true

if [ "$SHUTTING_DOWN" -eq 1 ]; then
    log "已停止"
    exit 0
fi

log "子进程异常退出，容器退出交由 restart 策略重启"
exit 1

# 构建上下文：gateway/ 模块目录
# 入口：deployment/gateway/build.sh（docker build -f deployment/gateway/Dockerfile gateway/）
FROM docker.m.daocloud.io/rust:1.93-slim AS builder

WORKDIR /app

# 安装 OpenSSL 和 pkg-config 依赖
RUN apt-get update && apt-get install -y \
    libssl-dev \
    pkg-config \
    && rm -rf /var/lib/apt/lists/*

# 预拷贝清单文件以充分利用 Docker 缓存
COPY Cargo.toml Cargo.lock* ./
COPY src ./src

# 使用 sparse 协议加速依赖下载
ENV CARGO_REGISTRIES_CRATES_IO_PROTOCOL=sparse

RUN cargo build --release

FROM docker.m.daocloud.io/debian:stable-slim

WORKDIR /app

# 安装运行时依赖和 curl（用于健康检查）
RUN apt-get update && apt-get install -y \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY --from=builder /app/target/release/gateway /usr/local/bin/gateway

# 配置文件（默认配置，可被挂载覆盖）
COPY config.yaml /app/config.yaml

# 日志目录
RUN mkdir -p /app/logs

EXPOSE 8094

ENV RUST_LOG=info

CMD ["gateway"]

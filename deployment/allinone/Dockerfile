# allinone 单容器镜像：gateway（Rust）+ worker（Python + LibreOffice）打进同一个镜像。
#
# 设计目标：企业现场一次部署，只需一个容器 + 一个外部 Redis。
# 两个进程通过 Redis 队列和共享产物目录 /data/preview 协作，彼此不发起 HTTP 调用。
#
# 构建上下文是仓库根（需要 gateway/、worker/、view/ 三个源码目录）：
#   docker build -f deployment/allinone/Dockerfile .
# 或用同目录的 build.sh（会自动定位仓库根并处理镜像 tag）。

# ============ 阶段 1：编译 gateway ============
# 1.93 与本地开发工具链对齐（Cargo.toml 注明 sea-orm 2.0.0-rc.35 在 1.93.x 上验证通过，
# 2.0.x 正式版要求 ≥1.94，升级 sea-orm 时需同步上调此镜像版本）
FROM docker.m.daocloud.io/rust:1.93-slim AS gateway-builder

WORKDIR /build

# apt 换清华镜像 + 装编译期依赖（与 runtime 阶段的 apt 源保持一致）
# Acquire::Retries：镜像站限流断连时自动重试（默认 0，单个包下载失败整个 RUN 就失败）
RUN echo 'Acquire::Retries "5";' > /etc/apt/apt.conf.d/80-retries &&\
    sed -i 's@deb.debian.org@mirrors.tuna.tsinghua.edu.cn@g' /etc/apt/sources.list.d/debian.sources &&\
    apt-get update &&\
    apt-get install -y --no-install-recommends \
        libssl-dev \
        pkg-config &&\
    rm -rf /var/lib/apt/lists/*

# cargo 源换 rsproxy 镜像（crates.io 国内直连常超时），仅作用于构建阶段
COPY deployment/allinone/cargo-config.toml ./.cargo/config.toml

# 预拷贝清单文件以充分利用 Docker 缓存
COPY gateway/Cargo.toml gateway/Cargo.lock* ./

# 使用 sparse 协议加速依赖下载
ENV CARGO_REGISTRIES_CRATES_IO_PROTOCOL=sparse

# 依赖预编译层：先用假入口把全部依赖编译进 target/。这层只在 Cargo.toml/Cargo.lock
# 变化时失效——日常改 gateway/src 代码不会触发依赖的重新下载与编译（否则每改一行
# 代码都要重新下载全部 crates + 重编 sea-orm/axum 等，约 5 分钟）。
# 假入口需同时覆盖 lib 与 bin 两个 target（与真实结构一致）
RUN mkdir -p src &&\
    echo "" > src/lib.rs &&\
    echo "fn main() {}" > src/main.rs &&\
    cargo build --release

# 真实源码：依赖产物已缓存，这里只重编译 gateway 自身的 lib + bin（秒级）。
# touch 不能省：BuildKit COPY 保留上下文文件的旧 mtime，而依赖层里假入口文件的
# mtime 是构建时刻（更新），cargo 的增量判定会误判"源码未变"而跳过重编，
# 导致镜像里留下假入口编译出的空二进制（gateway 启动即退、无任何输出）
COPY gateway/src ./src
RUN find src -type f -exec touch {} + && cargo build --release

# ============ 阶段 2：构建 view 前端 ============
# 产物（首页 index.html + 预览页模板 preview.html + assets/）烤入 /app/gateway/static/，
# / 首页、/static 路由与 /preview 模板开箱可用。
# npm 源换 npmmirror（国内直连 npm 官方源常超时）
FROM docker.m.daocloud.io/node:20-slim AS view-builder

WORKDIR /build

COPY view/package.json view/package-lock.json ./
RUN npm ci --registry=https://registry.npmmirror.com

COPY view/ ./
RUN npm run build

# ============ 阶段 3：运行时（Python + LibreOffice + gateway 二进制）============
FROM docker.m.daocloud.io/python:3.11-slim

WORKDIR /app

# 转码依赖层：沿用 worker/Dockerfile 的做法，把 LibreOffice、中文字体、中文 locale
# 一次性烤进镜像，运行时零安装。
# - libreoffice-nogui：无 GUI 栈的服务器变体，writer/calc/impress
#   覆盖 doc/docx/xls/xlsx/ppt/pptx → PDF
# - 中文字体：noto（思源黑/宋）+ wqy（文泉驿）+ arphic（明体/楷体）+ liberation
#   （Arial/Times New Roman 度量兼容替身），覆盖文档常见字体，避免乱码方块
# - locales + zh_CN.UTF-8：转换时日期/数字格式按中文习惯本地化
# - tzdata + Asia/Shanghai：日志与状态时间戳对齐北京时间（compose 里 TZ 同值）
# - ca-certificates：gateway 侧 HTTPS 证书链（SSRF 校验的 DNS 解析也依赖系统解析器）
# apt 源换清华镜像加速国内构建（与下方 pip 的清华源一致）
# Acquire::Retries：LibreOffice 上百个包并发下载时容易被镜像站限流断连，
# 自动重试 5 次；仍失败可临时把源换成 mirrors.aliyun.com（替换规则同款）
RUN echo 'Acquire::Retries "5";' > /etc/apt/apt.conf.d/80-retries &&\
    sed -i 's@deb.debian.org@mirrors.tuna.tsinghua.edu.cn@g' /etc/apt/sources.list.d/debian.sources &&\
    apt-get update &&\
    export DEBIAN_FRONTEND=noninteractive &&\
    apt-get install -y --no-install-recommends \
        tzdata \
        locales \
        fontconfig \
        libreoffice-nogui \
        fonts-liberation \
        fonts-noto-cjk \
        fonts-wqy-microhei \
        fonts-wqy-zenhei \
        fonts-arphic-uming \
        fonts-arphic-ukai \
        ca-certificates &&\
    ln -sf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime &&\
    echo 'Asia/Shanghai' > /etc/timezone &&\
    localedef -i zh_CN -c -f UTF-8 -A /usr/share/locale/locale.alias zh_CN.UTF-8 &&\
    fc-cache -fv &&\
    apt-get autoremove -y &&\
    apt-get clean &&\
    rm -rf /var/lib/apt/lists/*

ENV TZ=Asia/Shanghai LANG=zh_CN.UTF-8 LC_ALL=zh_CN.UTF-8

# 自带字体投放点（做法同 worker/Dockerfile）：
# 把 apt 装不到的字体文件（TTF/TTC/OTF，如宋体/黑体/微软雅黑等）放进 worker/fonts/，
# 重新构建即可生效；目录为空时此层无影响。
COPY worker/fonts/ /usr/share/fonts/chinese/
RUN fc-cache -fv

# 先拷贝依赖清单，充分利用 Docker 缓存
COPY worker/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

# worker 源码：/app/worker 同时是 worker 进程的 cwd
# （worker 的 config.yaml 与 logs/ 都按 cwd 相对路径解析）
COPY worker/ /app/worker/

# gateway 目录整体拷贝：/app/gateway 同时是 gateway 进程的 cwd。
# 构建产物 target/ 与运行产物 logs/ data/ 已被 .dockerignore 排除；
# 目录里的开发用 config.yaml 会被下方 COPY 的现场默认配置覆盖
COPY gateway/ /app/gateway/

# view 前端构建产物 → /app/gateway/static/（/static 路由 + / 首页 + /preview 页模板）；
# 产物自带 index.html（首页）与 preview.html（预览页模板），无需改名
COPY --from=view-builder /build/dist/ /app/gateway/static/

# gateway 二进制
COPY --from=gateway-builder /build/target/release/gateway /app/bin/gateway

# 默认配置（覆盖 gateway/ 目录里的开发配置；compose 会把现场配置目录挂载到 /config 再覆盖）
COPY deployment/allinone/config/gateway.yaml /app/gateway/config.yaml
COPY deployment/allinone/config/worker.yaml /app/worker/config.yaml

# 容器入口：探活 Redis → 起两个进程 → 互为守护
COPY deployment/allinone/entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

# healthcheck 探活脚本（compose healthcheck 调用，探 8094 /health 与 8095 /api/v1/health）
COPY deployment/allinone/healthcheck.py /app/healthcheck.py

# 目录约定（与 compose 的挂载点一一对应）：
#   /app/gateway  —— gateway 的 cwd：config.yaml / static（预览页模板）/ logs / data（SQLite）
#   /app/worker   —— worker 的 cwd：config.yaml / logs / tmp（中间产物）
#   /data/preview —— 共享产物目录：worker 写 {url_sha256 或 task_id}.pdf，gateway 读同一个文件
RUN mkdir -p /app/gateway/static /app/gateway/logs /app/gateway/data \
             /app/worker/logs /app/worker/tmp \
             /data/preview

# 只开放 gateway 8094；worker 8095 仅容器内回环（config/worker.yaml http.host=127.0.0.1），不对外
EXPOSE 8094

CMD ["/app/entrypoint.sh"]

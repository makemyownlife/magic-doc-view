# 构建上下文：worker/ 模块目录
# 入口：deployment/worker/build.sh（docker build -f deployment/worker/Dockerfile worker/）
FROM docker.m.daocloud.io/python:3.11-slim

WORKDIR /app

# 转码依赖层：参考 kkFileView 的 kkfileview-base 镜像做法，把 LibreOffice、中文字体、
# 中文 locale 一次性烤进镜像，运行时零安装
# - libreoffice-nogui：无 GUI 栈的服务器变体（kkFileView 同款），writer/calc/impress
#   覆盖 doc/docx/xls/xlsx/ppt/pptx → PDF，比全家桶 libreoffice 少装 X11/GTK 依赖
# - 中文字体：noto（思源黑/宋）+ wqy（文泉驿）+ arphic（明体/楷体）+ liberation
#   （Arial/Times New Roman 度量兼容替身），覆盖文档常见字体，避免乱码方块
#   （kkFileView 另装的 ttf-mscorefonts-installer 需从 SourceForge 下载，国内构建
#   不可靠，故用 liberation 替代，LibreOffice 会自动做度量兼容替换）
# - locales + zh_CN.UTF-8：转换时日期/数字格式按中文习惯本地化
# - tzdata + Asia/Shanghai：日志与状态时间戳对齐北京时间（compose 里 TZ 同值）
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
        fonts-arphic-ukai &&\
    ln -sf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime &&\
    echo 'Asia/Shanghai' > /etc/timezone &&\
    localedef -i zh_CN -c -f UTF-8 -A /usr/share/locale/locale.alias zh_CN.UTF-8 &&\
    fc-cache -fv &&\
    apt-get autoremove -y &&\
    apt-get clean &&\
    rm -rf /var/lib/apt/lists/*

ENV TZ=Asia/Shanghai LANG=zh_CN.UTF-8 LC_ALL=zh_CN.UTF-8

# 自带字体投放点（做法同 kkFileView 的 docker/kkfileview-base/fonts）：
# 把 apt 装不到的字体文件（TTF/TTC/OTF，如宋体/黑体/微软雅黑等）放进 worker/fonts/，
# 重新构建即可生效；目录为空时此层无影响。单独成层，加字体不会使上方 apt 层失效
COPY fonts/ /usr/share/fonts/chinese/
RUN fc-cache -fv

# 先拷贝依赖清单，充分利用 Docker 缓存
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

COPY . .

# 默认配置（可被挂载覆盖）
COPY config.yaml /app/config.yaml

RUN mkdir -p /app/logs /app/tmp

CMD ["python", "main.py"]

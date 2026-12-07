FROM docker.m.daocloud.io/python:3.11-slim

WORKDIR /app

# LibreOffice：Office 文档转码依赖（apt 源自带，版本随 Debian 稳定版）
RUN apt-get update && apt-get install -y \
    libreoffice \
    fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

# 先拷贝依赖清单，充分利用 Docker 缓存
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple

COPY . .

# 默认配置（可被挂载覆盖）
COPY config.yaml /app/config.yaml

RUN mkdir -p /app/logs /app/tmp

CMD ["python", "main.py"]

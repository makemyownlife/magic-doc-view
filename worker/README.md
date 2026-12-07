# doc-view-worker

文档预览服务的转码 worker（Python），从 Redis 队列消费转码任务，调用 LibreOffice 等工具把
Office/PDF 文档转为可预览的格式，结果回写存储与数据库。

> 骨架阶段：只搭好配置加载、Redis 队列消费循环和任务处理 TODO，转码逻辑待补充。

## 目录结构

```
worker/
├── main.py            # 入口：加载配置 → 连 Redis → 启动消费循环
├── config.py          # config.yaml 配置加载（dataclass）
├── consumer.py        # 队列消费循环骨架（BLPOP + 并发信号量）
├── tasks.py           # 任务处理骨架（TODO: LibreOffice 转码 / 结果回写）
├── config.yaml        # 本地配置
├── requirements.txt
└── app/               # 预留包目录
```

## 开发

```bash
pip install -r requirements.txt
python main.py                # 默认读取当前目录 config.yaml，可用 CONFIG_PATH 覆盖
```

## 转码依赖

LibreOffice 安装脚本见 `../deployment/bin/install.sh`（RedHat/Ubuntu 双栈）。

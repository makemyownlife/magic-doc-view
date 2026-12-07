# magic-doc-view

文档预览服务：接收文档上传 → 转码 worker 转为可预览格式 → 签发预览地址。

## 模块结构

| 模块 | 语言 | 说明 |
|------|------|------|
| [gateway/](gateway/) | Rust (Axum + Sea-ORM) | 网关接收层与预览展示，端口 8094 |
| [worker/](worker/) | Python | 转码 worker，消费 Redis 队列调用 LibreOffice 转码 |
| [deployment/](deployment/) | Docker | 部署编排：mysql / redis / gateway / worker |

任务流转：gateway 把转码任务 RPUSH 到 Redis 队列 `docview:transcode:queue`，worker BLPOP 消费并转码，失败任务落入 `docview:transcode:dead`。

## 本地开发

```bash
# gateway
cd gateway && cargo run          # 默认读当前目录 config.yaml

# worker
cd worker && pip install -r requirements.txt && python main.py
```

## 部署

见 [deployment/README.md](deployment/README.md)。

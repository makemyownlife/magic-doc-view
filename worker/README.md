# doc-view-worker

文档预览服务的转码 worker（Python），从 Redis 队列消费转码任务，调用 LibreOffice 等工具把
Office/PDF 文档转为可预览的格式，结果回写存储与 Redis 状态。

## 目录结构

```
worker/
├── main.py            # 入口：加载配置 → 连 Redis → 启动消费循环
├── config.py          # config.yaml 配置加载（dataclass，含 transcode 业务段）
├── consumer.py        # 队列消费循环（BLPOP + 并发信号量）+ process_task 主流程
├── downloader.py      # 源文件下载（httpx 流式，限时限量）
├── filetype.py        # 魔数检测（纯函数，与扩展名交叉校验防伪装文件）
├── transcoder.py      # 转码路由 + soffice 调用（每任务独立 profile，超时整组杀进程）
├── status.py          # 任务状态回写 Redis（SETEX，TTL 7 天）
├── test_worker_units.py  # 单元测试（python test_worker_units.py）
├── config.yaml        # 本地配置
├── requirements.txt
└── app/               # 预留包目录
```

## 转码链路

| 扩展名 | 处理方式 |
|--------|----------|
| pdf | 直通（魔数校验后复制为 `{task_id}.pdf`） |
| doc/docx/xls/xlsx/ppt/pptx | `soffice --headless --convert-to pdf` |
| 其他 | 失败（error_code=1000700002 文档格式不支持） |

关键细节（对齐 kkFileView 经验，见 docs/00 分析）：

- 产物统一按 task_id 命名：`{output_dir}/{task_id}.pdf`
- 每任务独立 `-env:UserInstallation` profile，避免并发 soffice 锁冲突
- 转码超时 300s，超时 killpg 整组杀掉防僵尸 soffice 进程
- 下载限时（60s）限量（50MB），下载后魔数与扩展名交叉校验

## 队列契约

- 消费 `docview:transcode:queue`（gateway RPUSH），失败任务落 `docview:transcode:dead`（**不自动重试**，人工 RPUSH 原 body 可重放，payload 幂等）
- 入队 payload（gateway/doc_task_service.rs 为唯一事实源）：
  ```json
  {"task_id": "...", "source_url": "...", "file_name": "...", "file_ext": "docx", "created_at": "..."}
  ```
- 状态回写 key `docview:task:{task_id}`（gateway 查询接口读取并惰性回写 DB），JSON 契约（gateway WorkerStatus 结构对齐）：
  ```json
  {"task_id": "...", "status": "transcoding|success|failed", "preview_path": "...", "error_code": 0, "error_msg": "", "finished_at": "..."}
  ```
  error_code 对齐 gateway 错误码：1000700002 格式不支持 / 1000700003 转码失败

## 开发

```bash
pip install -r requirements.txt
python main.py                # 默认读取当前目录 config.yaml，可用 CONFIG_PATH 覆盖
python test_worker_units.py   # 单元测试
```

本地联调：`config.yaml` 的 `transcode.output_dir` 需与 gateway 侧读到同一目录（gateway 默认配 `../worker/data/preview`）。

## 转码依赖

LibreOffice 安装脚本见 `../deployment/bin/install.sh`（RedHat/Ubuntu 双栈）；部署镜像 Dockerfile 已内置 `libreoffice` + `fonts-noto-cjk`。本地 macOS 无 soffice 时仅能验 PDF 直通链路。

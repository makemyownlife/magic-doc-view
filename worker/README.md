# doc-view-worker

文档预览服务的转码 worker（Python），从 Redis 队列消费转码任务，调用 LibreOffice 等工具把
Office/PDF 文档转为可预览的格式，结果回写存储与 Redis 状态。

## 设计

Worker 参考 `magic-translate-server` 的组件化结构，但针对转码任务做了以下修正：

- `WorkerApplication` 统一管理 Redis、LibreOffice 和消费者的启动/关闭顺序；
- `component/` 只放基础设施适配器，`domain/` 负责消息边界，`service/` 负责编排；
- `converter/` 使用工厂选择 PDF 直通或 LibreOffice，业务层不再拼命令；
- 每个消费线程只有空闲时才 `BLPOP`，不再维护无界 Future 列表或大量预取任务；
- 收到 SIGTERM 后停止领取新任务，等待在途任务结束，再关闭 Office 和 Redis；
- 队列消息先转为 `TranscodeTask`，严格校验 task_id 和扩展名，防止路径穿越；
- PDF 和 Office 产物先写临时文件，再原子替换最终文件。

依赖方向保持单向：

```text
python main.py
  -> application.py                   组件装配与生命周期
      -> job/                          Redis 消费线程
          -> service/                  单任务业务编排
              -> domain/               任务模型和业务规则
              -> converter/            转换策略
              -> component/       下载、状态、Office、Redis
      -> api/                          HTTP 直转接口（FastAPI，后台线程）
          -> service/direct_convert_service
              -> converter/            复用同一套转换策略
```

## 目录结构

```
worker/
├── main.py                 # python main.py 入口
├── application.py          # 组件装配与生命周期
├── config.py               # 类型化 YAML 配置（所有键必填、无代码默认值，缺失启动报错）
├── domain/                 # TranscodeTask、文件类型规则、表格行列标注规则、异常
├── converter/              # BaseConverter、工厂、PDF/LibreOffice 实现
├── service/                # 下载→校验→转换→状态回写的任务编排；HTTP 直转编排
├── job/                    # Redis 队列消费者
├── api/                    # FastAPI 应用、路由、响应模型（HTTP 直转接口 + Swagger）
├── component/              # Redis、HTTP、状态存储、LibreOffice、日志
├── tests/                  # unittest 单元测试
├── config.yaml             # 本地配置
└── requirements.txt
```

## 命名约定

`component/` 下的模块文件统一以 `_component.py` 结尾（`download` / `logging` / `office` / `redis` / `status`）。模块内的类再按角色定后缀，判定标准是「`WorkerApplication` 要不要管理它的生命周期」：

- `*Component`：由 `WorkerApplication` 装配并管理 `start()`/`stop()` 的基础设施组件，同时提供对应的能力入口（`RedisComponent` 提供连接，`OfficeComponent` 提供 Office 转换）。接口和实现一起带后缀，如 `OfficeComponent` / `LibreOfficeComponent`。
- `*Store`：数据访问端口，无生命周期，依赖注入的 client（`TaskStatusStore` / `RedisTaskStatusStore`）。
- 无状态能力直接用模块函数（`logging_component.setup_logging()`、`download_component.download()`）。

## 转码链路

| 扩展名 | 处理方式 |
|--------|----------|
| pdf | 直通（魔数校验后复制为产物文件名） |
| ofd | 直通（zip 魔数校验后原样落盘 `.ofd`；前端 cnofd 阅读器渲染，参考 kkFileView。仅队列链路：HTTP 直转不支持 ofd） |
| xls/xlsx/et | `soffice --headless --convert-to html`（HTML 保合并/颜色/边框/列宽；转 PDF 受打印分页影响版式易乱）。产物注入 WPS/Excel 式行列标头（第二趟 `--convert-to fods` 取结构对齐真实坐标，见下文「行列标头」）。队列链路图片 sidecar 移入 `output_dir/assets/{url_sha256}/` 并把 src 重写为 `/api/doc/asset/{sha}/imgN.png` 外链（gateway 静态下发，sha 即能力令牌不走验签）；HTTP 直转内联为 data URI 保持单文件自包含 |
| doc/docx/ppt/pptx/wps/dps | `soffice --headless --convert-to pdf`（wps/dps 为金山 WPS 文字/演示，et 为 WPS 表格） |
| 其他 | 失败（error_code=1000700002 文档格式不支持） |

关键细节（结合 kkFileView 经验）：

- 行列标头（xls/xlsx/et）：HTML 产物注入 A/B/C 列标与真实行号（WPS/Excel 风格网格，
  列标行/行号列冻结、列宽严格按 Excel、网格贴左上角对齐）。做法：同一任务内再跑一趟
  `soffice --convert-to fods`（flat ODS，xls/xlsx/et 同路径），`domain/sheet_grid.py`
  解析隐藏行列与内容坐标，与 HTML 的 `<table>` 按内容对齐后内嵌 JSON，页内 JS 建表头。
  两趟 soffice **共用 `task_timeout_secs` 一份预算**（第二趟只拿剩余，预算不足即跳过）；
  元数据任何失败只退化为顺序编号，不影响交付。详细算法见
  [docs/04-Excel-HTML预览-实现方案.md](../docs/04-Excel-HTML预览-实现方案.md)
- 产物命名：payload 带 `url_sha256` 时按 hash 命名（`{output_dir}/{url_sha256}.{pdf|html}`，gateway 据此跨任务复用产物；扩展名按源类型分派，xls/xlsx → `.html`）；旧 gateway 的 payload 不带时按 `{task_id}.{pdf|html}`
- 暂存文件与 LibreOffice 中间产物始终按 task_id 命名（`.{task_id}.{pdf|html}.tmp`），同 URL 任务并发时互不干扰
- Worker 启动时执行 `soffice --headless --version`，不可用则快速失败
- `office.pool_size` 控制 Office 转换槽位，PDF 直通不占槽位
- 每任务独立进程和绝对 `UserInstallation=file:///...` profile
- 转码超时先 SIGTERM，宽限期后再 SIGKILL 整个进程组
- 同时保留 stdout/stderr 尾部，便于定位 LibreOffice 转换失败
- 输出先写暂存文件，校验后原子替换
- 下载限时（60s）限量（50MB），下载后魔数与扩展名交叉校验

当前 `LibreOfficeComponent` 采用任务级独立进程，不是 kkFileView/JODConverter 的
常驻 UNO 进程池。这种方式冷启动稍慢，但任务隔离和超时恢复更简单。组件接口已
从业务层解耦；后续压测确认冷启动成为瓶颈后，可以增加 `unoserver` 常驻池实现，
无需改动 `TranscodeTaskService` 或消费者。

完整选型依据见 [../docs/03-worker-架构决策.md](../docs/03-worker-架构决策.md)。

## 生命周期

```text
启动：日志 -> Redis 自检 -> LibreOffice 自检 -> 消费线程
关闭：停止领取新任务 -> 等待在途任务 -> 停 Office -> 断 Redis
```

部署配置设置 `stop_grace_period: 330s`，覆盖默认 300 秒 Office 任务超时。

## HTTP 直转接口

与队列链路并行的同步直转：上传文档 → 立即转 PDF → 以文件流返回下载。不经 Redis、不回写状态，适合调试与轻量集成；批量/异步场景仍走队列。

- 启动：随 worker 一起拉起（`http.enabled` 可关），后台线程跑 uvicorn，**与队列消费者共用 Office 转换槽位**
- Swagger UI：`http://<host>:8095/docs`，OpenAPI JSON：`/openapi.json`
- 端口：默认 `8095`（compose 已映射到宿主机），上传上限 `http.upload_max_mb`（默认 50MB）

| 接口 | 说明 |
|------|------|
| `POST /api/v1/convert` | multipart 字段 `file`；支持 pdf（直通）/ doc / docx / xls / xlsx / ppt / pptx / wps / et / dps。成功返回 `application/pdf` + `Content-Disposition: attachment`，文件名 `{原名}.pdf` |
| `GET /api/v1/health` | 健康检查 |

响应契约与 gateway 的 `CommonResult<T>` 对齐：成功返回 PDF 文件流；**失败返回 `{"code": ..., "msg": ...}`**（FastAPI 自身的 404/422 也统一包成此格式）。错误码对齐 [gateway/src/domain/result_enum.rs](../gateway/src/domain/result_enum.rs)：

| HTTP | code | 场景 |
|------|------|------|
| 400 | 400 | 未提供文件 / 请求校验失败 |
| 400 | 1000700002 | 扩展名不受支持 / 魔数与扩展名不符（伪装文件） |
| 413 | 413 | 超过 `upload_max_mb` |
| 500 | 1000700003 | LibreOffice 转换失败 |
| 503 | 503 | 直转服务未就绪 |

产物在 HTTP 响应发完后自动删除，不占用 `transcode.output_dir`（直转中间文件走 `work_dir/http/`）。

```bash
curl -F "file=@合同.docx" http://127.0.0.1:8095/api/v1/convert -o 合同.pdf
```

## 队列契约

- 消费 `docview:transcode:queue`（gateway RPUSH），失败任务落 `docview:transcode:dead`（**不自动重试**，人工 RPUSH 原 body 可重放）
- 入队 payload（gateway/doc_task_service.rs 为唯一事实源）：
  ```json
  {"task_id": "...", "source_url": "...", "file_name": "...", "file_ext": "docx", "url_sha256": "...", "created_at": "..."}
  ```
  `url_sha256` 为源文件 URL 的 SHA-256（64 位小写 hex），决定产物文件名；可为空（旧 gateway），为空时产物按 task_id 命名
- 状态回写 key `docview:task:{task_id}`（gateway 查询接口读取并惰性回写 DB），JSON 契约（gateway WorkerStatus 结构对齐）：
  ```json
  {"task_id": "...", "status": "transcoding|success|failed", "preview_path": "...", "error_code": 0, "error_msg": "", "finished_at": "..."}
  ```
  error_code 对齐 gateway 错误码：1000700002 格式不支持 / 1000700003 转码失败

## 开发

```bash
pip install -r requirements.txt
python main.py                         # 启动 Worker
python -m unittest discover -s tests -v          # 单元测试
```

本地联调：`config.yaml` 的 `transcode.output_dir` 需与 gateway 侧读到同一目录（gateway 默认配 `../worker/data/preview`）。

本地没有 LibreOffice 时，可将 `office.validate_on_start` 设为 `false` 验证 PDF
直通链路；Office 任务仍会在实际执行时失败。生产必须保持为 `true`。

## 已知可靠性边界

当前为兼容 Gateway 的既有协议仍使用 Redis List + `BLPOP`。Worker 在弹出消息后
若被 `SIGKILL` 或主机断电，消息可能丢失。下一阶段应把 Gateway 和 Worker 一起迁移
到 Redis Streams consumer group，使用 `XACK/XAUTOCLAIM` 恢复未确认任务；这属于
跨 Gateway/Worker 的协议升级，不在本次包结构重构中单边修改。

## 转码依赖

部署镜像 Dockerfile 参考 kkFileView 的 base 镜像做法，内置 `libreoffice-nogui`（无 GUI 栈服务器变体）+ 中文字体（noto/wqy/arphic/liberation）+ `zh_CN.UTF-8` locale。本地 macOS 无 soffice 时仅能验 PDF 直通链路。

镜像不保留自带字体投放目录：字体统一由 Dockerfile 的 apt 层安装并刷新 fontconfig 缓存，运行时无需额外字体文件。

与 kkFileView v4.4.0（`references/kkFileView`）的对照：

| | kkFileView v4.4.0 | 本项目 worker |
|---|---|---|
| 基础镜像 | `ubuntu:24.04` | `python:3.11-slim`（Debian 13） |
| 安装方式 | `apt install libreoffice-nogui`，不锁版本 | 同样 apt 安装，不锁版本 |
| LibreOffice | 7.5.3（随发行版，v4.3.0 changelog 记录） | 26.8.x（随 Debian 13，容器内 `soffice --version` 实测） |
| 驱动方式 | jodconverter-local 4.4.6（进程内 soffice.bin） | `soffice --headless --convert-to pdf` 命令行 |

两边装法相同，版本差异来自基础镜像的发行版不同；均不锁定版本，跟随发行版包升级。

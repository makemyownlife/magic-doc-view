# magic-doc-view（魔法预览）

文档预览服务：接收文档上传 → 转码 worker 转为可预览格式 → 签发预览地址。

## 快速开始

```bash
# 1. 构建镜像
cd deployment/allinone
./build.sh

# 2. 启动服务
./restart.sh
```

3. 浏览器打开 <http://localhost:8094/>，看到产品首页：

![首页](docs/images/quickstart-home.png)

4. 点右上角「在线演示」（或 hero 区「开始体验」按钮），粘贴任意文档地址（docx / xlsx / pptx / pdf / ofd，需公网可达），点「预览」即可新窗口看到转码渲染效果：

![在线演示](docs/images/quickstart-demo.png)

## 模块结构

| 模块 | 语言 | 说明 |
|------|------|------|
| [gateway/](gateway/) | Rust (Axum + Sea-ORM) | 网关接收层与预览展示，端口 8094 |
| [worker/](worker/) | Python | 转码 worker，消费 Redis 队列调用 LibreOffice 转码 |
| [view/](view/) | Vue 3 + Vite | 前端（预览页），构建产物拷入 gateway/static/ |
| [deployment/](deployment/) | Docker | 部署编排：mysql / redis / gateway / worker |

任务流转：gateway 把转码任务 RPUSH 到 Redis 队列 `docview:transcode:queue`，worker BLPOP 消费并转码，失败任务落入 `docview:transcode:dead`。

## API 速查

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/` | 首页（产品门面 + Demo 入口）；`?url=<文件地址>` 收敛跳转到一站式预览页 |
| GET | `/static/preview.html?url=<文件地址>` | 一站式预览页：页面内 AJAX 建任务→轮询，loading 后原地渲染 PDF，地址栏不变（最简嵌入方式） |
| POST | `/api/doc/tasks` | 创建转码任务：`{"file_url": "https://.../a.docx"}`（需签名头，见下文验收示例；SSRF 校验 + 扩展名白名单）。同一 URL 按 SHA-256 复用已转好的产物：命中时返回原 task_id，已完成则直接带 `preview_url`；`force: true` 跳过复用强制重转 |
| GET | `/api/doc/tasks/{task_id}` | 查询状态；`status=success` 时返回带签名+过期的 `preview_url` |
| GET | `/preview/{task_id}?expires=&sign=` | 预览页（验签后原样返回 view 构建的 Vue 页面，页面自行拼流式地址） |
| GET | `/api/doc/files/{task_id}?expires=&sign=` | PDF 流式下发（支持 Range，206 分片） |

入队 payload 与 worker 状态回写 JSON 是**两侧契约**，详见 [gateway/README.md](gateway/README.md) 与 [worker/README.md](worker/README.md)。

## 快速验收（allinone 部署）

前置：`deployment/allinone` 已构建并启动（`./build.sh && ./start.sh`，Redis 可达）。

```bash
# 0. 准备调用方签名（clientId/timestamp/signature 三头，douyin-assistant 同款）
#    signature = Base64(HMAC-SHA256(clientId + timestamp, client_secret))
#    client_id/secret 与 gateway 配置 auth 段一致（view/.env.* 同源）
read -r TS SIG < <(python3 -c "
import hmac, hashlib, base64, time
ts = str(int(time.time() * 1000))
sig = base64.b64encode(hmac.new(b'69abcb7b-0d0f-487c-8786-17927ad62ddb', f'magic-doc-view-web{ts}'.encode(), hashlib.sha256).digest()).decode()
print(ts, sig)
")
AUTH=(-H 'clientId: magic-doc-view-web' -H "timestamp: $TS" -H "signature: $SIG")
# 1. 创建任务。file_url 必须公网可达（gateway SSRF 校验拒绝内网地址），
#    扩展名在白名单内（pdf/doc/docx/xls/xlsx/ppt/pptx）
curl -s -X POST http://127.0.0.1:8094/api/doc/tasks -H 'Content-Type: application/json' "${AUTH[@]}" \
  -d '{"file_url": "https://<公网地址>/测试.docx", "file_name": "测试.docx"}'
# → {"code":0,"data":{"task_id":"...","status":"pending"}}（缺/错签名 → HTTP 401）

# 2. 轮询状态，status=success 时返回带签名与过期时间的 preview_url
curl -s "${AUTH[@]}" http://127.0.0.1:8094/api/doc/tasks/<task_id>

# 3. 浏览器打开 preview_url，pdf.js 渲染 PDF；产物在 deployment/allinone/data/preview/
open "http://127.0.0.1:8094<preview_url>"
```

预期：PDF 正常渲染，流式接口对 Range 请求返回 206；不带 sign 直接访问预览页返回 403。
完整验收清单（含失败链路与检查点）见 [deployment/allinone/README.md](deployment/allinone/README.md)。

## 本地开发

本地测试统一走 allinone 容器（gateway + worker 同容器，前端由镜像 view-builder 阶段从 view/ 源码烤入）：

```bash
# 整链路 / 后端测试：重烤镜像并重启（对外仅 gateway 8094，worker 8095 仅容器内）
cd deployment/allinone
./build.sh && ./restart.sh

# 前端迭代（分离调试：vite dev + allinone 的 gateway:8094，无需重烤镜像）
cd view && npm install
npm run dev                      # 首页 http://localhost:5173/?url=<文件地址>
                                 # /api /preview /static 由 vite proxy 转发到 gateway:8094，链路全程留在 5173
./build.sh                       # 仅构建校验，产物拷入 gateway/static/
```

## 部署

见 [deployment/README.md](deployment/README.md)。

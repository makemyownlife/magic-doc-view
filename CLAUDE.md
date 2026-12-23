# CLAUDE.md

魔法预览（magic-doc-view）：文档预览服务，接收文档上传 → 转码 worker 转为可预览格式 → 签发预览地址。

**本文档只做指针，详细内容以各 README 为准，分析代码前先读对应 README。**

## 文档指针

| 想了解 | 去看 |
|--------|------|
| 项目总览、演示流程（README 只保留快速开始，模块结构 / API / 验收 / 本地开发已移出） | [README.md](README.md) |
| gateway 架构（分层、core 组件、分层职责） | [gateway/README.md](gateway/README.md) |
| worker 架构（消费循环、转码 TODO） | [worker/README.md](worker/README.md) |
| 服务器部署（Docker 编排、启停脚本） | [deployment/README.md](deployment/README.md) |
| 单容器一体化部署（gateway + worker 同镜像同容器） | [deployment/allinone/README.md](deployment/allinone/README.md) |
| 技术方案 / 参考项目实现分析 | [docs/](docs/)（`00` 开头编号排序） |

## 快速指针

- **端口**：gateway `8094`，健康检查 `/health`；worker HTTP 直转 `8095`（Swagger `/docs`；allinone 形态下仅容器内回环监听，不映射宿主机）
- **队列**：Redis `docview:transcode:queue`（gateway RPUSH）→ worker BLPOP；失败任务落 `docview:transcode:dead`
- **PDF/OFD/XLSX 直通**：`doc.pdf_passthrough` 配置（默认 `proxy`）——PDF、OFD、XLSX 任务不入转码队列，创建即 success，无盘上产物，`/api/doc/files` 按模式回源：`proxy`=gateway 流式反代源 URL（源地址不暴露、源站无需 CORS）；`redirect`=302 跳源（零流量，但源 URL 暴露且源站需放行 CORS）；`off`=照常入队（worker 校验后落盘直通产物；xlsx 回落 LibreOffice → HTML 转码链路）。产物已存在时始终优先本地盘下发（含 Range）。OFD 与 XLSX 预览为纯前端渲染（kkFileView 同款）：preview_url 分别带 `&ext=ofd` / `&ext=xlsx` 提示，预览页 iframe 直嵌本地打包的阅读器——OFD 用 cnofd（[view/public/ofd/](view/public/ofd/)，自带缩放/翻页/打印），XLSX 用 Luckysheet+LuckyExcel（[view/public/xlsx/](view/public/xlsx/)，只读，多 sheet 页签/行列标头内置，xls/et 老格式不走此路线），阅读器均 vendor 自 references/kkFileView、按 `?file=` 自行拉流（见 [docs/06](docs/06-xlsx直通-Luckysheet前端渲染-实现方案.md)）
- **调用方签名认证**：`/api/doc/tasks` 建任务/查任务需带 `clientId`/`timestamp`/`signature` 三头（douyin-assistant 同款，`Base64(HMAC-SHA256(clientId+timestamp, secret))`）；配置在 gateway `auth` 段与 [view/.env.*](view/.env.development)，**删除 auth 段即不启用**；`/preview` 与流式接口走各自的资源级验签
- **配置**：`gateway/config.yaml`、`worker/config.yaml`（默认读当前目录，`CONFIG_PATH` 可覆盖；gateway 的 database.driver 支持 `sqlite`/`mysql` 切换）
- **表结构 DDL**：[gateway/src/repository/schema.rs](gateway/src/repository/schema.rs)
- **xls/et 走 HTML 路线**：xlsx 已改直通前端渲染（见上一条与 [docs/06](docs/06-xlsx直通-Luckysheet前端渲染-实现方案.md)），本条仅适用于 xls/et 老格式（LuckyExcel 不支持）及 `pdf_passthrough=off` 时回退转码的 xlsx。xls/xlsx/et 不转 PDF（打印分页会切碎宽表），worker `--convert-to html` 产 HTML（队列链路图片 sidecar 外链 `assets/{sha}/` + gateway `/api/doc/asset/{sha}/{filename}` 静态下发，sha 即能力令牌不走验签；HTTP 直转内联 data URI 单文件自包含），gateway 按 `text/html` 下发并在 preview_url 追加 `&ext=html`（仅渲染提示，不参与验签），预览页 iframe 直嵌渲染（不走 pdf.js viewer）；产物注入 WPS/Excel 式行列标头（第二趟 `--convert-to fods` 对齐真实坐标，列标行/行号列冻结、列宽按 Excel，失败退顺序编号，见 [docs/04](docs/04-Excel-HTML预览-实现方案.md)「行列标头」）；产物命名 `{url_sha256 或 task_id}.html`，PDF 任务不受影响
- **LibreOffice 转码依赖**：[deployment/worker/Dockerfile](deployment/worker/Dockerfile)（已内置镜像，含中文字体与中文 locale；Dockerfile 统一放 `deployment/<形态>/`，见 [deployment/README.md](deployment/README.md)）
- **前端**：源码在 [view/](view/)（Vue 3 + Vite MPA 双入口，pdf.js 官方 viewer 本地打包于 `view/public/viewer/`，v4.10.38 与 npm `pdfjs-dist` 同版本）；`./view/build.sh` 构建并拷入 `gateway/static/`。两个页面：
  - **首页** `index.html`（gateway `/` 路由，`HOME_TEMPLATE_PATH` 可覆盖）：产品门面（hero + 能力地图 + Demo + 接入表）；`?url=<文件地址>` 收敛跳转到预览页一站式模式；Demo 按钮 `window.open` 新窗口打开预览页
  - **预览页** `preview.html`，三种打开方式（[view/src/preview.ts](view/src/preview.ts) 解析，共享 AJAX 客户端 [view/src/utils/preview-api.ts](view/src/utils/preview-api.ts)）：拿到流式地址后**原地内嵌 iframe 加载官方 viewer**（`/viewer/web/viewer.html?file=<流式地址>`，dev；生产 `/static/viewer/web/viewer.html`）——工具栏/缩略图/大纲/搜索/文本选择/下载全由 viewer 自带（大纲入口由文档是否带书签数据自动显隐，原生行为未改动）：
    - **一站式** `preview.html?url=<文件地址>`（生产 `/static/preview.html?url=..`）：页面内 AJAX 建任务→轮询，loading 转圈后内嵌 viewer 渲染，**地址栏不变**——业务系统嵌入的最简方式
    - **验签** `/preview/{task_id}?expires=&sign=`：gateway 验签后**原样返回**（无服务端注入），页面从路径解析参数拼流式地址；dev 下 vite 直接服务本页（`/preview.html?task_id=..`）可热更新；`PREVIEW_TEMPLATE_PATH` 可覆盖路径
  - ⚠️ viewer 有 file origin 同源校验：流式地址与 viewer 页必须同源，**dev 不要设 `VITE_API_BASE` 直连 gateway**（保持 vite proxy 同源）
  - 分离调试：`cd view && npm run dev`（vite:5173），整条链路留在 5173 同源——`/api`、`/preview`、`/static` 由 vite proxy 转发到 allinone 的 gateway `127.0.0.1:8094`（预览页跳转不离开 5173）；`VITE_API_BASE` 默认留空；生产（allinone）下 8094 同源托管；allinone 镜像由 view-builder 阶段烤入产物（gateway 单独镜像不含前端）

## 本地开发速查

本地测试统一走 allinone 容器（gateway + worker 同容器，前端由镜像 view-builder 阶段从 view/ 源码烤入）：

```bash
cd deployment/allinone
./build.sh && ./restart.sh    # 改后端/整链路测试：重烤镜像并重启（对外仅 gateway 8094，worker 8095 仅容器内）
./log.sh                      # 跟踪容器日志；./stop.sh 停止
```

前端迭代不重烤镜像：`cd view && npm run dev`（vite 5173，`/api`、`/preview`、`/static` 由 proxy 转发到 allinone 的 gateway 8094，见上文分离调试）。`view/build.sh` 仅作前端构建校验与产物落 `gateway/static/`。

## 约定

- 结构参考兄弟项目 `../douyin-assistant/`（gateway 骨架、deployment 布局、restart/stop.sh 均拷贝自它）
- git 远端：`origin`=gitee（主仓库），`github`=副仓库（宣传用）；日常 push 到 origin，两边需同步时再 `git push github master`
- git commit 用中文、Conventional Commits 前缀（feat/chore/fix/doc）

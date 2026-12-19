# Excel HTML 预览实现方案

> ⚠️ 2026-12 起 xlsx 改为直通 + 前端 Luckysheet 渲染（见
> [docs/06](06-xlsx直通-Luckysheet前端渲染-实现方案.md)）。本方案仍适用于
> xls/et 老格式与 `pdf_passthrough=off` 时回退转码的 xlsx。

## 结论

xls/xlsx 不再走 LibreOffice → PDF（pdf.js 渲染），改为 LibreOffice → HTML：

```text
worker: soffice --headless --convert-to html
  → 产物 {url_sha256}.html（全部 sheet + 锚点导航）
  → 图片 sidecar 外链 assets/{sha}/imgN.png（src 重写为 /api/doc/asset/{sha}/imgN.png）
  → 注入预览样式（字号/网格线/卡片/导航美化）
gateway:
  /api/doc/files/{task_id}    text/html 下发（Content-Type 按盘上产物扩展名）
  /api/doc/asset/{key}/{file} 图片静态下发（key=sha 即能力令牌，不走验签）
  preview_url 追加 &ext=html  仅渲染提示，不参与验签
前端: ext=html → iframe 直嵌流式地址（load 即就绪）；否则 pdf.js viewer
  → 注入 JS 生成底部 sheet tab 条：每个 sheet 包成 <section>，点击切换显示
```

PDF/Word/PPT 链路完全不受影响；HTTP 直转（8095）保持单文件自包含（图片内联 data URI）。

## 为什么 Excel 不转 PDF

LibreOffice 转 PDF 走的是**打印布局**：宽表按纸张宽度被切碎、分页位置随机、
字体缺失错位——kkFileView 同款问题，是 Excel 预览样式乱的最大根源。
而 xlsx 内部本来就存着列宽/行高/合并/样式，转 HTML 是直接"翻译"成 `<table>`，
没有分页概念，保真度天然更高（ow365 即此方案）。

实验对比（ow365 公开示例文件，allinone 镜像内 LibreOffice）：
`--convert-to html` 产物保留全部合并单元格（colspan/rowspan）、背景色、
边框、列宽（colgroup）、行高；`--convert-to "xhtml:Xhtml Calc"` 过滤器不可用。

## 设计决策

| 决策 | 理由 |
|---|---|
| `target_format` 放 `TranscodeTask` property，不加到 ConverterFactory | xls/xlsx 本就路由到 LibreOfficeConverter，加参数无收益；`artifact_name` 引用它，扩展名决策保持单点 |
| gateway Content-Type 按**盘上实际产物**扩展名，不按 `model.file_ext` | 历史 xlsx 行回退的 `{task_id}.pdf` 仍按 pdf 下发，纯 iframe 内浏览器自带 viewer 优雅降级 |
| 不给 xls/xlsx 加 `{sha}.pdf` 复用回退 | 旧 PDF 产物是本特性要摆脱的坏版式，不能永久复用；让 `find_reusable` miss 一次，重新转码的 html 行按 id 倒序自然胜出（自愈） |
| preview_url 用 `&ext=html` 传类型，不加响应字段 | 签名模式（业务系统嵌入）页面无 client 凭据、不会调任务查询 API；URL 参数是 onestop/signed 两模式通用通道。sign 只 HMAC `{task_id}.{expires}`（已验证），追加参数不影响验签 |
| 图片外链走 `/api/doc/asset/{key}/{file}` 不验签 | key 是 32/64 位 hex 产物键（url_sha256/task_id），不可猜测；内容是转码衍生物而非源文件。filename 走纯文件名 + 图片扩展名白名单，杜绝路径穿越 |
| 队列链路外链、HTTP 直转内联 | 队列产物由 gateway 同源托管，外链可并行加载、可缓存、无 base64 膨胀（12MB → 44KB）；直转是单文件下载，必须自包含 |

## Worker 实现要点

- `domain/task.py`：`HTML_TARGET_EXTENSIONS = {"xls","xlsx"}`；`target_format` 与
  `artifact_name`（`{sha 或 task_id}.{target_format}`）
- `component/office_component.py`：
  - `convert(..., *, target_format="pdf", assets_base_url="")`（keyword-only，兼容既有位置参数调用）
  - `build_command`：`--convert-to html|pdf`；后处理按 target 分支，产物校验
    （html：BOM 后以 `<` 开头且前 64KB 含 `<table`；pdf：魔数不变）
  - `link_html_sidecar_assets`：sidecar 确定性重命名 `imgN.{ext}`（按首次出现顺序，
    URL 不泄露 task_id、同源文件多次转码引用一致），先按 task_id 暂存再原子改名
    （同 sha 并发任务图片内容相同，无半截文件）；外链/缺失引用原样保留
  - `inline_html_sidecar_images`：base64 内联，直转路径使用
  - `polish_html_artifact`：注入覆盖 CSS（必须位于 LO 样式块**之后**，同权重选择器
    按顺序后者胜出）——13px 字号/网格线/灰底卡片/hide hr/胶囊导航；同时修
    "Overview 块、Sheet N 标题、viewport meta"。失败只告警不阻断交付
  - 多 sheet 底部 tab 条（`_TABS_JS`，无依赖 vanilla JS）：加载时把每个 sheet 区块
    （锚点 `<a name="tableN">` 到下一锚点之间）包成 `<section>`，默认只显示第一个、
    其余 `display:none`，底部 fixed tab 条按 h1 里的 sheet 名生成按钮，点击切换 +
    回滚顶部。**不用 CSS 预隐藏**——JS 挂了优雅退化为纵向全排列；单 sheet 文件
    不注入脚本。sheet ≥ 2 时顶部锚点导航整块移除（被 tab 取代）
- `service/task_service.py`：`ConversionContext(asset_base_url="/api/doc/asset")`

## Gateway 实现要点

- `doc_task_service.rs`：`artifact_ext(file_ext)`（xls/xlsx→html）；`artifact_name`
  加 file_ext 参数；`to_status_data` 签发 preview_url 后按类型追加 `&ext=html`
- `doc_controller.rs`：`content_type_for_artifact`（html→`text/html; charset=utf-8`，
  LO Calc 导出固定 UTF-8）；`get_asset` + `sanitize_asset_path`（hex key 校验、
  纯文件名 + 扩展名白名单）+ `Cache-Control: public, max-age=86400`

## 前端实现要点

- `preview.ts`：`PreviewContext.fileExt`（signed/stream 模式读 query `ext`）
- `preview-api.ts`：`extFromPreviewUrl(previewUrl)`（onestop 从 preview_url 取，
  `previewUrlToStreamUrl` 保留完整 query 无需改）
- `PreviewPage.vue`：`frameSrc` 分叉——html → 流式地址直嵌，`@load` 即关 loading
  （图片随文档/并行加载）；pdf → 原 pdf.js 路径 + `hookViewerReady` 不变

## 行列标头（真实坐标对齐）

预览页要像 WPS/Excel：顶部列标 A、B、C…、左侧行号 1、2、3…，且与源文件真实坐标
一致（数据从 C5 开始就标 C5，隐藏行列照 Excel 跳号）。

**为什么不能直接从 HTML 数出来**（已读 LO 源码核实，`ScExportBase::GetDataArea` +
`ScTable::GetDataStart`）：LO 导出的 `<table>` 起点 = `GetDataStart`（内容、批注、
可见格式三者取最小行列，**只有填充色/边框的空格也会把起点往外拉**），再跳过开头的
隐藏行/列；终点 = 打印区域（含图片）；隐藏行、隐藏列、隐藏工作表整体跳过。HTML 自身
不带坐标，且 LO 命令行一次只接受一个 `--convert-to`。

```text
同一任务、同一槽位、同一 task_timeout_secs 预算：
  ① soffice --convert-to html                （产物）
  ② soffice --convert-to fods                （flat ODS = LO 自己的文档模型，同 profile 秒级）
  ③ domain/sheet_grid.py  解析 fods + 扫描 html → 按内容对齐 → 行号/列标 RLE（JSON）
  ④ polish_html_artifact  注入 JSON + 建表头 JS + 网格 CSS
页内 JS：建 <thead>（角格 + 列标）、每行行首插行号 <th>、按 rowspan/colspan 占位补齐空格；
取不到元数据 → 顺序编号兜底；转码本身不失败
```

要点：

- **fods 结构**（对照 LO 26.8 实测）：隐藏 sheet 经表样式
  `style:table-properties[@table:display=false]` 标注；隐藏行/列写
  `table:visibility="collapse"`（筛选隐藏为 `filter`）；尾部空行列以
  `number-*-repeated` 大数收尾（解析只做游标算术不物化）；流式解析（iterparse +
  读完即 clear），图片 base64 等大子树内存有界，超 256MB 放弃对齐
- **对齐算法**（`domain/sheet_grid.py`）：HTML 首个非空文本格 ↔ FODS 首个"可见行 ×
  可见列非空文本"行中同文本的格（重复文本逐个当候选），起点 = 各自往回数等量可见
  行/列——不必复刻"可见格式也算"的启发式。校验 = 范围覆盖 sheet 全部可见内容 +
  HTML 首部每格文本与 FODS 映射位置一致（HTML ⊆ FODS，图形覆盖格不误杀）
- **兜底链**：校验通过（真实坐标）→ 失配退内容最小坐标（不标 verified，日志
  `sheet 元数据 … verified=` 可查）→ 无法对齐/无 colgroup/表多于 sheet → 顺序编号
- **元数据形状**：`<script type="application/json" id="mdv-sheet-meta">`，数字-only
  RLE：`{"v":1,"tables":[{"rows":[[4,4]],"cols":[[0,1],[2,2]],"extra":0},null]}`；
  rows 为 1 基 Excel 行号、cols 为 0 基列号，`extra` = rowspan 越过末行的幽灵行数
- **列宽严格化**：LO 每列都有正 `<colgroup width>`（px，即 Excel 列宽）时 JS 挂
  `mdv-fixed`（`table-layout: fixed`）——auto 布局下浏览器会按内容拉宽列、列宽就
  不再对应 Excel；fixed 下长内容用 `overflow-wrap: anywhere` 折行不裁剪。
  行高：`padding: 0 4px` + `line-height: 1.3` 后 LO 的 `height="17"` 成为实际行高
  （此前被 padding/行高撑到约 1.6 倍）
- **冻结**：列标行 `position: sticky; top: 0`、行号列 `sticky; left: 0`，层级
  角格(4) > 列标(3) > 行号(2)；打印时取消 sticky 并隐藏 tab 条
- **贴角布局**：网格生效后 body 挂 `mdv-grid-on`，表格 `margin: 0` 贴左上角
  （Excel 式），不再是居中卡片；单 sheet 的空导航块一并收掉，sheet 标题左对齐
- 元数据采集放在图片内联/外链**之前**（此时 HTML 还没有 base64，扫描最省）；
  `.fods` 只存在于 task_dir，随现有 rmtree 清理
- 旧产物保持旧样式（产物是转码时一次性注入的）；调用方 `force: true` 重转即刷新

## 踩过的坑

1. **`<p><center>` 自动闭合**：LO 导航结构是 `<p><center><a>…`，`<center>` 是块级
   元素，浏览器解析时会把 `<p>` 提前闭合，`<a>` 成为 `<p>` 的兄弟节点——样式 class
   挂在 `<p>` 上时 `.mdv-nav a` 永远匹配不到。修复：class 挂 `<center>`，闭合标签
   `</center></p>` 同步替换为 `</center>`
2. **`re.subn` 计数包含未改动匹配**：内联函数要统计"真正内联"的数量，得用闭包
   计数器而非 subn 返回值
3. **XHTML 过滤器不可用**：`--convert-to "xhtml:Xhtml Calc"` 存储失败（IO Parameter
   错误），用默认 `html`（Calc 解析到 "HTML (StarCalc)"）
4. **`table:style-name` 是 table 命名空间**：`table:table` 元素上的样式引用是
   `table:style-name`，与 `style:style` 元素自身的 `style:name` 是两回事；且
   automatic-styles 区子元素结束即被 clear，隐藏 sheet 判定（display=false）必须在
   `style:table-properties` 的结束事件做（父节点 style:style 结束时属性已没了）
5. **列/格游标必须分开**：`table:table-column` 定义（含尾部大 repeat）与行内单元格
   各自独立计数；单元格游标每行归零。混用一处，列标整体错 16384
6. **FODS 里的嵌套 `table:table` 不是工作表**：含图表的工作表，FODS 会在图表对象
   内部再写一张 `<table:table table:name="local-table">`（图表自带的数据表）。若把
   任何 `table:table` 都当工作表，它会顶掉当前 sheet——该 sheet 之后的行全部
   记到它头上，且「表 ↔ sheet」对应整体错位一格（表现为 verified=False、退化为
   顺序编号）。只认 `office:spreadsheet` 的直接子元素为工作表，嵌套表整体跳过

## 混部窗口（部署注意）

gateway 与 worker 必须一起升级：任一不同步，新 xlsx 任务会 404
（gateway 找 `{sha}.html` / worker 产 `{sha}.pdf`，反之亦然）。
allinone 单镜像一体构建天然规避；分体部署需在发布流程里锁定同版本。

## E2E 验证基线（javayong.cn/pics/1.xlsx，含两张 4.4MB 照片）

| 指标 | 内联版 | 外链版（当前） |
|---|---|---|
| HTML 产物 | 12MB（base64 膨胀） | 44KB |
| 图片 | 嵌在 HTML 里 | 2 张 PNG 独立请求 + 长缓存 |
| Content-Type | text/html; charset=utf-8 | 同左 |
| 图片响应 | — | image/png + Cache-Control，PNG 魔数校验 |

已知优化空间：sidecar 原图原样下发（LO 从 xlsx 里原样导出），大图可加
压缩/降分辨率步骤（PIL，最宽 1600px + JPEG q80 量级），架构不变。

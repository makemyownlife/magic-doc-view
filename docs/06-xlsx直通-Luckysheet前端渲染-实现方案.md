# xlsx 直通 + Luckysheet 前端渲染实现方案

## 结论

xlsx 不再走 LibreOffice → HTML 转码，改为**直通下发原文件 + 前端 Luckysheet 原生渲染**（kkFileView 同款，其默认配置 `office.type.web=web` 对 xlsx 即前端渲染）：

```text
gateway: xlsx 任务不入转码队列，创建即 success（无盘上产物，pdf_passthrough 开关）
  → preview_url 带 &ext=xlsx 渲染提示
  → /api/doc/files/{task_id} 按模式回源（proxy 流式反代 / redirect 302 跳源）
前端: preview 页 ext=xlsx → iframe 直嵌本地打包阅读器 view/public/xlsx/index.html
  → 阅读器按 ?file= 自行拉流 → LuckyExcel（Worker 内）解析 xlsx → luckysheet.create 只读渲染
```

**适用范围**：仅 `.xlsx`（OOXML）。老格式 `.xls`（BIFF8/OLE2）与 `.et`（WPS）LuckyExcel
不支持，仍走 [docs/04](04-Excel-HTML预览-实现方案.md) 的 LibreOffice → HTML 转码链路；
`pdf_passthrough: "off"` 时 xlsx 也回落该链路。

## 为什么

- 服务端 LibreOffice 转 HTML 对 xlsx 的样式保真度有限（条件格式、冻结窗格、图表都丢），
  前端直接读 OOXML 可以拿到完整模型
- kkFileView 对 xlsx 的默认路径就是前端渲染（`officeweb.ftl` + Luckysheet），
  多 sheet 页签、行列标头（行号 + A/B/C 列标）、冻结、合并单元格均由 Luckysheet
  生态内置支持——其中行列标头正是 docs/04 给 HTML 链路辛苦补的能力，这里天然具备
- 与 PDF/OFD 直通模式架构对齐：浏览器/前端能渲染的格式不入队，后端只做归一化

## 设计决策

| 决策 | 说明 |
|------|------|
| 开关沿用 `doc.pdf_passthrough` | 一个开关管所有直通格式（pdf/ofd/xlsx），语义为「直通模式」；off 时 xlsx 回落转码 |
| `artifact_ext` 与渲染提示解耦 | `artifact_ext()` 的 xlsx→html **保持不动**（盘上产物扩展名是 worker 契约，off 回退时 worker 仍产 `{sha}.html`）；渲染提示独立为 `preview_hint_ext(file_ext, passthrough)`：直通 xlsx → `"xlsx"`，否则按 artifact_ext 映射 |
| `is_pdf_passthrough` 改名 `is_passthrough_task` | 直通不再只关于 PDF，避免误导 |
| 提示按行判定 | `to_status_data` 传 `is_passthrough_task(&model)`——开关切换后旧转码行仍提示 html、新直通行提示 xlsx，各按实际管线 |
| 只读渲染配置集 | `showtoolbar/showinfobar/sheetFormulaBar/sheetBottomConfig` 关、`allowEdit: false`、`allowCopy: true`、`showsheetbar/showstatisticBar` 开；**不传** `showRowBar/showColumnBar`——本 bundle（2.1.13）无此配置键，行列标头是内置行为 |
| 不做页面级「切换 HTML 预览」 | kkFileView 能切是因为它同时持有 xlsx 与 HTML 两份产物；直通模式无现成 HTML 产物，需 gateway 加重建接口，第一版不做。部署级兜底：`pdf_passthrough: "off"` 全量回落 |
| Worker 内解析 | `luckyexcel-worker.js` 优先（不卡 UI），`onerror`/type=error 回退主线程 `transformExcelToLuckyByUrl`（kkFileView 同款编排；worker 内 `self.window = self` 补丁必留） |

## vendor 清单

来源 `references/kkFileView/server/src/main/resources/static/xlsx/` → `view/public/xlsx/`：
`luckysheet.umd.js`（2.1.13）、`luckyexcel.umd.js`、`luckyexcel-worker.js`、
`css/`、`plugins/`、`assets/iconfont/`、`expendPlugins/chart/`；不拷
`demoData/`、`fonts/`、`assets/iconfont2、monthSelect、images`（无引用）。

**坑**：luckysheet.umd.js 按小写路径 `expendPlugins/chart/vue.js` 动态加载 chart 插件，
但 kkFileView vendored 文件名是 `Vue.js`——macOS 大小写不敏感看不出来，
Linux 容器（allinone）会 404，拷贝时必须改名。许可见
[view/public/xlsx/LICENSE.md](../view/public/xlsx/LICENSE.md)（Luckysheet/LuckyExcel 均 MIT，已归档，官方接棒 Univer）。

## 风险边界

- **大文件性能**：解析在 Worker，渲染单线程——几万行 × 多样式文件 create 可能数秒、
  内存数百 MB。超大文件建议 `pdf_passthrough: "off"` 回退 HTML 链路
- **公式缓存**：`forceCalculation: false` 下无缓存值的公式显示空/0（kkFileView 同款）；
  改 true 会全量重算拖慢大文件
- **混部复用语义**：升级前的旧 xlsx 转码行（行上带 preview_path、盘上有
  `{sha}.html`）仍会被 `find_reusable` 复用且按 HTML 渲染（提示 `&ext=html`）；
  直通行（行上无产物）一律回源原文件、**不捞盘上遗留产物**——提示与下发用同一
  判定（行上是否有 preview_path），否则会出现下发 HTML 却提示 xlsx 的错位
  （前端报「非 zip 文件」）。旧 URL 想走新渲染传 `force: true` 重建任务
- **redirect 模式**：源站直连浏览器，需允许直链并放行 CORS（与 PDF/OFD 直通同款已知边界）
- proxy 模式透传上游 Content-Type，LuckyExcel 按 ArrayBuffer 读，不挑 Content-Type

## 验收清单

1. xlsx 建任务立即 success、`preview_url` 带 `&ext=xlsx`、产物目录无新文件
2. 浏览器渲染：多 sheet 页签、行列标头、冻结窗格、合并单元格、条件格式、图表（验证 vue.js 改名）、中文文件名
3. 只读：双击单元格不可编辑；`curl -H "Range: bytes=0-99" /api/doc/files/...` → 206
4. 回退：`pdf_passthrough: "off"` 重启 → xlsx 走转码 `&ext=html`（旧行为回归）；xls/et 全程走转码
5. 复用：同 URL 建两次返回同 task_id；升级前旧转码行（带 preview_path）同 URL
   仍按 HTML 复用（提示 html），`force: true` 重建为直通行走 Luckysheet

# 00 kkFileView 实现分析：是不是全靠 LibreOffice？

> 分析对象：`references/kkFileView`（fork 自 yidianxinan/kkFileView，v4.4.0，Spring Boot 单体）。
> 以下所有 `文件:行号` 均指 `references/kkFileView/` 下的路径，行号以本地 v4.4.0 源码为准。
> 写作目的：为本项目（gateway 收上传 → worker 转码 → 签发预览地址）提供实现参考。

## 结论先行

**不是全靠 LibreOffice。** LibreOffice 只承担一条链路：Office 系文档（`FileType.java:37` 的 `OFFICE_TYPES`，41 个扩展名：doc/docx/xls/ppt/wps/rtf/odt…以及被归入 office 的 psd/tga/eps/wmf/emf/pages 等）转 PDF。其余格式各有各的路：

- **PDF / 图片 / 文本 / 代码 / 长尾格式**（OFD、3D、epub、bpmn、dcm、drawio、xmind、svg、markdown）：服务端基本零转换，下载到本地后靠**前端 JS 库**渲染（pdf.js、ofdrw、cornerstone、epub.js、bpmn-js…）。
- **CAD**（dwg/dxf 等）：用 **Aspose CAD 商业库**转 SVG/PDF，不经 LibreOffice（`FileHandlerService.java:13,352`）。
- **视频**：默认可播的直接播；需转码的（avi/mov/wmv/mkv/3gp/rm）用 **ffmpeg**（bytedeco 打包版）转 mp4（`MediaFilePreviewImpl.java:64`）。
- **TIFF**：JAI/iText 转 jpg 或拼 PDF（`ConvertPicUtil.java:5-15`）。

按格式覆盖面算，LibreOffice 只覆盖一类；但按真实业务量（word/excel/ppt 是文档预览的大头），它是服务端最重、运维上最容易出问题的依赖——进程池、超时、僵尸进程管理都在为它服务。

## 一、整体架构：URL 预览模型（同步单体）

kkFileView 不接收文件上传，而是**预览一个远程 URL**：调用方把文件 URL 传给它，它下载 → 判型 → 转换 → 渲染。

```
GET /onlinePreview?url=xxx          (OnlinePreviewController.java:66)
  → FileType.typeFromUrl 判型        (FileType.java:127-137，按扩展名查表)
  → FilePreviewFactory.get          (FilePreviewFactory.java:20-22，按 FileType 映射的 bean 名取 24 个实现之一)
  → XxxFilePreviewImpl.filePreviewHandle
      下载到本地 fileDir（ConfigConstants.java:36，默认 {home}/file/）
      需要转换的当场转（首次同步，之后走缓存）
  → 返回 FTL 模板 + model，前端 JS 渲染
```

异步部分只有一个**预热队列**：`GET /addTask`（`OnlinePreviewController.java:181`）把 URL 塞进队列，后台单线程提前转好，等真正预览时命中缓存。转换仍是复用同一个 `filePreviewHandle`（`FileConvertQueueTask.java:64-66`）。

与本项目的对照：kkFileView 是**拉 URL + 同步转换**，我们是**收上传 + Redis 队列 + worker 异步转码**——转码慢/失败不会拖住预览请求，这是两代架构的本质差别。

## 二、格式 → 链路对照总表

| 格式组（默认扩展名） | 处理类 | 服务端转换 | LibreOffice? |
|---|---|---|---|
| OFFICE 41 种（doc/docx/xls/xlsx/ppt/pptx/wps/et/dps/rtf/odt/vsd/psd/eps/tga/wmf/emf/pages…） | `OfficeFilePreviewImpl` | jodconverter → PDF | ✅ 唯一走 LO 的 |
| ├─ xlsx / csv（`office.type.web=web` 时，默认即 web） | `OfficeFilePreviewImpl.java:59-68` | **不转**，直出前端 luckysheet/luckyexcel（xlsx）、xspreadsheet（csv） | ❌ 免转码旁路 |
| PDF | `PdfFilePreviewImpl` | 无，直接 pdf.js viewer（`pdf.ftl:29`） | ❌ |
| 图片 jpg/png/gif/webp 等 | `PictureFilePreviewImpl` | 无，前端渲染 | ❌ |
| 纯文本/代码 txt/java/py… | `SimTextFilePreviewImpl` / `CodeFilePreviewImpl` | 读文件 + 编码探测（`EncodingDetects`），FTL 输出 | ❌ |
| markdown / xml/xbrl | `MarkdownFilePreviewImpl` / `XmlFilePreviewImpl` | 无，前端渲染 | ❌ |
| 压缩包 zip/rar/7z/tar | `CompressFilePreviewImpl` + `CompressFileReader`/`RarUtils` | 解包列目录树，包内文件二次预览 | ❌（解包用 zip4j 等） |
| 音视频（可直播）mp3/wav/mp4/flv | `MediaFilePreviewImpl` | 无，ckplayer/video.js 播放 | ❌ |
| 需转码视频 avi/mov/wmv/mkv/3gp/rm | `MediaFilePreviewImpl.java:64` | bytedeco **ffmpeg** 转 mp4 | ❌ |
| CAD dwg/dxf/dwf… | `CadFilePreviewImpl` → `FileHandlerService` | **Aspose CAD**（商业库）转 SVG（默认，`cad.preview.type`，`ConfigConstants.java:554`）或 PDF/TIFF；超时 90s、并发 5（`:568,582`） | ❌ |
| TIFF | `TiffFilePreviewImpl` | JAI 转 jpg / iText 拼 PDF（`ConvertPicUtil`），`tif.preview.type` 可选 | ❌ |
| OFD | `OfdFilePreviewImpl.java:25` | 无，直接返回 `ofd.ftl`，ofdrw 前端渲染 | ❌ 服务端零转换 |
| 医疗影像 dcm | `DcmFilePreviewImpl` | 无，cornerstone.js 前端渲染 | ❌ |
| 3D obj/stl/gltf… | `Online3DFilePreviewImpl` | 无，three.js 系前端渲染 | ❌ |
| epub / bpmn / drawio / xmind / svg | 各自 `*FilePreviewImpl` | 无，epub.js / bpmn-js / drawio viewer / 前端解析 | ❌ |
| 其他未知 | `OtherFilePreviewImpl` | notSupported 页面 | ❌ |

前端 JS 库都在 `server/src/main/resources/static/` 下（pdfjs、xlsx/luckysheet、dcm/cornerstone、epub、bpmn、drawio、ckplayer 等），模板在 `server/src/main/resources/web/*.ftl`。

## 三、LibreOffice 链路详解（本项目最该抄的部分）

### 3.1 依赖与进程管理

- 依赖：`jodconverter-local`（`server/pom.xml:39`），即 **进程内驱动本地 LibreOffice 的 soffice.bin**，不是命令行拼参数。
- 启动：`OfficePluginManager`（`OfficePluginManager.java:55-83`）`@PostConstruct` 时 `LocalOfficeManager.builder()` 起 LibreOffice 进程池：
  - **进程池**：`office.plugin.server.ports` 默认 `2001,2002`（`:40`）→ **2 个 soffice.bin 实例**并行转换；
  - **超时**：单任务超时与任务执行超时均默认 `5m`（`:43-47`）；
  - **每进程任务数上限**：`maxTasksPerProcess` 默认 **5**（`:49`）——jodconverter 会在一个进程转满 5 个任务后自动重启该进程，防 LibreOffice 内存泄漏，这是久经考验的参数；
  - **office.home 探测**：配置项 `office.home`（默认 `default` = 自动探测，`LocalOfficeUtils.java:28` 起，按 OS 猜 LibreOffice 安装目录）；
  - **启动前杀僵尸**：`killProcess()`（`:85-134`）检测并 kill 残留的 `soffice.bin`，避免端口占用导致启动失败；
  - 停机：`@PreDestroy` 优雅关闭（`:136-142`）。

### 3.2 转换调用

`OfficeToPdfService.converterFile`（`OfficeToPdfService.java:30-68`）：

- `LocalConverter.builder().storeProperties(customProperties)` 塞 `FilterData`，可注入：`PageRange`（限制页数）、`Watermark`（LO 层水印）、`Quality`（默认 80）、`MaxImageResolution`（默认 150 DPI）、`ExportBookmarks/ExportNotes`、`DocumentOpenPassword`（给产出的 PDF 加密码）——默认值见 `ConfigConstants.java:658-736`。
- 加密源文件：先用 POI 试开判断是否加密（`OfficeUtils.java:29-57`），加密则 `loadProperties` 带 `Password + Hidden + ReadOnly` 加载（`OfficeToPdfService.java:58-64`），密码错误回到前端要求重输（`OfficeFilePreviewImpl.java:87-92`）。
- 输出：`fileDir/cacheName.pdf`；转换失败统一降级为"版本不兼容"提示页（`OfficeFilePreviewImpl.java:93`）。

### 3.3 PDF 之后的两种渲染

1. **默认**：前端 pdf.js 直接渲染 PDF（`pdf.ftl:29` 拼 `pdfjs/web/viewer.html?file=...`）。
2. **图片模式**：`office.preview.type=image/allImages` 时（默认值 `image`，`ConfigConstants.java:192`），用 **pdfbox** `PDFRenderer` 把 PDF 逐页转 jpg 再翻页看（`OfficeFilePreviewImpl.java:111-146`）。ppt 还有专用 ppt.ftl。

## 四、转码队列、缓存与清理

- **队列**：`cache.type` 三选一——JDK 内存（`ArrayBlockingQueue`，`CacheServiceJDKImpl.java:31`）/ Redis（Redisson `RBlockingQueue`，`CacheServiceRedisImpl.java:114-121`，多实例部署用）/ RocksDB。队列名 `convert-task`（`CacheService.java:16`）。
- **消费**：`FileConvertQueueTask` `@PostConstruct` 起**单线程**死循环 `take()`（`FileConvertQueueTask.java:32-37,55-81`），处理异常 sleep 10s 重试；只预热 OFFICE/COMPRESS/CAD 三类（`isNeedConvert`，`:83-86`）。没有 dead letter，失败就丢日志等下次。
- **结果缓存**：4 类缓存池（PDF 路径、压缩包图片、PDF 转图片、视频转码路径，`CacheService.java:12-15`），容量默认各 50 万条（`:18-21`）；实现可以是内存 map / RocksDB / Redis。
- **缓存键**：直接用**原始文件名 + 派生后缀**（`FileHandlerService.java:497-506`），不是 md5——同名不同内容的文件会互相命中，这是个已知局限，我们做预览地址签发时应带文件 ID 避开。
- **清理**：默认关闭（`cache.clean.enabled:false`）；开启后 cron（默认每天 3 点）**清空全部缓存并删除整个 file 目录**（`SchedulerCleanConfig.java:30-35`），粒度很粗，没有按文件 TTL 的精确清理。

## 五、水印、安全、预览地址

- **前端水印**：`watermark.txt/x.space/y.space/alpha/rotate…`（`WatermarkConfigConstants.java:41` 起）经 `AttributeSetFilter` 注入模板（`AttributeSetFilter.java:57-62`），URL 参数可覆盖——是**展示层水印**，能被绕过。
- **文档层水印**：Office 转 PDF 时通过 FilterData 烧进 PDF（`OfficeToPdfService.java:42-44`），这个才是防扩散的。
- **SSRF 防护**：`TrustHostFilter`/`UrlCheckFilter` 按 `trust.host` 白名单过滤预览 URL（拉远程 URL 的架构必须防内网穿透，kkFileView 历史上有过相关 CVE）。
- **预览地址**：`/onlinePreview?url=...` 开箱即用、无鉴权 token，靠 `trust.host` 和禁止列表兜底——内网工具定位。我们对外签发预览地址必须带签名+过期时间，不能学它。

## 六、对 magic-doc-view 的启示

1. **Office→PDF 选 LibreOffice 是共识**：kkFileView 数年的生产打磨都压在 jodconverter + soffice.bin 上。我们 worker 用 Python，对应做法是 `soffice --headless --convert-to pdf` 命令行（部署镜像已内置依赖，见 deployment/worker/Dockerfile），但要把它验证过的参数抄过来：任务超时 5m 量级、转换进程定期重启、启动前清理僵尸 soffice 进程。
2. **能不转码就不转码**：xlsx/csv 走前端 luckysheet 直读（它的 web 旁路）、PDF 直接 pdf.js、长尾格式全靠前端库。我们 worker 初期只需覆盖 Office→PDF + 已有 PDF 直通，其余格式让前端渲染，转码面最小化。
3. **架构上我们已经更先进**：它首次预览同步转换会卡请求线程；我们 gateway 收上传后入队、worker 异步转、签发地址，天然解耦。它值得抄的是**队列外的细节**：失败重试 sleep、转换结果缓存键设计（我们用文件 ID 比它的原始文件名更稳）、按进程任务数重启 LibreOffice。
4. **不要学的部分**：缓存清理全量删目录、预览地址无鉴权、单线程消费无死信队列——我们已有 `docview:transcode:dead`，别退回去。

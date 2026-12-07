# 01 永中云预览（Yozo DCS）API 梳理：一份商业"预览地址签发"的范本

> 来源：永中软件官方文档（yozocloud.cn 系列页面，页面标注更新时间 2021-01-27）。
> 本文为原文档的去重与结构化整理；原文只有 SDK 示例、未公开签名算法本体，细节以官方最新文档为准。
> 收录目的：同类商业产品的对照参考——它的「上传 → 发标识 → 签发预览地址」流程，与本项目 gateway 收上传 → worker 转码 → 签发预览地址同构。

## 结论先行

永中云预览是把「转码 + 预览」整包托管的 SaaS：调用方上传文件拿 `fileVersionId`，拼一个**带签名的预览 URL** 直接在浏览器打开，文档在云端转成 HTML5 输出，调用方不需要自建 LibreOffice/worker。对本项目最有参考价值的三样东西：

1. **fileId + fileVersionId 双层标识**——逻辑文件与具体版本分离，预览/下载/删除都挂在版本 id 上；
2. **预览 URL 的一整套控制参数**（过期时长、水印、防复制、试读页范围、高清模式）——权限与时效直接编码进 URL；
3. **全参数签名**——除 sign 外的所有 query 参数参与签名，预览地址不可篡改。

它的付费档位（免费版 120 秒过期、500 次/天、有广告）也说明了 SaaS 托管的局限——数据不出域、无次数限制，正是本项目自建的理由。

## 一、产品定位与格式支持

基于永中 DCS 的文档在线预览，把文档原样输出为 HTML5，集成到第三方网站/系统。

| 文档类型 | 原始文件格式 | 目标格式 |
|---|---|---|
| Word 97-2016 | doc, docx | html5 |
| Excel 97-2016 | xls, xltx | html5 |
| PowerPoint 97-2016 | ppt, pptx | html5 |
| PDF | pdf | html5 |
| OFD | ofd | html5 |
| 图片 | jpeg, jpg, png, gif, bmp, tif | html5 |
| 压缩包 | rar, zip | html5 |
| 标文通（UOF 标准） | uof, uot, uos, uop | html5 |

对比 kkFileView（见 [00-kkFileView-实现分析.md](00-kkFileView-实现分析.md)）：格式覆盖面窄很多（无 CAD/视频/医疗影像/3D），但 Office + PDF 这条主线与本项目目标一致。

## 二、定价与限制（商业化如何「卡」能力）

| 权益项 | 免费版 | 专业版 ¥3000/年/应用 | 高级版 ¥9600/年/应用 |
|---|---|---|---|
| 单个文档大小 | 5M | 100M | 100M |
| 预览格式 | doc/docx/xls/xlsx/ppt/pptx/pdf | + zip/uof 等 | + zip/uof/ofd 等 |
| 日预览次数 | 500 次 | 2500 次 | 8000 次 |
| 文本防复制 | ✗ | ✓ | ✓ |
| 高清预览 | ✗ | ✓ | ✓ |
| 文档水印 | ✗ | ✓ | ✓ |
| 试读功能 | ✗ | ✓ | ✓ |
| 极简模式 | ✗ | ✓ | ✓ |
| PPT 动画播放 | ✗ | ✓ | ✓ |
| 源文件下载 | ✗ | ✓ | ✓ |
| **文档过期时间** | **120 秒** | **7200 秒** | **14 天** |
| 设置 html/文档标题 | ✗ | ✓ | ✓ |
| 用户总容量 | 1G | 500G | 1T |
| 广告 | 有 | （原文未标注） | （原文未标注） |

注意分档的抓手恰好都是「预览地址的开关」：过期时长、水印、防复制、试读、下载——见下文预览接口参数，一一对应。

## 三、调用流程与接口总览

```
① 上传文件（三选一）                ② 预览
   /api/file/upload   (本地上传)      GET eic.yozocloud.cn/api/view/file
   /api/file/template (新建模版)        ?fileVersionId=xxx
   /api/file/http     (URL 拉取)         &appId=xxx&sign=xxx
        ↓ 返回 fileId + fileVersionId      → 浏览器直接打开，云端转 HTML5
   （可选：download / 查询 / 删除，均在 dmc 域）
```

- **管理面域名 `dmc.yozocloud.cn`**（文件管理），**预览面域名 `eic.yozocloud.cn`**（预览渲染）——管理与预览分离部署。
- **每个接口都必带 `sign` 签名参数**（生成规则见第六节）。
- 统一响应壳：HTTP 200 表示请求送达，业务层看 `errorcode`（0 = 成功，其余查官方「常见错误码」），数据在 `data` 字段。

## 四、文档管理接口（dmc.yozocloud.cn）

所有接口均需 `appId` + `sign`（query 参数），下表不再重复。

| 接口 | 方法 | 业务参数 | 返回 data |
|---|---|---|---|
| `/api/file/upload` 上传本地文件 | POST（multipart/form-data） | `file`（formData 必填） | `{fileId, fileVersionId}` |
| `/api/file/template` 新建模版文件 | POST | `templateType`（1doc/2docx/3ppt/4pptx/5xls/6xlsx）、`fileName`（可选） | `{fileId, fileVersionId}` |
| `/api/file/http` HTTP 上传 | POST | `fileUrl`（服务端自行下载该 URL） | `{fileId, fileVersionId}` |
| `/api/file/download` 下载文件 | GET | `fileVersionId` | 文件流 |
| `/api/document/getFiles` 列出全部文件 | POST | — | `[{fileid, filename, lastversion, appid, gmtCreate, gmtModified}]` |
| `/api/document/getFilesByName` 按名查文件 | POST | `name` | 同上 |
| `/api/document/getFileVersions` 列出版本 | POST | `fileId` | `[{fileversionid, fileid, version, status, filename, filesize, appid, gmtCreate, gmtModified}]` |
| `/api/file/delete/file` 删除文件 | GET | `fileId`（连所有版本一起删） | 被删的 fileId |
| `/api/file/delete/version` 删除版本 | GET | `fileVersionId` | 被删的 fileVersionId |
| `/api/file/delete/versions` 批量删版本 | GET | `fileVersionIds`（数组，重复 query key） | `{versions: [...], appId}` |

设计要点：

- **双层标识**：`fileId` 是逻辑文件（可多版本），`fileVersionId` 是具体版本。上传/新建返回两者；预览、下载、删版本**都挂在 fileVersionId 上**，删文件才走 fileId。查询接口的 `lastversion` 字段支持取最新版。
- **三种上传入口**：本地 multipart、服务端 URL 拉取（`/api/file/http`，调用方只需给可下载链接）、纯线上新建模版——覆盖不同集成场景。
- 版本带 `status` 和 `filesize`，说明云端有转码状态机（对应我们 worker 的任务状态字段）。

## 五、预览接口（eic.yozocloud.cn）

**GET `/api/view/file`**，拼接后浏览器直接访问，无需再调任何 API。

| 参数 | 必填 | 说明 |
|---|---|---|
| `fileVersionId` | ✓ | 待预览的文档版本 id |
| `appId` / `sign` | ✓ | 应用 id / 签名 |
| `expiration` | ✗ | 过期时间（秒）——超时后地址失效 |
| `watermark` | ✗ | 水印内容（字符串） |
| `isCopy` | ✗ | 是否防复制（1/0） |
| `viewType` | ✗ | 预览模式：1-canvas 预览，2-高清 |
| `pageStart` / `pageEnd` | ✗ | 预览页起始/终止页（试读） |
| `isShowBar` | ✗ | 是否显示黑条（1/0） |
| `isDownload` | ✗ | 是否支持源文件下载（1/0） |
| `htmlTitle` / `htmlName` | ✗ | 自定义 html 标题 / 预览文件名 |
| `noCache` | ✗ | 是否强制重新转换（1/0） |

**这张参数表就是定价表的实现面**：免费版锁死的「水印/防复制/高清/试读/下载/过期时长」，在付费版全部变成这里的可调参数。换句话说——**产品能力的开关做在预览地址的 query 参数里，再靠签名保证不可篡改**。

## 六、签名机制

- 开发者申请审核通过后获得 `appId` + `appKey`；`appKey` 是签名密钥，泄漏需重置。
- **sign = SDK 根据「当前接口请求路径中所有用到的参数集合（排除 sign 本身）」+ `appKey` 生成**。
- 参数集合格式为「参数名 → 值数组」，多值参数传数组：

```java
// Java SDK 示例（官方原文）
Map<String, String[]> params = new HashMap<>();
params.put("appId", new String[]{"yozo001Test"});
params.put("fileVersionId", new String[]{"yozo001TestFile_1"});
params.put("watermark", new String[]{"yozo"});   // 用到的每个参数都要参与签名
AppAuthenticator authenticator = new UaaAppAuthenticator(UaaConstant.SIGN, null, UaaConstant.APPID);
String sign = authenticator.generateSign("appKey", params);
```

- 注意事项（官方原文）：`multipartFile` 不参与签名；**没用到的参数不要传 null 或空字符串**——即「请求里带了什么参数，签名集合里就得有什么，反之亦然」。
- 官方提供 Java / JS / Python / PHP / C# / Go 六种 SDK；**原文档未公开算法本体**，从示例 sign 为 64 位大写十六进制看属 SHA-256 家族，确切实现以 SDK 源码为准。

## 七、对 magic-doc-view 的启示

1. **标识设计向它看齐**：fileId（逻辑文件，多版本）+ fileVersionId（具体版本）的两层结构，预览/下载/删除版本都锚定版本 id。对照本项目 `gateway/src/repository/schema.rs` 的表结构，值得检查我们是否把「文件」与「版本」分开了。
2. **预览地址签发的参数清单可以直接抄**：`expiration`（时效）、`watermark`（水印）、`isCopy`（防复制）、`pageStart/pageEnd`（试读）、`isDownload`（下载开关）、`noCache`（强制重转）。签发预览地址时把权限与时效编码进 URL，正是 kkFileView 没做好（无鉴权）而永中做对了的部分。
3. **签名必须覆盖全部 query 参数**：否则攻击者可改 `expiration`/`pageEnd` 白嫖。我们签发地址时用 HMAC 对「参数名+值集合」整体签名，与它的全参数签名思路一致。
4. **三方架构对照**：kkFileView 拉远程 URL + 首次同步转码；永中 SaaS 全托管（调用方连转码都不感知）；我们自建 gateway + Redis 队列 + worker 异步转码，介于两者之间——**安全设计（签名、过期、水印）向永中看齐，转码链路走自己的异步队列**。
5. **SaaS 的局限就是自建的立项理由**：免费版 120 秒过期、500 次/天、带广告、文档必须上传到第三方服务器。数据敏感场景（我们项目的场景）只能自建——但它的计费抓手清单（大小/次数/时长/水印/防复制）将来若要内部计费或多租户配额，可照抄这套开关。

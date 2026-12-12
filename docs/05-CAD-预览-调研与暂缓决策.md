# 05 CAD 预览：kkFileView 实现真相、我们的可选路线与暂缓决策

> 调研时间：2026-12-12。背景：kkFileView v5.0.x 发布说明出现「cadviewer 转换」，一度以为 CAD 支持是前端方案，立项前核实实现与授权。
> 结论：**kkFileView 的 CAD 是服务端商业库方案，不是前端方案**；本项目暂缓接入，但 DXF 路线已实测可行，重启时照第四章清单执行。

## 一、kkFileView 的 CAD 到底怎么实现（澄清误解）

### v4.4.0（`references/kkFileView`，本项目参考基线）

- 识别扩展名（`FileType.java:50`）：`dwg / dxf / dwf / iges / igs / dwt / dng / ifc / dwfx / stl / cf2 / plt` 共 12 种，归入 `FileType.CAD`。
- 转换：**服务端进程内**，商业 Java 库 `com.aspose:aspose-cad:23.9`（pom 走 Aspose 自家仓库）。`CadFilePreviewImpl` 下载源文件后调 `FileHandlerService.cadToPdf`：`Image.load` → `CadRasterizationOptions`（背景白、按图元尺寸、`ExportAllLayoutContent`）→ 按配置输出 SVG / PDF / TIF，固定线程池 + `cad.timeout`（默认 90s）超时兜底。
- 前端**没有任何 CAD 专用库**：SVG 用 `svg-pan-zoom.js`、TIF 用 `UTIF.js`、PDF 用现有 pdf.js——都是通用渲染器。
- README 原话（`README.cn.md:407`）：「CAD 引用于 aspose-cad 测试版本 **商用请自行购买**」。

### v5.0.x（上游新增的 "cadviewer"）

- 服务端转换本质不变：aspose-cad 升到 25.10，重构成虚拟线程 + 信号量限流（`CadToPdfService.java`）。
- **新增可选路线**：`cad.conversionmodule=2` 时调外部原生二进制 `cadviewer`（cadviewer.com 的 **AutoXchange**，需单独下载 + 配 SHX 字体目录），产出 svgz/svg/pdf。
- **新增前端 CADViewer JS**（`static/cadviewer/`，951 个文件 15.3MB）：这是 **AutoWebSoftware/TailorMade 的商业产品**（cadviewer.com），授权 key 直接打在 `cvlicense.js` 里（二进制编码的 `cvjsLicenseKey`），目录里没有 LICENSE 文件，kkFileView README 的致谢也没提它——再分发授权状态不明。
- 端到端流程：`CadFilePreviewImpl` → 查转换状态（在转/失败/超时则回 `waiting.ftl` 轮询页）→ 异步启动转换 → 按 preview type 分发模板：tif→tiff.ftl、svg→（conversionmodule=2 才走）cadviewer.ftl、pdf（代码默认值）→pdf.ftl。

**误解澄清**：「前端方案」的印象来自 v5 新增的 cadviewer.ftl 静态目录，但它只是转换完成后的展示层；且它是商业产品，核心转换始终在服务端。

## 二、我们项目的可行性实测（2026-12-12）

| 检查项 | 结果 |
|---|---|
| allinone 镜像内 LibreOffice | 26.8.3.1（Debian 13），**`libreoffice-draw-nogui` 已安装** |
| DXF 导入过滤器 | **存在**：`graphicfilter.xcd` / `main.xcd` 含 `dxf_AutoCAD_Interchange`（Draw 模块，IMPORT ALIEN） |
| DWG 导入过滤器 | **不存在**（全部 `.xcd` 中 0 处 dwg） |
| 真实转换 | kkFileView e2e fixture（232KB DXF，含 HEADER 段）→ `soffice --headless --convert-to pdf` → 22.6KB 合法 PDF（`%PDF-1.7`），秒级完成 |

## 三、路线对比与决策

| 路线 | 范围 | 新增依赖 | 授权 | 工作量 | 判定 |
|---|---|---|---|---|---|
| A. LibreOffice 管线（实测 ✅） | 仅 DXF | **无** | 无 | 小 | **可行，推荐起步** |
| B. ODA File Converter 前置 | DXF + DWG | 原生二进制（免费，但仅 x86_64、官网注册手动下载；本机 arm64 无法验证） | 无 | 中 | DWG 硬需求时再议 |
| C. kkFileView 同款（aspose-cad / CADViewer） | 最广 | JVM 或商业 JS | **商业授权，评估版带水印** | 大 | 走不通 |
| D. 纯前端 `dxf-viewer`（npm/three.js） | 仅 DXF | WebGL 渲染栈 | 无 | 中 | 复杂图纸质量无保障，不选 |

**决策：暂缓**（2026-12-12）。理由：DXF 单独价值有限（多数 CAD 协作场景核心诉求是 DWG），而 DWG 没有免费 + 自托管 + 双架构的方案；等真实业务需求出现再启动。

## 四、重启接入时的执行清单（DXF，路线 A）

照 **转码型格式**的模板做（参考 commit `b80a9df` WPS 家族），不是 OFD 的直通型（`2f52f66`）：

**gateway**
- [ ] `gateway/src/core/config_component.rs` `default_doc_allow_exts()` 加 `dxf`
- [ ] 三个 yaml 的 `doc.allow_exts`：`gateway/config.yaml`、`deployment/allinone/config/gateway.yaml`，以及陈旧的 `deployment/gateway/config/config.yaml`（OFD/WPS 时就漏改了，顺手补齐）
- [ ] `artifact_ext()` 不用动（dxf 默认落 `"pdf"`）；无直通、无新 ext hint
- [ ] 测试：`doc_task_service.rs` 现有 artifact_name 测试旁补一例

**worker**
- [ ] `domain/task.py`：`SUPPORTED_EXTENSIONS` 加 `dxf`（`target_format` 默认分支已是 pdf，不用动）
- [ ] `converter/factory.py`：`OFFICE_EXTENSIONS` 加 `dxf`（soffice 会按 DXF 过滤器用 Draw 打开）
- [ ] `domain/file_type.py`：⚠️ DXF 是文本格式，现有「固定 8 字节魔数表」覆盖不了——`ext_matches("dxf", head)` 需特判：strip 空白后以 `0` + `SECTION` 开头（样例头部 `  0\r\nSECTION\r\n  2\r\nHEADER`）
- [ ] 测试：`tests/test_task.py`（仿 `test_xlsx_targets_html_artifact`）、`test_file_type.py`、`test_direct_convert.py` 各补一例
- [ ] HTTP 直转 `/api/v1/convert`：`CONVERTIBLE_EXTENSIONS` 自动跟随 SUPPORTED_EXTENSIONS，文档字符串补 dxf

**前端**
- [ ] 零改动（产物就是 PDF，走现有 pdf.js viewer）；`HomePage.vue` 的 `FORMATS` 可加「CAD 图纸：DXF · LibreOffice 转换」卡片

**部署/文档**
- [ ] 无新系统依赖；`worker/README.md` 转码表、`CLAUDE.md`、`deployment/allinone/README.md` 的格式清单补 dxf
- [ ] DWG 如将来必须支持：引入 ODA File Converter 的两段转换（DWG→DXF→PDF），仅 amd64 镜像可做，需单独评估

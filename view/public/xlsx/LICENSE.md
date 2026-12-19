# xlsx 阅读器 vendor 来源与许可

本目录为本地打包的 Luckysheet 前端 Excel 渲染器，**vendor 自**
`references/kkFileView/server/src/main/resources/static/xlsx/`
（kkFileView 项目同款资产），拷贝时做了两处调整：

- `expendPlugins/chart/Vue.js` 改名 `vue.js`——luckysheet.umd.js 按小写路径
  动态加载，Linux 容器（allinone 镜像）大小写敏感，不改名会 404
- `fonts/` 只保留 fontawesome 系列文件（`plugins/plugins.css` 引用），
  弃 `new-add/`；`static/css/loading.gif` 是补拷（luckysheet 图表插件按
  `image://static/css/loading.gif` 相对页面根取图，缺了控制台 404）
- 删除无引用的 `demoData/`、`assets/iconfont2`、`assets/monthSelect`、
  `assets/images`

## 文件清单与角色

| 文件 | 角色 |
|------|------|
| `luckysheet.umd.js` | Luckysheet v2.1.13 渲染核心（MIT） |
| `luckyexcel.umd.js` | LuckyExcel：xlsx（OOXML）→ Luckysheet JSON 解析（MIT） |
| `luckyexcel-worker.js` | Web Worker 解析入口（内含 `self.window = self` 补丁，必留） |
| `css/`、`plugins/`、`assets/iconfont/` | Luckysheet 样式/图表插件/图标字体 |
| `expendPlugins/chart/` | chart 插件（vue.js + chartmix UMD） |
| `index.html` | 胶水页（本项目手写，非 vendor）：读 `?file=` 拉流解析渲染 |

## 许可

- Luckysheet、LuckyExcel 均为 mengshukeji 出品，MIT License
  （上游 https://github.com/dream-num/Luckysheet 、
  https://github.com/dream-num/LuckyExcel ，两仓库已归档，官方接棒 Univer）
- 图标字体 `assets/iconfont/` 来自阿里 iconfont，随 Luckysheet 发行分发

注意：LuckyExcel 仅支持 .xlsx（OOXML），不支持老 .xls（BIFF）与 .et（WPS）——
这两类文件不走本渲染器，由 worker LibreOffice → HTML 链路处理（见 docs/06）。

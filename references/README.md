# references/ 参考学习项目收纳区

第三方/参考项目统一放在本目录，**整体不参与版本控制**（根 `.gitignore` 已用 `references/*` + `!references/README.md` 忽略目录内容，只保留本文件）。与主仓库业务无依赖——业务代码在 `gateway/`（Rust）与 `worker/`（Python），这里只用于对照学习，**按需获取，不用不下**。

## 已就位的本地目录

| 目录 | 来源 | 参考价值 |
|------|------|----------|
| `kkFileView/` | 上游 github.com/yidianxinan/kkFileView 的 **v4.4.0** 源码包（Spring Boot，Apache-2.0；`pom.xml` 版本 4.4.0，jodconverter 4.4.6，内置 LibreOffice 7.5.3） | 文档在线预览的成熟实现：格式支持清单、LibreOffice（jodconverter-local）转码链路、POI 处理 Office、预览地址签发与缓存、水印等。对应本项目 gateway 的「上传 → 转码 worker → 签发预览地址」链路设计 |

本地这份是**源码快照**（**不含 `.git`**，无法 `git log` / 对照上游历史）。需要看历史或与上游 diff 时再单独 clone：

```bash
git clone --depth 1 https://github.com/yidianxinan/kkFileView.git references/kkFileView
```

## 新环境按需获取

```bash
# 想看哪个 clone 哪个，例如：
git clone --depth 1 https://github.com/yidianxinan/kkFileView.git references/kkFileView
```

## 维护约定

- 本目录内容**永不入库**；新增参考项目时在本 README 补一行来源
- 参考结论落到主仓库文档（根 `README.md`、`gateway/README.md`、`worker/README.md`），不要把参考项目的代码直接拷进业务目录

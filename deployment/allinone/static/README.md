# 预览页模板目录

gateway 的 `/preview/{task_id}` 接口会读取本目录下的 `preview.html` 作为预览页模板，
运行时替换其中的 `{{STREAM_URL}}` 占位符为 PDF 流式地址后返回。

- 模板由**现场提供**，本目录默认是空的（仓库不内置默认模板）。
- 容器内路径：`/app/gateway/static/preview.html`（compose 以只读方式挂载本目录）。
- 模板里必须保留 `{{STREAM_URL}}` 占位符，否则预览页拿不到 PDF 地址。
- 内网环境请把 pdf.js 与 worker 一并自托管（把 CDN 地址换成同源的 `/static/vendor/...`），
  避免外网不可达时预览页白屏。

如需换到别的路径，启动容器时设置环境变量 `PREVIEW_TEMPLATE_PATH` 即可（指向容器内绝对路径）。

# static 目录（可选挂载）

预览页与首页的前端产物落点。gateway `/preview/{task_id}` 验签后**原样返回**
`preview.html`（无服务端注入），`/` 原样返回 `index.html`（首页）。

- 自备页面需自行从 URL 解析 `task_id` / `expires` / `sign`，再请求流式接口
  `/api/doc/files/{task_id}?expires=&sign=`（同一签名串）获取 PDF。
- 整体替换时：把一份含 `preview.html`（必要时含 `index.html` 与 `assets/`）的目录放进
  `deployment/allinone/static/`，并取消 `docker-compose.yml` 中 static 挂载行的注释。

相关环境变量：`PREVIEW_TEMPLATE_PATH`（预览页路径）、`HOME_TEMPLATE_PATH`（首页路径）。

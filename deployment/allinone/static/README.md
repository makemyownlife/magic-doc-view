# 预览页模板目录

gateway 的 `/preview/{task_id}` 接口会读取 `static/preview.html`（相对 gateway 进程 cwd）作为
预览页模板，运行时替换其中的 `{{STREAM_URL}}` 占位符为 PDF 流式地址后返回。

- **镜像已内置默认模板**（源码 `gateway/static/preview.html`），开箱即用，本目录默认不需要放任何文件。
- 需要替换模板（如自托管 pdf.js）时：把 `preview.html` 放进本目录，并取消 `docker-compose.yml`
  中 static 挂载行的注释（整目录挂载会遮蔽内置默认模板，因此默认不挂载）。
- 模板里必须保留 `{{STREAM_URL}}` 占位符，否则预览页拿不到 PDF 地址。
- 内网环境请把 pdf.js 与依赖一并自托管（把 CDN 地址换成同源的 `/static/vendor/...`），
  避免外网不可达时预览页白屏；此时同样需要启用上面的 static 挂载。

如需换到别的路径，启动容器时设置环境变量 `PREVIEW_TEMPLATE_PATH` 即可（指向容器内绝对路径）。

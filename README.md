# magic-doc-view（魔法预览）

文档预览服务：接收文档上传 → 转码 worker 转为可预览格式 → 签发预览地址。

## 快速开始

```bash
# 1. 构建镜像
cd deployment/allinone
./build.sh

# 2. 启动服务
./restart.sh
```

3. 浏览器打开 <http://localhost:8094/>，看到产品首页：

![首页](docs/images/quickstart-home.png)

4. 点右上角「在线演示」（或 hero 区「开始体验」按钮），粘贴任意文档地址（docx / xlsx / pptx / pdf / ofd，需公网可达），点「预览」即可新窗口看到转码渲染效果：

![在线演示](docs/images/quickstart-demo.png)

## 部署

见 [deployment/README.md](deployment/README.md)。

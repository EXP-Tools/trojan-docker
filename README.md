# trojan-docker

用 Docker Compose 部署 Trojan 服务，通过 HTTPS 后台管理证书、流量、会话和客户端配置。支持域名和公网 IPv4、IPv6，包括只有 IPv6 出口的服务器。

[v1.0.0 Release](https://github.com/EXP-Tools/trojan-docker/releases/tag/v1.0.0) · [查看使用手册](https://github.com/EXP-Tools/trojan-docker/wiki) · [打开在线演示](https://exp-tools.github.io/trojan-docker/)

部署命令、客户端接入、证书续签和常见故障排查都在 Wiki。在线演示已预填 `admin / 123456`，可直接操作浏览器里的示例数据。

运行 `python3 bin/deploy.py` 完成交互式部署，打开命令行给出的管理地址，在「客户端配置」中创建、冻结或删除代理用户，并按用户导出二维码和客户端配置。

## 使用 Docker Hub 镜像

固定版本镜像为 `expm02/trojan-docker:1.0.0`（`linux/amd64`）。新装时下载以下两个文件到同一目录，将环境变量模板重命名为 `.env`，再填写域名或公网 IP 和 Web 管理密码。

[下载 compose.hub.yml](https://github.com/EXP-Tools/trojan-docker/releases/download/v1.0.0/compose.hub.yml) · [下载环境变量模板](https://github.com/EXP-Tools/trojan-docker/releases/download/v1.0.0/default.env.example)

已有部署在原目录将 `gateway` 的 `image` 改为此版本，沿用原项目名、`.env` 和 `state` 卷。 [Docker Hub 安装](https://github.com/EXP-Tools/trojan-docker/wiki#使用-docker-hub-镜像) · [已有部署升级](https://github.com/EXP-Tools/trojan-docker/wiki#已有部署升级-docker-hub-镜像)

使用 `compose.hub.yml` 时，执行以下命令拉取并启动。其他部署沿用自己的 Compose 文件参数。

```bash
docker compose -f compose.hub.yml pull gateway
docker compose -f compose.hub.yml up -d --no-build --wait gateway
```

## 界面截图

以下为在线演示界面，使用示例数据。

![海伦的秘密花园登录页](docs/screenshots/login.jpg)

![代理概况，显示流量、会话及 CPU、内存和磁盘使用率](docs/screenshots/dashboard.png)

![客户端配置，显示代理用户列表、冻结状态及所选用户的客户端二维码](docs/screenshots/client-users.png)

## 海伦的名字由来

登录页的「海伦」取自希腊神话中的特洛伊的海伦，呼应项目使用的 Trojan 协议。[Getty 图像志中的海伦](https://www.getty.edu/cona/CONAIconographyRecord.aspx?iconid=901001020)

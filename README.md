# trojan-docker

用 Docker Compose 部署 Trojan 服务，支持域名、公网 IPv4 和 IPv6，包括只有 IPv6 出口的服务器。

通过 HTTPS 后台管理代理用户、客户端配置、连接会话和证书，查看流量、系统资源、站点连通性和 Vultr 账单。

[下载 v1.1.0](https://github.com/EXP-Tools/trojan-docker/releases/tag/v1.1.0) · [Docker Hub](https://hub.docker.com/r/expm02/trojan-docker/tags) · [使用手册](https://github.com/EXP-Tools/trojan-docker/wiki) · [在线演示](https://exp-tools.github.io/trojan-docker/)

## 界面截图

以下为在线演示界面，使用示例数据。

![海伦的禁书目录登录页](docs/screenshots/login.jpg)

![代理概况，显示流量、会话及 CPU、内存和磁盘使用率](docs/screenshots/dashboard.png)

![客户端配置，显示代理用户列表、冻结状态及所选用户的客户端二维码](docs/screenshots/client-users.png)

## 海伦的名字由来

登录页的「海伦」取自希腊神话中的特洛伊的海伦，呼应项目使用的 Trojan 协议。[Getty 图像志中的海伦](https://www.getty.edu/cona/CONAIconographyRecord.aspx?iconid=901001020)

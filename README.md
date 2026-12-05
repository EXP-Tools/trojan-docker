# trojan-docker

用 Docker Compose 部署 Trojan 服务，通过 HTTPS 后台管理证书、流量、会话和客户端配置。支持域名和公网 IPv4、IPv6，包括只有 IPv6 出口的服务器。

[查看使用手册](https://github.com/EXP-Tools/trojan-docker/wiki) · [打开在线演示](https://exp-tools.github.io/trojan-docker/)

部署命令、客户端接入、证书续签和常见故障排查都在 Wiki。在线演示已预填 `admin / 123456`，可直接操作浏览器里的示例数据。

运行 `python3 bin/deploy.py` 完成交互式部署，打开命令行给出的管理地址，在「客户端配置」中创建、冻结或删除代理用户，并按用户导出二维码和客户端配置。

## 界面截图

以下为在线演示界面，使用示例数据。

![海伦的秘密花园登录页](docs/screenshots/login.jpg)

![代理概况，显示流量、会话及 CPU、内存和磁盘使用率](docs/screenshots/dashboard.png)

![客户端配置，显示代理用户列表、冻结状态及所选用户的客户端二维码](docs/screenshots/client-users.png)

## 海伦的名字由来

登录页的「海伦」取自希腊神话中的特洛伊的海伦，呼应项目使用的 Trojan 协议。[Getty 图像志中的海伦](https://www.getty.edu/cona/CONAIconographyRecord.aspx?iconid=901001020)

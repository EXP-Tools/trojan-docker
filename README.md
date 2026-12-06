# trojan-docker

> 一键部署 Trojan 代理 —— 「海伦の禁書目録」

------

用 Docker Compose 部署 Trojan 服务，支持域名、公网 IPv4 和 IPv6，包括只有 IPv6 出口的服务器。

通过 HTTPS 后台管理代理用户、客户端配置、连接会话和证书，查看流量、系统资源、站点连通性和 Vultr 账单。

[v1.2.0 Release](https://github.com/EXP-Tools/trojan-docker/releases/tag/v1.2.0) · [Docker Hub](https://hub.docker.com/r/expm02/trojan-docker/tags) · [使用手册](https://github.com/EXP-Tools/trojan-docker/wiki) · [在线演示](https://exp-tools.github.io/trojan-docker/)

[下载 compose.hub.yml](https://github.com/EXP-Tools/trojan-docker/releases/download/v1.2.0/compose.hub.yml) · [下载 .env.example](https://github.com/EXP-Tools/trojan-docker/releases/download/v1.2.0/default.env.example)

## 界面截图

以下为在线演示界面，使用示例数据。

![海伦の禁書目録登录页](docs/screenshots/login.jpg)

![代理概况，显示流量、会话及 CPU、内存和磁盘使用率](docs/screenshots/dashboard.png)

![客户端配置，显示代理用户列表、冻结状态及所选用户的客户端二维码](docs/screenshots/client-users.png)


## 代理名字起源

为什么把 Trojan 叫海伦？

Trojan 监听 `443`，普通浏览器发来的 HTTPS 请求会回落给 Nginx，因此旧版需要大家自己在 `8443` 放了一个假站点。

但是反正 HTTPS 都配好了，干脆做个真能用的管理后台。

而管理后台需要登录，可真要是把登录页命名为「Trojan 管理后台」，就真的等着被查水表了。

顺着 Trojan 想到特洛伊，又联想到希腊神话最美的特洛伊少女「海伦」。

但「海伦」只是人的名字，站点登录页还得加个功能名。本来 AI 想了个「海伦的秘密花园」 还配了图，但这个名字有点擦边，不适合用来推广。

Trojan 的功能是科学上网 …… 魔法上网 …… 科学 …… 魔法 …… 《某科学的超电磁炮》《魔法禁书目录》！！！

—— 「海伦の禁書目録」


# trojan-docker

用 Docker Compose 一键构建并启动 Trojan 服务，用 HTTPS 管理后台维护证书、查看流量和控制代理。

[在线操作演示](https://exp-tools.github.io/trojan-docker/) · [使用手册](https://github.com/EXP-Tools/trojan-docker/wiki)

演示页预填 `admin / 123456`，可体验流量统计、会话封禁、证书续签、连通性测试和客户端配置。操作只修改当前浏览器标签页里的示例数据，可随时点「重置演示」。实际部署的管理账号和代理密码在配置服务器时各自设置。

## 海伦的名字由来

为了伪装 8443 页面， web 站点取名「海伦」。

「海伦」取自希腊神话中的特洛伊的海伦（Helen of Troy）。她以美貌闻名，故事与特洛伊战争相连。

Trojan 意为「特洛伊」，名字也就呼应了项目所用的 Trojan 协议。

> [Getty 图像志中的海伦](https://www.getty.edu/cona/CONAIconographyRecord.aspx?iconid=901001020)


## 新服务器部署

1. 在 Debian 或 Ubuntu 服务器上安装 Python 3、Git、Docker Engine 27 或更新版本和 Docker Compose 插件。确认当前 SSH 用户可以运行 `docker info` 和 `docker compose version`。[Debian 安装 Docker](https://docs.docker.com/engine/install/debian/) · [Ubuntu 安装 Docker](https://docs.docker.com/engine/install/ubuntu/)
2. 放行云防火墙和宿主机上的 TCP 80、443、8443，按实际公网地址族配置 IPv4、IPv6 规则。使用域名时，先设置指向服务器的 A 或 AAAA 记录。裸 IP 部署可以只用公网 IPv6。Let's Encrypt 的 HTTP-01 验证需要公网 TCP 80 到达容器。
3. 克隆仓库后运行交互部署脚本。脚本会询问证书模式、域名或公网 IP、IPv6-only 选项、端口，以及代理和 Web 的两套配置。密码输入不回显，回车可分别随机生成。脚本以 `600` 权限创建 `.env`，验证配置、构建镜像并等候服务健康。重复执行时沿用已有 `.env`。

   ```bash
   git clone https://github.com/EXP-Tools/trojan-docker.git
   cd trojan-docker
   python3 bin/deploy.py
   ```

   如果 IPv6-only 服务器无法直接连接 GitHub，在可访问 GitHub 的机器上获取包含部署脚本的版本，运行 `git archive --format=tar.gz -o trojan-docker.tar.gz HEAD`，再用 `scp -6` 上传到服务器并解压到项目目录。确认 SSH 能通过 IPv6 连到服务器后即可部署。脚本为 IPv6-only 主机选用 Linux 宿主机构建网络，并可为运行中的网关启用 DNS64/NAT64。

4. 打开 `https://你的域名:8443/`、`https://公网IPv4:8443/` 或 `https://[公网IPv6]:8443/`，用 Web 账号登录。在后台先检查证书状态，再进入「连通性测试」验证代理出口。也可运行 `docker compose ps` 和 `docker compose exec -T gateway tail -n 80 /var/lib/trojan-gateway/logs/gateway.log` 检查启动及签发进度。

| 端口 | 用途 |
| --- | --- |
| 80 | 默认静态站点和 ACME HTTP-01 验证 |
| 443 | Trojan 入口。普通 HTTPS 访问回落到默认静态站点 |
| 8443 | HTTPS 管理后台 |

Trojan 的 HTTP/1.1 和 HTTP/2 回落都由 Nginx 提供静态站点。可通过 `HTTP_PORT`、`PROXY_PORT`、`ADMIN_PORT` 修改宿主机监听端口，自动签发仍要求外部 80 端口转发到验证入口。

### 账号与手动配置

| 配置 | 用途 |
| --- | --- |
| `ADMIN_USERNAME`、`ADMIN_PASSWORD` | Web 管理后台的登录账号和密码 |
| `PROXY_USERNAME`、`PROXY_PASSWORD` | `PROXY_USERNAME` 用于二维码和分享链接中的客户端配置名称，Trojan 协议以 `PROXY_PASSWORD` 验证连接 |

两套密码必须不同。需要手动部署时，可复制 `.env.example` 为 `.env`，填写上表配置和 `DOMAIN`。裸 IP 部署将 `DOMAIN` 留空并填写 `PUBLIC_IPV4`、`PUBLIC_IPV6` 或两者。含 `$`、`#` 的简单值可用单引号包裹，复杂密码可使用交互脚本生成或写入。Linux 执行 `chmod 600 .env` 后运行 `./bin/run.sh`，Windows PowerShell 运行 `./bin/run.ps1`。只构建镜像可执行对应的 `build` 脚本。

`.env` 在创建容器时读取，修改后重新运行启动脚本即可应用。凭据随容器环境注入，拥有 Docker 管理权限的人可以查看。请保管 `.env` 和证书私钥，并避免将它们提交到 Git。

### 升级旧部署

保留现有 `.env` 中的代理配置和 Compose 项目名。在启动新版前，新增 `ADMIN_USERNAME` 和独立的 `ADMIN_PASSWORD`，然后运行启动脚本。旧代理客户端继续使用原有代理密码，Web 后台使用新配置。已有证书、签发账号和封禁规则随原命名卷保留。若有旧的独立 Compose 工程占用端口，先停止该工程。内置续证接管后可移除旧的续证 cron。

## 证书

默认的 `CERT_MODE=letsencrypt` 会在启动后申请证书，并每 12 小时检查是否进入 30 天续证窗口。已有可用证书时会继续使用，成功签发才会切换。首次签发前会使用临时自签证书，浏览器无法验证其信任链。签发结果也记录在状态卷的 `logs/gateway.log` 中。

裸 IP 模式使用 Let's Encrypt 的短期 IP 证书，约 6 天有效，进入 2 天续证窗口后自动检查并刷新。只填 IPv6 就能签发。填写两种地址时同一张证书覆盖两个 IP，且两个地址的公网 80 端口都需能到达本服务。

自动签发模式可在后台手动「强制续签」，即使证书还没有进入续签窗口，也会向证书机构发起新申请。`./bin/renew_cert.sh` 可手动触发常规检查。

如果已有证书，设置 `CERT_MODE=manual` 并将匹配已配置域名或 IP 的 `fullchain.pem` 和 `privkey.pem` 放到 `cert/`。容器以 UID/GID 10001 运行，Linux 上请为该用户或组赋予所需的目录和文件访问权限，并限制其他宿主机用户读取私钥。替换完两个文件后，在后台点击「重新导入」，或运行 `./bin/renew_cert.sh`。

新证书通过标识、有效期和私钥匹配校验后，Nginx 重载，运行中的 Trojan 进程重启。证书读取或签发失败会保留现用证书。刷新期间后台保持在线，成功切换时已建立的代理会话会断开。

## 管理后台

- 启动、停止或重启 Trojan。停止代理时，后台和证书验证入口继续在线。
- 查看证书来源、到期时间及刷新结果。
- 查看代理入口的累计上下行流量、最近 60 分钟趋势和当前 TCP 会话。统计含 TLS 开销及普通 HTTPS 回落。「清空统计」会重置累计值和趋势，无需断开会话。
- 按会话断开连接，或按来源 IP/CIDR 持久封禁与解除。来源以容器接收到的 TCP 地址为准，经过 NAT 的多个客户端可能共用同一个地址。
- 连接会话页按来源 IP 汇总最近 7 天的接入记录，显示最近连接时间、累计 TCP 次数和国家或地区，可从历史表逐行封禁。接入记录包含扫描和普通 HTTPS 回落。接入历史和归属地都使用本地 SQLite，后台每月下载轻量国家数据，IP 查询在本地完成。[IP Geolocation by DB-IP](https://db-ip.com/db/lite.php)
- 单独启用或关闭 IPv4、IPv6 的代理接入。设置保存在状态卷，关闭某一类会断开匹配的代理会话，后台和证书验证入口继续在线。Docker 网络启用 IPv6，公网访问仍取决于宿主机地址、路由和防火墙。
- 裸 IPv6 部署会优先选择目标网站的 IPv6 地址。使用域名且宿主机只有 IPv6 出口时，可设置 `PREFER_IPV6=1` 启用同样的选择顺序。
- 通过真实 Trojan 连接测试预设站点或输入自定义公网域名，查看 HTTPS 状态和耗时。自定义测试只使用 HTTPS 443。
- 在「客户端配置」为 Shadowrocket、v2rayN 生成二维码和链接，或下载 Linux、Windows 命令行客户端配置。导出的配置含代理密码。左侧「使用手册」链接到本仓库 Wiki。

流量历史只在内存保留 60 个分钟桶，代理流量不写入磁盘缓存。概况页显示缓存和服务日志实际占用，支持强制清理。服务日志在状态卷轮转，最多 3 个文件，每个 5 MiB。每天检查并清理超过 7 天的日志。若网关未运行，可用 `docker compose run --rm --no-deps --entrypoint tail gateway -n 80 /var/lib/trojan-gateway/logs/gateway.log` 从状态卷查看。Certbot 的工作日志在临时文件系统内，任务结束后清理。

证书、签发账号、封禁规则、接入历史和 IP 归属地数据库存放在 Compose 命名卷。正常停止用 `./bin/stop.sh` 或 `./bin/stop.ps1`，命名卷会保留。

### Linux 服务器接入

在后台的「客户端配置」选「Linux 服务器」，选择可从客户端访问的服务地址并下载 `trojan-client.json`。将配置保存到客户端，在 Debian 或 Ubuntu 上执行以下命令。[Trojan 客户端配置说明](https://trojan-gfw.github.io/trojan/config.html)

```bash
sudo apt install trojan ca-certificates curl
chmod 600 trojan-client.json
trojan -c trojan-client.json
```

另开终端运行 `curl --noproxy '' --proxy socks5h://127.0.0.1:1080 https://www.google.com/generate_204`。生成的配置只监听本机，代理服务的证书必须能由客户端信任。使用自有 CA 时，将该 CA 加入客户端信任链。

### Windows 命令行接入

在「客户端配置」选「Windows 命令行」，下载 `trojan-client.json`，与 `trojan.exe` 和 `cacert.pem` 放在同一目录。使用自有 CA 时，将该 CA 的 PEM 证书加入客户端使用的 CA 文件。[Trojan 官方 Windows 发布包](https://github.com/trojan-gfw/trojan/releases/tag/v1.16.0) · [curl 提供的 CA 文件](https://curl.se/docs/caextract.html)

在该目录打开 PowerShell，运行 `.\trojan.exe -c .\trojan-client.json`。另开一个 PowerShell 窗口测试。

```powershell
curl.exe --noproxy localhost --proxy socks5h://127.0.0.1:11080 -I https://www.google.com/generate_204
```

## IPv6-only 出口

在 IPv6-only Linux 宿主机上，`compose.ipv6-build.yml` 让镜像构建步骤使用宿主机网络，运行中的容器仍使用 Compose 网络。需要访问只有 IPv4 的站点时，可添加 `compose.dns64.yml`。交互部署脚本会按所选选项写入 `.env`，手动部署可使用以下配置。

```dotenv
COMPOSE_FILE=docker-compose.yml:compose.ipv6-build.yml:compose.dns64.yml
PREFER_IPV6=1
```

DNS64 文件只为 gateway 容器启用 [nat64.net](https://www.nat64.net/) 的公共解析器，让有原生 IPv6 的域名优先走 IPv6，并为只有 IPv4 的域名补上 NAT64 出口。可用 `DNS64_PRIMARY`、`DNS64_SECONDARY` 覆盖解析器。客户端需将域名交给代理解析，直接指定的 IPv4 地址不经过 DNS64。

## 修改回落站点

编辑 `nginx/html/fallback.html`，然后重新运行启动脚本。后台页面位于 `nginx/admin/`。

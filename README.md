# trojan-docker

用 Docker Compose 一键构建并启动 Trojan 服务，用 HTTPS 管理后台维护证书、查看流量和控制代理。

## 启动

需要 Docker Engine 和 Docker Compose v2。自动签发模式使用 Let's Encrypt HTTP-01 验证，域名必须解析到宿主机，公网 TCP 80 必须能到达容器。默认还会发布 TCP 443 和 8443。

1. 将 `.env.example` 复制为同级的 `.env`，设置 `DOMAIN`、`PROXY_USERNAME`、`PROXY_PASSWORD` 和 `ACME_EMAIL`。密码建议使用随机长密码。含空格、`$` 或 `#` 的值用单引号包裹。Linux 上可用 `chmod 600 .env` 限制文件访问。
2. Linux 运行 `./bin/run.sh`，Windows PowerShell 运行 `./bin/run.ps1`。两个入口都执行 `docker compose up -d --build --wait`。只构建镜像可执行对应的 `build` 脚本。
3. 打开 `https://你的域名:8443/`，用 `.env` 中的用户名和密码登录。Trojan 客户端连接同一域名的 443 端口，使用同一个密码。Trojan 协议只有密码字段，用户名可作为客户端配置名称。

`.env` 由 Compose 在创建容器时读取，更改后重新运行启动脚本即可应用。密码存放在容器环境和启动时生成的内存配置中。拥有 Docker 管理权限的人仍可查看容器环境。

| 端口 | 用途 |
| --- | --- |
| 80 | 默认静态站点和 ACME HTTP-01 验证 |
| 443 | Trojan 入口。普通 HTTPS 访问回落到默认静态站点 |
| 8443 | HTTPS 管理后台 |

Trojan 的 HTTP/1.1 和 HTTP/2 回落都由 Nginx 提供静态站点。可通过 `HTTP_PORT`、`PROXY_PORT`、`ADMIN_PORT` 修改宿主机监听端口，自动签发仍要求外部 80 端口可达。升级旧版本时，先停止旧 Compose 工程以释放端口。新的证书流程接管后，移除旧的续证 cron。部署时生成的 `.env` 和私钥不要提交到 Git。

## 证书

默认的 `CERT_MODE=letsencrypt` 会在启动后申请证书，并每 12 小时检查是否进入 30 天续证窗口。已有可用证书时会继续使用，成功签发才会切换。首次签发前会使用临时自签证书，浏览器无法验证其信任链。签发结果可用 `docker compose logs gateway` 查看。

如果已有证书，设置 `CERT_MODE=manual` 并将匹配 `DOMAIN` 的 `fullchain.pem` 和 `privkey.pem` 放到 `cert/`。容器以 UID/GID 10001 运行，Linux 上请为该用户或组赋予所需的目录和文件访问权限，并限制其他宿主机用户读取私钥。替换完两个文件后，在后台点击「刷新证书」，或运行 `./bin/renew_cert.sh`。自动签发模式也可以用同样方式触发检查。

新证书通过域名、有效期和私钥匹配校验后，Nginx 重载，运行中的 Trojan 进程重启。证书读取或签发失败会保留现用证书。刷新期间后台保持在线，成功切换时已建立的代理会话会断开。

## 管理后台

- 启动、停止或重启 Trojan。停止代理时，后台和证书验证入口继续在线。
- 查看证书来源、到期时间及刷新结果。
- 查看代理入口的累计上下行流量、最近 60 分钟趋势和当前 TCP 会话。统计含 TLS 开销及普通 HTTPS 回落。「清空统计」会重置累计值和趋势，无需断开会话。
- 按会话断开连接，或按来源 IP/CIDR 持久封禁与解除。来源以容器接收到的 TCP 地址为准，经过 NAT 的多个客户端可能共用同一个地址。
- 通过真实 Trojan 连接测试 Google、GitHub、ChatGPT、Claude、Instagram、YouTube 和 Netflix 的 HTTPS 可达性。显示 HTTP 状态，站点限流或拒绝也会单独展示。测试不会登录站点账号。

流量历史只在内存保留 60 个分钟桶，容器重建后自动清零。Docker 容器日志最多轮转 3 份，每份 5 MiB。Certbot 的工作日志在临时文件系统内，任务结束后清理。证书、签发账号与封禁规则存放在 Compose 命名卷。正常停止用 `./bin/stop.sh` 或 `./bin/stop.ps1`，命名卷会保留。

## 修改回落站点

编辑 `nginx/html/fallback.html`，然后重新运行启动脚本。后台页面位于 `nginx/admin/`。

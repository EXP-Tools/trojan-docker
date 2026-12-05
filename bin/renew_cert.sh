#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
docker compose kill --signal SIGUSR1 gateway
printf '%s\n' '已请求刷新证书，结果可在管理后台或容器日志查看。'

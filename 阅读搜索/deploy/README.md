# 部署参考

当前部署配置针对 Linux VPS，资料只包括经筛选的非报纸 PDF。它不会复制 `RMRB`、原有约 15.8 GiB 的全文数据库或 OCR 缓存；服务器会为这批资料新建索引。程序更新与资料、时间轴数据库分开保存。

## 准备资料

在 Windows 项目目录 `阅读搜索` 中运行：

```powershell
python deploy/prepare_corpus.py
```

脚本只复制 `列宁全集`、`马恩全集`、`毛泽东著作与年谱`、`中共党史` 中的 PDF，以及项目上一级目录中的 PDF。它还会准备约 924 MB 的本地模型和著作时间轴数据库。不会复制《人民日报》目录、ZIP/RAR、旧索引数据库或 OCR 缓存。`deploy/corpus-manifest.json` 保存文件大小及 SHA-256。上传后运行 `python3 verify_corpus.py` 校验传输完整性；脚本也会确认目标目录未包含 `RMRB`。

准备后 `deploy/library` 和 `deploy/state` 是部署数据，包含可再生成的副本。不要把 `RMRB` 或整个本地 `data` 目录手动复制到服务器。

## 服务器要求

- 64 位 Ubuntu 22.04/24.04 或同类 Linux，建议 4 核 CPU、8 GB 内存、至少 100 GB SSD；扫描识别和模型速度取决于 CPU。
- 安装 Docker Engine 和 Compose 插件。
- 配置域名 A 记录指向服务器公网 IP；若没有可用 IPv6，不要配置 AAAA 记录。
- 防火墙只需开放 TCP 80/443（以及证书验证所需的出站网络）。不要开放应用 8000、模型 8790 端口。

## 首次启动

1. 将整个 `deploy` 目录传到服务器，例如 `/srv/reading-search/deploy`。确认其中有 `library`、`state/local-ai/Qwen2.5-1.5B-Instruct-Q3_K_M.gguf` 和 `state/timeline.sqlite3`。
2. 在服务器把 `.env.example` 复制为 `.env`，填写真实域名和登录用户名。使用 `docker run --rm -it --entrypoint caddy caddy:2-alpine hash-password` 交互生成 bcrypt 密码哈希，将哈希写入 `DEPLOY_PASSWORD_HASH`；不要把明文密码写进 `.env`。
3. 修改 `Caddyfile` 无需额外配置。将域名的 DNS 生效后，在 `deploy` 目录执行：

```sh
sudo chown -R 10001:10001 state
docker compose --env-file .env -f compose.yaml up -d --build
docker compose --env-file .env -f compose.yaml logs -f app caddy model
```

首次启动后检查 HTTPS 登录、馆藏数量、时间轴和 AI 问答；后台会为所选资料重新提取正文和识别扫描页，可能需要较长时间。若文件系统不区分大小写，确认同名 PDF 不会冲突。

## 更新与备份

- 更新程序：只上传代码并运行 `docker compose --env-file .env -f compose.yaml up -d --build app`。保留 `state`，不要覆盖服务器上的时间轴或全文索引数据库。
- 新增资料：将 PDF 放入服务器 `library` 对应分类目录，再通过界面“更新资料库”触发增量扫描。
- 定期备份 `library` 和 `state`。运行中 SQLite 数据库使用 SQLite 在线备份或停服务后备份；不要只复制 `library.sqlite3` 主文件而遗漏 WAL。
- 部署启用 Caddy Basic Auth 与自动 HTTPS。当前提供单组共享账号；需要个人账号、细粒度权限或访问审计时，应再接入独立身份服务。

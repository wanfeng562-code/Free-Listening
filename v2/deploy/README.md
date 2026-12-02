# 私有 Web 部署

准备 Linux 主机、指向主机的域名以及 Docker Compose。首次启动前，在本地安装 V2 依赖后生成管理员密码哈希与凭据加密密钥：

```powershell
$env:PYTHONPATH = "$PWD/v2/backend"
v2/.venv/Scripts/python.exe -m freelisten --hash-password
v2/.venv/Scripts/python.exe -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

复制 `.env.example` 为 `.env`，填写域名、哈希、密钥；哈希用单引号包围以保留 `$`。保持 `.env` 与加密密钥私有。该文件已被 Git 和 Docker 构建上下文排除。

在项目根目录启动：

```sh
docker compose --project-directory v2/deploy --env-file v2/deploy/.env -f v2/deploy/compose.yaml up --build -d
```

仅 Caddy 暴露 80/443 端口，应用通过内部网络提供服务。Caddy 为域名申请 TLS 证书，浏览器登录使用 Secure、HttpOnly、SameSite=Strict 会话 Cookie。应用没有公共注册入口。

打开 `https://你的域名`，输入管理员密码，分别配置云端 B 站凭据。在设置页签发桌面设备令牌并复制到桌面端；令牌只在签发时显示，之后可以撤销。

部署后检查：

1. 健康检查与 HTTPS 登录正常，未登录时资料接口返回 401。
2. 在该服务器网络上实际验证 B 站搜索、凭据状态、音频解析与进度拖动。
3. 本地文件、下载、转换和视频接口在 Web 模式返回 403。
4. 两个客户端之间新增收藏、编辑歌单、断网重连与删除同步正常。

服务器的 B 站访问结果取决于部署网络及该端凭据。解析与音频转发在云端完成，媒体流量计入主机带宽；应用不长期保存音频缓存。

## 备份与恢复

界面中的资料备份包含媒体元数据、歌单、播放记录及已迁入该数据库的旧下载历史。设置页恢复时会校验文件版本和歌单引用，并显示实际写入、跳过的数量。

完整服务恢复需要同时保留 `app-data` 数据卷和 `.env` 中的加密密钥。停机后备份数据卷，或使用 SQLite 在线备份接口创建一致性副本；恢复前停止容器并保留当前数据卷的副本。完整恢复后重新签发设备令牌。桌面端先清空同步地址并点击关闭同步，再填回地址与新令牌后启用同步，以重置增量游标并进行全量校准；核对生成的歌单冲突副本后再继续编辑。

更新时先备份、构建新镜像，再启动应用；数据库自动升级到代码声明的 Alembic 版本。回退需要同时恢复对应版本的数据卷，避免旧代码读取新结构。

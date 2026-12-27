# ARCP论文讨论班 - 部署指南

本文档汇总了 ARCP 论文讨论班系统的部署方式，包括**传统部署**、**Docker 部署**以及 **Docker 镜像构建与上传**。

## 目录

- [一、传统部署](#一传统部署)
- [二、Docker 部署](#二docker-部署)
- [三、Docker 镜像构建与上传](#三docker-镜像构建与上传)

---

## 从当前公开站升级

1. 暂停旧服务的写入和定时任务，备份整个 `instance/` 目录（含 SQLite 数据库和附件），另行保管环境变量。先用副本演练。回退时停止新版服务，一起恢复旧代码和升级前的备份。
2. 新版首次启动会按姓名匹配原排班和报销归属。每季报销按成员编号限一笔，既有记录的姓名、金额和附件字段保持原样。在后台核对成员年级、公开状态和归属后，再发放个人专属链接。升级不会自动修改排班日期。
3. **上线后手动核对 2025 年 9 月的两次组会。** 在「论文档案」搜索 `HardCore Generation`。如果师朗辰和谭思成仍同在 9 月 12 日，且 9 月 15 日至 21 日没有其他排期，点谭思成的「编辑论文」，只把日期改为 **2025-09-19**，保留题目和附件。师朗辰的 `Disjoint projected enumeration` 保留在 **2025-09-12**。如果已改好就跳过，记录不匹配或目标周已占用时先核实。
4. 清空筛选，在长卷点选这两周，确认月历的 12 日和 19 日分别指向师朗辰、谭思成，论文总数不变。用未登录窗口确认报销明细和邮箱不可见。

升级验收时，在临时数据库中用测试成员验证登录。先打开「组员登录」说明页，再在同一标签页打开完整专属链接。浏览器只会切换 URL 片段，因此登录页需要在首次加载及 `hashchange` 时读取并清除片段。确认地址栏不再显示密钥，点击「进入我的讲解」后可查看个人排班，退出后不再显示编辑入口。此流程已在 Chromium 验证通过。

## 一、传统部署

### 部署前准备

1. 一台运行 Linux/Windows 的服务器
2. Python 3.8+
3. 邮件服务器账号信息

### 1. 安装 uv 并同步依赖

首先在服务器上安装 `uv`（Ruff 团队的超高速包管理器），然后一键同步项目依赖：

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
uv sync
```

### 2. 配置环境变量

将 `instance/.env.example` 复制为 `.env` 并编辑其中的配置：

```bash
cp instance/.env.example .env
```

编辑 `.env` 文件，填入您的实际配置：

```
SECRET_KEY=使用至少32字符的随机密钥并在各进程间保持一致
MAIL_SERVER=您的邮件服务器地址
MAIL_PORT=邮件服务器端口
MAIL_USERNAME=邮箱用户名
MAIL_PASSWORD=邮箱密码
MAIL_DEFAULT_SENDER=发件人邮箱
```

### 3. 初始化数据库

```bash
uv run flask db-init
uv run flask change-password
```

### 4. 使用 Gunicorn 部署（Linux）

可以通过 `uv` 安装 Gunicorn 并运行项目：

```bash
uv pip install gunicorn
```

启动应用：

```bash
uv run gunicorn -w 4 -b 0.0.0.0:5001 wsgi:app
```

### 5. 使用 Waitress 部署（Windows）

Waitress 已包含在项目依赖中，直接启动 [wsgi.py](wsgi.py) 即可：

```bash
uv run python wsgi.py
```

### 6. 配置 Nginx（推荐）

安装 Nginx 并配置反向代理：

```nginx
server {
    listen 80;
    server_name your_domain.com;

    location / {
        proxy_pass http://127.0.0.1:5001;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### 7. 使用 Systemd 管理服务（Linux）

创建服务文件 `/etc/systemd/system/paper-schedule.service`：

```ini
[Unit]
Description=Paper Schedule System
After=network.target

[Service]
User=your_user
WorkingDirectory=/path/to/your/app
ExecStart=/path/to/your/app/.venv/bin/gunicorn -w 4 -b 127.0.0.1:5001 wsgi:app
Restart=always

[Install]
WantedBy=multi-user.target
```

启用并启动服务：

```bash
sudo systemctl enable paper-schedule
sudo systemctl start paper-schedule
```

### 故障排除

如果遇到问题，请检查：

1. 应用日志
2. 确保数据库权限正确
3. 确保邮件服务器配置正确
4. 确保防火墙允许相关端口访问

---

## 二、Docker 部署

### 前置条件

1. 安装 Docker 和 Docker Compose：
   - [Docker 安装指南](https://docs.docker.com/get-docker/)
   - [Docker Compose 安装指南](https://docs.docker.com/compose/install/)

2. 确保以下端口未被占用：
   - 5001：Web 服务端口

### 1. 准备环境变量

将 `instance/.env.example` 复制为 `.env` 并编辑其中的配置：

```bash
cp instance/.env.example .env
```

填入您的实际配置（同上文的环境变量说明）。

### 2. 使用 Docker Compose 启动服务

```bash
docker-compose up -d
```

仓库中的 `docker-compose.yml` 使用预构建镜像 `komqaq/arcp-paper-discussion:latest`。请确认镜像包含目标提交。首次运行会初始化数据库。

### 3. 访问系统

启动成功后，通过浏览器访问：

```
http://localhost:5001
```

访客只读。先在「管理后台 → 内部信息 → 成员管理」核实在册邮箱和报销归属。在启用 HTTPS 的站点设置 `SESSION_COOKIE_SECURE=1`，将 `MEMBER_LOGIN_ORIGIN` 设为本站固定的 HTTPS 地址（仅协议和域名），并配置邮件服务。未设置该地址时只提供管理员私发的链接。更新配置后需重建容器。

组员可在「组员登录」申请一次性邮件链接，15 分钟内有效。仅向唯一匹配的在册邮箱发送。每位组员两次申请至少间隔 2 分钟，滚动 24 小时内每位最多 6 次、全站最多 60 次，撤销登录记录时会清除该成员的计数。邮件投递失败时请检查应用日志和发件配置。管理员也可点击「生成链接」并私发给本人。组员打开完整链接、点击「进入我的讲解」后，即可与管理员共同维护现有排班和公开发表信息。保存后立即公开，管理员可在编辑页恢复单条记录的旧版本。请定期备份数据库和附件。

首次部署或升级旧默认密码时，用 `docker compose exec web flask change-password` 为 `admin` 设置密码。默认密码无法登录。升级前请参阅 README 的数据备份、成员归属及专属链接说明。

### 4. 管理容器

查看日志：

```bash
docker-compose logs -f
```

停止服务：

```bash
docker-compose down
```

重新启动服务：

```bash
docker-compose restart
```

### 数据持久化

系统数据保存在 `./instance` 目录下。请先停止写入，再复制完整目录。

### 系统升级

如已发布新镜像，备份后拉取并启动已发布版本。

```bash
docker compose pull web
docker compose up -d
```

如需使用当前检出的源码，先在部署目录创建 `compose.local.yml`，让 Compose 从本地构建。默认配置只有 `image`，单独传入 `--build` 不会构建本地源码。

```yaml
services:
  web:
    image: arcp-paper-discussion:local
    build: .
```

```bash
docker compose -f docker-compose.yml -f compose.local.yml up -d --build
```

后续管理该版本时沿用这两个 `-f` 参数。完成后按文首升级步骤核对数据。

### 常见问题

1. 如果遇到权限问题，请检查 `instance` 目录的权限
2. 如果邮件发送失败，请检查邮件服务器配置
3. 如果容器无法启动，请查看日志以获取详细错误信息

---

## 三、Docker 镜像构建与上传

### 构建 Docker 镜像

在项目根目录执行以下命令构建 Docker 镜像：

```bash
docker build -t arcp-paper-discussion:latest .
```

构建完成后，可以通过以下命令验证镜像是否创建成功：

```bash
docker images
```

应该能看到名为 `arcp-paper-discussion` 的镜像。

### 推送到 Docker Hub

1. 登录 Docker Hub：

   ```bash
   docker login
   ```

2. 标记镜像（格式为 `用户名/镜像名:标签`）：

   ```bash
   docker tag arcp-paper-discussion:latest 您的用户名/arcp-paper-discussion:latest
   ```

3. 推送镜像：

   ```bash
   docker push 您的用户名/arcp-paper-discussion:latest
   ```

### 推送到私有 Docker 仓库

```bash
docker login 私有仓库地址
docker tag arcp-paper-discussion:latest 私有仓库地址/arcp-paper-discussion:latest
docker push 私有仓库地址/arcp-paper-discussion:latest
```

### 使用推送的镜像

```bash
# 从 Docker Hub 拉取
docker pull 您的用户名/arcp-paper-discussion:latest

# 运行容器
docker run -d -p 5001:5001 -v $(pwd)/instance:/app/instance --env-file .env --name arcp-paper-discussion 您的用户名/arcp-paper-discussion:latest
```

### 使用 GitHub Actions 自动构建和推送

在项目根目录创建 `.github/workflows/docker-build.yml` 文件：

```yaml
name: Docker Build and Push

on:
  push:
    branches: [ main ]
    tags: [ 'v*' ]

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout code
        uses: actions/checkout@v2

      - name: Set up Docker Buildx
        uses: docker/setup-buildx-action@v1

      - name: Login to DockerHub
        uses: docker/login-action@v1
        with:
          username: ${{ secrets.DOCKERHUB_USERNAME }}
          password: ${{ secrets.DOCKERHUB_TOKEN }}

      - name: Build and push
        uses: docker/build-push-action@v2
        with:
          context: .
          push: true
          tags: |
            您的用户名/arcp-paper-discussion:latest
            您的用户名/arcp-paper-discussion:${{ github.ref_name }}
```

注意：您需要在 GitHub 仓库设置中添加 `DOCKERHUB_USERNAME` 和 `DOCKERHUB_TOKEN` 作为 secrets。

### 多架构镜像构建（ARM64/AMD64）

如果需要同时支持多种硬件架构：

```bash
docker buildx create --use
docker buildx build --platform linux/amd64,linux/arm64 -t 您的用户名/arcp-paper-discussion:latest --push .
```

这将创建同时支持 Intel/AMD 处理器和 ARM 处理器的 Docker 镜像。

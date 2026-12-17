# Xray Web Tester (ProxySpeed)

一个可通过 Docker 一键运行的临时 Xray 节点测速 Web 工具。它作为 `xray-core` 客户端连接目标代理节点，测试连通性、延迟和下载速度。

> **临时模式**：不持久化任何配置、历史记录或日志。容器重启/页面刷新后数据即清空。

## 功能

- Web 面板手动填写节点配置，或粘贴分享链接自动解析填充
- 支持协议（MVP）：`VMess` / `VLESS` / `Trojan` / `Shadowsocks`
- 支持常见传输与安全：`tcp` / `ws` / `grpc` / `httpupgrade` / `xhttp` + `tls` / `reality`
- 单节点临时测试：连通性、延迟（min/avg/max）、下载速度（Mbps / MB/s）
- 实时显示测试结果与 xray 日志尾部（敏感信息脱敏）
- 单容器部署，无数据库、无 volume
- GitHub Actions 自动构建并推送 GHCR 多架构镜像（`linux/amd64`, `linux/arm64`）

## 快速开始

### 使用 GHCR 镜像

```bash
docker pull ghcr.io/<owner>/<repo>:latest
docker run --rm -p 8080:8080 ghcr.io/<owner>/<repo>:latest
```

打开浏览器访问：<http://localhost:8080>

### 本地构建

```bash
docker build -t xray-web-tester .
docker run --rm -p 8080:8080 xray-web-tester
```

启用 Web 访问密码：

```bash
docker run --rm -p 8080:8080 -e WEB_PASSWORD='your-password' xray-web-tester
```

页面首次打开会弹出密码输入框；验证通过后密码保存在当前浏览器本地，刷新页面自动解锁。

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `PORT` | `8080` | Web 服务监听端口 |
| `MAX_CONCURRENT_TESTS` | `1` | 最大并发测试数 |
| `DEFAULT_TIMEOUT_SEC` | `60` | 单次测试总超时（秒） |
| `XRAY_LOG_LEVEL` | `warning` | xray 默认日志级别 |
| `ALLOW_INSECURE_TLS_DEFAULT` | `false` | 是否默认允许不安全 TLS（不建议开启） |
| `WEB_PASSWORD` | 空 | Web 访问密码；设置后 API 需要 `X-Access-Password`，页面首次打开会弹出密码框，密码保存在浏览器 localStorage |

## API（无状态）

- `GET /api/health` - 健康检查（含 xray 版本）
- `GET /api/schemas` - 协议/字段 schema
- `POST /api/parse-link` - 解析分享链接并归一化配置
- `POST /api/validate` - 校验配置
- `POST /api/test` - 执行临时测速
- `POST /api/generate-config` - 生成 xray JSON（调试用）

## 安全说明

- xray 测试入站仅绑定 `127.0.0.1` 随机端口
- 不保存节点配置；临时配置文件测试后立即删除
- 日志展示前对密码/UUID/密钥等敏感字段脱敏
- 测速 URL 仅允许 `http(s)`，并限制下载大小与时长
- 建议不要将本工具直接暴露到公网；如需暴露请自行加访问控制

## 开发

后端（FastAPI）：

```bash
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8080
```

前端（Vite）：

```bash
cd frontend
npm install
npm run dev
```

## CI/CD

仓库包含 `.github/workflows/docker-publish.yml`：
- `main` 分支 push / `v*` tag：构建并推送到 GHCR
- PR：仅构建验证不推送
- 多架构：`linux/amd64` + `linux/arm64`

## 许可证

MIT

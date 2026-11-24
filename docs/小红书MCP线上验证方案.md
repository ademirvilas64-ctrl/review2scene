# 小红书 MCP 线上验证方案（独立验证组件）

> **目标**：在独立的 M豆 应用中部署小红书 MCP 组件，验证线上可行性后再决定是否接入主项目。
>
> **隔离原则**：独立申请 M豆 网址，不修改现有线上服务，验证完成后可直接删除。

---

## 一、验证目标

在 mdou2 上部署一个**完全独立**的小红书 MCP 组件，验证五项可行性：

| 验证项 | 通过标准 |
|---|---|
| **扫码登录** | 设置页能显示二维码，手机扫码后显示「已登录」；如果要求二次设备验证导致登不上，算不通过 |
| **登录态保存** | 重启组件后仍是登录状态；过几天再看，记下多久过期 |
| **机房网络** | 连续 50 次「搜索 + 取详情」，成功率不低于 80%，期间没有出现验证码、账号异常提示 |
| **资源占用** | 内存占用 < 500MB，不影响其他组件 |
| **摸底数据** | 每个搜索词实际返回多少篇；笔记链接隔 1 天、7 天还能不能打开 |

**验证结果**：
- ✅ **通过**：继续开发接入主项目
- ❌ **不通过**：讨论替代方案（本机中继等），删除验证组件

---

## 二、组件架构

```
xhs-validation/
├── Dockerfile                    # 小红书 MCP + Chromium 镜像
├── deploy.py                     # 部署脚本
├── validation.py                 # 本地验证脚本
├── .env.example                  # 环境变量示例
└── README.md                     # 使用说明
```

**组件职责**：
- 运行 xiaohongshu-mcp v2.7.4 HTTP 服务
- 提供登录、搜索、详情接口
- 数据目录持久化（登录态、缓存）

---

## 三、实施步骤

### 步骤 1：准备环境（5 分钟）

1. **创建独立工作目录**

```bash
mkdir xhs-validation
cd xhs-validation
```

2. **设置环境变量**

创建 `.env` 文件：

```bash
# 小红书 MCP 访问令牌（随机生成一个）
XHS_AUTH_TOKEN=xhs_test_$(openssl rand -hex 16)
```

3. **安装依赖**

确保已安装：
- Python 3.9+
- Docker（用于本地测试）
- appctl（M豆 命令行工具，已登录）

### 步骤 2：创建 Dockerfile（10 分钟）

创建 `Dockerfile`：

```dockerfile
# 第一阶段：编译 xiaohongshu-mcp
FROM golang:1.21-bookworm AS builder

WORKDIR /build

# 下载源码（如果 GitHub 访问有问题，可以先在本地克隆后 COPY）
RUN apt-get update && apt-get install -y git && \
    git clone --depth 1 --branch v2.7.4 https://github.com/VisActor/xiaohongshu-mcp.git && \
    cd xiaohongshu-mcp && \
    go build -o xhs-mcp ./cmd/server

# 第二阶段：运行环境
FROM debian:bookworm-slim

# 安装 Chromium 及依赖
RUN apt-get update && apt-get install -y \
    chromium \
    chromium-driver \
    fonts-liberation \
    fonts-noto-cjk \
    libasound2 \
    libatk-bridge2.0-0 \
    libatk1.0-0 \
    libatspi2.0-0 \
    libcups2 \
    libdbus-1-3 \
    libdrm2 \
    libgbm1 \
    libgtk-3-0 \
    libnspr4 \
    libnss3 \
    libwayland-client0 \
    libxcomposite1 \
    libxdamage1 \
    libxfixes3 \
    libxkbcommon0 \
    libxrandr2 \
    xdg-utils \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# 复制编译好的二进制
COPY --from=builder /build/xiaohongshu-mcp/xhs-mcp /usr/local/bin/

# 创建数据目录
RUN mkdir -p /app/data && chmod 777 /app/data

WORKDIR /app

# 环境变量
ENV CHROME_BIN=/usr/bin/chromium
ENV HOME=/app/data

EXPOSE 8081

# 启动命令
CMD ["xhs-mcp", "--port=8081", "--data-dir=/app/data"]
```

**说明**：
- 如果 GitHub 访问有问题，可以先本地克隆 xiaohongshu-mcp 仓库，然后改用 `COPY . /build/xiaohongshu-mcp`
- `HOME` 指向 `/app/data`，Chromium 会把登录态存在这里
- 数据目录需要持久化挂载

### 步骤 3：创建部署脚本（15 分钟）

创建 `deploy.py`：

```python
#!/usr/bin/env python3
"""
部署小红书验证组件到 mdou2
"""
import os
import sys
import subprocess
import tarfile
import tempfile
from pathlib import Path

# M豆 配置（替换成你申请的应用名）
APP_NAME = "xhs-validation"  # 应用名称
COMPONENT_NAME = "xhs-mcp"   # 组件名称

def build_context():
    """准备构建上下文"""
    print("📦 准备构建上下文...")
    
    if not Path("Dockerfile").exists():
        print("❌ 找不到 Dockerfile")
        sys.exit(1)
    
    # 创建临时目录
    temp_dir = Path(tempfile.mkdtemp(prefix="xhs-validation-"))
    print(f"   临时目录：{temp_dir}")
    
    # 复制 Dockerfile
    subprocess.run(["cp", "Dockerfile", str(temp_dir)], check=True)
    
    # 打包成 tar.gz
    tarball = temp_dir / "context.tar.gz"
    with tarfile.open(tarball, "w:gz") as tar:
        tar.add("Dockerfile", arcname="Dockerfile")
    
    print(f"✓ 构建上下文已打包：{tarball}")
    return tarball

def deploy():
    """部署到 mdou2"""
    print("🚀 开始部署到 mdou2...\n")
    
    # 1. 检查 appctl 是否已登录
    print("1️⃣ 检查 appctl 登录状态...")
    result = subprocess.run(
        ["appctl", "auth", "status"],
        capture_output=True,
        text=True
    )
    if "not logged in" in result.stdout.lower() or result.returncode != 0:
        print("❌ appctl 未登录，请先执行：appctl auth login")
        sys.exit(1)
    print("✓ appctl 已登录\n")
    
    # 2. 检查 AUTH_TOKEN
    auth_token = os.getenv("XHS_AUTH_TOKEN")
    if not auth_token:
        print("❌ 环境变量 XHS_AUTH_TOKEN 未设置")
        print("   请在 .env 文件中设置或执行：export XHS_AUTH_TOKEN='your-token'")
        sys.exit(1)
    print(f"✓ 找到 AUTH_TOKEN（末 4 位：...{auth_token[-4:]})\n")
    
    # 3. 构建上下文
    tarball = build_context()
    
    # 4. 上传组件
    print(f"\n2️⃣ 上传组件 {COMPONENT_NAME}...")
    upload_cmd = [
        "appctl", "component", "upload",
        "--app", APP_NAME,
        "--name", COMPONENT_NAME,
        "--context", str(tarball),
        "--dockerfile", "Dockerfile"
    ]
    subprocess.run(upload_cmd, check=True)
    print(f"✓ 组件 {COMPONENT_NAME} 已上传\n")
    
    # 5. 部署应用
    print("3️⃣ 部署应用...")
    deploy_cmd = [
        "appctl", "app", "deploy",
        "--name", APP_NAME,
        "--component", COMPONENT_NAME,
        "--port", "8081",
        "--env", f"AUTH_TOKEN={auth_token}",
        "--volume", "/app/data"
    ]
    subprocess.run(deploy_cmd, check=True)
    print(f"✓ 应用 {APP_NAME} 已部署\n")
    
    # 6. 获取访问地址
    print("4️⃣ 获取访问地址...")
    url = f"https://{APP_NAME}--mdou2.modelbest.co"
    print(f"\n✅ 部署完成！")
    print(f"   访问地址：{url}")
    print(f"\n   下一步：运行本地验证脚本")
    print(f"   python validation.py --endpoint {url}\n")

def status():
    """查看应用状态"""
    print(f"📊 查看应用 {APP_NAME} 状态...\n")
    subprocess.run([
        "appctl", "app", "status",
        "--name", APP_NAME
    ])

def delete():
    """删除应用"""
    confirm = input(f"⚠️  确定要删除应用 {APP_NAME}？(yes/no): ")
    if confirm.lower() != "yes":
        print("已取消")
        return
    
    print(f"\n🗑️  删除应用 {APP_NAME}...")
    subprocess.run([
        "appctl", "app", "delete",
        "--name", APP_NAME
    ], check=True)
    print("✓ 已删除\n")

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法：")
        print("  python deploy.py deploy   # 部署应用")
        print("  python deploy.py status   # 查看状态")
        print("  python deploy.py delete   # 删除应用")
        sys.exit(1)
    
    command = sys.argv[1]
    if command == "deploy":
        deploy()
    elif command == "status":
        status()
    elif command == "delete":
        delete()
    else:
        print(f"❌ 未知命令：{command}")
        sys.exit(1)
```

**使用方式**：

```bash
# 部署
python deploy.py deploy

# 查看状态
python deploy.py status

# 删除
python deploy.py delete
```

### 步骤 4：创建验证脚本（20 分钟）

创建 `validation.py`：

```python
#!/usr/bin/env python3
"""
本地运行的小红书 MCP 验证脚本
"""
import sys
import time
import json
import requests
import argparse
from datetime import datetime
from typing import Dict

class XHSValidator:
    def __init__(self, endpoint: str, auth_token: str):
        self.endpoint = endpoint.rstrip('/')
        self.auth_token = auth_token
        self.headers = {"Authorization": f"Bearer {auth_token}"}
        self.report: Dict = {
            "start_time": datetime.now().isoformat(),
            "tests": {}
        }
    
    def _call(self, method: str, path: str, **kwargs) -> requests.Response:
        """调用 API"""
        url = f"{self.endpoint}{path}"
        kwargs.setdefault("headers", self.headers)
        kwargs.setdefault("timeout", 30)
        return requests.request(method, url, **kwargs)
    
    def test_1_login(self) -> bool:
        """验证 1：扫码登录"""
        print("\n" + "="*60)
        print("验证 1：扫码登录")
        print("="*60)
        
        # 检查当前登录状态
        print("1. 检查登录状态...")
        try:
            resp = self._call("GET", "/api/v1/login/status")
            if resp.status_code == 200:
                status = resp.json()
                if status.get("logged_in"):
                    print(f"   ✓ 已登录（用户：{status.get('username', '未知')}）")
                    self.report["tests"]["login"] = {
                        "passed": True,
                        "note": "已有登录态"
                    }
                    return True
        except Exception as e:
            print(f"   ⚠️  检查失败：{e}")
        
        # 获取二维码
        print("\n2. 获取登录二维码...")
        try:
            resp = self._call("GET", "/api/v1/login/qrcode")
            if resp.status_code != 200:
                print(f"   ❌ 获取二维码失败：{resp.status_code}")
                self.report["tests"]["login"] = {
                    "passed": False,
                    "error": f"HTTP {resp.status_code}"
                }
                return False
            
            data = resp.json()
            qr_image = data.get("qrcode")  # base64 图片
            
            print("   ✓ 二维码已生成")
            print(f"\n   请打开小红书 App 扫描二维码（4 分钟内有效）")
            print(f"   二维码 base64 前 50 字符：{qr_image[:50]}...")
            print("\n   💡 提示：可以把 base64 字符串复制到在线工具转成图片")
            
        except Exception as e:
            print(f"   ❌ 获取二维码失败：{e}")
            self.report["tests"]["login"] = {
                "passed": False,
                "error": str(e)
            }
            return False
        
        # 轮询登录状态
        print("\n3. 等待扫码（每 2 秒检查一次，最多 4 分钟）...")
        start = time.time()
        timeout = 240  # 4 分钟
        
        while time.time() - start < timeout:
            try:
                resp = self._call("GET", "/api/v1/login/status")
                if resp.status_code == 200:
                    status = resp.json()
                    if status.get("logged_in"):
                        username = status.get("username", "未知")
                        print(f"\n   ✅ 登录成功！用户：{username}")
                        self.report["tests"]["login"] = {
                            "passed": True,
                            "username": username,
                            "elapsed_seconds": int(time.time() - start)
                        }
                        return True
                
                # 显示进度
                elapsed = int(time.time() - start)
                print(f"   等待中... ({elapsed}s / {timeout}s)", end="\r")
                time.sleep(2)
                
            except Exception as e:
                print(f"\n   ⚠️  检查出错：{e}")
                time.sleep(2)
        
        print(f"\n   ❌ 超时（{timeout}秒内未完成登录）")
        self.report["tests"]["login"] = {
            "passed": False,
            "error": "timeout"
        }
        return False
    
    def test_2_persistence(self) -> bool:
        """验证 2：登录态保存（需要重启组件）"""
        print("\n" + "="*60)
        print("验证 2：登录态保存")
        print("="*60)
        
        print("⚠️  此项验证需要手动重启组件")
        print("   请在 M豆 控制台重启组件，或执行：")
        print("   appctl app restart --name xhs-validation")
        print()
        input("   重启完成后按回车继续 > ")
        
        print("\n检查登录状态...")
        try:
            resp = self._call("GET", "/api/v1/login/status")
            if resp.status_code == 200:
                status = resp.json()
                if status.get("logged_in"):
                    print(f"   ✅ 登录态已保存（用户：{status.get('username')}）")
                    self.report["tests"]["persistence"] = {"passed": True}
                    return True
                else:
                    print("   ❌ 登录态丢失，需要重新登录")
                    self.report["tests"]["persistence"] = {
                        "passed": False,
                        "error": "login state lost"
                    }
                    return False
        except Exception as e:
            print(f"   ❌ 检查失败：{e}")
            self.report["tests"]["persistence"] = {
                "passed": False,
                "error": str(e)
            }
            return False
    
    def test_3_network(self) -> bool:
        """验证 3：机房网络成功率"""
        print("\n" + "="*60)
        print("验证 3：机房网络（50 次搜索 + 详情）")
        print("="*60)
        
        total = 50
        success_count = 0
        failures = []
        
        print(f"\n开始测试（共 {total} 次）...\n")
        
        for i in range(1, total + 1):
            try:
                # 搜索
                search_resp = self._call(
                    "POST",
                    "/api/v1/feeds/search",
                    json={"keyword": "蔚来ES8", "count": 10}
                )
                
                if search_resp.status_code != 200:
                    failures.append(f"#{i} 搜索失败: HTTP {search_resp.status_code}")
                    print(f"   ❌ #{i} 搜索失败")
                    continue
                
                search_data = search_resp.json()
                notes = search_data.get("notes", [])
                
                if not notes:
                    failures.append(f"#{i} 搜索返回空")
                    print(f"   ⚠️  #{i} 搜索返回空")
                    continue
                
                # 取第一篇详情
                note_id = notes[0].get("note_id")
                detail_resp = self._call(
                    "POST",
                    "/api/v1/feeds/detail",
                    json={"note_id": note_id}
                )
                
                if detail_resp.status_code != 200:
                    failures.append(f"#{i} 详情失败: HTTP {detail_resp.status_code}")
                    print(f"   ❌ #{i} 详情失败")
                    continue
                
                success_count += 1
                print(f"   ✓ #{i} 成功")
                
                # 每次间隔 3 秒
                if i < total:
                    time.sleep(3)
                
            except Exception as e:
                failures.append(f"#{i} 异常: {str(e)}")
                print(f"   ❌ #{i} 异常：{e}")
        
        success_rate = success_count / total
        print(f"\n结果：{success_count}/{total} 成功（{success_rate:.1%}）")
        
        passed = success_rate >= 0.8
        self.report["tests"]["network"] = {
            "passed": passed,
            "success_count": success_count,
            "total": total,
            "success_rate": f"{success_rate:.1%}",
            "failures": failures[:5]  # 只记录前 5 个失败
        }
        
        if passed:
            print("   ✅ 通过（≥80%）")
        else:
            print(f"   ❌ 未通过（需要 ≥80%，实际 {success_rate:.1%}）")
        
        return passed
    
    def test_4_memory(self) -> bool:
        """验证 4：资源占用"""
        print("\n" + "="*60)
        print("验证 4：资源占用")
        print("="*60)
        
        print("\n⚠️  此项需要在 M豆 控制台查看内存占用")
        print("   或执行：appctl app metrics --name xhs-validation")
        print()
        
        memory_mb = input("   请输入内存占用（MB）> ")
        
        try:
            memory = float(memory_mb)
            passed = memory < 500
            
            self.report["tests"]["memory"] = {
                "passed": passed,
                "memory_mb": memory,
                "threshold_mb": 500
            }
            
            if passed:
                print(f"   ✅ 通过（{memory}MB < 500MB）")
            else:
                print(f"   ❌ 未通过（{memory}MB ≥ 500MB）")
            
            return passed
            
        except ValueError:
            print("   ⚠️  输入无效，跳过此项")
            self.report["tests"]["memory"] = {
                "passed": None,
                "error": "invalid input"
            }
            return False
    
    def test_5_data_sampling(self) -> bool:
        """验证 5：摸底数据"""
        print("\n" + "="*60)
        print("验证 5：摸底数据")
        print("="*60)
        
        keywords = [
            "蔚来ES8",
            "蔚来ES8 家庭长途",
            "蔚来ES8 家庭短途",
            "蔚来ES8 家庭日常接送",
            "蔚来ES8 工作",
            "蔚来ES8 商务",
            "蔚来ES8 城市休闲",
            "蔚来ES8 户外探索",
            "蔚来ES8 车内独处"
        ]
        
        results = {}
        sample_note_id = None
        
        print("\n搜索 9 个关键词...")
        for kw in keywords:
            try:
                resp = self._call(
                    "POST",
                    "/api/v1/feeds/search",
                    json={"keyword": kw, "count": 20}
                )
                
                if resp.status_code == 200:
                    data = resp.json()
                    notes = data.get("notes", [])
                    count = len(notes)
                    results[kw] = count
                    
                    # 保存一个笔记 ID 用于链接存活测试
                    if count > 0 and not sample_note_id:
                        sample_note_id = notes[0].get("note_id")
                    
                    print(f"   ✓ {kw}: {count} 篇")
                else:
                    results[kw] = 0
                    print(f"   ❌ {kw}: 失败")
                
                time.sleep(3)
                
            except Exception as e:
                results[kw] = 0
                print(f"   ❌ {kw}: {e}")
        
        print(f"\n笔记链接存活测试（笔记ID: {sample_note_id}）")
        print("   请在 1 天、7 天后分别测试链接是否有效")
        print(f"   链接：https://www.xiaohongshu.com/explore/{sample_note_id}")
        
        self.report["tests"]["data_sampling"] = {
            "passed": True,
            "search_results": results,
            "sample_note_id": sample_note_id,
            "note": "需要手动测试链接存活时间"
        }
        
        print("   ✅ 数据已记录\n")
        return True
    
    def run_all(self):
        """运行全部验证"""
        print("\n" + "="*60)
        print("小红书 MCP 线上验证")
        print("="*60)
        print(f"组件地址：{self.endpoint}")
        print(f"开始时间：{self.report['start_time']}\n")
        
        # 运行验证
        results = {
            "login": self.test_1_login(),
            "persistence": self.test_2_persistence(),
            "network": self.test_3_network(),
            "memory": self.test_4_memory(),
            "data_sampling": self.test_5_data_sampling()
        }
        
        # 汇总
        self.report["end_time"] = datetime.now().isoformat()
        self.report["summary"] = {
            "total": len(results),
            "passed": sum(1 for v in results.values() if v),
            "failed": sum(1 for v in results.values() if not v)
        }
        
        # 输出报告
        print("\n" + "="*60)
        print("验证报告")
        print("="*60)
        
        for name, passed in results.items():
            status = "✅ 通过" if passed else "❌ 未通过"
            print(f"  {name:20s} {status}")
        
        print(f"\n总计：{self.report['summary']['passed']}/{self.report['summary']['total']} 通过\n")
        
        # 保存报告
        report_file = f"validation_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        with open(report_file, "w", encoding="utf-8") as f:
            json.dump(self.report, f, ensure_ascii=False, indent=2)
        
        print(f"完整报告已保存：{report_file}\n")
        
        # 结论
        all_passed = all(results.values())
        if all_passed:
            print("🎉 全部验证通过！可以继续开发接入主项目。\n")
        else:
            print("⚠️  存在未通过项，建议讨论替代方案。\n")
        
        return all_passed

def main():
    parser = argparse.ArgumentParser(description="小红书 MCP 线上验证")
    parser.add_argument(
        "--endpoint",
        required=True,
        help="组件访问地址，如 https://xhs-validation--mdou2.modelbest.co"
    )
    parser.add_argument(
        "--auth-token",
        help="访问令牌（不提供则从环境变量 XHS_AUTH_TOKEN 读取）"
    )
    
    args = parser.parse_args()
    
    auth_token = args.auth_token or os.getenv("XHS_AUTH_TOKEN")
    if not auth_token:
        print("❌ 需要提供 --auth-token 或设置环境变量 XHS_AUTH_TOKEN")
        sys.exit(1)
    
    validator = XHSValidator(args.endpoint, auth_token)
    success = validator.run_all()
    
    sys.exit(0 if success else 1)

if __name__ == "__main__":
    main()
```

**使用方式**：

```bash
# 运行验证
python validation.py --endpoint https://xhs-validation--mdou2.modelbest.co
```

### 步骤 5：创建说明文档（5 分钟）

创建 `README.md`：

```markdown
# 小红书 MCP 线上验证

独立验证组件，测试小红书 MCP 在 M豆 机房的可行性。

## 快速开始

### 1. 部署到 M豆

```bash
# 设置环境变量
export XHS_AUTH_TOKEN=xhs_test_$(openssl rand -hex 16)

# 部署
python deploy.py deploy
```

### 2. 运行验证

```bash
python validation.py --endpoint https://xhs-validation--mdou2.modelbest.co
```

### 3. 查看结果

验证完成后会生成 `validation_report_YYYYMMDD_HHMMSS.json`。

## 验证项

1. **扫码登录**：手机扫码能否登录
2. **登录态保存**：重启后是否保持登录
3. **机房网络**：50 次请求成功率 ≥80%
4. **资源占用**：内存 <500MB
5. **摸底数据**：搜索结果数量、链接存活时间

## 清理

```bash
python deploy.py delete
```
```

创建 `.env.example`：

```bash
# 小红书 MCP 访问令牌（随机生成）
XHS_AUTH_TOKEN=your_random_token_here
```

---

## 四、注意事项

### 1. M豆 应用配置

部署时需要确保：
- **数据卷挂载**：`/app/data` 目录必须持久化（登录态存在这里）
- **端口映射**：容器 8081 端口映射到公网
- **环境变量**：`AUTH_TOKEN` 通过环境变量传入
- **资源限制**：建议设置内存上限 1GB

### 2. appctl 命令适配

上面的 `deploy.py` 中的 appctl 命令可能需要根据实际的 M豆 CLI 接口调整。请参考：
- M豆 官方文档
- `appctl --help` 查看可用命令
- 已有的 `deploy/mdou2.py` 中的实现

主要需要确认的命令：
```bash
# 上传组件
appctl component upload ...

# 部署应用
appctl app deploy ...

# 查看状态
appctl app status ...

# 重启应用
appctl app restart ...

# 删除应用
appctl app delete ...
```

### 3. Dockerfile 构建注意

如果 M豆 构建环境访问不了 GitHub：
1. 本地克隆 xiaohongshu-mcp 仓库
2. 修改 Dockerfile，改用 `COPY` 而不是 `git clone`
3. 在 `deploy.py` 的 `build_context()` 中添加：
   ```python
   # 复制 xiaohongshu-mcp 源码
   subprocess.run(["cp", "-r", "../xiaohongshu-mcp", str(temp_dir)], check=True)
   ```

### 4. 验证脚本使用

```bash
# 基本用法
python validation.py --endpoint <组件地址>

# 指定令牌
python validation.py --endpoint <组件地址> --auth-token <令牌>

# 从环境变量读取令牌
export XHS_AUTH_TOKEN=your_token
python validation.py --endpoint <组件地址>
```

### 5. 二维码显示

`validation.py` 返回的是 base64 编码的二维码图片，有两种方式显示：

**方式 1**：在线工具转换
- 复制 base64 字符串
- 打开 https://base64.guru/converter/decode/image
- 粘贴并转换成图片

**方式 2**：本地转换（需安装 PIL）
```python
# 在 validation.py 中添加
from PIL import Image
import base64
import io

img_data = base64.b64decode(qr_image)
img = Image.open(io.BytesIO(img_data))
img.show()
```

---

## 五、预期时间

| 步骤 | 预计耗时 |
|---|---|
| 准备环境与文件 | 15 分钟 |
| 部署到 M豆 | 10 分钟（含构建） |
| 运行验证脚本 | 30 分钟（含手动步骤） |
| **总计** | **约 1 小时** |

---

## 六、验证结果处理

### 全部通过 ✅

1. 保存验证报告
2. 把 `xhs-validation` 组件改名为 `xhs-pool`
3. 继续开发 v4.13 第 1 步（搜索、筛选、抽取）

### 存在问题 ❌

1. 记录具体失败项和数据
2. 讨论替代方案：
   - 本机中继（xiaohongshu-mcp 跑在本机，M豆 通过内网访问）
   - 其他账号池方案
   - 调整限速策略
3. 暂停 v4.13 开发，或改为纯汽车之家方案

---

## 七、常见问题

**Q1：GitHub 访问失败怎么办？**
- 本地先克隆 xiaohongshu-mcp 仓库
- 修改 Dockerfile 改用 COPY

**Q2：M豆 构建超时？**
- 增加构建超时配置
- 或者本地 docker build 后推送镜像

**Q3：登录失败？**
- 检查机房网络是否能访问小红书
- 尝试不同时段（避开高峰期）
- 换一个小红书账号（小号）

**Q4：网络成功率低于 80%？**
- 记录失败的错误类型
- 是否出现验证码或封禁提示
- 考虑调整请求间隔（3 秒 → 5 秒）

---

## 八、文件清单

完整的文件结构：

```
xhs-validation/
├── Dockerfile              # 镜像定义
├── deploy.py              # 部署脚本
├── validation.py          # 验证脚本
├── .env                   # 环境变量（不上传）
├── .env.example           # 环境变量示例
├── README.md              # 使用说明
└── .gitignore             # Git 忽略规则
```

`.gitignore` 内容：
```
.env
__pycache__/
*.pyc
validation_report_*.json
```

---

交给另一个 Agent 开发时，提供：
1. 这份完整文档
2. 独立的 M豆 应用网址（你申请的）
3. `.env` 文件中的 `XHS_AUTH_TOKEN`

验证完成后，根据结果决定是否继续 v4.13 的正式开发。

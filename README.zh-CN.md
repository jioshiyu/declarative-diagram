# declarative-diagram

[English](README.md) | 简体中文

[![ci](https://github.com/jioshiyu/declarative-diagram/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/jioshiyu/declarative-diagram/actions/workflows/ci.yml)
[![pypi](https://img.shields.io/pypi/v/declarative-diagram.svg)](https://pypi.org/project/declarative-diagram/)

只描述**逻辑**，不摆坐标：把 YAML/JSON 里的节点、端口和关系，自动变成
确定性的正交 SVG。布局与布线是派生数据。

```text
diagram/v1  ->  文字测量  ->  ELK 布局  ->  正交布线  ->  SVG
```

![流程图](https://raw.githubusercontent.com/jioshiyu/declarative-diagram/main/docs/assets/showcase-flow.png)

当前版本是 **alpha**。支持流程图、陈氏/Crow's Foot ER、分组、泳道、子流程、
分页、覆盖层和几何门禁。

## 安装

需要 Python 3.10+、Node.js 22+。Python 包**不包含** `elkjs`：

```bash
python -m pip install declarative-diagram
mkdir -p ~/.local/share/ddiag-elk
cd ~/.local/share/ddiag-elk
npm init -y
npm install elkjs@0.12.2
export DDIAG_ELK_HOME="$PWD"
ddiag doctor
```

Windows PowerShell：

```powershell
python -m pip install declarative-diagram
mkdir "$HOME\ddiag-elk"
cd "$HOME\ddiag-elk"
npm init -y
npm install elkjs@0.12.2
$env:DDIAG_ELK_HOME = "$PWD"
ddiag doctor
```

> `examples/` 属于仓库，不包含在 PyPI wheel 里。从 PyPI 安装后想跑示例，请
> clone 仓库，或使用 `trials/first-flow.yaml` 里的自包含 YAML。

## 快速开始

```bash
ddiag check examples/basic/flow.yaml
ddiag render examples/basic/flow.yaml --out flow.svg
ddiag render examples/er/chen.yaml --out er.svg
ddiag batch examples --render --out-dir out/
```

更多示例：`examples/reimbursement/`（外部子流程 + 长 CJK 标签 + ER）、
`examples/acceptance/`（OAuth、HTTP、CI、事故响应、Django auth 等）。

## 能做什么

- 流程图：起止、处理、判断、IO、预定义、文档、准备、子流程、循环、分支
- ER：陈氏、Crow's Foot、弱实体、复合属性、联系属性、基数
- 端口：显式端口/自动推断；正交折线；不穿节点；交叉有预算
- 覆盖层：pin / waypoint / locked
- 分组、容器、泳道、嵌套子流程、外部 `source:`
- 纵向/横向分页、分组断页、实验性页级路由
- `check` 失败不会写出半成品 SVG；确定性输出

## 已知边界

- 任意合法图不保证零交叉；密集图会被门禁拒绝。
- 非单调跨页边、ER 页级路由、嵌套泳道 + 页级路由仍未闭合。
- 不提供 Web 编辑器、Visio/draw.io/Mermaid 导入、自然语言转图。
- `elkjs` 是外部依赖，需要 Node。

## 文档

- [IR](docs/ir.md) · [CLI](docs/cli.md) · [Python API](docs/api.md)
- [错误码](docs/errors.md) · [架构](docs/architecture.md) · [FAQ](docs/faq.md)
- [状态与边界](docs/status.md) · [发布检查单](docs/release.md)

## 许可

Apache-2.0。`elkjs` 以外部 npm 依赖使用，不随 wheel 分发；字体不随包分发。

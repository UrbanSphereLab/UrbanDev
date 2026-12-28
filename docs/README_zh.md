<p align="center">
  <img src="../assets/banner.webp" width="100%" alt="UrbanDev">
</p>

<p align="center">
  <a href="https://github.com/UrbanSphereLab"><img src="https://raw.githubusercontent.com/UrbanSphereLab/.github/main/brand/b-projects.png" height="40" alt="所有项目"></a>
  <a href="../README.md"><img src="https://raw.githubusercontent.com/UrbanSphereLab/.github/main/brand/b-lang_zh.png" height="40" alt="English"></a>
</p>

**UrbanDev 在一座空岛上逐月建起一座三维城市，再让 AI 智能体在里面生活和交易。** 规则智能体在起伏的坡地上修路、选址、盖楼。建成的规划是一份程序可以直接读取的记录，每条道路、每块地、每处高程和完工月份都在里面。三维场地和十二个月的市场游戏都由这份记录生成，参加游戏的是语言模型智能体。

本仓库是技术报告 *UrbanDev: Growing 3D Cities into Worlds for Multi-Agent Play* 的核心代码。

<p align="center"><img src="../assets/growth.webp" width="100%" alt="一号岛第 0、46、97、184 个月，从空山到 233 段道路和 884 栋建筑"></p>
<p align="center"><sub>一号岛第 0、46、97、184 个月，由下面的演示程序绘制。</sub></p>

## 快速开始

只需要 64 位 Python 3.12，不需要 API 密钥、额外下载或游戏引擎。

```sh
python urbandev.py demo
python urbandev.py serve
```

- `demo` 生成一号岛，跑一局脚本对局，并导出地形高程图，以及道路、地基和步道的 GLB 模型，都保存在 `.local/demo/`。
- `serve` 在本机提供结果网页，用浏览器打开 <http://127.0.0.1:18841/pipelines/island/812/>，可以看施工时间轴、地图图层和对局账本。网页展示的是较早的游戏版本，每位玩家带一支 20 人的队伍。

`python urbandev.py test` 运行测试。

## 让你的模型来玩

在报告的游戏里，36 位居民各自做决定。`play` 每次给出一位居民看到的文本，再根据收到的回复逐月结算。

```python
from island_harness.land import generate
from residents.match import make, play

def answer(resident, prompt):
    # 把 prompt 发给模型，返回它的回复
    return '{"action": 0, "message": "hello"}'

results, months = play(make(generate(812), 812), answer)
```

## 重新计算结果

下面三项不需要语言模型，在笔记本电脑上各用几秒钟。

| 结果 | 命令 |
|---|---|
| 23 座岛全部通过坡度、入口和重叠检查 | `python -m experiments.islands` |
| 坡度规则和用地规则各自的作用（表 5） | `python -m experiments.ablation` |
| 规则玩家在两种地图上的得分（表 7） | `python -m experiments.rule_players` |

代码用种子编号称呼岛屿。种子 812、813、814 是报告里的 1、2、3 号岛，900 至 919 是 4 至 23 号岛。

## 目录

| 目录 | 内容 |
|---|---|
| `island_harness` | `land.py` 逐月规划城市，`audit.py` 检查结果。`terrain.py`、`grading.py`、`watershed.py` 和 `site.py` 生成地形、排水和场地网格。`game.py` 和 `evaluate.py` 是演示网页用的早期团队版游戏 |
| `residents` | 报告里的游戏：`game.py` 是市场规则，`match.py` 是座位、提示词和每月流程，`policies.py` 是规则玩家 |
| `experiments` | 上面的三项计算 |
| `web` | `serve` 打开的网页 |
| `tests` | 测试 |

语言模型的回复、建筑模型和 Unreal Engine 场景不在本仓库中。

## 许可

代码的许可尚未确定。

<p align="center"><sub>横幅图依据开放地图数据制作 © OpenStreetMap contributors 及公共机构，详见<a href="https://github.com/UrbanSphereLab/Code2City/blob/main/docs/CREDITS.md">来源与许可</a>。</sub></p>

<!-- family -->
---

<p align="center">
  <a href="https://github.com/UrbanSphereLab"><img src="https://raw.githubusercontent.com/UrbanSphereLab/.github/main/brand/mark-small.svg" height="34" alt="UrbanSphere"></a><br>
  <b><a href="https://github.com/UrbanSphereLab">UrbanSphere</a></b><br>
  <sub><a href="https://github.com/UrbanSphereLab/Code2City/blob/main/docs/README_zh.md">Code2City</a> · <a href="https://github.com/UrbanGround/UrbanGround">UrbanGround</a> · <a href="https://github.com/UrbanSphereLab/UrbanDev/blob/main/docs/README_zh.md">UrbanDev</a> · <a href="https://github.com/UrbanSphereLab/UrbanOdyssey/blob/main/docs/README_zh.md">UrbanOdyssey</a> · <a href="https://github.com/UrbanSphereLab/UrbanBlender/blob/main/docs/README_zh.md">UrbanBlender</a> · <a href="https://github.com/UrbanSphereLab/UrbanSimulation/blob/main/docs/README_zh.md">UrbanSimulation</a> · <a href="https://github.com/UrbanSphereLab/Urban-Last-Exam/blob/main/docs/README_zh.md">Urban Last Exam</a></sub>
</p>

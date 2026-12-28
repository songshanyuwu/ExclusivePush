# 新闻联播 + 天气每日推送

通过 GitHub Actions 定时抓取央视新闻联播文字稿和多城市天气，并使用 PushPlus 或 Server 酱推送。

## 天气数据源

天气脚本为 `weather-new.py`，每个城市按以下顺序查询：

1. **Open-Meteo（主数据源）**：通过城市名地理编码后，获取当前温度、湿度、风向风速和逐日天气预报。无需 API Key。
2. **itboy（备用数据源）**：Open-Meteo 请求失败、地理编码失败或逐日预报数据不完整时，自动请求 itboy 城市天气接口。

推送卡片会标出实际使用的数据源。主源和备用源都不可用时，该城市显示暂无天气数据。

默认城市：济南、蓬莱、东营、北京。可通过 `WEATHER_CITY_CODES` 环境变量修改，城市码使用 itboy 城市码：

```text
101120101,101120504,101121201,101010300
```

## 配置

在 GitHub 仓库的 **Settings → Secrets and variables → Actions** 中配置推送令牌：

| Secret | 用途 |
| --- | --- |
| `PUSHPLUSSCKEY` | PushPlus 推送令牌 |
| `SERVERSCKEY` | Server 酱推送令牌（可选） |

天气查询不需要配置 API Key。

## 定时运行

工作流文件：`.github/workflows/EP-daily-task.yml`。目前按 UTC 21:40 定时排队，约为北京时间次日 05:40；GitHub Actions 的 schedule 可能延迟，也可以在 Actions 页面手动运行。

## 本地预览

安装依赖后设置 PushPlus 令牌，并启用 `PREVIEW=1` 可生成 `weather_preview.html`，不会推送消息：

```bash
pip install -r requirements.txt
export PUSHPLUSSCKEY='你的 PushPlus Token'
PREVIEW=1 python weather-new.py
```

如需只预览指定城市，可设置 `WEATHER_CITY_CODES`，例如：

```bash
WEATHER_CITY_CODES='101120101' PREVIEW=1 python weather-new.py
```

## 项目文件

- `weather-new.py`：天气查询、主备数据源切换和天气卡片推送
- `news_plus.py`：央视新闻联播内容抓取与推送
- `.github/workflows/EP-daily-task.yml`：定时和手动运行工作流
- `requirements.txt`：Python 依赖

## License

MIT License

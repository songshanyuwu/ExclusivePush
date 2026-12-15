# -*- coding: utf-8 -*-
"""
天气推送脚本（v3 · 视觉重构版）

设计目标：
  1. 视觉：深色顶栏 + 按天气类型着色的 Hero + 逐行温度区间条，让「今天冷不冷、
     未来几天怎么走、昼夜温差多大」一眼可读；卡片的圆角、阴影、间距与主次层级统一。
  2. 兼容：微信 WebView 只认内联样式。不使用 <style>、class、JS；表格布局为主、
     inline-block 兜底；不依赖 CSS 变量、媒体查询或动画。
  3. 体积：单条 PushPlus 内容 ≤ 20000 字符（留 300 安全余量）。用「外层继承 +
     属性简写 + 共享标题」压缩重复样式，并保留按「生活指数条数 → 预报天数」逐级降级的超限保护。
  4. 数据源：itboy（主，含多日预报/昨日/空气质量/湿度/风力）+ 心知天气（补充实况与生活指数）。

与旧版完全兼容：对外函数名、环境变量、推送通道、PREVIEW 预览模式、云函数入口均保留。
"""

import json
import logging
import os
import re
import time
from datetime import datetime
from typing import Dict, List, Optional

import requests

# ==================== 配置 ====================

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# 推送通道（环境变量读取，未配置则跳过对应通道）
PUSHPLUSSCKEY = os.environ.get('PUSHPLUSSCKEY')
SERVERSCKEY = os.environ.get('SERVERSCKEY')

# 心知天气（免费版）补充数据源，私钥从环境变量读取，切勿明文写入文件
SENIVERSE_API_KEY = os.environ.get('SENIVERSE_API_KEY')

# itboy 城市编码 -> 心知查询位置。蓬莱在心知免费版无权限(AP010006)，映射至烟台。
SENIVERSE_CITY_MAP = {
    '101120101': 'jinan',     # 济南
    '101120504': 'yantai',    # 蓬莱（心知无该城市，用烟台）
    '101121201': 'dongying',  # 东营
    '101010300': 'beijing',   # 北京
}

DEFAULT_CITY_CODES = '101120101,101120504,101121201,101010300'
# 预报展示天数上限（含昨天/今天/未来三天 = 5 行）
MAX_FORECAST_DAYS = 5

# 生活指数中文名 / 图标 / 展示优先级（免费版仅返回部分，按此顺序取前 N 个）
SUGGESTION_NAMES = {
    "car_washing": "洗车", "dressing": "穿衣", "comfort": "舒适度",
    "sport": "运动", "uv": "紫外线", "travel": "旅游",
    "fishing": "钓鱼", "air_pollution": "空气污染", "allergy": "过敏",
    "umbrella": "雨伞", "flu": "感冒", "air_conditioner": "空调",
    "sunscreen": "防晒", "makeup": "化妆", "traffic": "交通",
    "spiritual": "心情",
}
SUGGESTION_EMOJI = {
    "car_washing": "🚗", "dressing": "👕", "comfort": "😌",
    "sport": "🏃", "uv": "☀️", "travel": "🧳",
    "fishing": "🎣", "air_pollution": "🏭", "allergy": "🤧",
    "umbrella": "☂️", "flu": "🤒", "air_conditioner": "❄️",
    "sunscreen": "🧴", "makeup": "💄", "traffic": "🚦",
    "spiritual": "💗",
}
SUGGESTION_PRIORITY = [
    "dressing", "umbrella", "car_washing", "sport", "flu",
    "uv", "comfort", "travel", "air_pollution", "allergy",
    "traffic", "makeup", "sunscreen", "air_conditioner", "spiritual", "fishing",
]

# 复用一个会话：4 城 × (1 天气 + 3 心知) + 英语 = 17 次请求，keep-alive 省握手
_SESSION = requests.Session()


# ==================== 通用工具 ====================

def _weekday_cn(date_str: str) -> str:
    """'YYYY-MM-DD' -> '周二'，无法解析返回空串。"""
    try:
        return '周' + '一二三四五六日'[datetime.strptime(date_str, '%Y-%m-%d').weekday()]
    except (ValueError, TypeError):
        return ''


def _md(date_str: str) -> str:
    """'YYYY-MM-DD' -> '12月15日'，无法解析返回空串。"""
    try:
        dt = datetime.strptime(date_str, '%Y-%m-%d')
        return f'{dt.month}月{dt.day}日'
    except (ValueError, TypeError):
        return ''


def _temp_num(s) -> str:
    """从 '高温 15℃' / '低温 -6℃' 提取带符号温度字符串，失败返回空串。

    负号必须保留：itboy 的 high/low 是「高温 -1℃」这类中文串，
    旧正则 r'(\\d+)' 会剥掉负号，把 -9 变成 9，表现为低温比高温还高。
    """
    if not s:
        return ''
    m = re.search(r'(-?\d+)', str(s))
    return m.group(1) if m else ''


def _to_int(v) -> Optional[int]:
    """稳妥地把温度字符串/数字转为 int，失败返回 None。"""
    try:
        return int(str(v).strip())
    except (TypeError, ValueError):
        return None


def cond_emoji(cond: str) -> str:
    """天气文字 -> emoji 图标（判定顺序与旧版一致）。"""
    c = cond or ''
    if '雷' in c:
        return '⛈️'
    if '冰雹' in c or '雹' in c:
        return '🌨️'
    if '雪' in c:
        return '🌨️'
    if '雨' in c:
        return '🌧️'
    if '沙' in c or '尘' in c:
        return '🌫️'
    if '雾' in c or '霾' in c:
        return '🌫️'
    if '阴' in c:
        return '☁️'
    if '多云' in c:
        return '⛅'
    if '晴' in c:
        return '☀️'
    return '🌡️'


def weather_theme(cond: str):
    """天气文字 -> Hero 渐变起止色，按天气类型区分配色（配色与旧版一致）。"""
    c = cond or ''
    if '雷' in c:
        return ('#3a4a6b', '#5b6b9e')
    if '冰雹' in c or '雹' in c:
        return ('#2b6cb0', '#4a9bd5')
    if '雪' in c:
        return ('#2b6cb0', '#6fb1e0')
    if '雨' in c:
        return ('#2563a8', '#3b82c4')
    if '沙' in c or '尘' in c:
        return ('#9a7b4f', '#c2a878')
    if '雾' in c or '霾' in c:
        return ('#5a6b7a', '#8e9eab')
    if '阴' in c:
        return ('#5a6b82', '#8696ad')
    if '多云' in c:
        return ('#3b7bd5', '#74a9e8')
    if '晴' in c:
        return ('#f59e0b', '#f97316')
    return ('#4f5bd5', '#7b5bf0')


# ==================== 数据源 ====================

def _get_json(url: str, params: Optional[Dict] = None, timeout: int = 10):
    """GET 并解析 JSON：非 200 或解析失败返回 None，网络异常不外抛。"""
    try:
        r = _SESSION.get(url, params=params, timeout=timeout)
        if r.status_code != 200:
            logger.warning(f'请求失败 [{r.status_code}]: {url}')
            return None
        return r.json()
    except (requests.RequestException, ValueError) as e:
        logger.error(f'请求异常: {url}, {e}')
        return None


def fetch_weather(city_code: str) -> Optional[Dict]:
    """获取单个城市天气（itboy 主数据源），失败返回 None。"""
    url = f'http://t.weather.itboy.net/api/weather/city/{city_code}'
    data = _get_json(url, timeout=15)
    if isinstance(data, dict) and data.get('status') == 200:
        logger.info(f'获取成功: {city_code}')
        return data
    logger.warning(f'itboy 返回异常: {city_code}')
    return None


def fetch_iciba() -> Optional[Dict]:
    """获取每日英语（金山词霸开放接口），失败返回 None。"""
    data = _get_json('http://open.iciba.com/dsapi/', timeout=15)
    if isinstance(data, dict):
        logger.info('获取每日英语成功')
        return data
    logger.warning('获取每日英语失败')
    return None


def fetch_seniverse(location: str) -> Optional[Dict]:
    """获取心知天气（免费版）：实况 + 3 天预报 + 生活指数。未配置/失败返回 None。"""
    if not SENIVERSE_API_KEY:
        logger.warning('未配置 SENIVERSE_API_KEY，跳过心知数据源')
        return None
    if not location:
        return None
    base = 'https://api.seniverse.com/v3'
    common = {'key': SENIVERSE_API_KEY, 'location': location, 'language': 'zh-Hans', 'unit': 'c'}
    payloads = [
        _get_json(f'{base}/weather/now.json', common),
        _get_json(f'{base}/weather/daily.json', {**common, 'days': 3}),
        _get_json(f'{base}/life/suggestion.json', common),
    ]
    firsts = [((p or {}).get('results') or [None])[0] for p in payloads]
    if not any(firsts):
        logger.warning(f'心知天气无返回数据: {location}')
        return None
    result: Dict = {}
    loc_name = next((x.get('location', {}).get('name') for x in firsts if x), None)
    if loc_name:
        result['location_name'] = loc_name
    if firsts[0]:
        result['now'] = firsts[0].get('now', {})
    if firsts[1]:
        result['daily'] = firsts[1].get('daily', [])
    if firsts[2]:
        result['suggestion'] = firsts[2].get('suggestion', {})
    logger.info(f'心知天气获取成功: {location}')
    return result


# ==================== HTML 渲染 ====================

def _section_title(text: str) -> str:
    """小节标题：紫色竖条标记 + 深色粗体，放在所有卡片区块之前统一层级。"""
    return (f'<div style="margin:12px 0 4px;color:#1f2433;font-weight:600;font-size:12px">'
            f'<span style="color:#7c6be6">▎</span>{text}</div>')


def _temp_bar_html(high: str, low: str, t_min: int, t_max: int) -> str:
    """单行温度区间条：浅灰轨道上，按「低~高」在全部展示天的总跨度内定位彩色条。

    彩色条由蓝到橙表示冷到暖；数据缺失返回空串，跨度为零时整条铺满。
    """
    hi, lo = _to_int(high), _to_int(low)
    if hi is None or lo is None:
        return ''
    span = t_max - t_min
    if span <= 0:
        width, left = 100, 0
    else:
        width = max(round((hi - lo) / span * 100), 8)  # 至少 8% 宽，单日温差小也看得见
        left = round((lo - t_min) / span * 100)
        left = max(0, min(left, 100 - width))
    return (f'<div style="height:6px;border-radius:3px;background:#e8edf6">'
            f'<div style="height:6px;width:{width}%;margin-left:{left}%;border-radius:3px;'
            f'background:linear-gradient(90deg,#60a5fa,#fb923c)"></div></div>')


def _forecast_row(label: str, item: Dict, today: bool) -> Dict:
    """把一条 itboy 预报/昨日数据规整为统一行结构。"""
    t = item.get('type', '')
    return {
        'label': label, 'type': t, 'emoji': cond_emoji(t),
        'high': _temp_num(item.get('high', '')),
        'low': _temp_num(item.get('low', '')),
        'today': today,
    }


def _build_forecast(itboy: Optional[Dict], seniverse: Optional[Dict], n_days: int) -> List[Dict]:
    """构建近期天气行：昨天 / 今天 / 明天 / 后天 / 大后天。

    优先 itboy（forecast[0] 即今天）；itboy 数据不足时用心知 daily 兜底。
    返回 [{'label','type','emoji','high','low','today'}, ...]，最多 n_days 行。
    """
    out: List[Dict] = []
    wd = (itboy.get('data') or {}) if isinstance(itboy, Dict) else {}
    fc = wd.get('forecast') or []
    yest = wd.get('yesterday') or {}
    labels = ['今天', '明天', '后天', '大后天']

    if isinstance(yest, Dict) and yest:
        out.append(_forecast_row('昨天', yest, today=False))
    for i, item in enumerate(fc[:4]):
        out.append(_forecast_row(labels[i], item, today=(i == 0)))

    # itboy 数据不足时，用心知 daily 补足后续天数
    if len(out) < n_days and isinstance(seniverse, Dict):
        for d in (seniverse.get('daily') or []):
            if len(out) >= n_days:
                break
            date = d.get('date', '')
            out.append({
                'label': _weekday_cn(date) or _md(date) or date,
                'type': d.get('text_day', ''),
                'emoji': cond_emoji(d.get('text_day', '')),
                'high': _temp_num(d.get('high', '')),
                'low': _temp_num(d.get('low', '')),
                'today': len(out) == 0,
            })

    return out[:n_days]


def city_block_html(itboy: Optional[Dict], seniverse: Optional[Dict], city_label: str,
                    n_sug: int = 4, n_days: int = MAX_FORECAST_DAYS,
                    notice_max: Optional[int] = None) -> str:
    """单城市卡片：天气渐变 Hero + 近期天气表（含温度区间条）+ 贴士 + 生活指数。

    n_sug：生活指数条数（0 表示不展示）；n_days：预报行数上限；
    notice_max：贴士文案字符上限（None 不限制，0 不展示），用于极端超限的末级降级。
    """
    ib_ok = isinstance(itboy, Dict) and bool(itboy)
    city_info = itboy.get('cityInfo', {}) if ib_ok else {}
    wd = (itboy.get('data') or {}) if ib_ok else {}
    fc = wd.get('forecast') or []
    today = fc[0] if fc else {}

    city_name = (f"{city_info.get('parent', '')} {city_info.get('city', '')}".strip()
                 if ib_ok else '') or city_label
    t_type = today.get('type', '')
    quality = wd.get('quality', '') if ib_ok else ''
    shidu = wd.get('shidu', '') if ib_ok else ''
    fx, fl = today.get('fx', ''), today.get('fl', '')
    notice = today.get('notice', '')
    if notice_max is not None and len(notice) > notice_max:
        notice = (notice[:notice_max] + '…') if notice_max > 0 else ''

    sx_now = seniverse.get('now') if isinstance(seniverse, Dict) else None
    sx_temp = sx_now.get('temperature') if isinstance(sx_now, Dict) else None

    # Hero 渐变：按天气类型着色
    gs, ge = weather_theme(t_type)
    hero_bg = f'linear-gradient(135deg,{gs} 0%,{ge} 100%)'

    # 大温度：优先心知实况；无心知时用 itboy 今日最高温兜底
    live = sx_temp is not None
    hero_temp = sx_temp if live else _temp_num(today.get('high', '') if ib_ok else '')
    hero_temp = hero_temp if hero_temp != '' else '—'
    live_html = '<div style="font-size:10px;opacity:.8;margin-top:3px">实况</div>' if live else ''

    meta_items = []
    if fx or fl:
        meta_items.append(f'💨 {fx} {fl}'.strip().replace('  ', ' '))
    if shidu:
        meta_items.append(f'💧 湿度 {shidu}')
    if quality:
        meta_items.append(f'🌫️ {quality}')
    meta = ' · '.join(meta_items) or '数据获取中…'

    # ---------- Hero：左侧城市与天气，右侧大温度 ----------
    hero = (
        f'<div style="background:{hero_bg};padding:14px 16px 12px;color:#fff;border-radius:16px 16px 0 0">'
        f'<table width="100%" cellpadding="0" cellspacing="0" border="0"><tr>'
        f'<td valign="top">'
        f'<div style="font-size:13px;font-weight:600">📍 {city_name}</div>'
        f'<div style="font-size:13px;margin-top:6px;opacity:.95">{cond_emoji(t_type)} {t_type or "—"}</div>'
        f'</td>'
        f'<td align="right" valign="top">'
        f'<div style="font-size:38px;font-weight:700;line-height:1">{hero_temp}°</div>'
        f'{live_html}'
        f'</td>'
        f'</tr></table>'
        f'<div style="margin-top:8px;font-size:11px;opacity:.9">{meta}</div>'
        f'</div>')

    # ---------- 近期天气表：日期 / 天气 / 低温 / 温度区间条 / 高温 ----------
    forecast = _build_forecast(itboy, seniverse, n_days)
    if forecast:
        vals = [v for d in forecast for v in (_to_int(d['high']), _to_int(d['low'])) if v is not None]
        t_min, t_max = (min(vals), max(vals)) if vals else (0, 0)
        head = ('<tr style="color:#9aa0ad;font-size:10px">'
                '<td>日期</td><td>天气</td>'
                '<td style="width:26px">低温</td><td>温度区间</td>'
                '<td style="width:26px">高温</td></tr>')
        rows = []
        for d in forecast:
            if d['today']:
                tr_style = 'background:#eef2ff;font-weight:700'
            else:
                tr_style = 'border-top:1px solid #f1f3f8'
            bar = _temp_bar_html(d['high'], d['low'], t_min, t_max)
            rows.append(
                f'<tr style="{tr_style}">'
                f'<td style="color:#9aa0ad">{d["label"]}</td>'
                f'<td style="white-space:nowrap">{d["emoji"]} {d["type"] or "—"}</td>'
                f'<td style="color:#3498db;font-weight:600">{d["low"] or "—"}°</td>'
                f'<td width="32%">{bar}</td>'
                f'<td style="color:#e74c3c;font-weight:600">{d["high"] or "—"}°</td>'
                f'</tr>')
        section_forecast = (
            _section_title('近期天气')
            + f'<table width="100%" cellpadding="5" cellspacing="0" border="0" '
              f'style="font-size:11px;color:#4b5163;text-align:center;border-collapse:collapse">'
              f'{head}{"".join(rows)}</table>')
    else:
        section_forecast = _section_title('近期天气') + '<div style="color:#9aa0ad">暂无数据</div>'

    # ---------- 今日贴士（itboy notice）----------
    notice_html = ''
    if notice:
        notice_html = (f'<div style="margin-top:8px;padding:7px 10px;background:#fff6e8;'
                       f'border-radius:10px;color:#b45309;line-height:1.5">💡 {notice}</div>')

    # ---------- 生活指数（胶囊标签，按优先级取前 n_sug 个）----------
    sx_sug = seniverse.get('suggestion') if isinstance(seniverse, Dict) else None
    sug_html = ''
    if isinstance(sx_sug, Dict) and n_sug > 0:
        ordered = sorted(sx_sug.keys(),
                         key=lambda k: SUGGESTION_PRIORITY.index(k) if k in SUGGESTION_PRIORITY else 999)
        chips = []
        for key in ordered:
            if len(chips) >= n_sug:
                break
            val = sx_sug[key]
            brief = val.get('brief', '') if isinstance(val, Dict) else ''
            if not brief:
                continue
            chips.append(
                f'<span style="display:inline-block;margin:0 4px 4px 0;padding:2px 7px;'
                f'background:#edf1fb;border-radius:8px;font-size:10px">'
                f'{SUGGESTION_EMOJI.get(key, "•")} {SUGGESTION_NAMES.get(key, key)}·{brief}</span>')
        if chips:
            sug_html = _section_title('生活指数') + '<div>' + ''.join(chips) + '</div>'
    if not sug_html and n_sug > 0:
        sug_html = _section_title('生活指数') + '<div style="color:#9aa0ad">暂无数据</div>'

    body = (f'<div style="background:#fff;padding:10px 14px 12px;font-size:11px;color:#4b5163;line-height:1.4">'
            f'{section_forecast}{notice_html}{sug_html}</div>')

    return (f'<div style="background:#fff;border-radius:16px;overflow:hidden;'
            f'box-shadow:0 4px 14px rgba(20,30,60,.08);margin-bottom:12px">{hero}{body}</div>')


def header_html() -> str:
    """顶部日期条（深色渐变），给整条推送一个日期锚点。"""
    now = datetime.now()
    date_line = f'{now.month}月{now.day}日 {_weekday_cn(now.strftime("%Y-%m-%d"))}'
    return (f'<div style="background:linear-gradient(135deg,#0f172a,#1e3a5f);border-radius:16px;'
            f'padding:14px 16px;margin-bottom:12px;color:#fff">'
            f'<div style="font-size:16px;font-weight:700">🌤️ {date_line} 天气播报</div>'
            f'<div style="font-size:11px;color:#9fb3cc;margin-top:4px">实时天气 · 未来走势 · 生活指数</div>'
            f'</div>')


def iciba_to_html(data: Optional[Dict]) -> str:
    """每日英语 -> 渐变卡；无数据返回空串。"""
    if not data:
        return ''
    return (f'<div style="background:linear-gradient(135deg,#4f46e5,#7c3aed);border-radius:16px;'
            f'padding:14px 16px;color:#fff">'
            f'<div style="font-size:10px;letter-spacing:1px;opacity:.8;margin-bottom:6px">📖 DAILY ENGLISH</div>'
            f'<div style="font-size:14px;font-weight:600;line-height:1.5">{data.get("content", "")}</div>'
            f'<div style="font-size:11px;opacity:.82;margin-top:6px;line-height:1.5">{data.get("note", "")}</div>'
            f'</div>')


def minify_html(html: str) -> str:
    """压缩 HTML：折叠标签间空白，不改变标签内样式与文本。"""
    return re.sub(r'>\s+<', '><', html)


# ==================== 推送通道 ====================

def push_plus(title: str, content: str) -> bool:
    """PushPlus 推送（HTML 模板）。未配置令牌返回 False。"""
    try:
        if not PUSHPLUSSCKEY:
            logger.error('未设置 PUSHPLUSSCKEY')
            return False
        body = json.dumps({
            'token': PUSHPLUSSCKEY, 'title': title,
            'content': content, 'template': 'html'
        }).encode('utf-8')
        response = requests.post('http://www.pushplus.plus/send', data=body,
                                 headers={'Content-Type': 'application/json'}, timeout=10)
        if response.status_code == 200:
            result = response.json()
            if result.get('code') == 200:
                logger.info('PushPlus推送成功')
                return True
            logger.error(f"PushPlus推送失败: {result.get('msg')}")
            return False
        logger.error(f'PushPlus请求失败 [{response.status_code}]')
        return False
    except Exception as e:
        logger.error(f'PushPlus推送异常: {e}')
        return False


def server_push(title: str, content: str) -> bool:
    """Server 酱推送。未配置令牌返回 False。"""
    try:
        if not SERVERSCKEY:
            logger.warning('未设置 SERVERSCKEY，跳过Server酱推送')
            return False
        response = requests.post(
            f'https://sc.ftqq.com/{SERVERSCKEY}.send',
            data={'text': title, 'desp': content.replace('\n', '\n\n')}, timeout=10)
        if response.status_code == 200:
            logger.info('Server酱推送成功')
            return True
        logger.error(f'Server酱推送失败 [{response.status_code}]')
        return False
    except Exception as e:
        logger.error(f'Server酱推送异常: {e}')
        return False


# ==================== 主程序 ====================

# PushPlus 单条推送内容上限（字符）
PUSH_CHAR_LIMIT = 20000
# 安全余量：留 300 字符缓冲，避免边界抖动导致截断
CHAR_SAFE_MARGIN = 300


def _compose(weather_results: List, seniverse_results: List, city_codes: List[str],
             iciba_result: Optional[Dict], n_sug: int, n_days: int,
             notice_max: Optional[int] = None) -> str:
    """按给定的「生活指数条数 / 预报天数 / 贴士上限」组装完整 HTML。"""
    blocks = []
    for i, result in enumerate(weather_results):
        ci = result.get('cityInfo', {}) if isinstance(result, Dict) else {}
        city_label = f"{ci.get('parent', '')} {ci.get('city', '')}".strip() or city_codes[i]
        if not isinstance(result, Dict) or not result:
            logger.error(f'获取城市 {city_codes[i]} 天气失败')
        blocks.append(city_block_html(result, seniverse_results[i], city_label,
                                      n_sug, n_days, notice_max))
    return (f'<div style="background:#eef2f9;padding:12px;'
            f"font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif\">"
            f'{header_html()}{"".join(blocks)}{iciba_to_html(iciba_result)}</div>')


def build_html() -> str:
    """拉取数据并组装完整 HTML（不推送），供预览/测试复用。

    内置超限保护：若组装结果超出 PushPlus 字符上限，按「先减生活指数、再减预报天数、
    最后截断贴士文案」的顺序逐级降级，确保任意输入下都不超限。
    """
    city_codes_str = os.environ.get('WEATHER_CITY_CODES', DEFAULT_CITY_CODES)
    city_codes = [c.strip() for c in city_codes_str.split(',') if c.strip()]
    logger.info(f'将获取 {len(city_codes)} 个城市的天气: {city_codes}')

    weather_results, seniverse_results = [], []
    for code in city_codes:
        weather_results.append(fetch_weather(code))
        sen_loc = SENIVERSE_CITY_MAP.get(code)
        seniverse_results.append(fetch_seniverse(sen_loc) if sen_loc else None)

    iciba_result = fetch_iciba()

    # 降级阶梯：(生活指数条数, 预报天数, 贴士字符上限)，从最完整到最精简
    ladder = [
        (4, 5, None), (3, 5, None), (2, 5, None),
        (0, 5, None), (0, 4, None), (0, 3, None), (0, 2, None),
        (0, 2, 60), (0, 2, 0),
    ]
    budget = PUSH_CHAR_LIMIT - CHAR_SAFE_MARGIN
    for n_sug, n_days, notice_max in ladder:
        html = minify_html(_compose(weather_results, seniverse_results,
                                    city_codes, iciba_result, n_sug, n_days, notice_max))
        if len(html) <= budget:
            if (n_sug, n_days, notice_max) != ladder[0]:
                logger.warning(f'内容超限，已降级：生活指数={n_sug}条 预报={n_days}天 '
                               f'贴士上限={notice_max}')
            return html
    # 极端兜底：全部降级后仍超限，直接返回最小版本
    logger.error('内容严重超限，已降级至最小版本')
    return minify_html(_compose(weather_results, seniverse_results,
                                city_codes, iciba_result, 0, 2, 0))


def main():
    start_time = time.time()
    logger.info('=' * 50)
    logger.info('天气推送脚本启动')
    logger.info('=' * 50)

    full_html = minify_html(build_html())

    # PREVIEW=1 时只写本地预览文件、不推送（用于设计校验）
    if os.environ.get('PREVIEW') == '1':
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'weather_preview.html')
        with open(out, 'w', encoding='utf-8') as f:
            f.write(full_html)
        logger.info(f'[PREVIEW] 已写入 {out}，字符数={len(full_html)}')
        return True

    title = '🌤️ 今日天气播报'
    success = True
    if PUSHPLUSSCKEY and not push_plus(title, full_html):
        success = False
    if SERVERSCKEY and not server_push(title, full_html):
        success = False

    elapsed = time.time() - start_time
    logger.info('=' * 50)
    logger.info(f'执行完成，耗时: {elapsed:.2f}秒，字符数: {len(full_html)}')
    logger.info(f"推送结果: {'成功' if success else '失败'}")
    logger.info('=' * 50)
    return success


if __name__ == '__main__':
    def main_handler(event, context):
        main()
        return '执行完成'

    main()

#!/usr/bin/env python3
"""Non-blocking AI radar derived from the daily report's existing source data."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from html import escape
from pathlib import Path
from typing import Dict, Iterable, List
from urllib.parse import urlsplit, urlunsplit


RADAR_VERSION = "1.0"
AUTHORITY_NAMES = (
    "openai", "anthropic", "claude", "google", "deepmind", "microsoft", "meta", "nvidia",
    "deepseek", "alibaba", "aliyun", "qwen", "moonshot", "kimi", "zhipu", "glm",
    "nature", "science", "hugging face",
)
TOPIC_RULES = {
    "MCP": ("mcp", "model context protocol"),
    "Computer Use": ("computer use", "computer-use", "browser agent"),
    "Agent Memory": ("agent memory", "memory store", "长期记忆", "记忆系统"),
    "Multi-Agent Orchestration": ("multi-agent", "agent team", "orchestration", "多智能体", "编排"),
    "Reasoning Models": ("reasoning model", "深度推理", "推理模型"),
    "AI Coding": ("coding agent", "code agent", "ai coding", "代码智能体", "编程智能体"),
    "RAG / Retrieval": ("rag", "retrieval", "检索增强", "向量检索"),
    "Multimodal": ("multimodal", "多模态", "vision-language", "vla"),
    "World Models": ("world model", "世界模型"),
    "Inference Efficiency": ("inference efficiency", "推理效率", "speculative decoding", "量化"),
}


def _text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _short(value: object, limit: int = 140) -> str:
    text = _text(value)
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _clean_url(value: object) -> str:
    url = _text(value)
    if not url.startswith(("http://", "https://")):
        return ""
    try:
        parts = urlsplit(url)
        return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), "", ""))
    except Exception:
        return url


def _normalized_title(value: object) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", _text(value).lower())


def _signal_key(signal: Dict) -> str:
    basis = _clean_url(signal.get("sourceUrl")) or _normalized_title(signal.get("title"))
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]


def _date(value: object, fallback: str) -> str:
    match = re.search(r"\d{4}-\d{2}-\d{2}", _text(value))
    return match.group(0) if match else fallback


def _number(value: object) -> int:
    match = re.search(r"-?\d+", _text(value).replace(",", ""))
    return int(match.group(0)) if match else 0


def _extract(report: Dict) -> List[Dict]:
    report_date = _text(report.get("date"))
    signals: List[Dict] = []

    def add(kind: str, title: object, source: object, url: object, published: object,
            summary: object, company: object = "", **extra: object) -> None:
        if not _text(title):
            return
        signals.append({
            "signalType": kind,
            "title": _text(title),
            "sourceLabel": _text(source) or "日报来源",
            "sourceUrl": _clean_url(url),
            "publishedAt": _date(published, report_date),
            "companyOrTeam": _text(company) or _text(source),
            "summary": _short(summary) or "该信号已进入日报，建议结合来源查看具体变化。",
            **extra,
        })

    for item in report.get("aiHighlights", []) or []:
        add("blog", item.get("title"), item.get("source"), item.get("link"), item.get("time"),
            item.get("coreIdea") or item.get("value"), item.get("source"))
    for item in report.get("llmModelReleases", []) or []:
        add("model_release", f"{item.get('company', '')} {item.get('model', '')}", item.get("company"),
            item.get("source"), item.get("release_date"), item.get("summary"), item.get("company"),
            version=_text(item.get("version")))
    for item in report.get("latestAiPapers", []) or []:
        add("paper", item.get("title"), item.get("authors") or "AI 论文", item.get("link"),
            item.get("published"), item.get("definition") or item.get("problem") or item.get("value"),
            item.get("authors"))
    for item in report.get("trendProjects", []) or []:
        add("github", item.get("repo"), item.get("source") or "GitHub", item.get("link"), report_date,
            item.get("description") or item.get("highlights") or item.get("why"),
            _text(item.get("repo")).split("/")[0], stars=item.get("currentStars", 0),
            delta7d=item.get("delta7d", item.get("stars7d", 0)))
    for block in report.get("priorityChannelHighlights", []) or []:
        for item in block.get("items", []) or []:
            add("official_update", item.get("title"), block.get("source"), item.get("link"),
                item.get("time"), item.get("summary"), block.get("source"))
    for item in report.get("twitterUpdates", []) or []:
        add("industry", item.get("title"), item.get("source") or "Twitter", item.get("link"),
            item.get("time"), item.get("raw") or item.get("summary"), item.get("source"))
    for item in report.get("brokerReports", []) or []:
        add("industry", item.get("title"), item.get("broker") or "券商研报", item.get("link"),
            item.get("time"), item.get("category"), item.get("broker"))
    ag_ui = report.get("ag_ui", {}) or {}
    if isinstance(ag_ui, dict) and ag_ui.get("repo"):
        add("agent_protocol", ag_ui.get("repo"), "AG-UI / GitHub", ag_ui.get("link"), report_date,
            ag_ui.get("description"), "AG-UI")
    for block in report.get("focusedSignals", []) or []:
        field = block.get("field", "重点领域")
        for item in block.get("items", []) or []:
            add("focused_signal", item.get("title"), item.get("source") or field, item.get("link"),
                item.get("time"), item.get("snippet"), field)
    for block in (report.get("skillTop", {}) or {}).values():
        for item in block.get("items", []) or []:
            add("github_skill", item.get("repo"), item.get("source") or "GitHub", item.get("link"),
                report_date, item.get("highlights") or item.get("why"), block.get("title", "SKILL"),
                stars=item.get("currentStars", 0), delta7d=item.get("delta7d", item.get("stars7d", 0)))
    for item in report.get("wechatTop20", []) or []:
        add("media_signal", item.get("accountName") or item.get("title"), "WeChat Top20",
            item.get("link"), report_date, item.get("summary") or item.get("raw"),
            item.get("accountName") or item.get("title"))
    for item in report.get("topicSummary", []) or []:
        add("emerging_topic", item.get("term"), "今日新词汇", item.get("sourceLink"),
            item.get("firstSeen") or report_date, item.get("definition") or item.get("why"), "跨来源聚合")
    return signals


def _dedupe(signals: Iterable[Dict]) -> List[Dict]:
    kept: List[Dict] = []
    for signal in signals:
        key = _signal_key(signal)
        title = _normalized_title(signal.get("title"))
        if any(
            key == old["signalId"] or (
                min(len(title), len(_normalized_title(old.get("title")))) >= 12
                and SequenceMatcher(None, title, _normalized_title(old.get("title"))).ratio() >= 0.9
            ) for old in kept
        ):
            continue
        signal["signalId"] = key
        kept.append(signal)
    return kept


def _authority(signal: Dict) -> int:
    text = f"{signal.get('sourceLabel', '')} {signal.get('companyOrTeam', '')} {signal.get('sourceUrl', '')}".lower()
    if any(name in text for name in AUTHORITY_NAMES):
        return 95
    if signal.get("signalType") == "paper":
        return 84
    if "github.com" in text:
        return 78
    return 65


def _rank(signals: List[Dict], seen: Dict[str, Dict]) -> List[Dict]:
    technical_clues = ("benchmark", "architecture", "reasoning", "inference", "memory", "mcp", "evaluation",
                       "训练", "推理", "架构", "评测", "记忆", "编排", "协议", "多模态")
    for signal in signals:
        previous = seen.get(signal["signalId"], {})
        count = int(previous.get("count", 0) or 0)
        novelty = 100 if not previous else max(25, 70 - count * 8)
        impact = _authority(signal)
        content = f"{signal.get('title', '')} {signal.get('summary', '')}".lower()
        depth = min(100, 45 + sum(8 for clue in technical_clues if clue in content))
        if signal.get("signalType") == "github":
            trend = min(100, 45 + min(_number(signal.get("delta7d")) // 50, 35) + min(_number(signal.get("stars")) // 5000, 20))
        else:
            trend = 72 if signal.get("signalType") in {"model_release", "paper"} else 60
        score = round(impact * 0.32 + novelty * 0.28 + depth * 0.2 + trend * 0.2)
        signal.update({
            "impactScore": impact, "noveltyScore": novelty, "technicalDepthScore": depth,
            "trendScore": trend, "score": score, "status": "new" if not previous else "continuing",
            "whyItMatters": _short(
                f"{signal.get('companyOrTeam', '该来源')}发布的{signal.get('signalType', '行业')}信号，"
                "兼具来源影响力、技术信息量与后续跟踪价值。", 70),
            "confidence": "high" if signal.get("sourceUrl") and impact >= 80 else "medium",
        })
    return sorted(signals, key=lambda item: (item["score"], item["noveltyScore"]), reverse=True)


def _themes(signals: List[Dict]) -> List[Dict]:
    counts: Counter[str] = Counter()
    links: Dict[str, str] = {}
    for signal in signals:
        text = f"{signal.get('title', '')} {signal.get('summary', '')}".lower()
        for topic, clues in TOPIC_RULES.items():
            if any(clue in text for clue in clues):
                counts[topic] += 1
                links.setdefault(topic, signal.get("sourceUrl", ""))
    return [{"topic": topic, "signalCount": count, "sourceUrl": links.get(topic, ""),
             "reason": f"今日 {count} 条独立信号共同指向该方向。"}
            for topic, count in counts.most_common(3)]


def _select_top_signals(ranked: List[Dict], limit: int = 5) -> List[Dict]:
    """Keep the radar representative of the full daily-report scope."""
    selected: List[Dict] = []
    selected_ids = set()
    preferred_groups = [
        ("model_release",),
        ("blog", "official_update"),
        ("paper",),
        ("github", "github_skill"),
        ("focused_signal", "agent_protocol", "emerging_topic"),
    ]
    for group in preferred_groups:
        candidate = next((item for item in ranked if item.get("signalType") in group), None)
        if candidate and candidate.get("signalId") not in selected_ids:
            selected.append(candidate)
            selected_ids.add(candidate.get("signalId"))
        if len(selected) >= limit:
            return selected
    for item in ranked:
        if item.get("signalId") in selected_ids:
            continue
        selected.append(item)
        selected_ids.add(item.get("signalId"))
        if len(selected) >= limit:
            break
    return selected


def _load(path: Path) -> Dict:
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write(path: Path, data: Dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
    temp.replace(path)


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        handle.write(content)
    temp.replace(path)


def render_ai_radar_html(radar: Dict) -> str:
    """Render a self-contained space-station radar dashboard."""
    date = escape(_text(radar.get("date")))
    stats = radar.get("stats", {}) or {}
    signals = list(radar.get("topSignals", []) or [])[:5]
    themes = list(radar.get("radarThemes", []) or [])[:3]
    distribution = list(radar.get("sourceDistribution", []) or [])[:5]
    if not distribution:
        fallback = Counter(_text(item.get("signalType")) or "other" for item in signals)
        distribution = [{"label": key, "count": value} for key, value in fallback.most_common(5)]

    positions = [(29, 28), (68, 22), (76, 55), (45, 72), (22, 59)]
    blips = []
    signal_cards = []
    detail_panels = []
    for idx, signal in enumerate(signals, start=1):
        x, y = positions[(idx - 1) % len(positions)]
        title = escape(_short(signal.get("title"), 70))
        kind = escape(_text(signal.get("signalType")).replace("_", " ").upper())
        status = "NEW" if signal.get("status") == "new" else "TRACKING"
        status_class = "new" if signal.get("status") == "new" else "tracking"
        score = escape(str(signal.get("score", "--")))
        source_url = escape(_text(signal.get("sourceUrl")))
        source_label = escape(_text(signal.get("sourceLabel")) or "SOURCE")
        summary = escape(_short(signal.get("summary"), 105))
        source_markup = f"<a href='{source_url}' target='_blank' rel='noreferrer'>{source_label}</a>" if source_url else source_label
        trace_button = (
            f"<a class='trace-button' href='{source_url}' target='_blank' rel='noreferrer' "
            f"data-trace='true'>追溯源头 <span>↗</span></a>"
            if source_url else "<span class='trace-button disabled'>来源未提供</span>"
        )
        blips.append(
            f"<button class='blip blip-{idx}' style='--x:{x}%;--y:{y}%' data-signal='{idx}' "
            f"aria-label='信号 {idx}: {title}'><span class='blip-core'></span><span class='blip-label'>"
            f"<b>{idx:02d}</b><em>{kind}</em><small>STR {score}</small></span></button>"
        )
        signal_cards.append(
            f"<article class='signal-card' data-signal='{idx}' tabindex='0'>"
            f"<div class='signal-rank'>{idx:02d}</div><div class='signal-body'><div class='signal-type'>{kind}</div>"
            f"<h3>{title}</h3><p>{summary}</p><div class='signal-card-footer'><div class='signal-source'>SOURCE / {source_markup}</div>"
            f"<button class='detail-trigger' type='button' data-signal='{idx}'>查看详情</button></div></div>"
            f"<div class='signal-score'><span>SCORE</span><strong>{score}</strong>"
            f"<i class='{status_class}'>{status}</i></div></article>"
        )
        detail_panels.append(
            f"<article class='detail-panel' data-detail='{idx}'>"
            f"<div class='detail-index'>CONTACT / {idx:02d}</div><div class='detail-type'>{kind}</div>"
            f"<h2>{title}</h2><div class='detail-meta'>"
            f"<span><b>来源机构</b>{escape(_text(signal.get('companyOrTeam')) or source_label)}</span>"
            f"<span><b>发布时间</b>{escape(_text(signal.get('publishedAt')) or date)}</span>"
            f"<span><b>置信度</b>{escape(_text(signal.get('confidence')).upper() or 'MEDIUM')}</span>"
            f"<span><b>跟踪状态</b>{'首次出现' if signal.get('status') == 'new' else '持续跟踪'}</span></div>"
            f"<section><h3>发生了什么</h3><p>{escape(_text(signal.get('summary')))}</p></section>"
            f"<section><h3>为什么重要</h3><p>{escape(_text(signal.get('whyItMatters')))}</p></section>"
            f"<section><h3>评分依据</h3><div class='score-grid'>"
            f"<div><span>影响力</span><strong>{escape(str(signal.get('impactScore', '--')))}</strong></div>"
            f"<div><span>新颖度</span><strong>{escape(str(signal.get('noveltyScore', '--')))}</strong></div>"
            f"<div><span>技术深度</span><strong>{escape(str(signal.get('technicalDepthScore', '--')))}</strong></div>"
            f"<div><span>趋势热度</span><strong>{escape(str(signal.get('trendScore', '--')))}</strong></div></div></section>"
            f"<div class='detail-actions'>{trace_button}<span class='source-domain'>{source_label}</span></div>"
            f"</article>"
        )

    theme_cards = []
    for idx, theme in enumerate(themes, start=1):
        topic = escape(_short(theme.get("topic"), 34))
        count = escape(str(theme.get("signalCount", 0)))
        reason = escape(_short(theme.get("reason"), 64))
        theme_cards.append(
            f"<article class='theme-card'><div class='hex'>{idx:02d}</div><div><span>SECTOR {idx}</span>"
            f"<h3>{topic}</h3><p>{reason}</p></div><strong>{count}</strong></article>"
        )
    if not theme_cards:
        theme_cards.append("<article class='theme-card empty'><div class='hex'>--</div><div><span>SECTOR</span><h3>等待有效主题</h3><p>下一轮信号将自动填充。</p></div></article>")

    total_sources = max(1, sum(int(item.get("count", 0) or 0) for item in distribution))
    source_bars = []
    for item in distribution:
        label = escape(_text(item.get("label")) or "OTHER")
        count = int(item.get("count", 0) or 0)
        percent = round(count / total_sources * 100)
        source_bars.append(
            f"<div class='source-bar'><div><span>{label.upper()}</span><strong>{count}</strong></div>"
            f"<i><b style='width:{percent}%'></b></i></div>"
        )

    return f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>AI RADAR / {date}</title>
  <style>
    :root {{ --void:#03090d; --panel:#07131a; --line:#173845; --cyan:#58e7ff; --cyan2:#00a7c4; --ice:#d8f7ff; --muted:#6f9dac; --amber:#ffbd4a; --danger:#ff6c4c; }}
    * {{ box-sizing:border-box; }}
    html {{ background:#010507; }}
    body {{ margin:0; min-height:100vh; color:var(--ice); font-family:"Avenir Next","DIN Alternate","PingFang SC",sans-serif; background:radial-gradient(circle at 42% 36%,#0b2530 0,transparent 32%),linear-gradient(135deg,#02070a,#061219 60%,#02080b); overflow-x:hidden; }}
    body::before {{ content:""; position:fixed; inset:0; pointer-events:none; opacity:.2; background-image:linear-gradient(rgba(88,231,255,.08) 1px,transparent 1px),linear-gradient(90deg,rgba(88,231,255,.08) 1px,transparent 1px); background-size:42px 42px; mask-image:radial-gradient(circle at center,#000,transparent 84%); }}
    body::after {{ content:""; position:fixed; inset:0; pointer-events:none; background:repeating-linear-gradient(0deg,transparent 0 3px,rgba(255,255,255,.018) 4px); mix-blend-mode:screen; }}
    .station {{ width:min(1880px,100%); min-height:100vh; margin:auto; padding:22px; display:grid; grid-template-columns:190px minmax(520px,1fr) minmax(350px,480px); grid-template-rows:auto 1fr auto; gap:14px; position:relative; z-index:1; }}
    .station::before {{ content:""; position:absolute; inset:10px; border:1px solid rgba(88,231,255,.22); clip-path:polygon(0 0,96% 0,100% 4%,100% 96%,96% 100%,4% 100%,0 96%); pointer-events:none; }}
    header {{ grid-column:1/-1; display:flex; align-items:flex-end; justify-content:space-between; padding:14px 22px 18px; border-bottom:1px solid var(--line); }}
    .brand h1 {{ margin:0; font-size:clamp(2.2rem,4vw,4.7rem); letter-spacing:.08em; line-height:.86; font-weight:700; text-shadow:0 0 28px rgba(88,231,255,.25); }}
    .brand p {{ margin:13px 0 0; color:var(--cyan); letter-spacing:.26em; font-size:.8rem; }}
    .system-status {{ text-align:right; color:var(--muted); font-family:ui-monospace,SFMono-Regular,Menlo,monospace; font-size:.75rem; line-height:1.8; }}
    .system-status b {{ color:var(--cyan); font-weight:500; }}
    .telemetry {{ display:grid; gap:10px; align-content:start; }}
    .telemetry-title,.panel-title {{ color:var(--cyan); letter-spacing:.16em; font-size:.74rem; font-weight:700; display:flex; align-items:center; gap:9px; }}
    .telemetry-title::before,.panel-title::before {{ content:""; width:18px; height:2px; background:var(--cyan); box-shadow:0 0 10px var(--cyan); }}
    .metric {{ padding:16px 14px; background:linear-gradient(145deg,rgba(10,29,37,.94),rgba(4,14,20,.9)); border:1px solid var(--line); position:relative; overflow:hidden; }}
    .metric::after {{ content:""; position:absolute; left:0; bottom:0; width:42%; height:2px; background:var(--cyan); box-shadow:0 0 12px var(--cyan); }}
    .metric span {{ color:var(--muted); font-size:.68rem; letter-spacing:.15em; }}
    .metric strong {{ display:block; margin-top:8px; font:600 2rem/1 ui-monospace,SFMono-Regular,monospace; color:var(--cyan); }}
    .metric small {{ display:block; margin-top:9px; color:#4b7b8a; font:500 .63rem/1.4 ui-monospace,SFMono-Regular,monospace; }}
    .radar-shell {{ min-height:660px; display:grid; place-items:center; position:relative; overflow:hidden; border:1px solid rgba(88,231,255,.14); background:radial-gradient(circle,rgba(7,42,52,.45),rgba(1,8,12,.5) 67%,rgba(0,0,0,.65)); }}
    .radar-shell::before {{ content:"RADAR ARRAY / ACTIVE"; position:absolute; top:16px; left:18px; color:var(--muted); letter-spacing:.2em; font-size:.62rem; }}
    .radar {{ width:min(92%,760px); aspect-ratio:1; border-radius:50%; position:relative; border:1px solid rgba(88,231,255,.55); background:repeating-radial-gradient(circle,transparent 0 11.8%,rgba(88,231,255,.2) 12%,transparent 12.35%),repeating-conic-gradient(from 0deg,rgba(88,231,255,.22) 0 .35deg,transparent .35deg 15deg),radial-gradient(circle,rgba(0,155,183,.12),transparent 68%); box-shadow:0 0 0 8px rgba(10,41,51,.65),0 0 0 10px rgba(88,231,255,.22),inset 0 0 65px rgba(0,183,217,.16),0 0 70px rgba(0,183,217,.12); }}
    .radar::before,.radar::after {{ content:""; position:absolute; background:rgba(88,231,255,.42); }}
    .radar::before {{ width:100%; height:1px; top:50%; left:0; }} .radar::after {{ height:100%; width:1px; left:50%; top:0; }}
    .sweep {{ position:absolute; inset:0; border-radius:50%; background:conic-gradient(from -18deg,transparent 0 300deg,rgba(0,219,255,.03) 314deg,rgba(88,231,255,.48) 355deg,rgba(156,247,255,.9) 359deg,transparent 360deg); animation:scan 8s linear infinite; filter:drop-shadow(0 0 8px var(--cyan)); }}
    .hub {{ position:absolute; width:14px; height:14px; border:2px solid var(--cyan); border-radius:50%; left:50%; top:50%; translate:-50% -50%; background:#d8fbff; box-shadow:0 0 22px var(--cyan); z-index:3; }}
    .blip {{ position:absolute; left:var(--x); top:var(--y); translate:-50% -50%; width:24px; height:24px; padding:0; border:0; border-radius:50%; background:transparent; cursor:pointer; z-index:4; color:var(--ice); }}
    .blip-core {{ position:absolute; inset:6px; border-radius:50%; background:var(--ice); box-shadow:0 0 8px 3px var(--cyan),0 0 24px 8px rgba(88,231,255,.55); animation:pulse 2.2s ease-in-out infinite; }}
    .blip::before {{ content:""; position:absolute; inset:-5px; border:1px solid rgba(88,231,255,.65); border-radius:50%; animation:ping 2.2s ease-out infinite; }}
    .blip-label {{ position:absolute; left:28px; top:-12px; min-width:150px; text-align:left; pointer-events:none; text-shadow:0 2px 5px #000; }}
    .blip-label b {{ color:var(--ice); font:500 .72rem ui-monospace,monospace; }} .blip-label em,.blip-label small {{ display:block; font-style:normal; }}
    .blip-label em {{ color:var(--cyan); font-size:.62rem; letter-spacing:.08em; margin:3px 0; }} .blip-label small {{ color:var(--muted); font-size:.57rem; }}
    .blip.active .blip-core,.blip:hover .blip-core {{ background:var(--amber); box-shadow:0 0 10px 4px var(--amber),0 0 30px 10px rgba(255,189,74,.4); }}
    .intel {{ display:flex; flex-direction:column; gap:10px; min-width:0; }}
    .intel-head {{ display:flex; justify-content:space-between; align-items:center; padding:2px 4px 9px; border-bottom:1px solid var(--line); }} .intel-head small {{ color:var(--muted); font:500 .6rem ui-monospace,monospace; }}
    .signal-card {{ display:grid; grid-template-columns:48px 1fr 66px; gap:12px; min-height:112px; padding:14px 12px; border:1px solid var(--line); background:linear-gradient(110deg,rgba(8,25,33,.96),rgba(5,16,22,.86)); transition:.25s ease; outline:none; }}
    .signal-card:hover,.signal-card.active,.signal-card:focus-visible {{ border-color:var(--cyan); translate:-4px 0; box-shadow:0 0 22px rgba(88,231,255,.12); }}
    .signal-rank {{ display:grid; place-items:center; border-right:1px solid var(--line); color:var(--cyan); font:600 1.55rem ui-monospace,monospace; }}
    .signal-type {{ color:var(--cyan); font-size:.62rem; letter-spacing:.14em; }} .signal-body h3 {{ font-size:.88rem; margin:5px 0 4px; line-height:1.35; }} .signal-body p {{ color:#8bb0bc; font-size:.68rem; line-height:1.4; margin:0; }}
    .signal-card-footer {{ display:flex; align-items:center; justify-content:space-between; gap:8px; margin-top:8px; }} .signal-source {{ color:#5f8997; font-size:.59rem; }} .signal-source a {{ color:var(--cyan); text-decoration:none; }}
    .detail-trigger {{ border:0; padding:0; color:var(--cyan); background:transparent; font:600 .58rem/1 ui-monospace,monospace; cursor:pointer; letter-spacing:.08em; white-space:nowrap; }} .detail-trigger:hover {{ text-decoration:underline; }}
    .signal-score {{ text-align:center; border-left:1px solid var(--line); display:flex; flex-direction:column; align-items:center; justify-content:center; }} .signal-score span {{ color:var(--muted); font-size:.55rem; }} .signal-score strong {{ color:var(--cyan); font:600 1.8rem ui-monospace,monospace; margin:3px 0 7px; }}
    .signal-score i {{ font-style:normal; font-size:.5rem; padding:4px 6px; border:1px solid; letter-spacing:.08em; }} .signal-score .new {{ color:var(--cyan); }} .signal-score .tracking {{ color:var(--amber); }}
    footer {{ grid-column:1/-1; display:grid; grid-template-columns:1.65fr 1fr; gap:14px; }}
    .themes,.sources {{ border:1px solid var(--line); background:rgba(3,13,18,.8); padding:14px; }} .theme-grid {{ display:grid; grid-template-columns:repeat(3,1fr); gap:10px; margin-top:12px; }}
    .theme-card {{ display:grid; grid-template-columns:48px 1fr auto; gap:12px; align-items:center; padding:12px; border:1px solid rgba(88,231,255,.15); background:rgba(7,24,31,.75); min-width:0; }} .theme-card span {{ color:var(--muted); font-size:.54rem; letter-spacing:.13em; }} .theme-card h3 {{ margin:4px 0; color:var(--cyan); font-size:.78rem; }} .theme-card p {{ margin:0; color:#6d929f; font-size:.58rem; }} .theme-card>strong {{ color:var(--cyan); font:600 1.35rem ui-monospace,monospace; }}
    .hex {{ width:42px; height:46px; display:grid; place-items:center; color:var(--cyan); font:.65rem ui-monospace,monospace; background:rgba(88,231,255,.08); clip-path:polygon(25% 5%,75% 5%,100% 50%,75% 95%,25% 95%,0 50%); border:1px solid var(--cyan); }}
    .source-grid {{ display:grid; grid-template-columns:repeat(5,1fr); gap:9px; margin-top:15px; }} .source-bar div {{ display:flex; justify-content:space-between; gap:5px; font-size:.55rem; color:var(--muted); }} .source-bar strong {{ color:var(--ice); }} .source-bar i {{ display:block; height:4px; background:#15333d; margin-top:8px; overflow:hidden; }} .source-bar b {{ display:block; height:100%; background:var(--cyan); box-shadow:0 0 8px var(--cyan); }}
    .detail-backdrop {{ position:fixed; inset:0; z-index:20; background:rgba(0,5,8,.74); backdrop-filter:blur(8px); opacity:0; pointer-events:none; transition:opacity .28s ease; }}
    .detail-drawer {{ position:fixed; z-index:21; top:0; right:0; width:min(580px,94vw); height:100vh; padding:28px; overflow:auto; background:linear-gradient(145deg,rgba(8,27,36,.99),rgba(2,10,15,.99)); border-left:1px solid var(--cyan); box-shadow:-28px 0 80px rgba(0,0,0,.55); translate:102% 0; transition:translate .34s cubic-bezier(.2,.8,.2,1); }}
    body.detail-open .detail-backdrop {{ opacity:1; pointer-events:auto; }} body.detail-open .detail-drawer {{ translate:0 0; }}
    .detail-close {{ position:sticky; top:0; float:right; z-index:2; width:42px; height:42px; border:1px solid var(--line); color:var(--cyan); background:#07131a; font-size:1.1rem; cursor:pointer; }} .detail-close:hover {{ border-color:var(--cyan); box-shadow:0 0 16px rgba(88,231,255,.16); }}
    .detail-panel {{ display:none; padding-top:42px; }} .detail-panel.active {{ display:block; animation:detailIn .32s ease both; }}
    .detail-index {{ color:var(--muted); font:.64rem ui-monospace,monospace; letter-spacing:.18em; }} .detail-type {{ margin-top:12px; color:var(--cyan); font:.7rem ui-monospace,monospace; letter-spacing:.16em; }}
    .detail-panel>h2 {{ margin:12px 0 22px; padding:0 0 18px; border-bottom:1px solid var(--line); background:none; color:var(--ice); font-size:clamp(1.4rem,3vw,2.2rem); line-height:1.2; display:block; }}
    .detail-meta {{ display:grid; grid-template-columns:repeat(2,1fr); gap:8px; margin-bottom:24px; }} .detail-meta span {{ padding:12px; border:1px solid var(--line); background:rgba(5,18,24,.75); color:var(--ice); font-size:.72rem; }} .detail-meta b {{ display:block; margin-bottom:6px; color:var(--muted); font-size:.56rem; letter-spacing:.12em; }}
    .detail-panel section {{ margin:22px 0; }} .detail-panel section h3 {{ margin:0 0 9px; color:var(--cyan); font-size:.72rem; letter-spacing:.14em; }} .detail-panel section p {{ margin:0; color:#a9c7d0; font-size:.9rem; line-height:1.8; }}
    .score-grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:8px; }} .score-grid div {{ padding:12px 8px; border:1px solid var(--line); text-align:center; background:#061218; }} .score-grid span {{ display:block; color:var(--muted); font-size:.58rem; }} .score-grid strong {{ display:block; margin-top:7px; color:var(--cyan); font:600 1.35rem ui-monospace,monospace; }}
    .detail-actions {{ display:flex; align-items:center; justify-content:space-between; gap:12px; margin-top:28px; padding-top:22px; border-top:1px solid var(--line); }} .trace-button {{ display:inline-flex; align-items:center; gap:14px; padding:13px 18px; color:#001015; background:var(--cyan); text-decoration:none; font-size:.76rem; font-weight:800; letter-spacing:.08em; box-shadow:0 0 24px rgba(88,231,255,.2); }} .trace-button:hover {{ background:#a2f4ff; }} .trace-button.disabled {{ color:var(--muted); background:#10242c; box-shadow:none; }} .source-domain {{ color:var(--muted); font-size:.62rem; text-align:right; }}
    @keyframes scan {{ to {{ rotate:360deg; }} }} @keyframes pulse {{ 50% {{ scale:1.45; opacity:.75; }} }} @keyframes ping {{ to {{ scale:2.1; opacity:0; }} }} @keyframes detailIn {{ from {{ opacity:0; translate:18px 0; }} }}
    @media(max-width:1180px) {{ .station {{ grid-template-columns:160px 1fr; }} .intel {{ grid-column:1/-1; display:grid; grid-template-columns:repeat(2,1fr); }} .intel-head {{ grid-column:1/-1; }} footer {{ grid-template-columns:1fr; }} }}
    @media(max-width:760px) {{ .station {{ padding:12px; grid-template-columns:1fr; }} header {{ padding:12px 6px; }} .brand h1 {{ font-size:2.4rem; }} .system-status {{ display:none; }} .telemetry {{ grid-template-columns:repeat(3,1fr); }} .telemetry-title {{ grid-column:1/-1; }} .metric {{ padding:10px; }} .metric strong {{ font-size:1.25rem; }} .metric small {{ display:none; }} .radar-shell {{ min-height:auto; aspect-ratio:1; }} .radar {{ width:88%; }} .blip-label {{ display:none; }} .intel {{ display:flex; }} .signal-card {{ grid-template-columns:42px 1fr 58px; }} .theme-grid,.source-grid {{ grid-template-columns:1fr; }} footer {{ grid-column:1; }} .detail-drawer {{ padding:18px; }} .detail-meta,.score-grid {{ grid-template-columns:repeat(2,1fr); }} }}
    @media(prefers-reduced-motion:reduce) {{ .sweep,.blip-core,.blip::before {{ animation:none; }} .signal-card {{ transition:none; }} }}
  </style>
</head>
<body>
  <main class="station">
    <header><div class="brand"><h1>AI RADAR</h1><p>ORBITAL INTELLIGENCE / 人工智能前沿情报站</p></div><div class="system-status">ARRAY <b>ONLINE</b><br/>SCAN DATE {date}<br/><span id="clock">--:--:-- CST</span></div></header>
    <aside class="telemetry"><div class="telemetry-title">SIGNAL TELEMETRY</div>
      <div class="metric"><span>TOTAL SIGNALS</span><strong>{escape(str(stats.get('total', 0)))}</strong><small>ALL VERIFIED CHANNELS</small></div>
      <div class="metric"><span>NEW CONTACTS</span><strong>{escape(str(stats.get('new', 0)))}</strong><small>FIRST SEEN IN HISTORY</small></div>
      <div class="metric"><span>CONTINUING</span><strong>{escape(str(stats.get('continuing', 0)))}</strong><small>TRACKED SIGNALS</small></div>
      <div class="metric"><span>SCAN DATE</span><strong style="font-size:1.05rem">{date}</strong><small>ASIA / SHANGHAI</small></div>
    </aside>
    <section class="radar-shell" aria-label="AI 信号雷达"><div class="radar"><div class="sweep"></div><div class="hub"></div>{''.join(blips)}</div></section>
    <section class="intel"><div class="intel-head"><div class="panel-title">TOP SIGNALS</div><small>PRIORITY SORT / IMPACT + NOVELTY + DEPTH + HEAT</small></div>{''.join(signal_cards)}</section>
    <footer><section class="themes"><div class="panel-title">THEME SECTORS</div><div class="theme-grid">{''.join(theme_cards)}</div></section><section class="sources"><div class="panel-title">SOURCE DISTRIBUTION</div><div class="source-grid">{''.join(source_bars)}</div></section></footer>
  </main>
  <div class="detail-backdrop" aria-hidden="true"></div><aside class="detail-drawer" aria-label="信号详情舱"><button class="detail-close" type="button" aria-label="关闭详情">×</button>{''.join(detail_panels)}</aside>
  <script>
    const cards=[...document.querySelectorAll('.signal-card')], blips=[...document.querySelectorAll('.blip')];
    function activate(id){{ cards.forEach(x=>x.classList.toggle('active',x.dataset.signal===id)); blips.forEach(x=>x.classList.toggle('active',x.dataset.signal===id)); }}
    function openDetail(id){{ activate(id); document.querySelectorAll('.detail-panel').forEach(x=>x.classList.toggle('active',x.dataset.detail===id)); document.body.classList.add('detail-open'); }}
    function closeDetail(){{ document.body.classList.remove('detail-open'); }}
    [...cards,...blips].forEach(x=>{{x.addEventListener('mouseenter',()=>activate(x.dataset.signal));x.addEventListener('focus',()=>activate(x.dataset.signal));x.addEventListener('click',e=>{{if(!e.target.closest('a'))openDetail(x.dataset.signal)}});}});
    document.querySelectorAll('.detail-trigger').forEach(x=>x.addEventListener('click',e=>{{e.stopPropagation();openDetail(x.dataset.signal)}}));
    document.querySelectorAll('[data-trace="true"]').forEach(x=>x.addEventListener('click',e=>e.stopPropagation()));
    document.querySelector('.detail-close').addEventListener('click',closeDetail); document.querySelector('.detail-backdrop').addEventListener('click',closeDetail); document.addEventListener('keydown',e=>{{if(e.key==='Escape')closeDetail()}});
    setInterval(()=>{{document.getElementById('clock').textContent=new Intl.DateTimeFormat('zh-CN',{{hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false,timeZone:'Asia/Shanghai'}}).format(new Date())+' CST';}},1000);
  </script>
</body>
</html>"""


def build_ai_radar(report: Dict, state_file: Path, output_dir: Path) -> Dict:
    """Build and persist radar data; the caller isolates failures from delivery."""
    report_date = _text(report.get("date")) or datetime.now().date().isoformat()
    state = _load(state_file)
    seen = state.get("seenSignals", {}) if isinstance(state.get("seenSignals"), dict) else {}
    ranked = _rank(_dedupe(_extract(report)), seen)
    new_count = sum(item.get("status") == "new" for item in ranked)
    radar = {
        "version": RADAR_VERSION,
        "date": report_date,
        "summary": f"识别 {len(ranked)} 条有效信号，其中 {new_count} 条为历史未出现；以下按影响力、新颖度、技术深度和热度排序。",
        "topSignals": _select_top_signals(ranked),
        "radarThemes": _themes(ranked),
        "stats": {"total": len(ranked), "new": new_count, "continuing": len(ranked) - new_count},
        "sourceDistribution": [
            {"label": label, "count": count}
            for label, count in Counter(_text(item.get("signalType")) or "other" for item in ranked).most_common(5)
        ],
    }
    cutoff = (datetime.strptime(report_date, "%Y-%m-%d") - timedelta(days=90)).date().isoformat()
    next_seen = {key: value for key, value in seen.items() if _text(value.get("lastSeen")) >= cutoff}
    for signal in ranked:
        previous = next_seen.get(signal["signalId"], {})
        next_seen[signal["signalId"]] = {
            "title": signal.get("title", ""), "firstSeen": previous.get("firstSeen", report_date),
            "lastSeen": report_date, "count": int(previous.get("count", 0) or 0) + 1,
            "sourceUrl": signal.get("sourceUrl", ""),
        }
    _write(state_file, {"version": RADAR_VERSION, "updatedAt": report_date, "seenSignals": next_seen})
    _write(output_dir / f"ai_radar_{report_date}.json", radar)
    _write_text(output_dir / f"ai_radar_{report_date}.html", render_ai_radar_html(radar))
    artifact_cutoff = (datetime.strptime(report_date, "%Y-%m-%d") - timedelta(days=30)).date().isoformat()
    for path in output_dir.glob("ai_radar_*.json"):
        match = re.search(r"(\d{4}-\d{2}-\d{2})", path.name)
        if match and match.group(1) < artifact_cutoff:
            try:
                path.unlink()
            except OSError:
                pass
    return radar

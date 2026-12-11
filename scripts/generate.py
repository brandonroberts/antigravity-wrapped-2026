#!/usr/bin/env python3
"""
Antigravity Wrapped Generator (Zero Dependencies · Python 3.9+)

Scans your local Antigravity transcripts (~/.gemini/antigravity/brain)
and injects your personalized stats into index.html.

Usage:
  python3 scripts/generate.py --handle @yourhandle
  python3 scripts/generate.py --handle @yourhandle --anonymize --out my-wrapped.html
"""

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

EXT_TO_LANG = {
    ".ts": "TypeScript",
    ".tsx": "TypeScript (TSX)",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript (JSX)",
    ".py": "Python",
    ".rs": "Rust",
    ".go": "Go",
    ".java": "Java",
    ".kt": "Kotlin",
    ".swift": "Swift",
    ".rb": "Ruby",
    ".php": "PHP",
    ".cs": "C#",
    ".cpp": "C++",
    ".c": "C",
    ".html": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".md": "Markdown",
    ".json": "JSON",
    ".yml": "YAML",
    ".yaml": "YAML",
    ".sql": "SQL",
    ".sh": "Shell",
}

KNOWN_BINARIES = {
    "git", "pnpm", "npm", "npx", "yarn", "bun", "bunx", "node", "deno",
    "python", "python3", "pip", "pip3", "uv", "pytest", "ruff",
    "gh", "curl", "wget", "grep", "rg", "find", "ls", "cat", "head", "tail",
    "sed", "awk", "jq", "tsc", "nx", "vite", "vitest", "jest", "playwright",
    "docker", "kubectl", "terraform", "go", "cargo", "rustc", "make", "cmake",
    "swift", "xcodebuild", "gradle", "mvn", "ruby", "bundle", "rails",
    "php", "composer", "dotnet", "sh", "bash", "zsh", "mkdir", "rm", "cp", "mv",
    "chmod", "tar", "zip", "unzip", "ssh", "scp", "rsync", "open", "code",
}

DAY_ORDER = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
DAY_FULL = {
    "Mon": "Monday", "Tue": "Tuesday", "Wed": "Wednesday",
    "Thu": "Thursday", "Fri": "Friday", "Sat": "Saturday", "Sun": "Sunday",
}
CHART_COLORS = [
    "var(--chart-1)", "var(--chart-2)", "var(--chart-3)",
    "var(--chart-4)", "var(--chart-5)", "var(--chart-6)",
]


def fmt_tokens(n: int) -> str:
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M" if n >= 10_000_000 else f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def fmt_hour_long(h: int) -> str:
    if h == 0:
        return "12:00 AM"
    if h < 12:
        return f"{h}:00 AM"
    if h == 12:
        return "12:00 PM"
    return f"{h - 12}:00 PM"


def fmt_hour_short(h: int) -> str:
    if h == 0:
        return "12a"
    if h < 12:
        return f"{h}a"
    if h == 12:
        return "12p"
    return f"{h - 12}p"


def fmt_hour_label(h: int) -> str:
    if h == 0:
        return "12 AM"
    if h < 12:
        return f"{h} AM"
    if h == 12:
        return "12 PM"
    return f"{h - 12} PM"


def fmt_mon_day(dt: datetime) -> str:
    return f"{dt.strftime('%b')} {dt.day}"


def fmt_mon_day_year(dt: datetime) -> str:
    return f"{dt.strftime('%b')} {dt.day}, {dt.year}"


def fmt_time_12h(dt: datetime) -> str:
    h = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    return f"{h}:{dt.minute:02d} {ampm}"


def fmt_duration(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes}m"
    h, m = divmod(minutes, 60)
    return f"{h}h {m:02d}m"


def unquote_arg(v):
    if isinstance(v, str) and len(v) >= 2 and v[0] == '"' and v[-1] == '"':
        try:
            return json.loads(v)
        except Exception:
            return v[1:-1]
    return v


def extract_user_request(content: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", content or "", re.S)
    return m.group(1).strip() if m else (content or "").strip()


def extract_model_setting(content: str):
    m = re.search(r"Model Selection` from .*? to ([^\n]+?)\.(?:\s|$)", content or "")
    return m.group(1).strip() if m else None


def normalize_model_name(raw: str) -> str:
    if not raw or raw == "unknown":
        return "Unknown Model"
    cleaned = raw.strip()
    if " " in cleaned and cleaned[0].isupper():
        return cleaned
    # Convert slug like gemini-4-neon-high or gemini-4-hydrogen-tiered-high
    parts = [p for p in cleaned.split("-") if p and p != "tiered"]
    tier = None
    if parts and parts[-1].lower() in ("high", "medium", "low"):
        tier = parts.pop().capitalize()
    label = " ".join(p.upper() if p.lower() in ("pro", "ai") else p.capitalize() for p in parts)
    return f"{label} ({tier})" if tier else label


def infer_project_from_path(path_str: str):
    if not path_str or not isinstance(path_str, str):
        return None
    if "/.gemini/" in path_str or "/.agents/" in path_str or "/tmp/" in path_str:
        return None
    parts = [p for p in Path(path_str).parts if p not in ("/", "\\")]
    # Look for common workspace roots
    markers = {"projects", "repos", "code", "dev", "src", "workspace", "workspaces", "git", "github", "work"}
    for idx, part in enumerate(parts):
        if part.lower() in markers and idx + 1 < len(parts):
            nxt = parts[idx + 1]
            # Handle org/repo nesting like projects/analogjs/analog
            if idx + 2 < len(parts) and nxt not in ("src", "packages", "apps", "lib") and "." not in parts[idx + 2]:
                cand2 = parts[idx + 2]
                if cand2 not in ("src", "packages", "apps", "lib", "docs", "scripts", "tests", ".github", ".nx", "node_modules"):
                    return f"{nxt}/{cand2}"
            return nxt
    return None


def parse_ts(s: str, tz):
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(tz) if tz else dt.astimezone()
    except Exception:
        return None


def get_tz(tz_name: str):
    if tz_name and ZoneInfo:
        try:
            return ZoneInfo(tz_name), tz_name
        except Exception:
            print(f"Warning: unknown timezone '{tz_name}', falling back to system local time.", file=sys.stderr)
    local_tz = datetime.now().astimezone().tzinfo
    return local_tz, str(local_tz or "Local Time")


def extract_shell_binaries(cmd: str):
    if not isinstance(cmd, str) or not cmd.strip():
        return []
    # Only inspect the first line or non-heredoc commands to avoid inline JS/Python code
    first_chunk = cmd.split("<<")[0]
    found = []
    for part in re.split(r"&&|\|\||;|\||\n", first_chunk):
        part = part.strip()
        if not part or part.startswith("#"):
            continue
        toks = part.split()
        idx = 0
        while idx < len(toks) and ("=" in toks[idx] or toks[idx] in ("cd", "export", "env", "nohup", "time", "sudo")):
            if toks[idx] == "cd":
                idx += 2
            else:
                idx += 1
        if idx < len(toks):
            b = os.path.basename(toks[idx].strip("'\"`"))
            if b in KNOWN_BINARIES:
                found.append(b)
    return found


def make_title_from_prompt(prompt: str, idx: int) -> str:
    clean = re.sub(r"\s+", " ", prompt or "").strip()
    if not clean:
        return f"Session #{idx}"
    clean = re.sub(r"^https?://\S+", "", clean).strip() or clean
    if len(clean) <= 44:
        return clean[0].upper() + clean[1:]
    return clean[:41].rstrip() + "..."


def choose_archetype(median_words, leverage, subagents, peak_hour, top_lang, top_marathon_steps):
    if subagents >= 10 and leverage >= 15:
        return (
            "The High-Leverage Fleet Architect",
            f"You direct Antigravity like a full engineering org: concise {median_words}-word prompts, {leverage}× tool leverage, and {subagents} specialist subagents working in parallel."
        )
    if median_words <= 6 and leverage >= 12:
        return (
            "The Precision Commander",
            f"Zero fluff, maximum throughput. With a {median_words}-word median prompt driving {leverage} tool calls per message, you steer agents with surgical intent."
        )
    if top_marathon_steps >= 1000:
        return (
            "The Deep-Work Marathoner",
            f"You go deep and ship end-to-end — pushing single sessions past {top_marathon_steps:,} steps in {top_lang} with sustained momentum."
        )
    if peak_hour >= 21 or peak_hour < 4:
        return (
            "The Midnight Shipper",
            f"Your sharpest focus hits after dark around {fmt_hour_long(peak_hour)}, turning late-night sparks into shipped {top_lang} code."
        )
    if peak_hour < 11:
        return (
            "The Early-Bird Builder",
            f"You front-load your best engineering around {fmt_hour_long(peak_hour)}, clearing ambitious builds before noon."
        )
    return (
        "The Afternoon Accelerator",
        f"You hit peak velocity around {fmt_hour_long(peak_hour)}, combining {top_lang} craftsmanship with steady agentic momentum."
    )


def analyze(brain_dir: Path, tz, tz_label: str, handle: str, year_filter: int, anonymize: bool, site_url: str, twitter_handle: str = ""):
    if not brain_dir.exists():
        raise FileNotFoundError(f"Antigravity brain directory not found: {brain_dir}")

    totals = defaultdict(int)
    models_by_turn = Counter()
    tools_counter = Counter()
    shell_cmds = Counter()
    file_exts = Counter()
    mcp_servers = Counter()
    mcp_tools_by_server = defaultdict(Counter)
    skills_used = Counter()
    subagent_calls = []
    hours_steps = Counter()
    hours_prompts = Counter()
    weekdays_steps = Counter()
    dates_steps = Counter()
    dates_prompts = Counter()
    all_prompts = []
    conversations = []
    subagent_convs = 0
    main_convs = 0

    for entry in sorted(brain_dir.iterdir()):
        if not entry.is_dir() or entry.name.startswith("."):
            continue
        tpath = entry / ".system_generated" / "logs" / "transcript.jsonl"
        if not tpath.exists():
            continue

        c_steps = 0
        c_user_msgs = 0
        c_model_turns = 0
        c_tool_calls = 0
        c_in = 0
        c_cache = 0
        c_out = 0
        c_subagents = 0
        c_first_ts = None
        c_last_ts = None
        c_first_prompt = ""
        c_active_minutes = set()
        c_proj_votes = Counter()
        c_models = Counter()
        setting_model = None
        c_has_year_match = False

        # Temp per-conv buffers in case year filter excludes the whole conversation
        rec_lines = []
        with tpath.open("r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                ts = parse_ts(rec.get("created_at"), tz)
                if year_filter and ts and ts.year != year_filter:
                    continue
                if ts:
                    c_has_year_match = True
                rec_lines.append((rec, ts))

        if not rec_lines or (year_filter and not c_has_year_match):
            continue

        for rec, ts in rec_lines:
            c_steps += 1
            if ts:
                if c_first_ts is None or ts < c_first_ts:
                    c_first_ts = ts
                if c_last_ts is None or ts > c_last_ts:
                    c_last_ts = ts
                hours_steps[ts.hour] += 1
                weekdays_steps[ts.strftime("%a")] += 1
                dates_steps[ts.strftime("%Y-%m-%d")] += 1
                c_active_minutes.add(ts.strftime("%Y-%m-%d %H:%M"))

            rtype = rec.get("type")
            content = rec.get("content", "")

            if rtype == "USER_INPUT":
                c_user_msgs += 1
                if ts:
                    hours_prompts[ts.hour] += 1
                    dates_prompts[ts.strftime("%Y-%m-%d")] += 1
                ms = extract_model_setting(content)
                if ms:
                    setting_model = ms
                req = extract_user_request(content)
                if not c_first_prompt and req:
                    c_first_prompt = req
                # Skip very long automated/cron prompts from interactive prompt DNA
                if req and len(req) < 1200 and not req.startswith("You are scouting"):
                    all_prompts.append({
                        "conv_id": entry.name,
                        "text": req,
                        "words": len(req.split()),
                        "ts": ts,
                    })

            if rtype == "PLANNER_RESPONSE":
                c_model_turns += 1
                c_in += int(rec.get("input_tokens") or 0)
                c_cache += int(rec.get("cache_read_tokens") or 0)
                c_out += int(rec.get("output_tokens") or 0)

                m = normalize_model_name(rec.get("model") or setting_model or "unknown")
                c_models[m] += 1
                models_by_turn[m] += 1

                for tc in rec.get("tool_calls") or []:
                    tname = tc.get("name", "unknown")
                    c_tool_calls += 1
                    norm_tool = "read_file / view_file" if tname in ("read_file", "view_file") else tname
                    tools_counter[norm_tool] += 1
                    args = tc.get("args") or {}

                    if tname == "run_command":
                        cmd = unquote_arg(args.get("CommandLine", ""))
                        cwd = unquote_arg(args.get("Cwd", ""))
                        proj = infer_project_from_path(cwd)
                        if proj:
                            c_proj_votes[proj] += 2
                        for b in extract_shell_binaries(cmd):
                            shell_cmds[b] += 1

                    if tname in ("read_file", "view_file", "edit_file", "write_file", "replace_file_content", "multi_replace_file_content", "write_to_file"):
                        p = unquote_arg(args.get("Path") or args.get("AbsolutePath") or args.get("TargetFile") or "")
                        if isinstance(p, str) and p:
                            if p.endswith("SKILL.md"):
                                skills_used[os.path.basename(os.path.dirname(p))] += 1
                            else:
                                proj = infer_project_from_path(p)
                                if proj:
                                    c_proj_votes[proj] += 1
                            _, ext = os.path.splitext(p)
                            if ext and len(ext) <= 8:
                                file_exts[ext.lower()] += 1

                    if tname == "call_mcp_tool":
                        srv = unquote_arg(args.get("ServerName", ""))
                        tn = unquote_arg(args.get("ToolName", ""))
                        if srv:
                            mcp_servers[srv] += 1
                            if tn:
                                mcp_tools_by_server[srv][tn] += 1

                    if tname == "invoke_subagent":
                        c_subagents += 1
                        subagent_calls.append({
                            "type": unquote_arg(args.get("TypeName", "subagent")),
                            "role": unquote_arg(args.get("Role", "Specialist Agent")),
                        })

        totals["steps"] += c_steps
        totals["user_msgs"] += c_user_msgs
        totals["model_turns"] += c_model_turns
        totals["tool_calls"] += c_tool_calls
        totals["input_tokens"] += c_in
        totals["cache_read_tokens"] += c_cache
        totals["output_tokens"] += c_out
        totals["active_minutes"] += len(c_active_minutes)

        is_main = c_user_msgs > 0
        if is_main:
            main_convs += 1
            proj_name = c_proj_votes.most_common(1)[0][0] if c_proj_votes else "General"
            conversations.append({
                "id": entry.name,
                "project": proj_name,
                "steps": c_steps,
                "user_msgs": c_user_msgs,
                "tool_calls": c_tool_calls,
                "tokens": c_in + c_cache + c_out,
                "active_minutes": len(c_active_minutes),
                "subagents": c_subagents,
                "first_ts": c_first_ts,
                "last_ts": c_last_ts,
                "first_prompt": c_first_prompt,
            })
        else:
            subagent_convs += 1

    if totals["steps"] == 0:
        raise RuntimeError(f"No Antigravity transcript data found in {brain_dir}" + (f" for year {year_filter}" if year_filter else ""))

    # Date span & streak
    sorted_dates = sorted(dates_steps.keys())
    first_dt = datetime.strptime(sorted_dates[0], "%Y-%m-%d")
    last_dt = datetime.strptime(sorted_dates[-1], "%Y-%m-%d")
    period_str = f"{fmt_mon_day(first_dt)} – {fmt_mon_day_year(last_dt)}" if first_dt.year == last_dt.year else f"{fmt_mon_day_year(first_dt)} – {fmt_mon_day_year(last_dt)}"
    display_year = year_filter or last_dt.year

    longest_streak = 0
    cur_streak = 0
    best_range = (sorted_dates[0], sorted_dates[0])
    cur_start = sorted_dates[0]
    prev_d = None
    for ds in sorted_dates:
        d = datetime.strptime(ds, "%Y-%m-%d").date()
        if prev_d and (d - prev_d).days == 1:
            cur_streak += 1
        else:
            cur_streak = 1
            cur_start = ds
        if cur_streak >= longest_streak:
            longest_streak = cur_streak
            best_range = (cur_start, ds)
        prev_d = d

    streak_start_dt = datetime.strptime(best_range[0], "%Y-%m-%d")
    streak_end_dt = datetime.strptime(best_range[1], "%Y-%m-%d")
    streak_range_str = f"{fmt_mon_day(streak_start_dt)} – {fmt_mon_day(streak_end_dt)}" if best_range[0] != best_range[1] else fmt_mon_day(streak_start_dt)
    streak_set = {ds for ds in sorted_dates if best_range[0] <= ds <= best_range[1]}

    busiest_ds, busiest_steps = dates_steps.most_common(1)[0]
    busiest_dt = datetime.strptime(busiest_ds, "%Y-%m-%d")
    busiest_day = {
        "date": fmt_mon_day(busiest_dt),
        "steps": busiest_steps,
        "prompts": dates_prompts.get(busiest_ds, 0),
    }

    # Group projects
    proj_map = defaultdict(lambda: {"convs": 0, "steps": 0, "tools": 0, "tokens": 0, "prompts": 0, "samples": []})
    for c in conversations:
        p = proj_map[c["project"]]
        p["convs"] += 1
        p["steps"] += c["steps"]
        p["tools"] += c["tool_calls"]
        p["tokens"] += c["tokens"]
        p["prompts"] += c["user_msgs"]
        if c["first_prompt"]:
            p["samples"].append(make_title_from_prompt(c["first_prompt"], p["convs"]))

    raw_projects = sorted(proj_map.items(), key=lambda kv: kv[1]["steps"], reverse=True)[:5]
    anon_names = ["Project Alpha", "Project Beta", "Project Gamma", "Project Delta", "Project Epsilon"]
    proj_alias = {}
    projects_out = []
    for idx, (pname, pdata) in enumerate(raw_projects):
        disp_name = anon_names[idx] if anonymize else pname
        proj_alias[pname] = disp_name
        highlights = (
            f"{pdata['convs']} sessions · {pdata['prompts']} prompts · {pdata['tools']:,} tool calls."
            if anonymize
            else f"{pdata['convs']} sessions covering: " + "; ".join(pdata["samples"][:3])
        )
        projects_out.append({
            "name": disp_name,
            "tag": "#1 Top Project" if idx == 0 else f"{pdata['convs']} {'session' if pdata['convs'] == 1 else 'sessions'}",
            "convs": pdata["convs"],
            "steps": pdata["steps"],
            "tools": pdata["tools"],
            "tokensM": fmt_tokens(pdata["tokens"]),
            "prompts": pdata["prompts"],
            "color": CHART_COLORS[idx % len(CHART_COLORS)],
            "highlights": highlights,
        })

    # Top 3 marathons
    conversations.sort(key=lambda c: c["steps"], reverse=True)
    marathons_out = []
    for idx, c in enumerate(conversations[:3]):
        d1 = fmt_mon_day(c["first_ts"]) if c["first_ts"] else ""
        d2 = fmt_mon_day(c["last_ts"]) if c["last_ts"] else ""
        dates_str = d1 if d1 == d2 else f"{d1} – {d2}"
        disp_proj = proj_alias.get(c["project"], "Private Project" if anonymize else c["project"])
        marathons_out.append({
            "rank": f"#{idx + 1}",
            "title": f"Deep-Work Marathon #{idx + 1}" if anonymize else make_title_from_prompt(c["first_prompt"], idx + 1),
            "project": disp_proj,
            "dates": dates_str,
            "steps": c["steps"],
            "prompts": c["user_msgs"],
            "tools": c["tool_calls"],
            "tokensM": fmt_tokens(c["tokens"]),
            "activeTime": fmt_duration(c["active_minutes"]),
            "subagents": c["subagents"],
            "openingPrompt": "[redacted]" if anonymize else (c["first_prompt"][:100] + ("..." if len(c["first_prompt"]) > 100 else "")),
            "story": f"{c['user_msgs']} prompts drove {c['tool_calls']:,} tool calls over {fmt_duration(c['active_minutes'])} of active agent time" + (f", dispatching {c['subagents']} subagents." if c["subagents"] else "."),
        })

    # Hours & Weekdays
    active_hour_keys = sorted(hours_steps.keys()) or [9, 12, 14]
    h_min = min(active_hour_keys)
    h_max = max(active_hour_keys)
    hours_out = [
        {"h": h, "label": fmt_hour_short(h), "steps": hours_steps.get(h, 0), "prompts": hours_prompts.get(h, 0)}
        for h in range(h_min, h_max + 1)
    ]
    peak_h, peak_h_steps = hours_steps.most_common(1)[0]
    weekdays_out = [{"day": d, "steps": weekdays_steps.get(d, 0)} for d in DAY_ORDER]
    power_day = max(weekdays_out, key=lambda x: x["steps"])["day"]

    timeline_slice = sorted_dates[-30:]
    daily_timeline = [
        {"d": fmt_mon_day(datetime.strptime(ds, "%Y-%m-%d")), "steps": dates_steps[ds], "streak": ds in streak_set}
        for ds in timeline_slice
    ]

    # Prompt DNA
    p_count = max(1, len(all_prompts))
    word_counts = sorted(p["words"] for p in all_prompts) if all_prompts else [0]
    median_words = word_counts[len(word_counts) // 2]
    avg_words = round(sum(word_counts) / p_count, 1)
    one_word_count = sum(1 for p in all_prompts if p["words"] == 1)
    short_count = sum(1 for p in all_prompts if p["words"] <= 5)

    go_cnt = sum(1 for p in all_prompts if p["text"].strip().lower() in ("yes", "yes.", "apply", "continue", "do it", "ready", "ok", "go", "looks good", "lgtm"))
    ship_cnt = sum(1 for p in all_prompts if any(k in p["text"].lower() for k in ("commit", "push", "ship it", "open pr", "merge", "deploy")))
    next_cnt = sum(1 for p in all_prompts if any(k in p["text"].lower() for k in ("whats left", "what's left", "what else", "what's next", "next?", "status")))
    cmp_cnt = sum(1 for p in all_prompts if any(k in p["text"].lower() for k in ("compare", "benchmark", "faster", "optimize", "perf")))

    quotes_out = []
    if not anonymize:
        seen_q = set()
        # Pick short, punchy memorable prompts (2–14 words)
        candidates = [p for p in all_prompts if 2 <= p["words"] <= 14 and "\n" not in p["text"] and "http" not in p["text"]]
        for p in candidates:
            key = p["text"].strip().lower()
            if key in seen_q or key in ("yes", "no", "ok", "continue", "status"):
                continue
            seen_q.add(key)
            quotes_out.append({
                "quote": p["text"].strip()[:110],
                "context": f"{fmt_mon_day(p['ts'])} at {fmt_time_12h(p['ts'])}" if p["ts"] else "Session transcript",
                "badge": f"{p['words']} words",
            })
            if len(quotes_out) >= 6:
                break

    # Models
    total_turns = max(1, totals["model_turns"])
    models_out = []
    for idx, (mname, mturns) in enumerate(models_by_turn.most_common(6)):
        pct = round(mturns / total_turns * 100, 1)
        models_out.append({
            "name": mname,
            "turns": mturns,
            "pct": pct,
            "color": CHART_COLORS[idx % len(CHART_COLORS)],
            "note": "Primary model" if idx == 0 else "",
        })

    # Tools
    tools_out = [{"name": t, "count": c, "desc": ""} for t, c in tools_counter.most_common(8)]

    # File extensions & top language
    total_ext_ops = max(1, sum(file_exts.values()))
    top_exts = file_exts.most_common(5)
    other_cnt = total_ext_ops - sum(c for _, c in top_exts)
    exts_out = [
        {"ext": ext, "count": cnt, "pct": round(cnt / total_ext_ops * 100, 1), "color": CHART_COLORS[i % len(CHART_COLORS)]}
        for i, (ext, cnt) in enumerate(top_exts)
    ]
    if other_cnt > 0:
        exts_out.append({"ext": "other", "count": other_cnt, "pct": round(other_cnt / total_ext_ops * 100, 1), "color": CHART_COLORS[5]})

    top_ext, top_ext_cnt = top_exts[0] if top_exts else (".ts", 0)
    top_lang_name = EXT_TO_LANG.get(top_ext, top_ext.lstrip(".").upper() or "Code")

    # Shell binaries
    shell_out = [{"cmd": b, "count": c} for b, c in shell_cmds.most_common(8)]

    # Fleet & MCPs & Skills
    browser_roles = list(dict.fromkeys(s["role"] for s in subagent_calls if s["type"] == "browser" and s["role"]))
    other_roles = list(dict.fromkeys(s["role"] for s in subagent_calls if s["type"] != "browser" and s["role"]))
    browser_count = sum(1 for s in subagent_calls if s["type"] == "browser")
    self_count = len(subagent_calls) - browser_count

    mcp_out = []
    for srv, cnt in mcp_servers.most_common(6):
        top_t = ", ".join(f"{c} {t}" for t, c in mcp_tools_by_server[srv].most_common(4))
        mcp_out.append({"name": srv, "calls": cnt, "detail": top_t or "MCP tool calls"})

    skills_out = [{"name": s, "count": c} for s, c in skills_used.most_common(12)]

    # Totals & Derived
    total_tokens = totals["input_tokens"] + totals["cache_read_tokens"] + totals["output_tokens"]
    denom_in = max(1, totals["input_tokens"] + totals["cache_read_tokens"])
    cache_hit = round(totals["cache_read_tokens"] / denom_in * 100, 1)
    leverage = round(totals["tool_calls"] / p_count, 1)
    top_marathon_steps = marathons_out[0]["steps"] if marathons_out else 0
    arch_name, arch_desc = choose_archetype(median_words, leverage, len(subagent_calls), peak_h, top_lang_name, top_marathon_steps)

    top_proj_names = " and ".join(p["name"] for p in projects_out[:2]) if projects_out else "Your projects"
    top_model_name = models_out[0]["name"] if models_out else "Gemini"
    top_model_pct = models_out[0]["pct"] if models_out else 100

    return {
        "year": display_year,
        "handle": handle,
        "twitterHandle": f"@{twitter_handle.lstrip('@')}" if twitter_handle else "",
        "timezone": tz_label,
        "siteUrl": site_url,
        "period": period_str,
        "heroSubtitle": f"Across {len(sorted_dates)} active days, {main_convs} main conversations, and {subagent_convs} subagent runs — here is your personalized Antigravity Wrapped.",
        "projectsSubtitle": f"{top_proj_names} led your engineering activity across {main_convs} main sessions.",
        "rhythmSubtitle": f"Peak velocity hit at {fmt_hour_long(peak_h)} with {DAY_FULL[power_day]} as your #1 power day and a {longest_streak}-day best streak.",
        "promptSubtitle": f"Median prompt: {median_words} words (avg {avg_words}) driving {leverage} tool calls per prompt.",
        "stackSubtitle": f"{top_model_name} handled {top_model_pct}% of turns and {top_lang_name} ({top_ext}) topped your file operations.",
        "fleetSubtitle": f"You dispatched {len(subagent_calls)} subagents, made {sum(mcp_servers.values()):,} MCP tool calls, and loaded {len(skills_used)} unique skills.",
        "archetype": {
            "name": arch_name,
            "description": arch_desc,
            "automationLabel": f"{sum(mcp_servers.values()):,} MCP calls · {len(skills_used)} skills",
        },
        "totalSessions": main_convs + subagent_convs,
        "mainConvs": main_convs,
        "subagentRuns": subagent_convs,
        "quickLookups": 0,
        "totalSteps": totals["steps"],
        "modelTurns": totals["model_turns"],
        "toolCalls": totals["tool_calls"],
        "interactivePrompts": len(all_prompts),
        "toolCallsPerPrompt": leverage,
        "activeMinutes": totals["active_minutes"],
        "activeHours": round(totals["active_minutes"] / 60, 1),
        "activeDays": len(sorted_dates),
        "longestStreak": longest_streak,
        "streakRange": streak_range_str,
        "peakHour": {
            "h": peak_h,
            "label": fmt_hour_long(peak_h),
            "shortLabel": fmt_hour_label(peak_h),
            "steps": peak_h_steps,
            "prompts": hours_prompts.get(peak_h, 0),
        },
        "powerDay": power_day,
        "powerDayFull": DAY_FULL[power_day],
        "busiestDay": busiest_day,
        "tokens": {
            "total": total_tokens,
            "totalM": fmt_tokens(total_tokens),
            "cacheRead": totals["cache_read_tokens"],
            "cacheReadM": fmt_tokens(totals["cache_read_tokens"]),
            "uncachedInput": totals["input_tokens"],
            "uncachedInputM": fmt_tokens(totals["input_tokens"]),
            "output": totals["output_tokens"],
            "outputM": fmt_tokens(totals["output_tokens"]),
            "cacheHitRate": cache_hit,
        },
        "projects": projects_out,
        "marathons": marathons_out,
        "hours": hours_out,
        "weekdays": weekdays_out,
        "dailyTimeline": daily_timeline,
        "promptDna": {
            "medianWords": median_words,
            "avgWords": avg_words,
            "oneWordCount": one_word_count,
            "oneWordPct": round(one_word_count / p_count * 100, 1),
            "shortCount": short_count,
            "shortPct": round(short_count / p_count * 100, 1),
            "signatureHint": "",
            "patterns": [
                {"label": "Green-lights ('yes', 'do it', 'continue')", "count": go_cnt, "color": "var(--chart-1)"},
                {"label": "Shipping ('commit', 'push', 'ship it')", "count": ship_cnt, "color": "var(--chart-2)"},
                {"label": "Momentum ('whats left', 'what else', 'status')", "count": next_cnt, "color": "var(--chart-3)"},
                {"label": "Benchmarking ('compare', 'faster', 'optimize')", "count": cmp_cnt, "color": "var(--chart-4)"},
            ],
            "quotes": quotes_out,
        },
        "models": models_out,
        "tools": tools_out,
        "topLanguage": {
            "name": top_lang_name,
            "ext": top_ext,
            "count": top_ext_cnt,
            "pct": round(top_ext_cnt / total_ext_ops * 100, 1),
        },
        "fileExts": exts_out,
        "shellBins": shell_out,
        "fleet": {
            "totalSubagents": len(subagent_calls),
            "browserCount": browser_count,
            "selfCount": self_count,
            "totalMcpCalls": sum(mcp_servers.values()),
            "mcpBadge": f"{len(mcp_servers)} servers" if mcp_servers else "",
            "skillsNote": f"Loaded {sum(skills_used.values())} times across your sessions." if skills_used else "",
            "browserRoles": browser_roles[:8] if not anonymize else [f"Browser Agent #{i + 1}" for i in range(min(4, browser_count))],
            "selfRoles": other_roles[:8] if not anonymize else [f"Specialist Agent #{i + 1}" for i in range(min(4, self_count))],
            "mcpServers": mcp_out,
            "skills": skills_out,
        },
    }


def inject_into_template(template_path: Path, out_path: Path, data: dict):
    html = template_path.read_text(encoding="utf-8")
    start_marker = "/* WRAPPED_DATA_START */"
    end_marker = "/* WRAPPED_DATA_END */"
    s_idx = html.find(start_marker)
    e_idx = html.find(end_marker)
    if s_idx == -1 or e_idx == -1:
        raise RuntimeError(f"Could not find {start_marker} ... {end_marker} markers in {template_path}")

    payload = json.dumps(data, indent=2, ensure_ascii=False).replace("</", "<\\/")
    replacement = f"{start_marker}\n    const DATA = {payload};\n    {end_marker}"
    updated = html[:s_idx] + replacement + html[e_idx + len(end_marker):]

    title_str = f"Antigravity Wrapped {data['year']} · {data['handle']}"
    og_desc = f"{data['tokens']['totalM']} tokens processed, {data['tokens']['cacheHitRate']}% cache hit rate, {data['toolCallsPerPrompt']} tool calls per prompt, and {data['totalSessions']} sessions."
    updated = re.sub(r"<title>.*?</title>", f"<title>{title_str}</title>", updated, count=1)
    updated = re.sub(r'property="og:title" content="[^"]*"', f'property="og:title" content="{title_str}"', updated, count=1)
    updated = re.sub(r'property="og:description" content="[^"]*"', f'property="og:description" content="{og_desc}"', updated, count=1)

    out_path.write_text(updated, encoding="utf-8")


def main():
    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Generate your own Antigravity Wrapped dashboard from local transcripts.")
    parser.add_argument("--brain-dir", default=str(Path.home() / ".gemini" / "antigravity" / "brain"), help="Path to Antigravity brain directory")
    parser.add_argument("--handle", default=f"@{os.environ.get('USER', 'developer')}", help="Your display handle (e.g. @yourhandle)")
    parser.add_argument("--tz", default="", help="IANA timezone (e.g. America/Chicago, America/New_York, UTC). Defaults to local system time.")
    parser.add_argument("--year", type=int, default=0, help="Filter transcripts to a specific year (0 = all time)")
    parser.add_argument("--site-url", default="", help="Optional deployed URL to include in the shareable text summary")
    parser.add_argument("--twitter", default="", help="Optional X/Twitter handle for twitter:site / twitter:creator card tags (e.g. @yourhandle)")
    parser.add_argument("--anonymize", action="store_true", help="Redact project names, session titles, and verbatim prompt quotes")
    parser.add_argument("--template", default=str(repo_root / "index.html"), help="HTML template path")
    parser.add_argument("--out", default=str(repo_root / "index.html"), help="Output HTML path (defaults to index.html)")
    parser.add_argument("--json-out", default="", help="Optional path to also export raw computed JSON")
    args = parser.parse_args()

    tz, tz_label = get_tz(args.tz)
    data = analyze(
        brain_dir=Path(args.brain_dir).expanduser(),
        tz=tz,
        tz_label=tz_label,
        handle=args.handle,
        year_filter=args.year,
        anonymize=args.anonymize,
        site_url=args.site_url,
        twitter_handle=args.twitter,
    )

    out_path = Path(args.out).expanduser()
    inject_into_template(Path(args.template).expanduser(), out_path, data)

    if args.json_out:
        Path(args.json_out).expanduser().write_text(json.dumps(data, indent=2), encoding="utf-8")

    print(f"Generated Antigravity Wrapped -> {out_path}")
    print(f"  Sessions: {data['totalSessions']} ({data['mainConvs']} main + {data['subagentRuns']} subagents)")
    print(f"  Steps:    {data['totalSteps']:,} | Tool calls: {data['toolCalls']:,} ({data['toolCallsPerPrompt']}x leverage)")
    print(f"  Tokens:   {data['tokens']['totalM']} ({data['tokens']['cacheHitRate']}% cache hit rate)")
    print(f"  Archetype: {data['archetype']['name']}")


if __name__ == "__main__":
    main()

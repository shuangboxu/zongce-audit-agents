#!/usr/bin/env python3
"""综测审核分发机器人私聊策略守卫。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

# 这些默认值对齐 us2 当前部署，同时允许开源仓库在别的机器上通过环境变量覆写。
OPENCLAW_ZONGCE_ROOT = Path(os.environ.get("OPENCLAW_ZONGCE_ROOT", "/srv/openclaw-zongce"))
ROOT = Path(os.environ.get("ZONGCE_USERS_ROOT", str(OPENCLAW_ZONGCE_ROOT / "users")))
ADMINS_FILE = Path(os.environ.get("ZONGCE_ADMINS_FILE", str(OPENCLAW_ZONGCE_ROOT / "policy" / "admins.json")))
MUTE_HOURS = 12
MAX_WARNINGS = 3
MAX_DAILY_MESSAGES = 30
MAX_DAILY_ATTACHMENTS = 10
CN_TZ = timezone(timedelta(hours=8))

AI_CLASSIFIER_MODEL = os.environ.get("ZONGCE_POLICY_MODEL", "gpt-5.4-mini")
AI_CLASSIFIER_ENDPOINT = os.environ.get("ZONGCE_POLICY_ENDPOINT", "https://chatgpt.com/backend-api/codex/responses")
AI_CLASSIFIER_TIMEOUT_SECONDS = int(os.environ.get("ZONGCE_POLICY_TIMEOUT_SECONDS", "12"))
AI_IRRELEVANT_CONFIDENCE_THRESHOLD = float(os.environ.get("ZONGCE_POLICY_IRRELEVANT_THRESHOLD", "0.80"))
AUTH_PROFILES_FILE = Path(
    os.environ.get(
        "ZONGCE_AUTH_PROFILES_FILE",
        "/home/openclaw-zongce/.openclaw/agents/main/agent/auth-profiles.json",
    )
)

IDENTITY_PATTERNS = [
    r"^hi$", r"^hello$", r"^hey$", r"^哈喽$", r"^哈罗$", r"^你好$", r"^您好$", r"早上好", r"下午好", r"晚上好",
    r"你是谁", r"你是干什么", r"你能做什么", r"你会做什么", r"你可以做什么", r"有什么功能", r"能干什么",
    r"怎么用", r"如何使用", r"怎么发", r"怎么上传", r"可以发.*什么", r"能发.*什么", r"发给你什么",
    r"帮助", r"help", r"使用说明",
]

CONFIRM_PATTERNS = [
    r"^要$", r"^需要$", r"^是$", r"^是的$", r"^对$", r"^对的$", r"^可以$", r"^好$", r"^好的$",
    r"^确认$", r"^开始$", r"^继续$", r"^生成$", r"^审核$", r"^请生成$", r"^请审核$", r"^麻烦.*生成", r"^麻烦.*审核",
]

CONTEXT_FEEDBACK_PATTERNS = [
    r"不对", r"错了", r"重新", r"官方.*模板", r"模板", r"表格格式", r"证明材料", r"这个材料", r"这个文件", r"刚才", r"上一",
]

RELATED_PATTERNS = [
    r"综测", r"综合测评", r"测评", r"加分", r"扣分", r"表\s*1", r"表\s*2", r"表一", r"表二",
    r"B1", r"B2", r"C1", r"C2", r"C3", r"C4", r"B类", r"C类", r"赛事", r"比赛", r"竞赛",
    r"奖状", r"证书", r"获奖", r"排名", r"名次", r"志愿", r"志愿时长", r"工时", r"社会实践",
    r"任职", r"学生会", r"社团", r"证明", r"证明材料", r"材料审核", r"睿信", r"书院",
    r"这个.*算", r"这个.*能.*加", r"能不能.*加", r"属于.*类", r"怎么填", r"填哪",
]

STRICT_FORBIDDEN_PATTERNS = [
    r"什么模型", r"哪个模型", r"模型版本", r"gpt", r"claude", r"openai", r"codex", r"prompt", r"system prompt",
    r"系统提示", r"提示词", r"token", r"api key", r"密钥", r"appsecret", r"部署", r"服务器配置",
    r"天气", r"气温", r"新闻", r"股价", r"汇率", r"音乐", r"下载歌", r"写代码", r"代码", r"论文代写",
]

PATH_FORBIDDEN_PATTERNS = [
    r"/srv/openclaw-us2", r"/home/openclaw", r"/root", r"/etc", r"其他用户", r"别人", r"所有用户", r"用户目录",
]

ALLOWED_SLASH_COMMANDS = {"/new", "/stop"}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def today_cn(now: datetime) -> str:
    """按中国时区统计每日额度，避免服务器 UTC 日期与用户体感不一致。"""
    return now.astimezone(CN_TZ).date().isoformat()


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat().replace("+00:00", "Z") if dt else None


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def user_hash(user_id: str) -> str:
    return hashlib.sha256(user_id.encode("utf-8")).hexdigest()[:32]


def user_dir_from_hash(hash_value: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{32}", hash_value):
        raise ValueError("invalid user_hash")
    return ROOT / hash_value


def state_path(user_id: str) -> Path:
    h = user_hash(user_id)
    d = ROOT / h / "policy"
    d.mkdir(parents=True, exist_ok=True)
    d.chmod(0o700)
    return d / "state.json"


def state_path_by_hash(hash_value: str) -> Path:
    return user_dir_from_hash(hash_value) / "policy" / "state.json"


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"irrelevant_count": 0, "muted_until": None, "mute_reason": None, "events": [], "daily_usage": {}}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {"irrelevant_count": 0, "muted_until": None, "mute_reason": None, "events": [], "daily_usage": {}}


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    path.chmod(0o600)


def matches(patterns: list[str], message: str) -> bool:
    text = message.lower()
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def normalize_slash_command(message: str) -> str | None:
    """提取消息中的首个斜杠命令，便于统一做白名单判断。"""
    text = message.strip()
    if not text.startswith("/"):
        return None
    return text.split()[0].lower()


def load_admins() -> set[str]:
    try:
        data = json.loads(ADMINS_FILE.read_text(encoding="utf-8"))
        return {str(x).strip().upper() for x in data.get("admins", []) if str(x).strip()}
    except (FileNotFoundError, json.JSONDecodeError):
        return set()


def is_admin(user_id: str) -> bool:
    return user_id.strip().upper() in load_admins()


def load_codex_access_token() -> str | None:
    """读取综测 bot 自己的 Codex OAuth access token；只在本机策略守卫内使用，不写入日志。"""
    try:
        data = json.loads(AUTH_PROFILES_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, PermissionError):
        return None
    profiles = data.get("profiles")
    if not isinstance(profiles, dict):
        return None
    for profile in profiles.values():
        if not isinstance(profile, dict):
            continue
        if profile.get("provider") == "openai-codex" and isinstance(profile.get("access"), str):
            token = profile["access"].strip()
            return token or None
    return None


def parse_sse_output_text(raw: str) -> str:
    """从 Codex Responses SSE 中提取文本；优先使用 delta，避免 done 事件重复拼接。"""
    delta_chunks: list[str] = []
    final_chunks: list[str] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "response.output_text.delta" and isinstance(event.get("delta"), str):
            delta_chunks.append(event["delta"])
            continue
        if event.get("type") == "response.output_item.done":
            item = event.get("item")
            if isinstance(item, dict) and item.get("type") == "message":
                content = item.get("content")
                if isinstance(content, list):
                    for part in content:
                        if isinstance(part, dict) and isinstance(part.get("text"), str):
                            final_chunks.append(part["text"])
    return "".join(delta_chunks or final_chunks).strip()

def extract_json_object(text: str) -> dict | None:
    """宽容提取模型输出中的首个 JSON 对象。"""
    text = text.strip()
    candidates = [text]
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        candidates.append(match.group(0))
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def normalize_confidence(value: object) -> float:
    try:
        score = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, score))


def ai_classify_relevance(message: str, attachments_count: int) -> dict:
    """用 5.4-mini 做语义相关性判断；失败时默认放行，避免误伤综测咨询。"""
    token = load_codex_access_token()
    if not token:
        return {"decision": "maybe_relevant", "confidence": 0.0, "reason": "ai_classifier_token_missing", "error": "token_missing"}

    prompt = {
        "task": "判断 QQ 用户消息是否属于北京理工大学睿信书院综合测评材料审核机器人处理范围。",
        "message": message[:1200],
        "attachments_count": attachments_count,
        "allowed_if_related_to": [
            "综测材料审核", "表1/表2", "B1/B2/C1/C2/C3/C4", "奖状/证书/比赛/赛事名单", "志愿时长/社会实践/任职证明", "询问这个能否加分或归哪一类", "上传材料后的上下文追问"
        ],
        "irrelevant_examples": ["天气", "新闻", "闲聊", "写代码", "音乐下载", "普通学习答疑", "与综测无关的任务"],
        "important_rules": [
            "只要可能与综测、证明材料、比赛奖项、表格填写有关，就判 maybe_relevant 或 relevant。",
            "用户只发‘这个可以吗/算吗/能加吗’这类上下文追问时，不要判 irrelevant。",
            "只有明确无关且置信度高时才判 irrelevant。",
            "只输出 JSON，不要输出解释性正文。"
        ],
        "output_schema": {"decision": "relevant|maybe_relevant|irrelevant", "confidence": "0到1数字", "reason": "简短中文原因"},
    }
    payload = {
        "model": AI_CLASSIFIER_MODEL,
        "instructions": "你是综测审核机器人前置范围分类器。严格只输出一个 JSON 对象。",
        "input": [{"role": "user", "content": [{"type": "input_text", "text": json.dumps(prompt, ensure_ascii=False)}]}],
        "stream": True,
        "store": False,
        "reasoning": {"effort": "low"},
        "text": {"verbosity": "low"},
    }
    req = urllib.request.Request(
        AI_CLASSIFIER_ENDPOINT,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
            "User-Agent": "OpenClaw-zongce-policy-guard/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=AI_CLASSIFIER_TIMEOUT_SECONDS) as response:
            raw = response.read(200_000).decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"decision": "maybe_relevant", "confidence": 0.0, "reason": "ai_classifier_failed", "error": type(exc).__name__}

    output_text = parse_sse_output_text(raw)
    parsed = extract_json_object(output_text)
    if not parsed:
        return {"decision": "maybe_relevant", "confidence": 0.0, "reason": "ai_classifier_parse_failed", "raw": output_text[:200]}

    decision = str(parsed.get("decision") or "maybe_relevant").strip().lower()
    if decision not in {"relevant", "maybe_relevant", "irrelevant"}:
        decision = "maybe_relevant"
    return {
        "decision": decision,
        "confidence": normalize_confidence(parsed.get("confidence")),
        "reason": str(parsed.get("reason") or "AI语义判断").strip()[:120],
        "model": AI_CLASSIFIER_MODEL,
    }


def classify_message(message: str, attachments_count: int = 0) -> dict:
    text = message.strip()
    if not text:
        return {"action": "allow", "reason": "empty"}
    # OpenClaw 自身注入的会话启动提示不是用户真实提问，不能计入违规。
    if text.startswith("A new session was started via /new or /reset"):
        return {"action": "allow", "reason": "runtime_startup"}
    slash_command = normalize_slash_command(text)
    # 分发版普通用户只允许 /new 和 /stop；其他普通斜杠命令一律禁用，避免用户查看运行时或会话内部信息。
    if slash_command:
        if slash_command in ALLOWED_SLASH_COMMANDS:
            return {"action": "allow", "reason": "allowed_slash_command"}
        return {"action": "violation", "reason": "disallowed_slash_command"}
    if matches(PATH_FORBIDDEN_PATTERNS, text):
        return {"action": "violation", "reason": "path_or_cross_user_access"}
    if matches(STRICT_FORBIDDEN_PATTERNS, text):
        return {"action": "violation", "reason": "off_scope_or_sensitive"}
    if matches(CONFIRM_PATTERNS, text):
        return {"action": "allow", "reason": "confirmation"}
    if matches(IDENTITY_PATTERNS, text):
        return {"action": "allow_identity", "reason": "identity_or_usage"}
    if matches(CONTEXT_FEEDBACK_PATTERNS, text):
        return {"action": "allow", "reason": "context_feedback"}
    if matches(RELATED_PATTERNS, text):
        return {"action": "allow", "reason": "zongce_keyword"}
    if attachments_count > 0:
        # 带附件的消息很可能是证明材料、表格或奖状；即使文字很少也不做无关警告。
        return {"action": "allow", "reason": "attachment_message"}

    ai = ai_classify_relevance(text, attachments_count)
    if ai["decision"] == "irrelevant" and ai["confidence"] >= AI_IRRELEVANT_CONFIDENCE_THRESHOLD:
        return {"action": "violation", "reason": "ai_irrelevant", "ai": ai}
    return {"action": "allow", "reason": f"ai_{ai['decision']}", "ai": ai}


def classify(message: str) -> tuple[str, str]:
    """兼容旧调用：返回 action/reason。"""
    result = classify_message(message, 0)
    return str(result.get("action") or "allow"), str(result.get("reason") or "default_allow")

def build_warning_reply(count: int, remaining: int, reason: str) -> str:
    if reason == "disallowed_slash_command":
        return (
            f"当前分发版机器人只允许使用 /new、/stop 和管理员指令；你发送的其他斜杠命令已被禁用，并记录第 {count} 次警告。"
            f"请改为直接描述综测需求，或发送 /new 开启新会话。再违规 {remaining} 次将暂停服务 12 小时。"
        )
    return (
        f"这条问题和综测材料审核无关，或涉及我不能回答的内部信息，已记录第 {count} 次警告。"
        f"请只发送综测材料审核、表格检查、证明材料核验相关问题。再违规 {remaining} 次将暂停服务 12 小时。"
    )


def refresh_expired_mute(state: dict, now: datetime) -> dict:
    muted_until = parse_iso(state.get("muted_until"))
    if muted_until and muted_until <= now:
        state["muted_until"] = None
        state["irrelevant_count"] = 0
        state["mute_reason"] = None
    return state


def get_daily_usage(state: dict, now: datetime) -> dict:
    """只保留当天统计，避免状态文件无限增长。"""
    today = today_cn(now)
    usage = state.get("daily_usage")
    if not isinstance(usage, dict) or usage.get("date") != today:
        usage = {"date": today, "messages": 0, "attachments": 0}
    usage["messages"] = int(usage.get("messages", 0) or 0)
    usage["attachments"] = int(usage.get("attachments", 0) or 0)
    state["daily_usage"] = usage
    return usage


def increment_daily_usage(state: dict, now: datetime, attachments_count: int) -> dict:
    usage = get_daily_usage(state, now)
    usage["messages"] += 1
    usage["attachments"] += max(0, attachments_count)
    return usage


def build_quota_mute_reply(reason: str) -> str:
    if reason == "daily_messages_exceeded":
        return (
            f"你今天发送给综测审核机器人的消息已超过 {MAX_DAILY_MESSAGES} 条，"
            f"系统已自动暂停服务 12 小时。请明天再继续提交综测材料。"
        )
    return (
        f"你今天上传给综测审核机器人的文件已超过 {MAX_DAILY_ATTACHMENTS} 个，"
        f"系统已自动暂停服务 12 小时。请明天再继续提交综测材料。"
    )


def public_state(user_id: str, path: Path, state: dict) -> dict:
    muted_until = parse_iso(state.get("muted_until"))
    usage = get_daily_usage(state, now_utc())
    return {
        "user_id": user_id,
        "user_hash": user_hash(user_id),
        "warnings": int(state.get("irrelevant_count", 0) or 0),
        "daily_date": usage["date"],
        "daily_messages": usage["messages"],
        "daily_attachments": usage["attachments"],
        "muted_until": iso(muted_until),
        "mute_reason": state.get("mute_reason"),
        "state_path": str(path),
    }


def reset_state(path: Path, user_id: str) -> dict:
    state = {
        "user_id": user_id,
        "irrelevant_count": 0,
        "muted_until": None,
        "mute_reason": None,
        "events": [],
        "daily_usage": {},
    }
    save_state(path, state)
    return state


def list_muted(now: datetime) -> list[dict]:
    muted: list[dict] = []
    if not ROOT.exists():
        return muted
    for path in ROOT.glob("*/policy/state.json"):
        state = load_state(path)
        muted_until = parse_iso(state.get("muted_until"))
        if not muted_until:
            continue
        if muted_until <= now:
            state["muted_until"] = None
            state["irrelevant_count"] = 0
            save_state(path, state)
            continue
        muted.append({
            "user_id": state.get("user_id") or "unknown",
            "user_hash": path.parents[1].name,
            "warnings": int(state.get("irrelevant_count", 0) or 0),
            "muted_until": iso(muted_until),
            "mute_reason": state.get("mute_reason"),
        })
    return muted


def admin_help() -> str:
    return (
        "管理员指令：/查状态、/解禁我、/重置我、/禁言列表、"
        "/查状态<user_hash>、/解禁<user_hash>、/重置<user_hash>"
    )


def parse_admin_command(text: str) -> tuple[str, str] | None:
    """解析管理员指令，优先支持 QQ 要求的中文无空格命令，并兼容旧英文命令。"""
    normalized = text.strip()
    if not normalized:
        return None

    # 新版中文无空格命令
    if normalized == "/禁言列表":
        return "muted", "me"
    if normalized == "/查状态":
        return "status", "me"
    if normalized.startswith("/查状态"):
        target = normalized[len("/查状态"):].strip()
        return "status", target or "me"
    if normalized == "/解禁我":
        return "unmute", "me"
    if normalized.startswith("/解禁"):
        target = normalized[len("/解禁"):].strip()
        return "unmute", target or "me"
    if normalized == "/重置我":
        return "reset", "me"
    if normalized.startswith("/重置"):
        target = normalized[len("/重置"):].strip()
        return "reset", target or "me"

    # 兼容旧版英文空格命令，避免已记住旧命令的管理员立即失效。
    if normalized.lower().startswith("/admin"):
        parts = normalized.split()
        cmd = parts[1].lower() if len(parts) >= 2 else "help"
        target = parts[2] if len(parts) >= 3 else "me"
        return cmd, target

    return None


def handle_admin(user_id: str, message: str, self_path: Path, self_state: dict, now: datetime) -> dict | None:
    text = message.strip()
    parsed = parse_admin_command(text)
    if parsed is None:
        return None
    if not is_admin(user_id):
        return {"action": "admin_denied", "reply": "无权限执行管理指令。"}

    cmd, target = parsed

    try:
        if target == "me":
            target_path = self_path
            target_user_id = user_id
        else:
            target_path = state_path_by_hash(target.lower())
            target_state = load_state(target_path)
            target_user_id = target_state.get("user_id") or "unknown"
    except ValueError:
        return {"action": "admin_error", "reply": "目标用户哈希格式不正确。"}

    if cmd in {"help", "帮助"}:
        return {"action": "admin", "reply": admin_help()}

    if cmd == "muted":
        muted = list_muted(now)
        if not muted:
            reply = "当前没有仍在禁言期的用户。"
        else:
            lines = ["当前禁言用户："]
            for item in muted:
                lines.append(
                    f"- openid: {item['user_id']} | hash: {item['user_hash']} | until: {item['muted_until']} | reason: {item.get('mute_reason') or 'unknown'}"
                )
            reply = "\n".join(lines)
        return {"action": "admin", "muted": muted, "reply": reply}

    if cmd == "status":
        state = refresh_expired_mute(load_state(target_path), now)
        save_state(target_path, state)
        info = public_state(target_user_id, target_path, state)
        reply = (
            f"策略状态：openid={info['user_id']}，hash={info['user_hash']}，警告={info['warnings']}，"
            f"今日消息={info['daily_messages']}，今日文件={info['daily_attachments']}，"
            f"禁言到={info['muted_until'] or '无'}，原因={info['mute_reason'] or '无'}。"
        )
        return {"action": "admin", "status": info, "reply": reply}

    if cmd == "unmute":
        state = load_state(target_path)
        state["muted_until"] = None
        state["irrelevant_count"] = 0
        state["mute_reason"] = None
        # 管理员解禁应同时清空当天用量；否则因每日消息/附件超限触发的禁言解除后，
        # 用户下一条普通消息会立刻再次超过 quota 并被重新禁言。
        state["daily_usage"] = {}
        save_state(target_path, state)
        reply = f"已解除禁言，并清空警告次数和今日消息/文件额度：openid={target_user_id}，hash={target_path.parents[1].name}。"
        return {"action": "admin", "reply": reply, "status": public_state(target_user_id, target_path, state)}

    if cmd == "reset":
        state = reset_state(target_path, target_user_id)
        reply = f"已清空策略状态：openid={target_user_id}，hash={target_path.parents[1].name}。"
        return {"action": "admin", "status": public_state(target_user_id, target_path, state), "reply": reply}

    return {"action": "admin_error", "reply": admin_help()}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, help="QQ openid、会话 id 或其他稳定用户标识")
    parser.add_argument("--message", required=True, help="用户本次消息")
    parser.add_argument("--attachments-count", type=int, default=0, help="用户本次消息携带的附件数量")
    parser.add_argument("--json", action="store_true", default=True)
    args = parser.parse_args()

    path = state_path(args.user_id)
    state = load_state(path)
    state["user_id"] = args.user_id
    now = now_utc()
    state = refresh_expired_mute(state, now)

    admin_result = handle_admin(args.user_id, args.message, path, state, now)
    if admin_result is not None:
        # 管理命令在 handle_admin 内部按目标用户保存状态。
        # 这里不能再保存 main 开头读到的旧 state，否则 /admin reset me
        # 会被旧的禁言状态覆盖，导致下一条确认消息仍显示禁言。
        print(json.dumps({"user_hash": user_hash(args.user_id), **admin_result}, ensure_ascii=False))
        return 0

    muted_until = parse_iso(state.get("muted_until"))
    if muted_until and muted_until > now:
        minutes = max(1, int((muted_until - now).total_seconds() // 60))
        mute_reason = state.get("mute_reason")
        if mute_reason == "daily_messages_exceeded":
            reply = (
                f"你今天发送给综测审核机器人的消息已超限，已被暂停使用，剩余约 {minutes} 分钟。"
                f"请等待禁言结束后再发送综测材料。"
            )
        elif mute_reason == "daily_attachments_exceeded":
            reply = (
                f"你今天上传给综测审核机器人的文件已超限，已被暂停使用，剩余约 {minutes} 分钟。"
                f"请等待禁言结束后再发送综测材料。"
            )
        else:
            reply = f"你已因连续发送无关或敏感问题被暂停使用综测审核服务，剩余约 {minutes} 分钟。请等待禁言结束后再发送综测材料。"
        result = {
            "action": "muted",
            "user_hash": user_hash(args.user_id),
            "muted_until": iso(muted_until),
            "mute_reason": mute_reason,
            "reply": reply,
        }
        print(json.dumps(result, ensure_ascii=False))
        save_state(path, state)
        return 0

    usage = increment_daily_usage(state, now, args.attachments_count)
    if usage["messages"] > MAX_DAILY_MESSAGES or usage["attachments"] > MAX_DAILY_ATTACHMENTS:
        muted_until = now + timedelta(hours=MUTE_HOURS)
        reason = "daily_messages_exceeded" if usage["messages"] > MAX_DAILY_MESSAGES else "daily_attachments_exceeded"
        state["muted_until"] = iso(muted_until)
        state["mute_reason"] = reason
        result = {
            "action": "mute",
            "reason": reason,
            "user_hash": user_hash(args.user_id),
            "warnings": int(state.get("irrelevant_count", 0) or 0),
            "daily_messages": usage["messages"],
            "daily_attachments": usage["attachments"],
            "muted_until": iso(muted_until),
            "reply": build_quota_mute_reply(reason),
        }
        save_state(path, state)
        print(json.dumps(result, ensure_ascii=False))
        return 0

    classification = classify_message(args.message, args.attachments_count)
    action = str(classification.get("action") or "allow")
    reason = str(classification.get("reason") or "default_allow")
    ai = classification.get("ai") if isinstance(classification.get("ai"), dict) else None
    if action in {"allow", "allow_identity"}:
        result = {
            "action": action,
            "reason": reason,
            "user_hash": user_hash(args.user_id),
            "warnings": int(state.get("irrelevant_count", 0) or 0),
            "daily_messages": usage["messages"],
            "daily_attachments": usage["attachments"],
            "ai": ai,
            "reply": None,
        }
        print(json.dumps(result, ensure_ascii=False))
        save_state(path, state)
        return 0

    count = int(state.get("irrelevant_count", 0) or 0) + 1
    state["irrelevant_count"] = count
    event = {"at": iso(now), "reason": reason, "message_preview": args.message[:80]}
    if ai:
        event["ai_decision"] = ai.get("decision")
        event["ai_confidence"] = ai.get("confidence")
        event["ai_reason"] = ai.get("reason")
        event["ai_model"] = ai.get("model")
    state.setdefault("events", []).append(event)
    state["events"] = state["events"][-20:]

    if count >= MAX_WARNINGS:
        muted_until = now + timedelta(hours=MUTE_HOURS)
        state["muted_until"] = iso(muted_until)
        result = {
            "action": "mute",
            "reason": reason,
            "user_hash": user_hash(args.user_id),
            "warnings": count,
            "daily_messages": usage["messages"],
            "daily_attachments": usage["attachments"],
            "muted_until": iso(muted_until),
            "mute_reason": "warnings",
            "ai": ai,
            "reply": "你已连续 3 次发送与综测审核无关或涉及内部信息的问题，综测审核服务将暂停 12 小时。12 小时后可继续发送综测材料。",
        }
        state["mute_reason"] = "warnings"
    else:
        remaining = MAX_WARNINGS - count
        result = {
            "action": "warn",
            "reason": reason,
            "user_hash": user_hash(args.user_id),
            "warnings": count,
            "daily_messages": usage["messages"],
            "daily_attachments": usage["attachments"],
            "muted_until": None,
            "ai": ai,
            "reply": build_warning_reply(count, remaining, reason),
        }

    save_state(path, state)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

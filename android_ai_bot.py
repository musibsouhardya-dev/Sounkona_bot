"""Android AI Bot (Termux + Telegram + Gemini REST, compact for mobile paste)."""
from __future__ import annotations
import base64, json, logging, os, subprocess, sys, threading, time, uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
import requests

DATA_DIR = Path.home() / ".android_ai_bot"
DATA_DIR.mkdir(parents=True, exist_ok=True)
NOTES_FILE, LOG_FILE = DATA_DIR / "notes.json", DATA_DIR / "bot.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[logging.StreamHandler(), RotatingFileHandler(LOG_FILE, maxBytes=262144, backupCount=2)],
)
log = logging.getLogger("bot")

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
GEM_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
ALLOW_UID = int(os.environ.get("ALLOWED_TELEGRAM_USER_ID", "0").strip() or "0")
MD_URL = os.environ.get("MACRODROID_WEBHOOK_URL", "").strip().rstrip("/")
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
TZ_NAME = os.environ.get("BOT_TIMEZONE", "Asia/Kolkata").strip()
M_TIME = os.environ.get("MORNING_SUMMARY_TIME", "07:00").strip()
STARTED = datetime.now(timezone.utc)
TG_API = f"https://api.telegram.org/bot{TG_TOKEN}"
TG_FILE = f"https://api.telegram.org/file/bot{TG_TOKEN}"
GEM_URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
BLOCKED = ("bank", "upi", "gpay", "paytm", "phonepe", "bhim", "cred", "wallet", "otp", "authenticator")
PENDING: dict[str, dict[str, Any]] = {}
LOCK = threading.Lock()

try:
    TZ = ZoneInfo(TZ_NAME)
except ZoneInfoNotFoundError:
    TZ = timezone(timedelta(hours=5, minutes=30))
try:
    M_H, M_M = (int(x) for x in M_TIME.split(":", 1))
except Exception:
    M_H, M_M = 7, 0


def tg(method: str, payload: dict[str, Any] | None = None, timeout: int = 35) -> dict[str, Any]:
    r = requests.post(f"{TG_API}/{method}", json=payload or {}, timeout=timeout)
    r.raise_for_status()
    return r.json()


def send(cid: int, text: str, markup: dict[str, Any] | None = None) -> None:
    p: dict[str, Any] = {"chat_id": cid, "text": text[:3980]}
    if markup:
        p["reply_markup"] = markup
    try:
        tg("sendMessage", p, 20)
    except Exception as e:
        log.error("sendMessage failed: %s", e)


def tcmd(args: list[str], timeout: int = 15) -> tuple[bool, str]:
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return (p.returncode == 0), (p.stdout if p.returncode == 0 else p.stderr or p.stdout).strip()
    except Exception as e:
        return False, str(e)


def md(trigger: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    if not MD_URL:
        return {"ok": False, "error": "MACRODROID_WEBHOOK_URL not set."}
    try:
        r = requests.get(f"{MD_URL}/{trigger.lstrip('/')}", params=params or {}, timeout=12)
        return {"ok": r.ok, "status": r.status_code, "text": r.text[:200]}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def load_notes() -> list[dict[str, str]]:
    try:
        return json.loads(NOTES_FILE.read_text("utf-8")) if NOTES_FILE.exists() else []
    except Exception:
        return []


def get_battery() -> dict[str, Any]:
    ok, out = tcmd(["termux-battery-status"])
    if not ok:
        return {"ok": False, "error": out}
    try:
        return {"ok": True, "battery": json.loads(out)}
    except Exception:
        return {"ok": True, "raw": out}


def set_setting(setting: str, value: str) -> dict[str, Any]:
    s, v = setting.strip().lower(), value.strip().lower()
    if s == "torch" and v in ("on", "off"):
        ok, out = tcmd(["termux-torch", v])
        return {"ok": ok, "detail": out or f"Torch {v}"}
    if s in ("volume_media", "volume_ring"):
        ok, out = tcmd(["termux-volume", "music" if s == "volume_media" else "ring", v])
        return {"ok": ok, "detail": out or f"{s}={v}"}
    if s in ("wifi", "dnd", "routine"):
        return md(f"setting_{s}", {"value": v})
    return {"ok": False, "error": f"Unsupported setting: {s}"}


def read_notifs(app_filter: str = "", limit: int = 10) -> dict[str, Any]:
    ok, out = tcmd(["termux-notification-list"])
    if not ok:
        return {"ok": False, "error": out}
    try:
        items = json.loads(out)
    except Exception:
        return {"ok": False, "error": "Invalid notification JSON"}
    res, f = [], app_filter.strip().lower()
    for n in items:
        pkg, title, txt = str(n.get("packageName", "")), str(n.get("title", "")), str(n.get("content", ""))
        if f and f not in pkg.lower() and f not in title.lower():
            continue
        res.append({"app": pkg, "title": title, "text": txt})
        if len(res) >= max(1, min(int(limit), 25)):
            break
    return {"ok": True, "count": len(res), "notifications": res}


def queue_action(kind: str, data: dict[str, Any]) -> dict[str, Any]:
    aid = uuid.uuid4().hex[:8]
    with LOCK:
        PENDING[aid] = {"type": kind, **data}
    return {"ok": True, "status": "awaiting_user_approval", "action_id": aid}


TOOLS = [
    {"name": "get_battery", "description": "Read phone battery level and status.", "parameters": {"type": "OBJECT", "properties": {}}},
    {"name": "set_setting", "description": "Change wifi, dnd, volume_media, volume_ring, torch, or routine (e.g. study_mode).",
     "parameters": {"type": "OBJECT", "properties": {"setting": {"type": "STRING"}, "value": {"type": "STRING"}}, "required": ["setting", "value"]}},
    {"name": "read_notifs", "description": "Read active Android notifications.",
     "parameters": {"type": "OBJECT", "properties": {"app_filter": {"type": "STRING"}, "limit": {"type": "INTEGER"}}}},
    {"name": "queue_reply", "description": "Queue an SMS or WhatsApp reply for user tap approval.",
     "parameters": {"type": "OBJECT", "properties": {"recipient": {"type": "STRING"}, "channel": {"type": "STRING"}, "message_text": {"type": "STRING"}}, "required": ["recipient", "channel", "message_text"]}},
    {"name": "queue_macro", "description": "Queue a MacroDroid UI macro for user tap approval.",
     "parameters": {"type": "OBJECT", "properties": {"macro_name": {"type": "STRING"}, "app_name": {"type": "STRING"}, "extra_text": {"type": "STRING"}}, "required": ["macro_name", "app_name"]}},
    {"name": "save_note", "description": "Save a local note.",
     "parameters": {"type": "OBJECT", "properties": {"title": {"type": "STRING"}, "body": {"type": "STRING"}}, "required": ["title", "body"]}},
    {"name": "list_notes", "description": "List saved notes.", "parameters": {"type": "OBJECT", "properties": {"limit": {"type": "INTEGER"}}}},
    {"name": "set_reminder", "description": "Schedule a reminder in minutes.",
     "parameters": {"type": "OBJECT", "properties": {"minutes": {"type": "INTEGER"}, "text": {"type": "STRING"}}, "required": ["minutes", "text"]}},
]

SYS_PROMPT = (
    "You are a concise Android automation assistant. Use the tools to check battery, change settings, "
    "read notifications, save notes, set reminders, or queue replies/macros. For voice notes, begin with "
    "'Heard: <brief transcript>'. Never send messages or run UI macros without queueing approval. "
    "Never automate banking, UPI, wallet, or OTP apps."
)


def gem(contents: list[dict[str, Any]], use_tools: bool = True) -> dict[str, Any]:
    body: dict[str, Any] = {"system_instruction": {"parts": [{"text": SYS_PROMPT}]}, "contents": contents, "generationConfig": {"temperature": 0.2}}
    if use_tools:
        body["tools"] = [{"function_declarations": TOOLS}]
    r = requests.post(GEM_URL, headers={"x-goog-api-key": GEM_KEY, "Content-Type": "application/json"}, json=body, timeout=60)
    r.raise_for_status()
    return r.json()


def run_tool(name: str, a: dict[str, Any], cid: int) -> dict[str, Any]:
    if name == "get_battery":
        return get_battery()
    if name == "set_setting":
        return set_setting(str(a.get("setting", "")), str(a.get("value", "")))
    if name == "read_notifs":
        return read_notifs(str(a.get("app_filter", "")), int(a.get("limit", 10)))
    if name == "queue_reply":
        return queue_action("reply", {"recipient": str(a.get("recipient", "")), "channel": str(a.get("channel", "whatsapp")).lower(), "text": str(a.get("message_text", ""))})
    if name == "queue_macro":
        m, app = str(a.get("macro_name", "")), str(a.get("app_name", ""))
        if any(k in f"{m} {app}".lower() for k in BLOCKED):
            return {"ok": False, "error": "Blocked: banking/UPI/OTP apps cannot be automated."}
        return queue_action("macro", {"macro_name": m, "app_name": app, "extra": str(a.get("extra_text", ""))})
    if name == "save_note":
        notes = load_notes()
        item = {"at": datetime.now(TZ).strftime("%Y-%m-%d %H:%M"), "title": str(a.get("title", "")), "body": str(a.get("body", ""))}
        notes.append(item)
        NOTES_FILE.write_text(json.dumps(notes, indent=2), "utf-8")
        return {"ok": True, "note": item}
    if name == "list_notes":
        return {"ok": True, "notes": load_notes()[-max(1, min(int(a.get("limit", 10)), 25)):]}
    if name == "set_reminder":
        mins, txt = max(1, min(int(a.get("minutes", 5)), 10080)), str(a.get("text", "")).strip()
        def _fire() -> None:
            send(cid, f"Reminder: {txt}")
            tcmd(["termux-notification", "--title", "AI Bot Reminder", "--content", txt])
        t = threading.Timer(mins * 60, _fire); t.daemon = True; t.start()
        return {"ok": True, "minutes": mins, "text": txt}
    return {"ok": False, "error": f"Unknown tool: {name}"}


def run_turn(cid: int, parts: list[dict[str, Any]]) -> None:
    with LOCK:
        before = set(PENDING)
    contents = [{"role": "user", "parts": parts}]
    reply = "Done."
    try:
        for _ in range(5):
            data = gem(contents, True)
            mparts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts") or []
            contents.append({"role": "model", "parts": mparts})
            calls = [p["functionCall"] for p in mparts if "functionCall" in p]
            if not calls:
                reply = "\n".join(p.get("text", "").strip() for p in mparts if "text" in p).strip() or "Done."
                break
            contents.append({"role": "user", "parts": [{"functionResponse": {"name": c["name"], "response": {"result": run_tool(c["name"], c.get("args") or {}, cid)}}} for c in calls]})
    except Exception as e:
        send(cid, f"Error: {e}")
        return
    send(cid, reply)
    with LOCK:
        added = [(k, PENDING[k]) for k in PENDING if k not in before]
    for aid, act in added:
        msg = f"Approve {act['channel'].upper()} to {act['recipient']}?\n\n\"{act['text']}\"" if act["type"] == "reply" else f"Approve macro '{act['macro_name']}' on {act['app_name']}?"
        send(cid, msg, {"inline_keyboard": [[{"text": "Approve", "callback_data": f"ok:{aid}"}, {"text": "Cancel", "callback_data": f"no:{aid}"}]]})


def morning_text() -> str:
    snap = {"date": datetime.now(TZ).strftime("%a, %d %b %I:%M %p"), "battery": get_battery(), "notes": load_notes()[-8:], "notifs": read_notifs("", 12).get("notifications", [])}
    try:
        d = gem([{"role": "user", "parts": [{"text": "Write a crisp <150-word morning summary (Battery, Notes, Unread Notifications):\n" + json.dumps(snap)}]}], False)
        txt = "\n".join(p.get("text", "").strip() for p in d["candidates"][0]["content"]["parts"] if "text" in p).strip()
        if txt:
            return txt
    except Exception:
        pass
    return f"Morning Summary ({snap['date']})\nNotes: {len(snap['notes'])} | Notifs: {len(snap['notifs'])}"


def scheduler() -> None:
    last = ""
    while True:
        now = datetime.now(TZ)
        day = now.strftime("%Y-%m-%d")
        if now.hour == M_H and now.minute == M_M and last != day:
            last = day
            send(ALLOW_UID, morning_text())
        time.sleep(25)


def on_cmd(cid: int, text: str) -> None:
    parts = text.split()
    cmd = parts[0].lower().split("@")[0]
    if cmd == "/start":
        send(cid, "Android AI Bot online.\nSend text or voice notes, or use /morning, /status, /logs, /restart.")
    elif cmd == "/morning":
        send(cid, morning_text())
    elif cmd == "/status":
        b = get_battery().get("battery", {})
        up = str(timedelta(seconds=int((datetime.now(timezone.utc) - STARTED).total_seconds())))
        send(cid, f"Status\n- Uptime: {up}\n- Model: {MODEL}\n- Battery: {b.get('percentage', '?')}%\n- Morning: {M_H:02d}:{M_M:02d} ({TZ_NAME})\n- Notes: {len(load_notes())}")
    elif cmd == "/logs":
        n = max(5, min(int(parts[1]), 60)) if len(parts) > 1 and parts[1].isdigit() else 25
        tail = "".join(deque(LOG_FILE.open(errors="replace"), maxlen=n)).strip() if LOG_FILE.exists() else "No logs yet."
        send(cid, tail[-3800:] or "Log file empty.")
    elif cmd == "/restart":
        send(cid, "Restarting now...")
        time.sleep(1)
        os.execv(sys.executable, [sys.executable, *sys.argv])


def on_cb(cb: dict[str, Any]) -> None:
    if (cb.get("from") or {}).get("id") != ALLOW_UID:
        return
    try:
        tg("answerCallbackQuery", {"callback_query_id": cb["id"]}, 10)
    except Exception:
        pass
    dec, _, aid = (cb.get("data") or "").partition(":")
    with LOCK:
        act = PENDING.pop(aid, None)
    if not act:
        st = "Expired."
    elif dec != "ok":
        st = "Cancelled."
    elif act["type"] == "reply":
        if act["channel"] == "sms":
            ok, out = tcmd(["termux-sms-send", "-n", act["recipient"], act["text"]])
            st = "SMS sent." if ok else f"SMS failed: {out}"
        else:
            r = md("send_whatsapp_reply", {"contact": act["recipient"], "message": act["text"]})
            st = "Reply sent via MacroDroid." if r.get("ok") else f"Failed: {r}"
    else:
        r = md(act["macro_name"], {"app": act["app_name"], "text": act["extra"]})
        st = f"Macro '{act['macro_name']}' ran." if r.get("ok") else f"Failed: {r}"
    m = cb.get("message") or {}
    try:
        tg("editMessageText", {"chat_id": m["chat"]["id"], "message_id": m["message_id"], "text": st}, 15)
    except Exception:
        send(ALLOW_UID, st)


def main() -> None:
    if not (TG_TOKEN and GEM_KEY and ALLOW_UID):
        raise RuntimeError("Set TELEGRAM_BOT_TOKEN, GEMINI_API_KEY, and ALLOWED_TELEGRAM_USER_ID.")
    threading.Thread(target=scheduler, daemon=True).start()
    log.info("Starting Android AI Automation Bot...")
    offset = 0
    while True:
        try:
            for u in tg("getUpdates", {"offset": offset, "timeout": 30}, 40).get("result", []):
                offset = u["update_id"] + 1
                if "callback_query" in u:
                    on_cb(u["callback_query"])
                elif (m := u.get("message")) and (m.get("from") or {}).get("id") == ALLOW_UID:
                    cid = m["chat"]["id"]
                    if "text" in m:
                        t = m["text"].strip()
                        on_cmd(cid, t) if t.startswith("/") else run_turn(cid, [{"text": t}])
                    elif media := (m.get("voice") or m.get("audio")):
                        fp = tg("getFile", {"file_id": media["file_id"]}, 20)["result"]["file_path"]
                        raw = requests.get(f"{TG_FILE}/{fp}", timeout=30).content
                        run_turn(cid, [{"inline_data": {"mime_type": media.get("mime_type") or "audio/ogg", "data": base64.b64encode(raw).decode()}}, {"text": "Transcribe briefly as 'Heard: ...' and execute the Android command."}])
        except Exception as e:
            log.warning("Loop error: %s", e)
            time.sleep(5)


if __name__ == "__main__":
    main()

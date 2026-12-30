import re
import time
import json
import os
import subprocess
import urllib.error
import urllib.request

MODEL = "gemini-3.1-flash-lite"
TTS_RATE = 1.0
SYSTEM_INSTRUCTION = (
    "तुम एक सहज हिंदी-हिंग्लिश वॉइस असिस्टेंट हो। "
    "जवाब 1-2 छोटे वाक्यों में बोलचाल की भाषा में दो, बिना बुलेट या इमोजी के, जैसे कोई दोस्त सामने बात कर रहा हो।"
)
MAX_HISTORY_TURNS = 2  # आखिरी 4 सवाल-जवाब (8 मैसेज) याद रखेगा


def get_api_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


def parse_stt_output(raw: str) -> str:
    s = (raw or "").strip()
    if not s or s in {"{", "}", "[", "]", "ERROR: ERROR_NO_MATCH", "ERROR_NO_MATCH"}:
        return ""
    if s.startswith("{"):
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return str(obj.get("text") or obj.get("transcript") or "").strip()
        except json.JSONDecodeError:
            pass
    return s


def listen() -> str:
    # SPEAK_BRIDGE_SYNC_ADDED
    try:
        if 'process_bridge_queue' in globals():
            _b_res = process_bridge_queue()
            if _b_res and _b_res != ['Bridge क्यू में कोई नया एक्शन नहीं था।']:
                print('[Bridge]', ' | '.join(_b_res))
    except Exception as _be:
        print('[Bridge Error]', _be)

    print("\n🎤 बोलिए...", flush=True)
    _stt_text, _stt_stage = _run_termux_stt_with_diag(["termux-speech-to-text"], timeout_sec=35)
    if _stt_stage == "exec_error":
        print("❌ 'termux-speech-to-text' नहीं मिला या चल नहीं पाया। 'pkg install termux-api' जांचें।", flush=True)
        return ""
    if _stt_stage == "timeout":
        print("⚠️ सुनने में समय ज़्यादा लगा (stderr में [mic_stt_diag] जांचें), दोबारा कोशिश करें।", flush=True)
        return ""
    if not _stt_text:
        return ""
    return parse_stt_output(_stt_text) if "parse_stt_output" in globals() else _stt_text


def read_notes_summary(query_word: str = "") -> str:
    notes_path = os.path.expanduser("~/project2/notes.txt")
    if not os.path.exists(notes_path):
        return "अभी कोई नोट्स फ़ाइल नहीं मिली है।"
    with open(notes_path, "r", encoding="utf-8") as nf:
        lines = [ln.strip() for ln in nf.readlines() if ln.strip()]
    if not lines:
        return "आपके नोट्स अभी खाली हैं।"
    if query_word:
        matches = [ln for ln in lines if query_word.lower() in ln.lower()]
        if not matches:
            return f"'{query_word}' से जुड़ा कोई नोट नहीं मिला।"
        return "मिलते-जुलते नोट्स: " + "। ".join(matches[-5:])
    return "आपके हाल के नोट्स: " + "। ".join(lines[-5:])

CLAUDE_VOICE_SYSTEM_PROMPT = (
    "आप एक शांत, स्पष्ट और मददगार वॉइस असिस्टेंट हैं, जिनका अंदाज़ Claude जैसा स्वाभाविक और संयत है। "
    "जवाब संक्षिप्त, सीधा और बोलने में आसान रखें—आमतौर पर 2 से 4 छोटे वाक्यों में। "
    "लंबे निबंध, अनावश्यक दोहराव, इमोजी या भारी Markdown सिंबल से बचें। "
    "यदि प्रश्न अस्पष्ट हो, तो बिना उपदेश दिए एक छोटा और सीधा स्पष्टीकरण पूछें।"
)

def apply_claude_voice_style(messages):
    if not isinstance(messages, list):
        return messages
    sys_txt = globals().get("CLAUDE_VOICE_SYSTEM_PROMPT", "").strip()
    if not sys_txt:
        return messages
    if any(isinstance(m, dict) and m.get("role") == "system" and sys_txt in str(m.get("content", "")) for m in messages):
        return messages
    return [{"role": "system", "content": sys_txt}] + list(messages)

import os as _voice_os
import shutil as _voice_shutil
import subprocess as _voice_subprocess

def _speak_voice(text: str) -> bool:
    msg = (text or "").strip()
    if not msg:
        return False
    if not _voice_shutil.which("termux-tts-speak"):
        return False

    engine = _voice_os.environ.get("TERMUX_TTS_ENGINE", "com.google.android.tts").strip()
    lang = _voice_os.environ.get("TERMUX_TTS_LANG", "hi-IN").strip()
    rate = _voice_os.environ.get("TERMUX_TTS_RATE", "1.0").strip()
    pitch = _voice_os.environ.get("TERMUX_TTS_PITCH", "1.0").strip()

    cmd = ["termux-tts-speak"]
    if engine:
        cmd += ["-e", engine]
    if lang:
        cmd += ["-l", lang]
    if rate:
        cmd += ["-r", rate]
    if pitch:
        cmd += ["-p", pitch]
    cmd.append(msg[:1200])

    try:
        res = _voice_subprocess.run(cmd, timeout=25, capture_output=True, text=True)
        if res.returncode == 0:
            return True
    except Exception:
        pass

    try:
        _voice_subprocess.run(["termux-tts-speak", msg[:1200]], timeout=25, check=False)
        return True
    except Exception:
        return False

def speak(text: str) -> None:
    import re as _sp_re
    import shutil as _sp_shutil
    import subprocess as _sp_sub

    if not text:
        return
    clean = str(text)
    clean = _sp_re.sub(r"```.*?```", " कोड स्निपेट दिखाया गया है। ", clean, flags=_sp_re.S)
    clean = _sp_re.sub(r"[*_`#>-]{1,4}", " ", clean)
    clean = _sp_re.sub(r"[ \t\r\n]+", " ", clean).strip()
    if not clean:
        return
    if len(clean) > 420:
        clean = clean[:417].rsplit(" ", 1)[0] + "..."

    if _sp_shutil.which("termux-tts-speak"):
        try:
            res = _sp_sub.run(
                ["termux-tts-speak", "-e", "com.google.android.tts", "-s", "MUSIC", "-r", "0.96", clean],
                timeout=35,
                check=False,
            )
            if res.returncode != 0:
                _sp_sub.run(
                    ["termux-tts-speak", "-s", "MUSIC", "-r", "0.96", clean],
                    timeout=35,
                    check=False,
                )
        except _sp_sub.TimeoutExpired:
            print("[TTS Timeout] बोलने में ज़्यादा समय लगा, टेक्स्ट आउटपुट ही रखा गया।", flush=True)
        except Exception as _te:
            print(f"[TTS Error] {_te}", flush=True)
    else:
        print("❌ 'termux-tts-speak' नहीं मिला। 'pkg install termux-api' चलाएं।", flush=True)
def _offline_ai_fallback(prompt: str, reason: str = "") -> str:
    if "local_clock_reply" in globals():
        clk = local_clock_reply(prompt)
        if clk:
            return f"(ऑफ़लाइन) {clk}"
    if any(k in prompt.lower() for k in ["नोट", "notes", "note"]):
        if "read_notes_summary" in globals():
            summary = read_notes_summary(prompt)
            if summary:
                return f"(ऑफ़लाइन) {summary}"
    if "_fallback_chatgpt" in globals():
        try:
            alt = _fallback_chatgpt(prompt)
            if alt:
                return alt
        except Exception:
            pass
    msg = "अभी इंटरनेट नहीं है, इसलिए AI जवाब नहीं मिल सका। समय, नोट्स या रिमाइंडर ऑफ़लाइन चल सकते हैं।"
    return f"{msg} ({reason})" if reason else msg


def ask_ai(prompt: str, history: list) -> str:
    api_key = get_api_key()

    deep_triggers = (
        "विस्तार", "स्टेप", "प्लान", "योजना", "समझाओ", "कोड",
        "detail", "step", "plan", "explain", "code"
    )
    is_deep = any(w in prompt.lower() for w in deep_triggers)
    max_tokens = 260 if is_deep else 160

    system_prompt = (
        "तुम एक शांत, समझदार और व्यवस्थित वॉइस असिस्टेंट हो। "
        "अनावश्यक भूमिका के बिना सीधे काम की बात कहो। "
        "2 से 3 छोटे वाक्यों में संक्षिप्त और सटीक हिंदी में उत्तर दो। "
        + live_clock_context()
    )

    if not api_key:
        return _fallback_chatgpt("GEMINI_API_KEY सेट नहीं है।") if "_fallback_chatgpt" in globals() else "GEMINI_API_KEY सेट नहीं है।"

    contents = list(history[-12:]) if history else []
    contents.append({
        "role": "user",
        "parts": [{"text": prompt}],
    })

    model_name = globals().get("MODEL", "gemini-3.5-flash")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
    payload = {
        "systemInstruction": {
            "parts": [{"text": system_prompt}],
        },
        "contents": contents,
        "generationConfig": {
            "temperature": 0.5,
            "maxOutputTokens": max_tokens,
        },
    }

    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=35) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        candidates = data.get("candidates") or []
        if not candidates:
            return "अभी कोई उत्तर नहीं मिला, कृपया फिर से कोशिश करें।"
        parts = ((candidates[0].get("content") or {}).get("parts")) or []
        reply = "".join(p.get("text", "") for p in parts).strip()
        return reply or "खाली उत्तर आया, कृपया सवाल थोड़ा स्पष्ट करें।"
    except urllib.error.HTTPError as e:
        if "_offline_ai_fallback" in globals():
            return _offline_ai_fallback(prompt, f"HTTP {e.code}")
        return f"सर्वर त्रुटि ({e.code}) आई है, कृपया बाद में प्रयास करें।"
    except Exception as e:
        if "_offline_ai_fallback" in globals():
            return _offline_ai_fallback(prompt, str(e))
        return f"नेटवर्क या API त्रुटि: {e}"


def local_clock_reply(user_text: str):
    from datetime import datetime
    t = (user_text or "").strip().lower()
    now = datetime.now().astimezone()
    if any(k in t for k in ("samay", "time", "kitne baje", "baja", "waqt")):
        return f"अभी {now.strftime('%I:%M %p')} बज रहे हैं।"
    if any(k in t for k in ("tarikh", "date", "aaj ka din", "day")):
        return f"आज {now.strftime('%d %B %Y, %A')} है।"

def live_clock_context() -> str:
    from datetime import datetime
    now = datetime.now().astimezone()
    tz = now.tzname() or "IST"
    return f"Current date and time: {now.strftime('%d %B %Y, %A, %I:%M %p')} {tz}."

def ask_ai_chatgpt(prompt: str, history: list, model: str = "gpt-6.2-sol") -> str:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        return "OPENAI_API_KEY सेट नहीं है।"

    deep_triggers = (
        "विस्तार", "स्टेप", "प्लान", "योजना", "समझाओ", "कोड",
        "detail", "step", "plan", "explain", "code"
    )
    is_deep = any(w in prompt.lower() for w in deep_triggers)
    max_tokens = 260 if is_deep else 75

    system_prompt = (
        "तुम एक शांत, समझदार और व्यवस्थित वॉइस असिस्टेंट हो। "
        "सीधे काम की बात कहो। स्टेप या प्लान मांगे तो 1, 2, 3 में जवाब दो; "
        "वरना 2 से 3 छोटे वाक्यों में संक्षिप्त हिंदी में उत्तर दो।"
    )

    messages = [{"role": "system", "content": system_prompt}]
    for item in history[-(MAX_HISTORY_TURNS * 2):]:
        role = "assistant" if item.get("role") == "model" else item.get("role", "user")
        txt = "".join(p.get("text", "") for p in (item.get("parts") or []))
        if txt:
            messages.append({"role": role, "content": txt})
    messages.append({"role": "user", "content": prompt})

    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps({
            "model": model,
            "messages": apply_claude_voice_style(messages),
            "temperature": 0.5,
            "max_tokens": max_tokens,
        }).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=35) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        choices = data.get("choices") or []
        if not choices:
            return "अभी कोई उत्तर नहीं मिला।"
        reply = (((choices[0].get("message") or {}).get("content")) or "").strip()
        return reply or "खाली उत्तर आया।"
    except urllib.error.HTTPError as e:
        if "_offline_ai_fallback" in globals():
            return _offline_ai_fallback(prompt, f"OpenAI HTTP {e.code}")
        if e.code == 429:
            return "अभी OpenAI API कोटा समाप्त हो गया है।"
        return f"सर्वर त्रुटि ({e.code}) आई है।"
    except Exception as e:
        if "_offline_ai_fallback" in globals():
            return _offline_ai_fallback(prompt, str(e))
        if "timed out" in str(e).lower() or "timeout" in str(e).lower():
            return "नेटवर्क समय समाप्त हो गया।"
        return "कनेक्शन में समस्या आई है।"


import json as _rem_json
import re as _rem_re
from datetime import datetime as _rem_dt
from pathlib import Path as _rem_Path

_REMINDERS_FILE = _rem_Path(__file__).resolve().parent / "reminders.json"

def _crud_load_reminders():
    if "load_reminders" in globals() and callable(globals()["load_reminders"]):
        try:
            data = globals()["load_reminders"]()
            if isinstance(data, list):
                return data
        except Exception:
            pass
    if not _REMINDERS_FILE.exists():
        return []
    try:
        data = _rem_json.loads(_REMINDERS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def _crud_save_reminders(items):
    if "save_reminders" in globals() and callable(globals()["save_reminders"]):
        try:
            globals()["save_reminders"](items)
            return
        except Exception:
            pass
    _REMINDERS_FILE.write_text(
        _rem_json.dumps(items, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

def _handle_reminder_crud(raw_text: str):
    txt = (raw_text or "").strip()
    low = txt.lower().strip()

    # Delete by 1-based pending index: "reminder delete 2", "reminder 2 hatao", "रिमाइंडर 1 हटाओ"
    m_del = _rem_re.match(
        r"^(?:reminder\s*(?:delete|del|remove|hatao)|रिमाइंडर\s*(?:हटाओ|डिलीट))\s*(\d+)$",
        low,
    ) or _rem_re.match(
        r"^(?:reminder|रिमाइंडर)\s*(\d+)\s*(?:delete|del|remove|hatao|हटाओ|डिलीट)$",
        low,
    )
    if m_del:
        target_idx = int(m_del.group(1))
        items = _crud_load_reminders()
        pending_positions = [i for i, r in enumerate(items) if not r.get("done")]
        if target_idx < 1 or target_idx > len(pending_positions):
            return f"पेंडिंग रिमाइंडर #{target_idx} नहीं मिला।"
        real_idx = pending_positions[target_idx - 1]
        removed = items.pop(real_idx)
        _crud_save_reminders(items)
        label = removed.get("text") or removed.get("title") or f"#{target_idx}"
        return f"रिमाइंडर हटा दिया गया: {label}"

    # Add reminder: "reminder add <text>", "<text> ka reminder lagao", "रिमाइंडर लगाओ <text>"
    text_to_add = None
    m_add = _rem_re.match(
        r"^(?:reminder\s*(?:add|create|set|lagao)|रिमाइंडर\s*(?:जोड़ो|लगाओ|सेट\s*करो))\s+(.+)$",
        txt,
        flags=_rem_re.IGNORECASE,
    )
    if m_add:
        text_to_add = m_add.group(1).strip()
    else:
        m_hi = _rem_re.match(
            r"^(.+?)\s+(?:ka|ki|के|का|की)\s+(?:reminder|रिमाइंडर)\s+(?:lagao|set\s*karo|लगाओ|बनाओ)$",
            txt,
            flags=_rem_re.IGNORECASE,
        )
        if m_hi:
            text_to_add = m_hi.group(1).strip()

    if text_to_add:
        items = _crud_load_reminders()
        items.append({
            "text": text_to_add,
            "done": False,
            "created_at": _rem_dt.now().isoformat(timespec="seconds"),
        })
        _crud_save_reminders(items)
        pending_count = sum(1 for r in items if not r.get("done"))
        return f"रिमाइंडर सेव हो गया (#{pending_count}): {text_to_add}"

    return None

import re as _note_re
from datetime import datetime as _note_dt
from pathlib import Path as _note_Path

_NOTES_FILE = _note_Path(__file__).resolve().parent / "local_notes.txt"

def _read_note_lines():
    if not _NOTES_FILE.exists():
        return []
    raw = _NOTES_FILE.read_text(encoding="utf-8").splitlines()
    return [ln for ln in raw if ln.strip()]

def _write_note_lines(lines):
    content = "\n".join(lines) + ("\n" if lines else "")
    _NOTES_FILE.write_text(content, encoding="utf-8")

def _handle_notes_crud(raw_text: str):
    txt = (raw_text or "").strip()
    low = txt.lower().strip()

    # Today notes filter: "notes today", "today notes", "aaj ke notes", "आज के नोट्स"
    if low in ("notes today", "today notes", "note today", "aaj ke notes", "aaj ka note", "आज के नोट्स", "आज का नोट"):
        lines = _read_note_lines()
        today_str = _note_dt.now().strftime("%Y-%m-%d")
        today_alt = _note_dt.now().strftime("%d-%m-%Y")
        matched = [ln for ln in lines if (today_str in ln or today_alt in ln)]
        if not matched:
            return f"आज ({today_str}) का कोई नोट नहीं मिला।"
        return f"आज के नोट्स ({today_str}):\n" + "\n".join(f"{i+1}. {ln}" for i, ln in enumerate(matched))

    # Delete note by 1-based index: "delete note 2", "note 2 hatao", "नोट हटाओ 1"
    m_del = (
        _note_re.match(r"^(?:delete|del|remove|hatao)\s+note\s+(\d+)$", low)
        or _note_re.match(r"^note\s+(?:delete|del|remove|hatao)\s+(\d+)$", low)
        or _note_re.match(r"^note\s+(\d+)\s*(?:delete|del|remove|hatao|हटाओ|डिलीट)$", low)
        or _note_re.match(r"^(?:नोट|notes?)\s*(?:हटाओ|डिलीट)\s*(\d+)$", low)
    )
    if m_del:
        target_idx = int(m_del.group(1))
        lines = _read_note_lines()
        if target_idx < 1 or target_idx > len(lines):
            return f"नोट #{target_idx} नहीं मिला।"
        removed = lines.pop(target_idx - 1)
        _write_note_lines(lines)
        return f"नोट हटा दिया गया (#{target_idx}): {removed}"

    return None

import atexit as _bridge_atexit
import json as _bridge_json
import os as _bridge_os
import tempfile as _bridge_tempfile
from datetime import datetime as _bridge_dt
from pathlib import Path as _bridge_Path

_MAYA_BRIDGE_FILE = _bridge_Path(__file__).resolve().parent / "maya_bridge.json"

def _ensure_maya_bridge_on_shutdown(reason: str = "shutdown") -> None:
    try:
        payload = {
            "source": "assistant.py",
            "last_sync": _bridge_dt.now().isoformat(timespec="seconds"),
            "shutdown_reason": reason,
            "status": "fallback_created" if not _MAYA_BRIDGE_FILE.exists() else "synced",
        }
        if _MAYA_BRIDGE_FILE.exists():
            try:
                existing = _bridge_json.loads(_MAYA_BRIDGE_FILE.read_text(encoding="utf-8"))
                if isinstance(existing, dict):
                    existing.update(payload)
                    payload = existing
            except Exception:
                pass
        _MAYA_BRIDGE_FILE.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_path = _bridge_tempfile.mkstemp(
            prefix=".maya_bridge_", suffix=".tmp", dir=str(_MAYA_BRIDGE_FILE.parent)
        )
        try:
            with _bridge_os.fdopen(fd, "w", encoding="utf-8") as fh:
                _bridge_json.dump(payload, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
            _bridge_os.replace(tmp_path, _MAYA_BRIDGE_FILE)
        except Exception:
            if _bridge_os.path.exists(tmp_path):
                _bridge_os.unlink(tmp_path)
            raise
    except Exception as exc:
        print(f"[Bridge] Fallback maya_bridge.json write skipped: {exc}")

_bridge_atexit.register(lambda: _ensure_maya_bridge_on_shutdown("atexit"))

import json as _done_json
import os as _done_os
import tempfile as _done_tempfile
from pathlib import Path as _done_Path

_DONE_REMINDERS_FILE = _done_Path(__file__).resolve().parent / "reminders.json"

def _done_load_reminders():
    if "load_reminders" in globals() and callable(globals()["load_reminders"]):
        try:
            data = globals()["load_reminders"]()
            if isinstance(data, list):
                return data
        except Exception:
            pass
    if not _DONE_REMINDERS_FILE.exists():
        return []
    try:
        data = _done_json.loads(_DONE_REMINDERS_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []

def _done_save_reminders(items):
    if "save_reminders" in globals() and callable(globals()["save_reminders"]):
        try:
            globals()["save_reminders"](items)
            return
        except Exception:
            pass
    _DONE_REMINDERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = _done_tempfile.mkstemp(
        prefix=".reminders_", suffix=".tmp", dir=str(_DONE_REMINDERS_FILE.parent)
    )
    try:
        with _done_os.fdopen(fd, "w", encoding="utf-8") as fh:
            _done_json.dump(items, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        _done_os.replace(tmp_path, _DONE_REMINDERS_FILE)
    except Exception:
        if _done_os.path.exists(tmp_path):
            _done_os.unlink(tmp_path)
        raise

def _handle_clear_done_reminders(raw_text: str):
    low = " ".join((raw_text or "").lower().strip().split())
    triggers = {
        "clear done reminders",
        "clear done reminder",
        "clear done",
        "remove done reminders",
        "done reminders hatao",
        "done reminder hatao",
        "पूरे रिमाइंडर हटाओ",
        "पूरे हुए रिमाइंडर हटाओ",
        "डन रिमाइंडर हटाओ",
    }
    if low not in triggers:
        return None

    items = _done_load_reminders()
    pending = [r for r in items if not r.get("done")]
    removed_count = len(items) - len(pending)
    if removed_count == 0:
        return "हटाने के लिए कोई पूरा हुआ (done) रिमाइंडर नहीं मिला।"

    _done_save_reminders(pending)
    return f"{removed_count} पूरे हुए रिमाइंडर हटा दिए गए। बाकी पेंडिंग: {len(pending)}"

import json as _brief_json
from pathlib import Path as _brief_Path

_BRIEF_DIR = _brief_Path(__file__).resolve().parent
_BRIEF_REMINDERS_FILE = _BRIEF_DIR / "reminders.json"
_BRIEF_NOTES_FILE = _BRIEF_DIR / "local_notes.txt"

def _brief_load_pending_reminders():
    items = []
    if "load_reminders" in globals() and callable(globals()["load_reminders"]):
        try:
            data = globals()["load_reminders"]()
            if isinstance(data, list):
                items = data
        except Exception:
            items = []
    if not items and _BRIEF_REMINDERS_FILE.exists():
        try:
            data = _brief_json.loads(_BRIEF_REMINDERS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                items = data
        except Exception:
            items = []
    return [r for r in items if isinstance(r, dict) and not r.get("done")]

def _brief_load_recent_notes(limit: int = 3):
    if not _BRIEF_NOTES_FILE.exists():
        return []
    try:
        lines = [
            ln.strip()
            for ln in _BRIEF_NOTES_FILE.read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        return lines[-limit:]
    except Exception:
        return []

def _handle_daily_briefing(raw_text: str):
    low = " ".join((raw_text or "").lower().strip().split())
    triggers = {
        "aaj ka plan batao",
        "aaj ka plan",
        "daily briefing",
        "briefing",
        "morning briefing",
        "good morning",
        "आज का प्लान बताओ",
        "आज का प्लान",
        "डेली ब्रीफिंग",
        "सुबह का प्लान",
    }
    if low not in triggers:
        return None

    pending = _brief_load_pending_reminders()
    notes = _brief_load_recent_notes(limit=3)

    parts = []
    if pending:
        rem_lines = [
            f"{i}. {r.get('text') or r.get('title') or r.get('reminder') or str(r)}"
            for i, r in enumerate(pending, 1)
        ]
        parts.append(f"पेंडिंग रिमाइंडर्स ({len(pending)}): " + " | ".join(rem_lines))
    else:
        parts.append("पेंडिंग रिमाइंडर्स: कोई नहीं।")

    if notes:
        parts.append(f"हाल के नोट्स ({len(notes)}): " + " | ".join(notes))
    else:
        parts.append("हाल के नोट्स: कोई नहीं।")

    return " / ".join(parts)

import os as _delnote_os
import re as _delnote_re
import tempfile as _delnote_tempfile
from pathlib import Path as _delnote_Path

_DELNOTE_DIR = _delnote_Path(__file__).resolve().parent
_DELNOTE_NOTES_FILE = _DELNOTE_DIR / "local_notes.txt"

def _delnote_atomic_write_lines(path: _delnote_Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = "".join(lines)
    fd, tmp_name = _delnote_tempfile.mkstemp(prefix=".notes_tmp_", dir=str(path.parent))
    try:
        with _delnote_os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            _delnote_os.fsync(f.fileno())
        _delnote_os.replace(tmp_name, path)
    except Exception:
        try:
            _delnote_os.unlink(tmp_name)
        except OSError:
            pass
        raise

def _handle_delete_note(raw_text: str):
    text = (raw_text or "").strip()
    if not text:
        return None

    patterns = [
        r"^(?:delete|remove|del)\s+note(?:\s+(?:number|no\.?|#))?\s+(\d+)$",
        r"^note\s+(\d+)\s+(?:delete|remove|hatao)$",
        r"^(?:नोट|note)\s*(?:नंबर|no\.?|#)?\s*(\d+)\s*(?:हटाओ|डिलीट|डिलीट करो|हटा दो|delete|remove)$",
    ]
    num = None
    low = " ".join(text.lower().split())
    for pat in patterns:
        m = _delnote_re.match(pat, low, flags=_delnote_re.IGNORECASE)
        if m:
            num = int(m.group(1))
            break
    if num is None:
        return None

    if not _DELNOTE_NOTES_FILE.exists():
        return "local_notes.txt खाली है या मौजूद नहीं है।"

    raw_lines = _DELNOTE_NOTES_FILE.read_text(encoding="utf-8").splitlines(keepends=True)
    non_empty_indices = [i for i, ln in enumerate(raw_lines) if ln.strip()]
    if not non_empty_indices:
        return "हटाने के लिए कोई नोट नहीं मिला।"
    if num < 1 or num > len(non_empty_indices):
        return f"नोट #{num} नहीं मिला। कुल {len(non_empty_indices)} नोट उपलब्ध हैं।"

    target_idx = non_empty_indices[num - 1]
    removed_text = raw_lines[target_idx].strip()
    remaining = [ln for i, ln in enumerate(raw_lines) if i != target_idx]
    _delnote_atomic_write_lines(_DELNOTE_NOTES_FILE, remaining)
    return f"नोट #{num} हटा दिया गया: {removed_text}"

import os as _editnote_os
import re as _editnote_re
import tempfile as _editnote_tempfile
from datetime import datetime as _editnote_datetime
from pathlib import Path as _editnote_Path

_EDITNOTE_FILE = _editnote_Path(__file__).resolve().parent / "local_notes.txt"

def _editnote_atomic_write_lines(path: _editnote_Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = _editnote_tempfile.mkstemp(prefix=".notes_edit_", dir=str(path.parent))
    try:
        with _editnote_os.fdopen(fd, "w", encoding="utf-8") as f:
            f.writelines(lines)
            f.flush()
            _editnote_os.fsync(f.fileno())
        _editnote_os.replace(tmp_name, path)
    except Exception:
        try:
            _editnote_os.unlink(tmp_name)
        except OSError:
            pass
        raise

def _handle_edit_note(raw_text: str):
    text = " ".join((raw_text or "").strip().split())
    if not text:
        return None

    patterns = [
        r"^(?:edit|update)\s+note(?:\s+(?:number|no\.?|#))?\s+(\d+)\s+(.+)$",
        r"^(?:नोट|note)\s*(?:नंबर|no\.?|#)?\s*(\d+)\s*(?:बदलो|एडिट करो|अपडेट करो|edit|update)\s+(.+)$",
    ]
    num = None
    new_body = None
    for pat in patterns:
        m = _editnote_re.match(pat, text, flags=_editnote_re.IGNORECASE)
        if m:
            num = int(m.group(1))
            new_body = m.group(2).strip()
            break
    if num is None:
        return None
    if not new_body:
        return "कृपया नया नोट टेक्स्ट दें।"
    if not _EDITNOTE_FILE.exists():
        return "local_notes.txt खाली है या मौजूद नहीं है।"

    raw_lines = _EDITNOTE_FILE.read_text(encoding="utf-8").splitlines(keepends=True)
    non_empty_indices = [i for i, ln in enumerate(raw_lines) if ln.strip()]
    if not non_empty_indices:
        return "एडिट करने के लिए कोई नोट नहीं मिला।"
    if num < 1 or num > len(non_empty_indices):
        return f"नोट #{num} नहीं मिला। कुल {len(non_empty_indices)} नोट उपलब्ध हैं।"

    target_idx = non_empty_indices[num - 1]
    old_line = raw_lines[target_idx].rstrip("\r\n")
    prefix_match = _editnote_re.match(r"^(\[[^\]]+\])\s*(.*)$", old_line)
    stamp = prefix_match.group(1) if prefix_match else f"[{_editnote_datetime.now().strftime('%Y-%m-%d %H:%M')}]"
    newline = "\n" if raw_lines[target_idx].endswith("\n") else ""
    raw_lines[target_idx] = f"{stamp} {new_body} (edited){newline}"

    _editnote_atomic_write_lines(_EDITNOTE_FILE, raw_lines)
    return f"नोट #{num} अपडेट हो गया: {stamp} {new_body}"

import os as _cf_os
import re as _cf_re
import tempfile as _cf_tempfile
from pathlib import Path as _cf_Path

_CF_BASE_DIR = _cf_Path(__file__).resolve().parent / "workspace"

_CODING_TOPICS = {
    "python": "Python आसान, पढ़ने में साफ़ भाषा है। स्क्रिप्ट्स, ऑटोमेशन और AI टूल्स में चलती है; सिंटैक्स जांचने के लिए python3 -m py_compile फ़ाइल.py चलाते हैं।",
    "html": "HTML पेज का ढांचा बनाता है, CSS स्टाइल देता है और JavaScript इंटरैक्शन जोड़ता है। सिंगल-फ़ाइल index.html से तुरंत प्रोटोटाइप बन जाता है।",
    "git": "Git वर्ज़न कंट्रोल है: git status -s से बदलाव देखें, git add व git commit से सेव करें, और git push origin main से सिंक करें।",
    "termux": "Termux Android पर Linux शेल है। इसमें Python, Git, termux-api और ~/.shortcuts/Assistant.sh से ऑटोमेशन चलता है।",
}

def _cf_safe_target(name: str) -> _cf_Path:
    cleaned = name.strip().strip("`\"'")
    target = (_CF_BASE_DIR / cleaned).resolve()
    base = _CF_BASE_DIR.resolve()
    if target == base or base not in target.parents:
        raise ValueError("अमान्य फ़ाइल नाम या पाथ।")
    return target

def _handle_create_file(raw_text: str):
    text = " ".join((raw_text or "").strip().split())
    if not text:
        return None
    patterns = [
        r"^(?:create|make)\s+file\s+(\S+)(?:\s+(.+))?$",
        r"^(?:file|फ़ाइल|फाइल)\s+(?:banao|bana do|बनाओ|बना दो)\s+(\S+)(?:\s+(.+))?$",
    ]
    m = None
    for pat in patterns:
        m = _cf_re.match(pat, text, flags=_cf_re.IGNORECASE)
        if m:
            break
    if not m:
        return None

    fname = m.group(1)
    content = (m.group(2) or "").strip()
    try:
        target = _cf_safe_target(fname)
    except ValueError as e:
        return str(e)

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = _cf_tempfile.mkstemp(prefix=".tmp_cf_", dir=str(target.parent))
    try:
        with _cf_os.fdopen(fd, "w", encoding="utf-8") as f:
            if content:
                f.write(content + "\n")
            f.flush()
            _cf_os.fsync(f.fileno())
        _cf_os.replace(tmp_name, target)
    except Exception:
        try:
            _cf_os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return f"फ़ाइल बन गई: workspace/{target.relative_to(_CF_BASE_DIR.resolve())}"

def _handle_coding_info(raw_text: str):
    text = (raw_text or "").strip().lower()
    if not text:
        return None
    if any(k in text for k in ("coding batao", "कोडिंग के बारे में", "कोडिंग क्या है", "programming kya hai")):
        return "कोडिंग कंप्यूटर को साफ़ निर्देश देने की कला है—जैसे लॉजिक, डेटा और ऑटोमेशन। आप Python, HTML/JS, Git या Termux पर पूछ सकते हैं।"
    for key, desc in _CODING_TOPICS.items():
        if key in text and any(w in text for w in ("kya", "क्या", "batao", "बताओ", "tips", "guide", "बारे")):
            return desc
    return None

import json as _ig_json
import os as _ig_os
import shutil as _ig_shutil
import subprocess as _ig_subprocess
import urllib.request as _ig_urllib
import urllib.error as _ig_urlerr
from pathlib import Path as _ig_Path

def _ig_load_config() -> dict:
    cfg = {
        "IG_USER_ID": _ig_os.environ.get("IG_USER_ID", "").strip(),
        "IG_ACCESS_TOKEN": _ig_os.environ.get("IG_ACCESS_TOKEN", "").strip(),
        "IG_USERNAME": _ig_os.environ.get("IG_USERNAME", "").strip(),
    }
    env_file = _ig_Path.home() / ".config" / "assistant" / "instagram.env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k in cfg and not cfg[k]:
                cfg[k] = v
    return cfg

def _ig_api_get(url: str) -> dict:
    req = _ig_urllib.Request(url, headers={"User-Agent": "assistant-py/1.0"})
    with _ig_urllib.urlopen(req, timeout=12) as resp:
        return _ig_json.loads(resp.read().decode("utf-8"))

def _handle_instagram(raw_text: str):
    text = (raw_text or "").strip().lower()
    if not text or not any(k in text for k in ("instagram", "इंस्टाग्राम", "insta ")):
        return None

    cfg = _ig_load_config()

    # 1. Open Instagram app / profile
    if any(k in text for k in ("kholo", "खोलो", "open")):
        username = cfg["IG_USERNAME"].lstrip("@")
        url = f"https://www.instagram.com/{username}/" if username else "https://www.instagram.com/"
        if _ig_shutil.which("termux-open-url"):
            _ig_subprocess.run(["termux-open-url", url], check=False)
            return f"Instagram खुल रहा है: {url}"
        return f"Instagram लिंक: {url}"

    # 2. Check API credentials for stats / posts
    user_id = cfg["IG_USER_ID"]
    token = cfg["IG_ACCESS_TOKEN"]
    if not user_id or not token:
        return (
            "Instagram API अभी सेट नहीं है। "
            "~/.config/assistant/instagram.env में IG_USER_ID और IG_ACCESS_TOKEN डालें।"
        )

    # 3. Profile stats
    if any(k in text for k in ("stats", "followers", "फॉलोअर्स", "follower", "count", "स्टैट्स")):
        ig_login_url = (
            "https://graph.instagram.com/v21.0/me"
            f"?fields=user_id,username,followers_count,media_count&access_token={token}"
        )
        fb_graph_url = (
            f"https://graph.facebook.com/v21.0/{user_id}"
            f"?fields=username,followers_count,media_count&access_token={token}"
        )
        url = ig_login_url if token.startswith("IG") else fb_graph_url
        try:
            data = _ig_api_get(url)
            uname = data.get("username", "account")
            foll = data.get("followers_count", "?")
            media = data.get("media_count", "?")
            return f"Instagram (@{uname}): {foll} फॉलोअर्स और {media} पोस्ट हैं।"
        except _ig_urlerr.HTTPError as e:
            return f"Instagram API त्रुटि (HTTP {e.code})—टोकन या परमिशन जांचें।"
        except Exception as e:
            return f"Instagram कनेक्शन फ़ेल: {e}"

    # 4. Recent posts
    if any(k in text for k in ("posts", "post", "पोस्ट", "recent", "latest")):
        ig_media_url = (
            "https://graph.instagram.com/v21.0/me/media"
            f"?fields=id,caption,permalink&limit=3&access_token={token}"
        )
        fb_media_url = (
            f"https://graph.facebook.com/v21.0/{user_id}/media"
            f"?fields=id,caption,permalink&limit=3&access_token={token}"
        )
        url = ig_media_url if token.startswith("IG") else fb_media_url
        try:
            data = _ig_api_get(url)
            items = data.get("data") or []
            if not items:
                return "Instagram पर कोई हालिया पोस्ट नहीं मिली।"
            lines = ["हाल की Instagram पोस्ट:"]
            for i, it in enumerate(items, 1):
                cap = (it.get("caption") or "बिना कैप्शन").replace("\n", " ")[:60]
                link = it.get("permalink", "")
                lines.append(f"{i}. {cap} {link}".strip())
            return "".join(lines)
        except _ig_urlerr.HTTPError as e:
            return f"Instagram पोस्ट लाने में त्रुटि (HTTP {e.code})।"
        except Exception as e:
            return f"Instagram कनेक्शन फ़ेल: {e}"

    return None

import json as _cg_json
import os as _cg_os
import re as _cg_re
import subprocess as _cg_subprocess
import urllib.request as _cg_urllib
import urllib.error as _cg_urlerr
from pathlib import Path as _cg_Path

_CG_PENDING_FILE = _cg_Path.home() / ".config" / "assistant" / "pending_termux_cmd.txt"

_CG_BLOCKED_PATTERNS = [
    r"\brm\s+-rf\b",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r"\b(shutdown|reboot|poweroff)\b",
    r":\(\)\s*\{",
    r"(curl|wget).{0,80}\|\s*(sh|bash)",
    r"\bchmod\s+777\s+/",
]

def _cg_load_env() -> dict:
    cfg = {
        "OPENAI_API_KEY": _cg_os.environ.get("OPENAI_API_KEY", "").strip(),
        "OPENAI_MODEL": _cg_os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip(),
        "TERMUX_AUTO_RUN": _cg_os.environ.get("TERMUX_AUTO_RUN", "0").strip(),
    }
    env_file = _cg_Path.home() / ".config" / "assistant" / "openai.env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k in cfg and not cfg[k]:
                cfg[k] = v
    return cfg

def _cg_is_safe_cmd(cmd: str) -> bool:
    for pat in _CG_BLOCKED_PATTERNS:
        if _cg_re.search(pat, cmd, flags=_cg_re.IGNORECASE):
            return False
    return True

def _cg_ask_command(prompt: str, cfg: dict) -> str:
    api_key = cfg["OPENAI_API_KEY"]
    model = cfg["OPENAI_MODEL"] or "gpt-4o-mini"
    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "You generate a single safe Termux bash command for Android ~/project2. "
                    "Return ONLY the raw command without markdown fences or explanation."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
    }
    req = _cg_urllib.Request(
        "https://api.openai.com/v1/chat/completions",
        data=_cg_json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    with _cg_urllib.urlopen(req, timeout=25) as resp:
        data = _cg_json.loads(resp.read().decode("utf-8"))
    content = (data["choices"][0]["message"]["content"] or "").strip()
    content = _cg_re.sub(r"^```[a-zA-Z]*\n?|\n?```$", "", content).strip()
    return content.splitlines()[0].strip() if content else ""

def _cg_exec_termux(cmd: str) -> str:
    if not _cg_is_safe_cmd(cmd):
        return f"ब्लॉक किया गया खतरनाक कमांड: {cmd}"
    proc = _cg_subprocess.run(
        ["bash", "-lc", cmd],
        cwd=str(_cg_Path.home() / "project2"),
        capture_output=True,
        text=True,
        timeout=30,
    )
    out = (proc.stdout or proc.stderr or "").strip()
    if len(out) > 600:
        out = out[:600] + "..."
    return f"Exit {proc.returncode}: {out or 'कोई आउटपुट नहीं'}"

def _handle_chatgpt_termux(raw_text: str):
    # DRY_RUN_FLAG_SUPPORT
    raw_text = (raw_text or '').strip()
    low = raw_text.lower()
    is_dry_run = bool(re.search(r'(?:^|\s)(?:--dry-run|dry-run|dryrun|preview)(?:\s|$)', low))
    if is_dry_run:
        cleaned = re.sub(r'(?:^|\s)(?:--dry-run|dry-run|dryrun|preview)(?:\s|$)', ' ', raw_text, flags=re.I)
        cleaned = re.sub(r'^(?:chatgpt\s+)?(?:run|cmd|exec|termux)\s+', '', cleaned.strip(), flags=re.I).strip()
        if not cleaned:
            return 'Dry-run प्रीव्यू के लिए कमांड दें, जैसे: chatgpt dry-run git status -s'
        checker = globals().get('_cg_is_safe_cmd')
        safe = checker(cleaned) if callable(checker) else True
        status = 'SAFE (pending में नहीं लिखा गया)' if safe else 'BLOCKED (सुरक्षा नियम से बाहर)'
        return f'[DRY-RUN] {status}: {cleaned}'
    text = (raw_text or "").strip()
    low = text.lower()

    if low in ("confirm run", "कमांड चलाओ", "हाँ चलाओ", "run pending"):
        if not _CG_PENDING_FILE.exists():
            return "कोई पेंडिंग Termux कमांड नहीं है।"
        cmd = _CG_PENDING_FILE.read_text(encoding="utf-8").strip()
        _CG_PENDING_FILE.unlink(missing_ok=True)
        return _cg_exec_termux(cmd)

    m = _cg_re.match(
        r"^(?:chatgpt\s+run|cgpt\s+termux|chatgpt\s+se\s+chalao|चैटजीपीटी\s+से\s+चलाओ)\s+(.+)$",
        text,
        flags=_cg_re.IGNORECASE,
    )
    if not m:
        return None

    task = m.group(1).strip()
    cfg = _cg_load_env()
    if not cfg["OPENAI_API_KEY"]:
        return "OPENAI_API_KEY सेट नहीं है। ~/.config/assistant/openai.env भरें।"

    try:
        cmd = _cg_ask_command(task, cfg)
    except _cg_urlerr.HTTPError as e:
        return f"ChatGPT API त्रुटि (HTTP {e.code})।"
    except Exception as e:
        return f"ChatGPT कनेक्शन फ़ेल: {e}"

    if not cmd:
        return "ChatGPT से कोई कमांड नहीं मिला।"
    if not _cg_is_safe_cmd(cmd):
        return f"सुरक्षा ब्लॉक: {cmd}"

    if cfg["TERMUX_AUTO_RUN"] == "1":
        return _cg_exec_termux(cmd)

    _CG_PENDING_FILE.parent.mkdir(parents=True, exist_ok=True)
    _CG_PENDING_FILE.write_text(cmd, encoding="utf-8")
    return f"प्रस्तावित Termux कमांड: {cmd} — चलाने के लिए 'confirm run' बोलें।"

def handle_voice_record_intent(text: str) -> str:
    low = (text or "").lower()
    if "call" in low and "record" in low:
        return "Android/Termux में फ़ोन कॉल रिकॉर्डिंग समर्थित नहीं है। चाहें तो 'voice note record' बोलकर माइक से ऑडियो नोट सेव कर सकते हैं।"
    if any(k in low for k in ("phone record", "voice record", "mic record", "audio record", "farmas")):
        return "कॉल रिकॉर्डिंग संभव नहीं है; माइक रिकॉर्डिंग के लिए termux-microphone-record से ऑडियो नोट शुरू किया जा सकता है।"
    return ""

# _voice_file_fallback_v1
def _voice_file_fallback_text(candidate: str, reason: str) -> str:
    import math, os, shutil, struct, subprocess, wave
    from pathlib import Path as _P

    if not candidate:
        return ""
    p = _P(candidate).expanduser()
    if not p.exists():
        return f"[voice-fallback] फ़ाइल नहीं मिली: {p.name}"
    if p.stat().st_size == 0:
        return f"[voice-fallback] खाली ऑडियो फ़ाइल (0B): {p.name}"

    if p.suffix.lower() == ".wav":
        try:
            with wave.open(str(p), "rb") as w:
                sr = w.getframerate() or 1
                n = w.getnframes()
                sw = w.getsampwidth()
                frames = w.readframes(min(n, sr * 15))
                rms = 0
                if frames and sw in (1, 2, 4):
                    if sw == 1:
                        samples = [b - 128 for b in frames]
                    elif sw == 2:
                        cnt = len(frames) // 2
                        samples = struct.unpack("<" + "h" * cnt, frames[: cnt * 2])
                    else:
                        cnt = len(frames) // 4
                        samples = struct.unpack("<" + "i" * cnt, frames[: cnt * 4])
                    if samples:
                        rms = int(math.sqrt(sum(s * s for s in samples) / len(samples)))
                if n == 0 or rms < 50:
                    return f"[voice-fallback] साइलेंट या बहुत कम सिग्नल (rms={rms}, dur={n/sr:.2f}s): {p.name}"
        except Exception as e:
            return f"[voice-fallback] WAV जांच विफल ({type(e).__name__}): {p.name}"

    custom_cmd = os.environ.get("ASSISTANT_FILE_STT_CMD", "").strip()
    if custom_cmd:
        try:
            proc = subprocess.run(
                custom_cmd.split() + [str(p)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            out = (proc.stdout or "").strip()
            if proc.returncode == 0 and out:
                return out
        except Exception:
            pass

    if shutil.which("whisper") is None:
        return f"[voice-fallback] STT बैकएंड उपलब्ध नहीं है ({reason}): {p.name}"
    return ""

# _voice_file_diag_v1
def _diag_voice_file_reason(target, stage: str, detail: str = "") -> str:
    import math, struct, sys, wave
    from pathlib import Path as _P
    reasons = [f"stage={stage}"]
    p = _P(str(target)).expanduser() if target else None
    if p is None:
        reasons.append("path=None")
    elif not p.exists():
        reasons.append("missing_file")
    elif p.stat().st_size == 0:
        reasons.append("empty_file")
    elif p.suffix.lower() == ".wav":
        try:
            with wave.open(str(p), "rb") as w:
                sr = w.getframerate() or 1
                n = w.getnframes()
                sw = w.getsampwidth()
                dur = n / sr
                frames = w.readframes(min(n, sr * 15))
                rms = 0
                if frames and sw in (1, 2, 4):
                    if sw == 1:
                        samples = [b - 128 for b in frames]
                    elif sw == 2:
                        cnt = len(frames) // 2
                        samples = struct.unpack("<" + "h" * cnt, frames[: cnt * 2])
                    else:
                        cnt = len(frames) // 4
                        samples = struct.unpack("<" + "i" * cnt, frames[: cnt * 4])
                    if samples:
                        rms = int(math.sqrt(sum(s * s for s in samples) / len(samples)))
                reasons.append(f"dur={dur:.2f}s")
                reasons.append(f"rms={rms}")
                if n == 0 or rms < 50:
                    reasons.append("silent_or_low_rms")
        except Exception as e:
            reasons.append(f"wav_inspect_err={type(e).__name__}:{e}")
    if detail:
        reasons.append(detail)
    msg = "[voice_file_diag] " + " | ".join(reasons)
    print(msg, file=sys.stderr)
    return msg


# _voice_ret_helper_v1
def _extract_stt_transcript(raw_stdout: str) -> str:
    import json
    txt = (raw_stdout or "").strip()
    if not txt:
        return ""
    for line in reversed(txt.splitlines()):
        s = line.strip()
        if s.startswith("{") and s.endswith("}"):
            try:
                obj = json.loads(s)
                if isinstance(obj, dict):
                    for k in ("output", "text", "transcript"):
                        v = obj.get(k)
                        if isinstance(v, str) and v.strip():
                            return v.strip()
            except Exception:
                pass
    for line in reversed(txt.splitlines()):
        s = line.strip()
        if s and not s.startswith("[voice_file_diag]"):
            return s
    return ""

def _fallback_stt_wrapper(audio_path: str, lang: str) -> str:
    import os, shlex, subprocess
    cmd_str = os.environ.get("ASSISTANT_FILE_STT_CMD", "").strip()
    if not cmd_str or not audio_path:
        return ""
    base = shlex.split(cmd_str)
    candidates = [
        base + [audio_path, lang] if lang else base + [audio_path],
        base + ["--file", audio_path] + (["--lang", lang] if lang else []),
    ]
    for cmd in candidates:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=120,
                env=os.environ.copy(),
            )
        except Exception:
            continue
        out = _extract_stt_transcript(proc.stdout or "")
        if proc.returncode == 0 and out:
            return out
        err_l = (proc.stderr or "").lower()
        if not any(tok in err_l for tok in ("usage:", "unrecognized", "unknown option")):
            if out:
                return out
    return ""

def _orig_handle_voice_file_command(text: str) -> str:
    import glob
    import re
    import shutil
    import subprocess
    import tempfile
    from datetime import datetime
    from pathlib import Path

    raw = (text or "").strip().lower()
    m = re.match(
        r"^(?:transcribe note|voice note transcribe|audio transcribe|note transcribe)(?:\s+(.*))?$",
        raw,
    )
    if not m:
        _m_file = re.search(r"([\w./~-]+\.(?:wav|mp3|m4a|ogg|opus|flac))", str(text or ""), re.I)
        _m_lang = re.search(r"--lang\s+([a-zA-Z-]+)", str(text or ""))
        _audio_p = _m_file.group(1) if _m_file else ""
        _lang_v = _m_lang.group(1) if _m_lang else "en"
        _fb_out = _fallback_stt_wrapper(_audio_p, _lang_v)
        if _fb_out:
            return _fb_out
        return ""

    tail = (m.group(1) or "").strip()
    save_note = bool(re.search(r"(?:^|\s)(?:--save|save(?:-note)?|save_note)(?:\s|$)", tail))
    tail_clean = re.sub(r"(?:^|\s)(?:--save|save(?:-note)?|save_note)(?=\s|$)", " ", tail).strip()

    lang = "hi"
    if tail_clean:
        lm = re.match(r"^(?:--lang=|lang=|-l\s+|lang\s+)?(hi|en|auto)$", tail_clean)
        if not lm:
            return "अमान्य भाषा फ़्लैग। केवल hi, en या auto उपयोग करें (वैकल्पिक: --save / save)।"
        lang = lm.group(1)

    rec_dir = Path.home() / "project2" / "recordings"
    wav = rec_dir / "note_16k.wav"
    has_valid_wav = wav.is_file() and wav.stat().st_size > 44

    ext_files = sorted(glob.glob("/storage/emulated/0/TermuxAudioRecording_*.m4a"))
    latest_ext = Path(ext_files[-1]) if ext_files else None

    src_audio = None
    for cand in ("note.3gp", "note.m4a", "note.ogg", "note.wav"):
        p = rec_dir / cand
        if p.exists():
            src_audio = p
            break

    need_convert = False
    if not has_valid_wav:
        need_convert = True
        if not src_audio and latest_ext:
            src_audio = latest_ext
    elif latest_ext and latest_ext.stat().st_mtime > wav.stat().st_mtime:
        need_convert = True
        src_audio = latest_ext

    fallback_used = False
    if need_convert:
        if not src_audio:
            if not has_valid_wav:
                return "recordings/note_16k.wav, note.3gp या TermuxAudioRecording_*.m4a नहीं मिली।"
        elif not shutil.which("ffmpeg"):
            if not has_valid_wav:
                return "ffmpeg उपलब्ध नहीं है; ऑडियो को note_16k.wav में नहीं बदल सके।"
            fallback_used = True
        else:
            rec_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=str(rec_dir), suffix=".wav", delete=False) as tmp:
                tmp_wav = Path(tmp.name)
            try:
                conv = subprocess.run(
                    ["ffmpeg", "-hide_banner", "-y", "-i", str(src_audio), "-ar", "16000", "-ac", "1", str(tmp_wav)],
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
                if conv.returncode == 0 and tmp_wav.is_file() and tmp_wav.stat().st_size > 44:
                    tmp_wav.replace(wav)
                    has_valid_wav = True
                else:
                    tmp_wav.unlink(missing_ok=True)
                    if not has_valid_wav:
                        return "ffmpeg से ऑडियो को note_16k.wav में बदलने में विफल रहा।"
                    fallback_used = True
            except (subprocess.TimeoutExpired, OSError):
                tmp_wav.unlink(missing_ok=True)
                if not has_valid_wav:
                    return "ffmpeg से ऑडियो को note_16k.wav में बदलने में विफल रहा।"
                fallback_used = True

    if not has_valid_wav:
        return "वैध note_16k.wav उपलब्ध नहीं है।"

    out = transcribe_with_whisper_cli(str(wav), lang=lang).strip()
    words = out.split()
    if not out or (len(words) >= 4 and len(set(words)) == 1):
        return f"ऑफ़लाइन ट्रांसक्रिप्ट ({lang}) खाली या दोहराव वाला आया; स्पष्ट आवाज़ में दोबारा रिकॉर्ड करें।"

    prefix_note = " (पुराने note_16k.wav का फ़ॉलबैक)" if fallback_used else ""
    if save_note:
        notes_path = Path.home() / "project2" / "local_notes.txt"
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        entry = f"[{stamp}] (voice:{lang}) {out}\n"
        tmp_path = notes_path.with_suffix(".txt.tmp")
        existing = notes_path.read_text(encoding="utf-8") if notes_path.exists() else ""
        tmp_path.write_text(existing + entry, encoding="utf-8")
        tmp_path.replace(notes_path)
        return f"ऑफ़लाइन ट्रांसक्रिप्ट ({lang}) सेव हुआ{prefix_note}: {out}"

    return f"ऑफ़लाइन ट्रांसक्रिप्ट ({lang}){prefix_note}: {out}"


# _voice_file_route_guard_v1
def _looks_like_voice_file_request(text: str) -> bool:
    import os, re
    s = (text or "").strip()
    if not s:
        return False
    if re.search(r"(?:^|\s)--file(?:\s|=)", s):
        return True
    m = re.search(r"([\w./~-]+\.(?:wav|mp3|m4a|ogg|opus|flac))", s, re.I)
    if not m:
        return False
    cand = os.path.expanduser(m.group(1))
    return ("/" in m.group(1) or cand.startswith("recordings/")) or os.path.exists(cand)

def handle_voice_file_command(text: str):
    if not _looks_like_voice_file_request(text):
        return ""
    import re
    m = re.search(r"([\w./~-]+\.(?:wav|mp3|m4a|ogg|opus|flac))", str(text or ""), re.I)
    candidate = m.group(1) if m else (str(text).strip() if isinstance(text, str) else "")
    try:
        res = _orig_handle_voice_file_command(text)
    except Exception as exc:
        _diag_voice_file_reason(candidate, "exception", f"{type(exc).__name__}:{exc}")
        return ""
    _has_transcript = (
        (isinstance(res, str) and bool(res.strip()))
        or (
            isinstance(res, dict)
            and any(
                bool(str(res.get(k) or "").strip())
                for k in ("output", "text", "transcript")
            )
        )
    )
    if res is None or not _has_transcript:
        backend_hint = "stt_backend_missing_or_no_transcript"
        _diag_voice_file_reason(candidate, "empty_output", backend_hint)
        fb = _voice_file_fallback_text(candidate, backend_hint)
        if fb:
            return fb
    return res


def handle_local_command(text: str):
    # _sn_hook_v2
    # _sn_return_fix_v3
    if isinstance(text, str):
        _t = text.strip()
        if _t.lower().startswith('search notes '):
            _q = _t[13:].strip()
            if _q.lower().startswith('notes '):
                _q = _q[6:].strip()
            if callable(globals().get('search_notes')):
                _res = search_notes(_q)
                if isinstance(_res, list):
                    return '\n'.join(str(x) for x in _res).strip()
                return (str(_res) if _res is not None else '').strip()
    if isinstance(text, str):
        _t = text.strip()
        if _t.lower().startswith('search notes '):
            _q = _t[13:].strip()
            if _q.lower().startswith('notes '):
                _q = _q[6:].strip()
            if callable(globals().get('search_notes')):
                return search_notes(_q)
    _fn_vr = globals().get("handle_voice_record_intent")
    _vr = _fn_vr(text) if callable(_fn_vr) else ""
    if _vr:
        return _vr
    _vf = handle_voice_file_command(text)
    if _vf:
        return _vf
    _cg_res = _handle_chatgpt_termux(text)
    if _cg_res:
        return _cg_res
    _ig_res = _handle_instagram(text)
    if _ig_res:
        return _ig_res
    _cf_res = _handle_create_file(text)
    if _cf_res:
        return _cf_res
    _code_res = _handle_coding_info(text)
    if _code_res:
        return _code_res
    _editnote_res = _handle_edit_note(text)
    if _editnote_res:
        return _editnote_res
    _delnote_res = _handle_delete_note(text)
    if _delnote_res:
        return _delnote_res
    _brief_res = _handle_daily_briefing(text)
    if _brief_res:
        return _brief_res
    _done_res = _handle_clear_done_reminders(text)
    if _done_res:
        return _done_res
    _notes_res = _handle_notes_crud(text)
    if _notes_res:
        return _notes_res
    _crud_res = _handle_reminder_crud(text)
    if _crud_res:
        return _crud_res
    import re as _note_re
    _raw_txt = str(text).strip()
    _low_txt = _raw_txt.lower()
    if text is None:
        return
        pass
    # 12. Weather & Quick Search
    _w_match = _note_re.match(r"^(?:मौसम|weather)(?:\s+(.+))?$", _raw_txt, flags=_note_re.IGNORECASE)
    if _w_match:
        import socket as _w_sock
        import urllib.request as _w_req
        import urllib.parse as _w_parse
        _city = (_w_match.group(1) or "Jansath").strip()
        try:
            _w_sock.create_connection(("wttr.in", 443), timeout=2.5).close()
        except OSError:
            return f"इंटरनेट नहीं है — ऑफ़लाइन मोड में {_city} का मौसम उपलब्ध नहीं है।"
        _w_url = f"https://wttr.in/{_w_parse.quote(_city)}?format=3"
        try:
            _req = _w_req.Request(_w_url, headers={"User-Agent": "curl/7.88.1"})
            with _w_req.urlopen(_req, timeout=12) as _resp:
                _w_raw = _resp.read().decode("utf-8", errors="replace").strip()
            if "<html" in _w_raw.lower() or "<!doctype" in _w_raw.lower():
                _m = _note_re.search(r'class="term-container"[^>]*>([^<]+)<', _w_raw)
                _w_out = _m.group(1).strip() if _m else ""
            else:
                _w_out = _note_re.sub(r"<[^>]+>", "", _w_raw).strip()
            return f"मौसम ({_city}): {_w_out}" if _w_out else f"{_city} के लिए मौसम डेटा नहीं मिला।"
        except Exception as _we:
            return f"मौसम जानकारी लाने में समस्या आई: {_we}"

    _s_match = _note_re.match(r"^(?:सर्च करो|खोजो|search)\s+(.+)$", _raw_txt, flags=_note_re.IGNORECASE)
    if _s_match:
        import socket as _s_sock
        import urllib.request as _s_req
        import urllib.parse as _s_parse
        import json as _s_json
        import html as _s_html

        _q = _s_match.group(1).strip()
        try:
            _s_sock.create_connection(("api.duckduckgo.com", 443), timeout=2.5).close()
        except OSError:
            return f"इंटरनेट नहीं है — ऑफ़लाइन मोड में '{_q}' की सर्च उपलब्ध नहीं है।"

        _hdrs = {"User-Agent": "Mozilla/5.0 (Linux; Android 13; Mobile)"}

        def _fetch_json(_url):
            _req = _s_req.Request(_url, headers=_hdrs)
            with _s_req.urlopen(_req, timeout=35) as _resp:
                return _s_json.loads(_resp.read().decode("utf-8", errors="replace"))

        try:
            # 1. DuckDuckGo Instant Answer
            _ddg_url = f"https://api.duckduckgo.com/?q={_s_parse.quote(_q)}&format=json&no_html=1&skip_disambig=1"
            _data = _fetch_json(_ddg_url)
            _ans = (_data.get("Answer") or "").strip()
            if _ans:
                return f"खोज ({_q}): {_ans}"

            _abstract = (_data.get("AbstractText") or "").strip()
            _heading = (_data.get("Heading") or "").strip()
            # Filter out obvious non-tech disambiguation quirks when querying tech terms
            if _abstract and not (len(_q) <= 10 and "Cold War" in _abstract and _q.lower() in {"python", "go", "rust", "java", "c", "ruby"}):
                _prefix = f"{_heading} — " if _heading else ""
                return f"खोज ({_q}): {_prefix}{_abstract[:350]}"

            # 2. Wikipedia Summary fallback (great for tech, tools, concepts)
            for _wiki_lang in ("en", "hi"):
                _wiki_title = _s_parse.quote(_q.replace(" ", "_"))
                _wiki_url = f"https://{_wiki_lang}.wikipedia.org/api/rest_v1/page/summary/{_wiki_title}"
                try:
                    _wdata = _fetch_json(_wiki_url)
                    _wext = (_wdata.get("extract") or "").strip()
                    if _wext and _wdata.get("type") != "disambiguation":
                        return f"खोज ({_q} [Wiki-{_wiki_lang}]): {_wext[:350]}"
                except Exception:
                    continue

            # 3. RelatedTopics from DDG if available
            for _topic in (_data.get("RelatedTopics") or []):
                if isinstance(_topic, dict) and _topic.get("Text"):
                    return f"खोज ({_q}): {_topic['Text'][:300]}"
                if isinstance(_topic, dict) and isinstance(_topic.get("Topics"), list):
                    for _sub in _topic["Topics"]:
                        if isinstance(_sub, dict) and _sub.get("Text"):
                            return f"खोज ({_q}): {_sub['Text'][:300]}"

            # 4. Lightweight DuckDuckGo HTML web results fallback
            _html_url = f"https://html.duckduckgo.com/html/?q={_s_parse.quote(_q)}"
            _hreq = _s_req.Request(_html_url, headers=_hdrs)
            with _s_req.urlopen(_hreq, timeout=35) as _hresp:
                _hraw = _hresp.read().decode("utf-8", errors="replace")
            _links = _note_re.findall(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', _hraw, flags=_note_re.S)
            _items = []
            for _href, _title_html in _links[:3]:
                _clean_t = _s_html.unescape(_note_re.sub(r"<[^>]+>", "", _title_html)).strip()
                _clean_u = _s_html.unescape(_href).strip()
                if _clean_t:
                    _items.append(f"{_clean_t} ({_clean_u})")
            if _items:
                return f"वेब परिणाम ({_q}):\n- " + "\n- ".join(_items)

            return f"'{_q}' के लिए कोई संक्षिप्त परिणाम नहीं मिला।"
        except Exception as _se:
            return f"सर्च करने में समस्या आई: {_se}"

        _q = _s_match.group(1).strip()
        _s_url = f"https://api.duckduckgo.com/?q={_s_parse.quote(_q)}&format=json&no_html=1&skip_disambig=1"
        try:
            _req = _s_req.Request(_s_url, headers={"User-Agent": "Mozilla/5.0"})
            with _s_req.urlopen(_req, timeout=35) as _resp:
                _data = _s_json.loads(_resp.read().decode("utf-8", errors="replace"))
            _abstract = (_data.get("AbstractText") or "").strip()
            if _abstract:
                return f"खोज ({_q}): {_abstract}"
            for _topic in (_data.get("RelatedTopics") or []):
                if isinstance(_topic, dict) and _topic.get("Text"):
                    return f"खोज ({_q}): {_topic['Text']}"
            return f"'{_q}' के लिए कोई संक्षिप्त परिणाम नहीं मिला।"
        except Exception as _se:
            return f"सर्च करने में समस्या आई: {_se}"

    # 13. Reminders & Timers with Termux Notification / Terminal Alert
    import json as _rem_json
    import time as _rem_time
    import shutil as _rem_shutil
    import subprocess as _rem_sub
    from pathlib import Path as _rem_Path

    _rem_file = _rem_Path("reminders.json")

    def _load_reminders():
        if not _rem_file.exists():
            return []
        try:
            _data = _rem_json.loads(_rem_file.read_text(encoding="utf-8"))
            return _data if isinstance(_data, list) else []
        except Exception:
            return []

    def _save_reminders(_items):
        _rem_file.write_text(_rem_json.dumps(_items, ensure_ascii=False, indent=2), encoding="utf-8")

    def _fmt_remaining(_sec):
        _sec = max(0, int(_sec))
        if _sec < 60:
            return f"{_sec} सेकंड"
        _mins, _rem_s = divmod(_sec, 60)
        if _mins < 60:
            return f"{_mins} मिनट {_rem_s} सेकंड" if _rem_s else f"{_mins} मिनट"
        _hrs, _rem_m = divmod(_mins, 60)
        return f"{_hrs} घंटे {_rem_m} मिनट" if _rem_m else f"{_hrs} घंटे"

    def _trigger_alert(_title, _body):
        _used = []
        if _rem_shutil.which("termux-notification"):
            try:
                _rem_sub.run(
                    ["termux-notification", "--title", _title, "--content", _body],
                    check=False,
                    timeout=35,
                )
                _used.append("termux-notification")
            except Exception as _ne:
                _used.append(f"termux-notification-err:{_ne}")
        if _rem_shutil.which("termux-vibrate"):
            try:
                _rem_sub.run(["termux-vibrate", "-d", "400"], check=False, timeout=35)
                _used.append("termux-vibrate")
            except Exception:
                pass
        if _rem_shutil.which("termux-toast"):
            try:
                _rem_sub.run(["termux-toast", f"{_title}: {_body}"], check=False, timeout=35)
                _used.append("termux-toast")
            except Exception:
                pass
        if not _used:
            _used.append("terminal-alert")
        return f"🔔 [ALERT] {_title} — {_body} (via: {', '.join(_used)})\a"

    def _check_due_reminders(_items):
        _now = _rem_time.time()
        _alerts = []
        _changed = False
        for _it in _items:
            if _it.get("due_at", _now) <= _now and not _it.get("notified", False):
                _lbl = _it.get("label", "रिमाइंडर")
                _alerts.append(_trigger_alert("Project2 रिमाइंडर", f"'{_lbl}' का समय पूरा हो गया!"))
                _it["notified"] = True
                _changed = True
        if _changed:
            _save_reminders(_items)
        return _alerts

    if any(k in _low_txt for k in ["रिमाइंडर दिखाओ", "reminders", "reminder list", "टाइमर दिखाओ", "रिमाइंडर चेक"]):
        pass
    normalized = _low_txt.strip()
    if normalized in ("remind batao", "remind dikhao", "reminder batao"):
        if "load_reminders" in globals():
            items = [r for r in load_reminders() if not r.get("done")]
            if not items:
                return "कोई पेंडिंग रिमाइंडर नहीं है।"
            return "पेंडिंग रिमाइंडर:\n" + "\n".join(f"{i+1}. {r.get('text') or r.get('title') or r}" for i, r in enumerate(items))
        _items = _load_reminders()
        _due_alerts = _check_due_reminders(_items)
        if not _items:
            return "कोई सेव किया हुआ रिमाइंडर या टाइमर नहीं मिला।"
        _now = _rem_time.time()
        _lines = []
        for _idx, _it in enumerate(_items, 1):
            _left = _it.get("due_at", _now) - _now
            _status = "पूरा हो गया (DUE)" if _left <= 0 else f"बाकी: {_fmt_remaining(_left)}"
            _lines.append(f"{_idx}. {_it.get('label', 'रिमाइंडर')} — {_status}")
        _out = "रिमाइंडर / टाइमर सूची:\n" + "\n".join(_lines)
        if _due_alerts:
            _out = "\n".join(_due_alerts) + "\n\n" + _out
        return _out

    if any(k in _low_txt for k in ["रिमाइंडर मिटाओ", "clear reminders", "टाइमर मिटाओ"]):
        _save_reminders([])
        return "सभी रिमाइंडर और टाइमर मिटा दिए गए हैं।"

    _t_match = _note_re.match(
        r"^(?:(\d+)\s*(?:सेकंड|sec|seconds?|मिनट|min|minutes?|घंटे|घंटा|hr|hours?))\s*(?:का\s*टाइमर|बाद\s*रिमाइंडर|रिमाइंडर|टाइमर)?(?:\s+(.+))?$",
        _raw_txt,
        flags=_note_re.IGNORECASE,
    )
    if not _t_match:
        _t_match = _note_re.match(
            r"^(?:रिमाइंडर\s*(?:लगाओ|सेट\s*करो|बनाओ)?|टाइमर\s*(?:लगाओ|सेट\s*करो)?|reminder|timer)\s+(\d+)\s*(?:सेकंड|sec|seconds?|मिनट|min|minutes?|घंटे|घंटा|hr|hours?)(?:\s+(.+))?$",
            _raw_txt,
            flags=_note_re.IGNORECASE,
        )

    if _t_match:
        _num = int(_t_match.group(1))
        _full_m = _t_match.group(0).lower()
        if any(u in _full_m for u in ["घंटे", "घंटा", "hr", "hour"]):
            _mult = 3600
            _unit_lbl = "घंटे"
        elif any(u in _full_m for u in ["सेकंड", "sec", "second"]):
            _mult = 1
            _unit_lbl = "सेकंड"
        else:
            _mult = 60
            _unit_lbl = "मिनट"

        _label = (_t_match.group(2) or "टाइमर").strip()
        _due_at = _rem_time.time() + (_num * _mult)
        _items = _load_reminders()
        _due_alerts = _check_due_reminders(_items)
        _items.append({
            "label": _label,
            "duration_sec": _num * _mult,
            "due_at": _due_at,
            "created_at": _rem_time.time(),
            "notified": False,
        })
        _save_reminders(_items)
        _msg = f"रिमाइंडर सेट हो गया: '{_label}' — {_num} {_unit_lbl} बाद।"
        return ("\n".join(_due_alerts) + "\n" + _msg) if _due_alerts else _msg

        return None
    # 11. Termux Clipboard
    if any(k in _low_txt for k in ["क्लिपबोर्ड दिखाओ", "clipboard dikhao", "show clipboard", "clipboard"]):
        import subprocess as _clip_sp
        try:
            _res = _clip_sp.run(["termux-clipboard-get"], capture_output=True, text=True, timeout=35)
            if _res.returncode == 0:
                _val = _res.stdout.strip()
                return f"क्लिपबोर्ड: {_val}" if _val else "क्लिपबोर्ड खाली है।"
            return "क्लिपबोर्ड पढ़ने में समस्या आई। (क्या termux-api इंस्टॉल है?)"
        except FileNotFoundError:
            return "termux-clipboard-get उपलब्ध नहीं है (termux-api इंस्टॉल करें)।"
        except Exception as _ce:
            return f"क्लिपबोर्ड त्रुटि: {_ce}"

    _clip_set = _note_re.match(r"^(?:क्लिपबोर्ड में लिखो|clipboard me likho|copy)\s+(.+)$", _raw_txt, flags=_note_re.IGNORECASE)
    if _clip_set:
        import subprocess as _clip_sp
        _c_text = _clip_set.group(1).strip()
        try:
            _res = _clip_sp.run(["termux-clipboard-set", _c_text], capture_output=True, text=True, timeout=35)
            if _res.returncode == 0:
                return f"क्लिपबोर्ड में कॉपी हो गया: {_c_text}"
            return "क्लिपबोर्ड में लिखने में समस्या आई। (क्या termux-api इंस्टॉल है?)"
        except FileNotFoundError:
            return "termux-clipboard-set उपलब्ध नहीं है (termux-api इंस्टॉल करें)।"
        except Exception as _ce:
            return f"क्लिपबोर्ड त्रुटि: {_ce}"

        return None
    # 10. Quick Notes / To-Do
    _note_match = _note_re.match(r"^(?:नोट लिखो|note likho|note)\s+(.+)$", _raw_txt, flags=_note_re.IGNORECASE)
    if _note_match:
        _note_text = _note_match.group(1).strip()
        from pathlib import Path as _NotePath
        _npath = _NotePath("notes.txt")
        with _npath.open("a", encoding="utf-8") as _nf:
            _nf.write(_note_text + "\n")
        return f"नोट सेव हो गया: {_note_text}"

    if any(k in _low_txt for k in ["नोट्स दिखाओ", "notes dikhao", "show notes", "mere notes"]):
        from pathlib import Path as _NotePath
        _npath = _NotePath("notes.txt")
        if not _npath.exists() or not _npath.read_text(encoding="utf-8").strip():
            return "अभी कोई नोट सेव नहीं है।"
        _lines = [ln.strip() for ln in _npath.read_text(encoding="utf-8").splitlines() if ln.strip()]
        _formatted = "\n".join(f"{i+1}. {ln}" for i, ln in enumerate(_lines))
        return f"आपके नोट्स:\n{_formatted}"

    if any(k in _low_txt for k in ["नोट्स मिटाओ", "नोट्स क्लियर करो", "clear notes", "delete notes"]):
        from pathlib import Path as _NotePath
        _npath = _NotePath("notes.txt")
        if _npath.exists():
            _npath.unlink()
        return "सभी सेव किए गए नोट्स मिटा दिए गए हैं।"

        return None
    low = str(text).strip().lower()
    if not low:
        return None

    import subprocess as _sp

    # 1. Volume controls
    _has_vol = ("volume" in low) or ("वॉल्यूम" in low) or ("वोल्यूम" in low) or ("awaaz" in low) or ("आवाज़" in low)
    if _has_vol:
        _is_down = any(k in low for k in ["kam", "down", "low", "कम"])
        _is_up = any(k in low for k in ["tez", "tej", "badhao", "zyada", "high", "up", "max", "तेज", "तेज़", "बढ़ाओ"])
        try:
            if _is_down and not _is_up:
                _r = _sp.run(["termux-volume", "music", "4"], capture_output=True, text=True)
                return "मीडिया वॉल्यूम कम कर दिया गया है।" if _r.returncode == 0 else "वॉल्यूम नहीं बदला जा सका। कृपया देखें कि Termux:API इंस्टॉल हो।"
            if _is_up:
                _r = _sp.run(["termux-volume", "music", "12"], capture_output=True, text=True)
                return "मीडिया वॉल्यूम बढ़ा दिया गया है।" if _r.returncode == 0 else "वॉल्यूम नहीं बदला जा सका। कृपया देखें कि Termux:API इंस्टॉल हो।"
        except Exception:
            return "वॉल्यूम नहीं बदला जा सका। कृपया देखें कि Termux:API इंस्टॉल हो।"

    # 2. Brightness controls
    _has_bright = ("brightness" in low) or ("ब्राइटनेस" in low) or ("चमक" in low)
    if _has_bright:
        _is_down = any(k in low for k in ["kam", "down", "low", "कम"])
        _is_up = any(k in low for k in ["tez", "tej", "badhao", "zyada", "high", "up", "max", "तेज", "तेज़", "बढ़ाओ"])
        try:
            if _is_down and not _is_up:
                _r = _sp.run(["termux-brightness", "70"], capture_output=True, text=True)
                return "स्क्रीन ब्राइटनेस कम कर दी गई है।" if _r.returncode == 0 else "ब्राइटनेस नहीं बदली जा सकी। कृपया देखें कि Termux:API इंस्टॉल हो।"
            if _is_up:
                _r = _sp.run(["termux-brightness", "210"], capture_output=True, text=True)
                return "स्क्रीन ब्राइटनेस बढ़ा दी गई है।" if _r.returncode == 0 else "ब्राइटनेस नहीं बदली जा सकी। कृपया देखें कि Termux:API इंस्टॉल हो।"
        except Exception:
            return "ब्राइटनेस नहीं बदली जा सकी। कृपया देखें कि Termux:API इंस्टॉल हो।"

    # 3. Torch / Flashlight
    _has_torch = (
        ("torch" in low)
        or ("flashlight" in low)
        or ("flash light" in low)
        or ("टॉर्च" in low)
        or ("फ्लैशलाइट" in low)
    )
    if _has_torch:
        _is_off = ("off" in low) or ("band" in low) or ("बंद" in low)
        _state = "off" if _is_off else "on"
        try:
            _tres = _sp.run(["termux-torch", _state], capture_output=True, text=True)
            if _tres.returncode == 0:
                return "टॉर्च बंद कर दी गई है।" if _is_off else "टॉर्च चालू कर दी गई है।"
        except Exception:
            pass
        return "टॉर्च नहीं बदली जा सकी। कृपया देखें कि Termux:API इंस्टॉल हो।"

    # 4. Wi-Fi
    _has_wifi = ("wifi" in low) or ("wi-fi" in low) or ("वाईफाई" in low) or ("वाई-फाई" in low)
    if _has_wifi:
        _is_off = ("off" in low) or ("band" in low) or ("बंद" in low)
        _wflag = "false" if _is_off else "true"
        try:
            _wres = _sp.run(["termux-wifi-enable", _wflag], capture_output=True, text=True)
            if _wres.returncode == 0:
                return "वाई-फाई बंद कर दिया गया है।" if _is_off else "वाई-फाई चालू कर दिया गया है।"
        except Exception:
            pass
        return "वाई-फाई नहीं बदला जा सका। कृपया देखें कि Termux:API इंस्टॉल हो।"

    # 5. Bluetooth
    _has_bt = ("bluetooth" in low) or ("ब्लूटूथ" in low)
    if _has_bt:
        _is_off = ("off" in low) or ("band" in low) or ("बंद" in low)
        return "ब्लूटूथ बंद करने के लिए क्विक सेटिंग्स पैनल का उपयोग करें।" if _is_off else "ब्लूटूथ चालू करने के लिए क्विक सेटिंग्स पैनल का उपयोग करें।"

    # 6. Open common apps
    _open_words = ["open", "kholo", "launch", "start", "खोलो", "चालू"]
    if any(_ow in low for _ow in _open_words):
        _apps = {
            "youtube": (("com.google.android.youtube",), "यूट्यूब"),
            "यूट्यूब": (("com.google.android.youtube",), "यूट्यूब"),
            "whatsapp": (("com.whatsapp", "com.whatsapp.w4b"), "व्हाट्सएप"),
            "व्हाट्सएप": (("com.whatsapp", "com.whatsapp.w4b"), "व्हाट्सएप"),
            "instagram": (("com.instagram.android",), "इंस्टाग्राम"),
            "इंस्टाग्राम": (("com.instagram.android",), "इंस्टाग्राम"),
            "chrome": (("com.android.chrome",), "क्रोम"),
            "क्रोम": (("com.android.chrome",), "क्रोम"),
            "camera": (("com.android.camera2", "com.android.camera", "com.google.android.GoogleCamera", "com.oplus.camera", "com.motorola.camera3", "com.xiaomi.camera", "com.transsion.camera"), "कैमरा"),
            "कैमरा": (("com.android.camera2", "com.android.camera", "com.google.android.GoogleCamera", "com.oplus.camera", "com.motorola.camera3", "com.xiaomi.camera", "com.transsion.camera"), "कैमरा"),
            "settings": (("com.android.settings",), "सेटिंग्स"),
            "setting": (("com.android.settings",), "सेटिंग्स"),
            "सेटिंग्स": (("com.android.settings",), "सेटिंग्स"),
            "सेटिंग": (("com.android.settings",), "सेटिंग्स"),
            "gallery": (("com.google.android.apps.photos", "com.android.gallery3d", "com.sec.android.gallery3d", "com.miui.gallery", "com.oneplus.gallery"), "गैलरी"),
            "photos": (("com.google.android.apps.photos", "com.android.gallery3d"), "गैलरी"),
            "गैलरी": (("com.google.android.apps.photos", "com.android.gallery3d", "com.sec.android.gallery3d", "com.miui.gallery", "com.oneplus.gallery"), "गैलरी"),
            "फोटो": (("com.google.android.apps.photos", "com.android.gallery3d"), "गैलरी"),
            "फ़ोटो": (("com.google.android.apps.photos", "com.android.gallery3d"), "गैलरी"),
        }
        for _key, (_pkgs, _label) in _apps.items():
            if _key in low:
                for _pkg in _pkgs:
                    try:
                        _ares = _sp.run(
                            ["am", "start", "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", _pkg],
                            capture_output=True,
                            text=True,
                        )
                        if _ares.returncode == 0:
                            return f"{_label} खोल दिया गया है।"
                    except Exception:
                        pass
                return f"{_label} नहीं खोला जा सका (ऐप इंस्टॉल नहीं मिला या अनुमति नहीं है)।"

    # 7. Current time & date
    _has_date = any(k in low for k in ["tarikh", "तारीख", "date", "aaj ka din", "आज की तारीख"])
    if _has_date and not any(k in low for k in ["timer", "alarm", "अलार्म"]):
        import datetime as _dt
        _now = _dt.datetime.now().astimezone()
        return f"आज {_now.strftime('%d %B %Y, %A')} है।"

    _has_time = any(k in low for k in ["time", "समय", "टाइम", "बजे", "samay"])
    if _has_time and not any(k in low for k in ["timer", "alarm", "अलार्म"]):
        import datetime as _dt
        _now = _dt.datetime.now().astimezone()
        return f"अभी {_now.strftime('%I:%M %p')} हुआ है।"

    _has_date = any(k in low for k in ["date", "तारीख", "तारीक़", "डेट", "आज कौन सा दिन", "आज का दिन"])
    if _has_date:
        import datetime as _dt
        _now = _dt.datetime.now()
        _days = {
            "Monday": "सोमवार",
            "Tuesday": "मंगलवार",
            "Wednesday": "बुधवार",
            "Thursday": "गुरुवार",
            "Friday": "शुक्रवार",
            "Saturday": "शनिवार",
            "Sunday": "रविवार",
        }
        _day_hi = _days.get(_now.strftime("%A"), _now.strftime("%A"))
        return f"आज {_day_hi}, {_now.strftime('%d-%m-%Y')} है।"

    # 8. Battery status
    _has_bat = any(k in low for k in ["battery", "बैटरी", "चार्ज", "charge"])
    if _has_bat:
        import json as _json
        try:
            _bres = _sp.run(["termux-battery-status"], capture_output=True, text=True)
            if _bres.returncode == 0 and _bres.stdout.strip():
                _bdata = _json.loads(_bres.stdout)
                _pct = _bdata.get("percentage")
                _status = str(_bdata.get("status", "")).lower()
                _charging_txt = " (चार्ज हो रहा है)" if "charg" in _status else ""
                if _pct is not None:
                    return f"बैटरी {_pct}% है{_charging_txt}।"
        except Exception:
            pass
        try:
            _cap_path = Path("/sys/class/power_supply/battery/capacity")
            if _cap_path.exists():
                _cap = _cap_path.read_text(encoding="utf-8").strip()
                if _cap.isdigit():
                    return f"बैटरी {_cap}% है।"
        except Exception:
            pass
        return "बैटरी की जानकारी नहीं मिल सकी। कृपया देखें कि Termux:API इंस्टॉल हो।"

    # 9. Claude-style Artifacts / Live Preview & Code Check
    if any(k in low for k in ["check code", "कोड चेक करो", "syntax check", "सिंटैक्स चेक"]):
        try:
            _cres = _sp.run(["python3", "-m", "py_compile", "assistant.py"], capture_output=True, text=True)
            if _cres.returncode == 0:
                return "कोड चेक पूरा: assistant.py में कोई सिंटैक्स त्रुटि नहीं है।"
            return f"सिंटैक्स त्रुटि मिली: {_cres.stderr.strip()}"
        except Exception as _e:
            return f"कोड चेक नहीं हो सका: {_e}"

    if any(k in low for k in ["preview html", "वेब प्रीव्यू", "artifact preview", "लाइव प्रीव्यू"]):
        from pathlib import Path as _ArtifactPath
        _art_dir = _ArtifactPath("artifacts")
        _art_dir.mkdir(exist_ok=True)
        _html_file = _art_dir / "preview.html"
        _sample_html = """<!DOCTYPE html>
<html lang="hi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Live Artifact Preview</title>
  <style>
    body { font-family: sans-serif; background: #0f172a; color: #f8fafc; display: flex; align-items: center; justify-content: center; height: 100vh; margin: 0; }
    .card { background: #1e293b; padding: 24px; border-radius: 16px; box-shadow: 0 10px 25px rgba(0,0,0,0.4); max-width: 360px; text-align: center; }
    h1 { color: #38bdf8; margin-bottom: 8px; }
    p { color: #cbd5e1; }
  </style>
</head>
<body>
  <div class="card">
    <h1>Live Preview तैयार है</h1>
    <p>यह फ़ाइल ~/project2/artifacts/preview.html से लोड हुई है।</p>
  </div>
</body>
</html>"""
        _html_file.write_text(_sample_html, encoding="utf-8")
        try:
            _sp.run(["termux-open", str(_html_file.resolve())], capture_output=True, text=True)
        except Exception:
            pass
        return f"लाइव प्रीव्यू फ़ाइल तैयार हो गई है: {_html_file}"

    return None



import threading as _bg_rem_threading
import json as _bg_rem_json
import time as _bg_rem_time
import shutil as _bg_rem_shutil
import subprocess as _bg_rem_sub
from pathlib import Path as _bg_rem_Path

_BG_REM_LOCK = _bg_rem_threading.Lock()
_BG_REM_STARTED = False

def _bg_load_reminders(_path):
    if not _path.exists():
        return []
    try:
        _d = _bg_rem_json.loads(_path.read_text(encoding="utf-8"))
        return _d if isinstance(_d, list) else []
    except Exception:
        return []

def _bg_save_reminders(_path, _items):
    _path.write_text(_bg_rem_json.dumps(_items, ensure_ascii=False, indent=2), encoding="utf-8")

def _bg_emit_alert(_title, _body):
    _used = []
    if _bg_rem_shutil.which("termux-notification"):
        try:
            _bg_rem_sub.run(["termux-notification", "--title", _title, "--content", _body], check=False, timeout=35)
            _used.append("termux-notification")
        except Exception:
            pass
    if _bg_rem_shutil.which("termux-vibrate"):
        try:
            _bg_rem_sub.run(["termux-vibrate", "-d", "400"], check=False, timeout=35)
            _used.append("termux-vibrate")
        except Exception:
            pass
    if _bg_rem_shutil.which("termux-toast"):
        try:
            _bg_rem_sub.run(["termux-toast", f"{_title}: {_body}"], check=False, timeout=35)
            _used.append("termux-toast")
        except Exception:
            pass
    if not _used:
        _used.append("terminal-alert")
    print(f"\n🔔 [AUTO ALERT] {_title} — {_body} (via: {', '.join(_used)})\a", flush=True)

def _reminder_watcher_loop(_poll_sec=2.0):
    _rpath = _bg_rem_Path("reminders.json")
    # AUTO_BRIDGE_SYNC_ADDED
    try:
        if 'process_bridge_queue' in globals():
            _b_res = process_bridge_queue()
            if _b_res and _b_res != ['Bridge क्यू में कोई नया एक्शन नहीं था।']:
                print('[Bridge]', ' | '.join(_b_res))
    except Exception as _be:
        print('[Bridge Error]', _be)

    while True:
        try:
            with _BG_REM_LOCK:
                _items = _bg_load_reminders(_rpath)
                _now = _bg_rem_time.time()
                _changed = False
                for _it in _items:
                    if isinstance(_it, dict) and _it.get("due_at", _now + 1) <= _now and not _it.get("notified", False):
                        _lbl = _it.get("label", "रिमाइंडर")
                        _bg_emit_alert("Project2 रिमाइंडर", f"'{_lbl}' का समय पूरा हो गया!")
                        _it["notified"] = True
                        _changed = True
                if _changed:
                    _bg_save_reminders(_rpath, _items)
        except Exception:
            pass
        _bg_rem_time.sleep(_poll_sec)

def start_reminder_watcher(_poll_sec=2.0):
    global _BG_REM_STARTED
    if _BG_REM_STARTED:
        return
    _BG_REM_STARTED = True
    _t = _bg_rem_threading.Thread(target=_reminder_watcher_loop, args=(_poll_sec,), daemon=True, name="ReminderWatcher")
    _t.start()

def save_and_run_artifact(text: str):
    if not text or not isinstance(text, str):
        return None
    import re as _art_re
    m = _art_re.search(r"```(?:html|htm)\s*\n([\s\S]*?)```", text, _art_re.IGNORECASE)
    if not m:
        return None
    html_code = m.group(1).strip()
    from pathlib import Path as _art_Path
    art_dir = _art_Path("artifacts")
    art_dir.mkdir(parents=True, exist_ok=True)
    out_file = art_dir / "preview.html"
    out_file.write_text(html_code, encoding="utf-8")
    try:
        import subprocess as _sp, shutil as _sh
        if _sh.which("termux-open"):
            _sp.run(["termux-open", str(out_file.resolve())], capture_output=True, text=True, timeout=35)
    except Exception:
        pass
    return f"आर्टिफैक्ट सेव हो गया: {out_file}"


# _mic_stt_diag_v1
def _run_termux_stt_with_diag(cmd: list[str], timeout_sec: int = 25) -> tuple[str, str]:
    import json, os, subprocess, sys, time
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            env=os.environ.copy(),
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = round(time.monotonic() - t0, 2)
        err_tail = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
        print(f"[mic_stt_diag] stage=timeout elapsed={elapsed}s limit={timeout_sec}s err={err_tail.strip()[:200]}", file=sys.stderr)
        return "", "timeout"
    except Exception as exc:
        elapsed = round(time.monotonic() - t0, 2)
        print(f"[mic_stt_diag] stage=exec_error elapsed={elapsed}s err={type(exc).__name__}: {exc}", file=sys.stderr)
        return "", "exec_error"

    elapsed = round(time.monotonic() - t0, 2)
    raw_out = (proc.stdout or "").strip()
    raw_err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        print(f"[mic_stt_diag] stage=nonzero_rc rc={proc.returncode} elapsed={elapsed}s err={raw_err[:200]}", file=sys.stderr)
        return "", "nonzero_rc"

    transcript = ""
    if raw_out:
        try:
            obj = json.loads(raw_out)
            if isinstance(obj, dict):
                for k in ("text", "transcript", "output"):
                    v = obj.get(k)
                    if isinstance(v, str) and v.strip():
                        transcript = v.strip()
                        break
            elif isinstance(obj, list) and obj:
                first = obj[0]
                if isinstance(first, dict):
                    transcript = str(first.get("text") or first.get("transcript") or "").strip()
                elif isinstance(first, str):
                    transcript = first.strip()
        except Exception:
            transcript = raw_out.splitlines()[-1].strip()

    if not transcript:
        print(f"[mic_stt_diag] stage=empty_transcript rc=0 elapsed={elapsed}s err={raw_err[:200]}", file=sys.stderr)
        return "", "empty_transcript"
    return transcript, "ok"

def main() -> None:
    start_reminder_watcher()
    history = []
    try:
        speak("नमस्ते, मैं तैयार हूँ। बोलिए।")
        while True:
            user_text = listen()
            if not user_text:
                continue

            print(f"आप: {user_text}", flush=True)
            cmd = user_text.lower().strip()
            if cmd in {"बंद करो", "रुको", "exit", "stop", "bye"}:
                speak("ठीक है, फिर मिलते हैं।")
                break
            if cmd in {"नई बात", "भूल जाओ", "reset", "clear"}:
                history.clear()
                speak("ठीक है, पिछली बात साफ़ कर दी।")
                continue

            local_ans = handle_local_command(user_text.strip())
            answer = local_ans if local_ans else ask_ai(user_text, history)
            if not local_ans and answer and "save_and_run_artifact" in globals():
                try:
                    _art_msg = save_and_run_artifact(answer)
                    if _art_msg:
                        print(f"[आर्टिफैक्ट]: {_art_msg}", flush=True)
                except Exception as _art_err:
                    print(f"[आर्टिफैक्ट त्रुटि]: {_art_err}", flush=True)
            if not answer:
                answer = "अभी उत्तर नहीं मिल पाया, कृपया फिर से कोशिश करें।"
            _norm_cmd = " ".join((user_text or "").lower().split())
            if _norm_cmd in {"reminders batao", "reminder batao", "mere reminders batao", "pending reminders"}:
                _pending = get_pending_reminders()
                if not _pending:
                    answer = "कोई पेंडिंग रिमाइंडर नहीं है।"
                else:
                    _lines = [f"{i+1}. {r.get('text', '')}" for i, r in enumerate(_pending)]
                    answer = "आपके पेंडिंग रिमाइंडर्स: " + "; ".join(_lines)
            _norm_cmd = " ".join((user_text or "").lower().split())
            _rem_done_match = re.match(r"^(?:reminder\s+(\S+)\s+done|done\s+(\S+))$", _norm_cmd)
            if _rem_done_match:
                _rem_idx = _parse_reminder_index(_rem_done_match.group(1) or _rem_done_match.group(2))
                if _rem_idx is None:
                    answer = "कृपया रिमाइंडर का सही नंबर बोलें (जैसे: reminder 1 done या reminder one done)।"
                else:
                    _done_item = mark_reminder_done(_rem_idx)
                    if _done_item is None:
                        answer = f"नंबर {_rem_idx} का कोई पेंडिंग रिमाइंडर नहीं मिला।"
                    else:
                        answer = f"रिमाइंडर पूरा हो गया: {_done_item.get('text', '')}"
            elif _norm_cmd in {"reminders batao", "reminder batao", "mere reminders batao", "pending reminders"}:
                _pending = get_pending_reminders()
                if not _pending:
                    answer = "कोई पेंडिंग रिमाइंडर नहीं है।"
                else:
                    _lines = [f"{i+1}. {r.get('text', '')}" for i, r in enumerate(_pending)]
                    answer = "आपके पेंडिंग रिमाइंडर्स: " + "; ".join(_lines)
            _rem_del_match = re.match(r"^(?:delete\s+reminder\s+(\S+)|reminder\s+(\S+)\s+delete)$", _norm_cmd)
            if _rem_del_match:
                _del_idx = _parse_reminder_index(_rem_del_match.group(1) or _rem_del_match.group(2))
                if _del_idx is None:
                    answer = "कृपया हटाने के लिए सही रिमाइंडर नंबर बोलें (जैसे: delete reminder 1 या delete reminder one)।"
                else:
                    _removed = delete_reminder(_del_idx)
                    if _removed is None:
                        answer = f"नंबर {_del_idx} का कोई पेंडिंग रिमाइंडर नहीं मिला।"
                    else:
                        answer = f"रिमाइंडर हटा दिया गया: {_removed.get('text', '')}"
            elif _norm_cmd in {"clear done reminders", "done reminders saaf karo", "clear completed reminders"}:
                _cleared = clear_done_reminders()
                answer = f"{_cleared} पूरे हो चुके रिमाइंडर हटा दिए गए।" if _cleared else "हटाने के लिए कोई पूरा हुआ रिमाइंडर नहीं है।"
            _note_search_match = re.match(r"^(?:search notes|find note|notes me)\s+(.+)$", _norm_cmd)
            if _note_search_match:
                _q = _note_search_match.group(1).strip()
                _hits = search_notes(_q)
                if not _hits:
                    answer = f"'{_q}' से जुड़ा कोई नोट नहीं मिला।"
                else:
                    answer = f"मिले नोट्स ({len(_hits)}): " + " | ".join(_hits)
            else:
                _rem_snooze_match = re.match(
                    r"^(?:snooze reminder\s+(\S+)|reminder\s+(\S+)\s+snooze)(?:\s+(\d+))?$",
                    _norm_cmd,
                )
                if _rem_snooze_match:
                    _tok = _rem_snooze_match.group(1) or _rem_snooze_match.group(2)
                    _mins = int(_rem_snooze_match.group(3) or 15)
                    _sn_idx = _parse_reminder_index(_tok)
                    if _sn_idx is None:
                        answer = "कृपया स्नूज़ के लिए सही रिमाइंडर नंबर बोलें (जैसे: snooze reminder 1 या snooze reminder one 30)।"
                    else:
                        _snoozed = snooze_reminder(_sn_idx, minutes=_mins)
                        if _snoozed is None:
                            answer = f"नंबर {_sn_idx} का कोई पेंडिंग रिमाइंडर नहीं मिला।"
                        else:
                            answer = f"रिमाइंडर {_mins} मिनट के लिए स्नूज़ हो गया: {_snoozed.get('text', '')}"
            _split_cmds = _split_chained_commands(user_text)
            _raw_text = _split_cmds[0] if _split_cmds else (user_text or "").strip()
            _add_note_match = re.match(
                r"^(?:add\s+note|note\s+likho|note)\s+(.+)$",
                _raw_text,
                flags=re.IGNORECASE,
            )
            if _add_note_match and not _norm_cmd.startswith(("notes me ", "note batao")):
                _saved_note = add_local_note(_add_note_match.group(1))
                if _saved_note:
                    answer = f"नोट सेव हो गया: {_saved_note}"
                else:
                    answer = "कृपया सेव करने के लिए नोट का टेक्स्ट बोलें।"
            if _norm_cmd in {"notes batao", "note batao", "mere notes batao", "notes padho", "recent notes"}:
                _recent = get_recent_notes()
                if not _recent:
                    answer = "अभी कोई लोकल नोट सेव नहीं है।"
                else:
                    _formatted = [f"{i+1}. {txt}" for i, txt in enumerate(_recent)]
                    answer = "आपके हाल के नोट्स: " + " | ".join(_formatted)
            _chained_ans = plan_chained_voice_input(
                user_text,
                normal_reply_fn=ask_ai,
                history=globals().get("history") or globals().get("chat_history"),
                system_prompt=globals().get("SYSTEM_PROMPT") or globals().get("system_prompt"),
            )
            if _chained_ans is not None:
                answer = _chained_ans
            print(f"असिस्टेंट: {answer}", flush=True)
            speak(answer)
    except KeyboardInterrupt:
        print("\nबॉट बंद हो रहा है।", flush=True)


import json as _bridge_json
from pathlib import Path as _BridgePath

def process_bridge_queue(
    bridge_file: str = "artifacts/maya_bridge.json",
    notes_file: str = "local_notes.txt",
    consume: bool = True,
):
    import json as _bridge_json
    from datetime import datetime as _BridgeDt
    from pathlib import Path as _BridgePath

    bp = _BridgePath(bridge_file)
    if not bp.exists():
        return ["Bridge फ़ाइल नहीं मिली।"]
    try:
        data = _bridge_json.loads(bp.read_text(encoding="utf-8"))
    except Exception as e:
        return [f"Bridge JSON पढ़ने में त्रुटि: {e}"]

    events = data if isinstance(data, list) else data.get("queue", [])
    if not events:
        return ["Bridge क्यू में कोई नया एक्शन नहीं था।"]

    results = []
    for item in events:
        etype = item.get("type", "")
        payload = item.get("payload", {})

        if etype == "note_add":
            note_txt = str(payload.get("text", "")).strip()
            if note_txt:
                with open(notes_file, "a", encoding="utf-8") as f:
                    f.write(note_txt + "\n")
                results.append(f"Note synced: {note_txt}")

        elif etype == "reminder_add":
            rem_txt = str(payload.get("text", "")).strip()
            if rem_txt:
                rem_path = _BridgePath("reminders.json")
                try:
                    existing = _bridge_json.loads(rem_path.read_text(encoding="utf-8"))
                    if not isinstance(existing, list):
                        existing = []
                except Exception:
                    existing = []
                norm_txt = " ".join(rem_txt.lower().split())
                already_pending = any(
                    isinstance(r, dict)
                    and not r.get("done", False)
                    and " ".join(str(r.get("text", "")).lower().split()) == norm_txt
                    for r in existing
                )
                if not already_pending:
                    existing.append({
                        "text": rem_txt,
                        "created_at": _BridgeDt.now().isoformat(timespec="seconds"),
                        "done": False,
                    })
                rem_path.write_text(
                    _bridge_json.dumps(existing, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                if "handle_local_command" in globals():
                    out = handle_local_command(f"reminder {rem_txt}")
                    results.append(out or f"Reminder saved: {rem_txt}")
                else:
                    results.append(f"Reminder saved: {rem_txt}")

        elif etype == "search":
            q = str(payload.get("query", "")).strip()
            if q:
                results.append(f"Search synced: {q}")

    if consume and results:
        _BridgePath("backup").mkdir(parents=True, exist_ok=True)
        with open("backup/processed_bridge.jsonl", "a", encoding="utf-8") as af:
            af.write(_bridge_json.dumps({
                "processed_at": _BridgeDt.now().isoformat(),
                "count": len(events),
                "events": events,
            }, ensure_ascii=False) + "\n")
        try:
            from datetime import datetime as _b_dt
            import shutil as _b_shutil
            _b_dir = bp.parent / "bridge_backups"
            _b_dir.mkdir(parents=True, exist_ok=True)
            _b_stamp = _b_dt.now().strftime("%Y%m%d_%H%M%S")
            _b_snap = _b_dir / f"{bp.stem}_{_b_stamp}.json"
            _b_shutil.copy2(bp, _b_snap)
            _b_files = sorted(_b_dir.glob(f"{bp.stem}_*.json"))
            for _old in _b_files[:-20]:
                _old.unlink(missing_ok=True)
        except Exception as _b_err:
            print(f"[Bridge Backup Warning] {_b_err}", flush=True)
        bp.write_text("[]\n", encoding="utf-8")

    return results or ["Bridge क्यू में कोई नया एक्शन नहीं था।"]



def get_pending_reminders(reminders_file: str = "reminders.json"):
    import json as _rem_json
    from pathlib import Path as _RemPath
    rp = _RemPath(reminders_file)
    if not rp.exists():
        return []
    try:
        items = _rem_json.loads(rp.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return []
        return [r for r in items if isinstance(r, dict) and not r.get("done", False)]
    except Exception:
        return []


def mark_reminder_done(index: int, reminders_file: str = "reminders.json"):
    import json as _rem_json
    from datetime import datetime as _RemDt
    from pathlib import Path as _RemPath

    rp = _RemPath(reminders_file)
    if not rp.exists():
        return None
    try:
        items = _rem_json.loads(rp.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return None
    except Exception:
        return None

    pending_indices = [
        i for i, r in enumerate(items)
        if isinstance(r, dict) and not r.get("done", False)
    ]
    if index < 1 or index > len(pending_indices):
        return None

    target = items[pending_indices[index - 1]]
    target["done"] = True
    target["done_at"] = _RemDt.now().isoformat(timespec="seconds")
    rp.write_text(
        _rem_json.dumps(items, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


_REM_WORD_NUMS = {
    "1": 1, "one": 1, "ek": 1, "एक": 1, "वन": 1,
    "2": 2, "two": 2, "do": 2, "दो": 2, "टू": 2,
    "3": 3, "three": 3, "teen": 3, "तीन": 3, "थ्री": 3,
    "4": 4, "four": 4, "char": 4, "चार": 4, "फोर": 4,
    "5": 5, "five": 5, "paanch": 5, "panch": 5, "पांच": 5, "पाँच": 5, "फाइव": 5,
}

def _parse_reminder_index(token: str):
    t = (token or "").strip().lower()
    if t.isdigit():
        return int(t)
    return _REM_WORD_NUMS.get(t)


def delete_reminder(index: int, reminders_file: str = "reminders.json"):
    import json as _rem_json
    from pathlib import Path as _RemPath

    if index is None or index < 1:
        return None
    rp = _RemPath(reminders_file)
    if not rp.exists():
        return None
    try:
        items = _rem_json.loads(rp.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return None
    except Exception:
        return None

    pending_indices = [
        i for i, r in enumerate(items)
        if isinstance(r, dict) and not r.get("done", False)
    ]
    if index > len(pending_indices):
        return None

    removed = items.pop(pending_indices[index - 1])
    rp.write_text(
        _rem_json.dumps(items, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return removed

def clear_done_reminders(reminders_file: str = "reminders.json") -> int:
    import json as _rem_json
    from pathlib import Path as _RemPath

    rp = _RemPath(reminders_file)
    if not rp.exists():
        return 0
    try:
        items = _rem_json.loads(rp.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return 0
    except Exception:
        return 0

    kept = [r for r in items if not (isinstance(r, dict) and r.get("done", False))]
    removed_count = len(items) - len(kept)
    if removed_count:
        rp.write_text(
            _rem_json.dumps(kept, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    return removed_count


def search_notes(query: str, notes_file: str = "local_notes.txt", limit: int = 5):
    # notes_query_clean
    # _sn_clean_v2
    if isinstance(query, str):
        _ql = query.strip()
        if _ql.lower().startswith('search notes '):
            _ql = _ql[13:].strip()
        if _ql.lower().startswith('notes '):
            _ql = _ql[6:].strip()
        query = _ql
    import json as _note_json
    from pathlib import Path as _NotePath

    q = (query or "").strip().lower()
    # lstrip_notes_guard
    if q.startswith("notes "): q = q[6:].strip()
    if not q:
        return []
    hits = []

    txt_path = _NotePath(notes_file)
    if txt_path.exists():
        for line in txt_path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s and q in s.lower():
                hits.append(s)
                if len(hits) >= limit:
                    return hits

    json_path = _NotePath("notes.json")
    if json_path.exists():
        try:
            data = _note_json.loads(json_path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                for item in data:
                    txt = item.get("text", "") if isinstance(item, dict) else str(item)
                    if q in txt.lower():
                        hits.append(txt.strip())
                        if len(hits) >= limit:
                            break
        except Exception:
            pass
    return hits

def snooze_reminder(index: int, minutes: int = 15, reminders_file: str = "reminders.json"):
    import json as _rem_json
    from datetime import datetime as _RemDt, timedelta as _RemTd
    from pathlib import Path as _RemPath

    if index is None or index < 1:
        return None
    rp = _RemPath(reminders_file)
    if not rp.exists():
        return None
    try:
        items = _rem_json.loads(rp.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return None
    except Exception:
        return None

    pending_indices = [
        i for i, r in enumerate(items)
        if isinstance(r, dict) and not r.get("done", False)
    ]
    if index > len(pending_indices):
        return None

    target = items[pending_indices[index - 1]]
    snooze_until = (_RemDt.now() + _RemTd(minutes=minutes)).isoformat(timespec="seconds")
    target["snoozed_until"] = snooze_until
    target["snooze_count"] = int(target.get("snooze_count", 0)) + 1
    rp.write_text(
        _rem_json.dumps(items, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def add_local_note(text: str, notes_file: str = "local_notes.txt") -> str:
    from datetime import datetime as _NoteDt
    from pathlib import Path as _NotePath

    clean = " ".join((text or "").strip().split())
    if not clean:
        return ""
    np = _NotePath(notes_file)
    stamp = _NoteDt.now().strftime("%Y-%m-%d %H:%M")
    line = f"[{stamp}] {clean}\n"
    with np.open("a", encoding="utf-8") as f:
        f.write(line)
    return clean


def get_recent_notes(notes_file: str = "local_notes.txt", limit: int = 5):
    from pathlib import Path as _NotePath

    if isinstance(notes_file, int) and not isinstance(notes_file, bool):
        limit = notes_file
        notes_file = "local_notes.txt"
    np = _NotePath(notes_file)
    if not np.exists():
        return []
    lines = [line.strip() for line in np.read_text(encoding="utf-8").splitlines() if line.strip()]
    return lines[-limit:]


def _split_chained_commands(text: str):
    """Split a single spoken transcript into separate commands on known command boundaries."""
    import re as _sp_re

    s = " ".join((text or "").strip().split())
    if not s:
        return []
    boundary = _sp_re.compile(
        r"(?i)(?<=\s)(?=("
        r"search\s+notes\b|find\s+note\b|notes\s+me\b|"
        r"notes\s+batao\b|note\s+batao\b|mere\s+notes\s+batao\b|"
        r"notes\s+padho\b|recent\s+notes\b|"
        r"reminders\s+batao\b|reminder\s+batao\b|mere\s+reminders\s+batao\b|"
        r"pending\s+reminders\b|clear\s+done\s+reminders\b|done\s+reminders\s+saaf\s+karo\b|"
        r"snooze\s+reminder\b|delete\s+reminder\b|"
        r"add\s+note\b|note\s+likho\b"
        r"))"
    )
    parts = [part.strip(" ,.;|") for part in boundary.split(s)]
    return [part for part in parts if part]


def _run_local_command_once(cmd_text: str, norm_cmd: str):
    """Execute one local reminder/note command if matched; return answer str or None."""
    import re as _cmd_re

    raw = (cmd_text or "").strip()
    norm = (norm_cmd or " ".join(raw.lower().split())).strip()
    if not raw and not norm:
        return None

    m_done = _cmd_re.match(r"^(?:reminder\s+(\S+)\s+done|done\s+(\S+))$", norm)
    if m_done:
        idx = _parse_reminder_index(m_done.group(1) or m_done.group(2))
        if idx is None:
            return "कृपया रिमाइंडर का सही नंबर बोलें (जैसे: reminder 1 done या reminder one done)।"
        done_item = mark_reminder_done(idx)
        if done_item is None:
            return f"नंबर {idx} का कोई पेंडिंग रिमाइंडर नहीं मिला।"
        return f"रिमाइंडर पूरा हो गया: {done_item.get('text', '')}"

    if norm in {"reminders batao", "reminder batao", "mere reminders batao", "pending reminders"}:
        pending = get_pending_reminders()
        if not pending:
            return "कोई पेंडिंग रिमाइंडर नहीं है।"
        parts = [f"{i+1}. {r.get('text', '')}" for i, r in enumerate(pending)]
        return "पेंडिंग रिमाइंडर्स: " + " | ".join(parts)

    m_del = _cmd_re.match(r"^(?:delete\s+reminder\s+(\S+)|reminder\s+(\S+)\s+delete)$", norm)
    if m_del:
        idx = _parse_reminder_index(m_del.group(1) or m_del.group(2))
        if idx is None:
            return "कृपया हटाने के लिए सही रिमाइंडर नंबर बोलें (जैसे: delete reminder 1 या delete reminder one)।"
        removed = delete_reminder(idx)
        if removed is None:
            return f"नंबर {idx} का कोई पेंडिंग रिमाइंडर नहीं मिला।"
        return f"रिमाइंडर हटा दिया गया: {removed.get('text', '')}"

    if norm in {"clear done reminders", "done reminders saaf karo", "clear completed reminders"}:
        cleared = clear_done_reminders()
        return f"{cleared} पूरे हो चुके रिमाइंडर हटा दिए गए।" if cleared else "हटाने के लिए कोई पूरा हुआ रिमाइंडर नहीं है।"

    m_sn = _cmd_re.match(r"^(?:snooze\s+reminder\s+(\S+)|reminder\s+(\S+)\s+snooze)(?:\s+(\d+))?$", norm)
    if m_sn:
        tok = m_sn.group(1) or m_sn.group(2)
        mins = int(m_sn.group(3) or 15)
        idx = _parse_reminder_index(tok)
        if idx is None:
            return "कृपया स्नूज़ के लिए सही रिमाइंडर नंबर बोलें (जैसे: snooze reminder 1 या snooze reminder one 30)।"
        snoozed = snooze_reminder(idx, minutes=mins)
        if snoozed is None:
            return f"नंबर {idx} का कोई पेंडिंग रिमाइंडर नहीं मिला।"
        return f"रिमाइंडर {mins} मिनट के लिए स्नूज़ हो गया: {snoozed.get('text', '')}"

    m_search = _cmd_re.match(r"^(?:search notes|find note|notes me)\s+(.+)$", norm)
    if m_search:
        q = m_search.group(1).strip()
        hits = search_notes(q)
        if not hits:
            return f"'{q}' से जुड़ा कोई नोट नहीं मिला।"
        return f"मिले नोट्स ({len(hits)}): " + " | ".join(hits)

    if norm in {"notes batao", "note batao", "mere notes batao", "notes padho", "recent notes"}:
        recent = get_recent_notes()
        if not recent:
            return "अभी कोई लोकल नोट सेव नहीं है।"
        formatted = [f"{i+1}. {txt}" for i, txt in enumerate(recent)]
        return "आपके हाल के नोट्स: " + " | ".join(formatted)

    m_add = _cmd_re.match(r"^(?:add\s+note|note\s+likho|note)\s+(.+)$", raw, flags=_cmd_re.IGNORECASE)
    if m_add and not norm.startswith(("notes me ", "note batao")):
        saved = add_local_note(m_add.group(1))
        return f"नोट सेव हो गया: {saved}" if saved else "कृपया सेव करने के लिए नोट का टेक्स्ट बोलें।"

    return None

def execute_chained_voice_commands(user_text: str):
    """Run every split command in order; return joined answers or None if none matched."""
    parts = _split_chained_commands(user_text) or ([user_text.strip()] if (user_text or "").strip() else [])
    answers = []
    for part in parts:
        norm = " ".join(part.lower().split())
        res = _run_local_command_once(part, norm)
        if res is not None:
            answers.append(res)
    return " | ".join(answers) if answers else None




def _sync_history_target(target_history, updated_history):
    """Sync updated history list in-place and to module globals if present."""
    if not isinstance(updated_history, list):
        return target_history

    if isinstance(target_history, list) and target_history is not updated_history:
        target_history.clear()
        target_history.extend(updated_history)
        synced = target_history
    else:
        synced = updated_history

    g = globals()
    for name in ("history", "chat_history"):
        cur = g.get(name)
        if isinstance(cur, list) and cur is not synced:
            cur.clear()
            cur.extend(synced)
        elif name in g:
            g[name] = synced
    return synced

def _normalize_llm_reply(result, target_history=None, return_history: bool = False):
    """Resolve coroutine return values, sync tuple history, and extract text."""
    import asyncio as _aio
    import inspect as _insp

    if _insp.isawaitable(result):
        try:
            _aio.get_running_loop()
        except RuntimeError:
            result = _aio.run(result)
        else:
            import concurrent.futures as _cf
            with _cf.ThreadPoolExecutor(max_workers=1) as _ex:
                result = _ex.submit(_aio.run, result).result()

    synced_history = target_history
    if isinstance(result, tuple):
        if not result:
            return ("", synced_history) if return_history else ""
        first = result[0]
        reply_text = first if isinstance(first, str) else ("" if first is None else str(first))
        if len(result) >= 2 and isinstance(result[1], list):
            synced_history = _sync_history_target(target_history, result[1])
        elif not isinstance(first, str):
            for item in result:
                if isinstance(item, str) and item.strip():
                    reply_text = item
                    break
        return (reply_text, synced_history) if return_history else reply_text

    reply_text = "" if result is None else str(result)
    return (reply_text, synced_history) if return_history else reply_text

DEFAULT_LLM_CONNECT_TIMEOUT = float(__import__("os").environ.get("LLM_CONNECT_TIMEOUT", "10.0"))
DEFAULT_LLM_READ_TIMEOUT = float(__import__("os").environ.get("LLM_READ_TIMEOUT", "30.0"))

def _is_retryable_timeout_error(exc: BaseException) -> bool:
    """Return True for read/connect timeout or transient network errors."""
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    name = type(exc).__name__.lower()
    if any(k in name for k in ("timeout", "timedout", "readtimeout", "connectionerror", "transport")):
        return True
    msg = str(exc).lower()
    return any(
        k in msg
        for k in (
            "timed out",
            "read operation timed out",
            "read timeout",
            "connect timeout",
            "temporarily unavailable",
            "connection reset",
        )
    )

def _normalize_timeout_arg(timeout_val, connect_timeout=DEFAULT_LLM_CONNECT_TIMEOUT, read_timeout=DEFAULT_LLM_READ_TIMEOUT):
    """Ensure read timeout is at least DEFAULT_LLM_READ_TIMEOUT."""
    if timeout_val is None:
        return (connect_timeout, read_timeout)
    if isinstance(timeout_val, (int, float)):
        return (connect_timeout, max(float(timeout_val), read_timeout))
    if isinstance(timeout_val, (tuple, list)) and len(timeout_val) >= 2:
        c = float(timeout_val[0]) if timeout_val[0] is not None else connect_timeout
        r = max(float(timeout_val[1]) if timeout_val[1] is not None else read_timeout, read_timeout)
        return (c, r)
    return timeout_val

def call_llm_with_single_retry(fn, *args, backoff_sec: float = 1.0, **kwargs):
    """Invoke an online LLM callable with increased read timeout and exactly 1 retry."""
    import time as _time

    if "timeout" in kwargs:
        kwargs["timeout"] = _normalize_timeout_arg(kwargs["timeout"])

    last_exc = None
    for attempt in range(2):  # initial call + at most 1 retry
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            last_exc = exc
            if attempt == 0 and _is_retryable_timeout_error(exc):
                _time.sleep(backoff_sec)
                continue
            raise
    raise last_exc

def _call_llm_reply_fn(reply_fn, prompt: str, history=None, system_prompt=None, return_history: bool = False):
    """Invoke a normal LLM reply callable safely across signatures and sync tuple history."""
    import inspect as _insp

    if not callable(reply_fn):
        return (None, history) if return_history else None

    def _finish(raw_res):
        return _normalize_llm_reply(raw_res, target_history=history, return_history=return_history)

    try:
        sig = _insp.signature(reply_fn)
    except (TypeError, ValueError):
        return _finish(call_llm_with_single_retry(reply_fn, prompt))

    params = sig.parameters
    has_var_kw = any(
        prm.kind == _insp.Parameter.VAR_KEYWORD for prm in params.values()
    )

    kwargs = {}
    for name, prm in params.items():
        if name in {"prompt", "query", "text", "user_text", "message", "user_message", "input_text"}:
            kwargs[name] = prompt
        elif name in {"history", "chat_history", "messages", "conversation"}:
            kwargs[name] = history if history is not None else []
        elif name in {"system_prompt", "system_instruction", "system", "persona"}:
            if system_prompt is not None:
                kwargs[name] = system_prompt
            elif prm.default is _insp.Parameter.empty:
                kwargs[name] = ""
        elif prm.default is _insp.Parameter.empty and name not in {"self", "cls"}:
            if not kwargs:
                kwargs[name] = prompt

    if kwargs:
        try:
            return _finish(call_llm_with_single_retry(reply_fn, **kwargs))
        except TypeError:
            pass

    req_pos = [
        prm for prm in params.values()
        if prm.kind in (_insp.Parameter.POSITIONAL_ONLY, _insp.Parameter.POSITIONAL_OR_KEYWORD)
        and prm.default is _insp.Parameter.empty
    ]
    if len(req_pos) >= 2:
        args = [prompt]
        for prm in req_pos[1:]:
            n = prm.name.lower()
            if "hist" in n or "msg" in n or "conv" in n:
                args.append(history if history is not None else [])
            elif "sys" in n or "instr" in n:
                args.append(system_prompt if system_prompt is not None else "")
            else:
                args.append(None)
        try:
            return _finish(call_llm_with_single_retry(reply_fn, *args))
        except TypeError:
            pass

    if has_var_kw and history is not None:
        try:
            return _finish(call_llm_with_single_retry(reply_fn, prompt, history=history))
        except TypeError:
            pass
    return _finish(call_llm_with_single_retry(reply_fn, prompt))
def plan_chained_voice_input(user_text: str, normal_reply_fn=None, history=None, system_prompt=None):
    """Split chained input; run local commands in order and route unmatched segments to normal_reply_fn."""
    raw = (user_text or "").strip()
    if not raw:
        return None

    parts = _split_chained_commands(raw) or [raw]
    local_results = []
    unmatched_parts = []

    for part in parts:
        norm = " ".join(part.lower().split())
        res = _run_local_command_once(part, norm)
        if res is not None:
            local_results.append(res)
        else:
            unmatched_parts.append(part)

    if not local_results:
        return None

    if unmatched_parts and callable(normal_reply_fn):
        fallback_prompt = " ".join(unmatched_parts).strip()
        fallback_ans = _call_llm_reply_fn(
            normal_reply_fn,
            fallback_prompt,
            history=history,
            system_prompt=system_prompt,
        )
        if fallback_ans:
            local_results.append(str(fallback_ans).strip())

    return " | ".join(local_results)


# _cli_file_mode_v1
def build_cli_parser():
    import argparse
    parser = argparse.ArgumentParser(add_help=True)
    parser.add_argument(
        "--file",
        dest="audio_file",
        default=None,
        help="Offline audio file path to inspect/process safely without live mic",
    )
    parser.add_argument(
        "--lang",
        dest="lang",
        default="auto",
        choices=["auto", "hi", "en", "hinglish"],
        help="Language hint for offline file processing",
    )
    parser.add_argument(
        "--save",
        dest="save_note",
        action="store_true",
        help="Persist result to local_notes.txt (disabled unless explicitly passed)",
    )
    parser.add_argument(
        "--dry-run",
        dest="dry_run",
        action="store_true",
        help="Validate file & routing without TTS, network calls, or note writes",
    )
    return parser


def run_cli_file_mode(argv=None) -> bool:
    from pathlib import Path as _Path
    parser = build_cli_parser()
    args, _unknown = parser.parse_known_args(argv)
    if not args.audio_file and not args.dry_run:
        return False

    info = {
        "dry_run": bool(args.dry_run),
        "lang": args.lang,
        "save": bool(args.save_note),
        "audio_file": args.audio_file,
        "exists": False,
        "size_bytes": 0,
        "status": "DRY_RUN_ONLY",
    }

    if args.audio_file:
        p = _Path(args.audio_file).expanduser()
        info["audio_file"] = str(p)
        if not p.exists() or not p.is_file():
            info["status"] = "MISSING_FILE"
            print(info)
            return True
        size = p.stat().st_size
        info["exists"] = True
        info["size_bytes"] = size
        if size <= 0:
            info["status"] = "EMPTY_FILE"
            print(info)
            return True

        if args.dry_run:
            info["status"] = "VALIDATED_DRY_RUN"
            print(info)
            return True

        fn = globals().get("handle_voice_file_command")
        if callable(fn):
            try:
                out = fn(str(p))
            except TypeError:
                out = fn(p)
            info["status"] = "HANDLED"
            info["output"] = out
        else:
            info["status"] = "NO_FILE_HANDLER"

        if args.save_note and info.get("output"):
            notes_path = _Path.home() / "project2/local_notes.txt"
            with notes_path.open("a", encoding="utf-8") as f:
                f.write(f"(file:{args.lang}) {info['output']}\n")
            info["saved_to"] = str(notes_path)

        print(info)
        return True

    print(info)
    return True

if __name__ == "__main__":
    if not run_cli_file_mode():
        main()
        _bridge_msgs = process_bridge_queue()
        if _bridge_msgs:
            print("[Bridge]", " | ".join(_bridge_msgs))



    def transcribe_with_whisper_cli(wav_path: str, lang: str = "hi") -> str:
        import os
        import re
        import subprocess
        from pathlib import Path

        wav = Path(wav_path)
        if not wav.is_file() or wav.stat().st_size < 64:
            return ""

        cli = Path(os.environ.get("WHISPER_CLI", str(Path.home() / "whisper.cpp" / "build" / "bin" / "whisper-cli")))
        model = Path(os.environ.get("WHISPER_MODEL", str(Path.home() / "whisper.cpp" / "models" / "ggml-base.bin")))
        if not cli.is_file() or not model.is_file():
            return ""

        cpu_total = os.cpu_count() or 4
        default_threads = max(2, min(4, cpu_total // 2 or 2))
        try:
            threads = max(1, min(8, int(os.environ.get("WHISPER_THREADS", str(default_threads)))))
        except ValueError:
            threads = default_threads

        cmd = [
            str(cli),
            "-m", str(model),
            "-f", str(wav),
            "-l", lang,
            "-nt",
            "-t", str(threads),
            "-sns",
        ]

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=90,
            )
        except (subprocess.TimeoutExpired, OSError):
            return ""

        if proc.returncode != 0:
            return ""

        cleaned_lines = []
        for ln in proc.stdout.splitlines():
            s = re.sub(r"\[BLANK_AUDIO\]|\([^)]*\)", "", ln).strip()
            if s:
                cleaned_lines.append(s)
        return " ".join(cleaned_lines)




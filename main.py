import asyncio
import glob
import io
import logging
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import requests
import speech_recognition as sr
import yt_dlp
from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    LabeledPrice,
    ReplyKeyboardMarkup,
    Update,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    PreCheckoutQueryHandler,
    filters,
)

# ==========================================
# 1. ማዋቀሪያ (CONFIGURATION)
# ==========================================
logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("tewahedo_bot")

BOT_TOKEN = (
    os.getenv("BOT_TOKEN")
    or "8613477221:AAHWyrB-1ZPnxmbMly-zrM_ksNNWCqnuMjs"
).strip()
CHANNEL_USERNAME = (os.getenv("CHANNEL_USERNAME") or "@DeqiqeTinsaeOfficial").strip()
CHANNEL_URL = f"https://t.me/{CHANNEL_USERNAME.lstrip('@')}"
YOUTUBE_API_KEY = (
    os.getenv("YOUTUBE_API_KEY")
    or "AIzaSyCOdYr3Pua9nf3cEnXY-qKR90osDanzM-g"
).strip()
GEMINI_API_KEY = (
    os.getenv("GEMINI_API_KEY")
    or "የቀዳኸውን_GEMINI_API_KEY_እዚህ_ለጥፍ"
).strip()

# የድጋፍ፣ የአስተያየት እና የባለቤት መረጃ
SUPPORT_BANK_NAME = "አቢሲንያ ባንክ"
SUPPORT_ACCOUNT_NUMBER = "241389049"
SUPPORT_ACCOUNT_NAME = "Biruk"
CONTACT_USERNAME = "@biruk4681"

# የታችኛው ቁልፎች (Bottom Reply Keyboard)
BTN_AI = "🤖 AI"
BTN_SUPPORT = "❤️ ለመደገፍ"
BTN_FEEDBACK = "💬 አስተያየት"
BTN_EXIT_AI = "🔙 ወደ መዝሙር ፍለጋ ተመለስ"

SEARCH_CACHE: dict[str, list[dict]] = {}
KNOWN_USER_IDS: set[int] = set()
ANY_URL_PATTERN = re.compile(r"(https?://\S+)", re.IGNORECASE)
MAX_RESULTS_PER_QUERY = 10


def _is_owner_user(update: Update) -> bool:
    user = update.effective_user
    if not user or not user.username:
        return False
    return f"@{user.username.lstrip('@').lower()}" == CONTACT_USERNAME.lower()


def _extract_any_url(text: str) -> str | None:
    match = ANY_URL_PATTERN.search(text or "")
    return match.group(1).strip().rstrip(".,)") if match else None


def main_bottom_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton(BTN_AI)],
            [KeyboardButton(BTN_SUPPORT), KeyboardButton(BTN_FEEDBACK)],
        ],
        resize_keyboard=True,
    )


def ai_mode_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton(BTN_EXIT_AI)],
            [KeyboardButton(BTN_SUPPORT), KeyboardButton(BTN_FEEDBACK)],
        ],
        resize_keyboard=True,
    )


def stars_support_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⭐ 10 Stars", callback_data="send_stars:10"),
            InlineKeyboardButton("⭐ 25 Stars", callback_data="send_stars:25"),
            InlineKeyboardButton("⭐ 50 Stars", callback_data="send_stars:50"),
        ]
    ])


def next_mezmur_keyboard(session_id: str, current_index: int, total_count: int) -> InlineKeyboardMarkup | None:
    next_index = current_index + 1
    if next_index >= total_count:
        return None
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                f"Next ⏭️ ({next_index + 1}/{total_count})",
                callback_data=f"next_mezmur:{session_id}:{next_index}",
            )
        ]
    ])


# ==========================================
# AI ረዳት (GEMINI)
# ==========================================
def _call_gemini_orthodox_ai(question_text: str) -> str:
    if not GEMINI_API_KEY or GEMINI_API_KEY == "የቀዳኸውን_GEMINI_API_KEY_እዚህ_ለጥፍ":
        return ""

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    )
    system_prompt = (
        "አንተ የኢትዮጵያ ኦርቶዶክስ ተዋሕዶ እምነት፣ በዓላት፣ አጽዋማት፣ ቅዱሳን፣ ታሪክ እና ሥርዓት AI ረዳት ነህ። "
        "ማንኛውም ጠያቂ (ከየትኛውም እምነት ቢሆን — ኦርቶዶክስ፣ ሙስሊም፣ ፕሮቴስታንት ወይም ሌላ) ስለ ኦርቶዶክስ ተዋሕዶ "
        "ሲጠይቅ በትሕትና፣ በአክብሮት እና በመንፈሳዊ መንፈስ ግልጽና የተሟላ መልስ ስጥ። "
        "ጥያቄው ከኢትዮጵያ ኦርቶዶክስ ተዋሕዶ እምነት፣ በዓላት፣ ቅዱሳን እና ሥርዓት ጋር ፈጽሞ የማይገናኝ ከሆነ "
        "ስለ ኦርቶዶክስ ተዋሕዶ ብቻ እንደምትመልስ በትሕትና ግለጽ። መዝሙር አትፈልግ።"
    )
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"parts": [{"text": question_text}]}],
    }

    try:
        resp = requests.post(url, json=payload, timeout=25)
        resp.raise_for_status()
        data = resp.json()
        candidates = data.get("candidates") or []
        if candidates:
            parts = ((candidates[0].get("content") or {}).get("parts")) or []
            texts = [p.get("text", "") for p in parts if p.get("text")]
            joined = "\n".join(texts).strip()
            if joined:
                return joined
    except Exception as exc:
        logger.warning("Gemini AI request failed: %s", exc)

    return ""


def answer_orthodox_ai_question(question_text: str) -> str:
    q = (question_text or "").strip()
    if not q:
        return (
            "🙏 ተዋሕዶ AI ረዳት\n\n"
            "እንኳን ደህና መጡ። ማንኛውም ሰው ስለ ኢትዮጵያ ኦርቶዶክስ ተዋሕዶ እምነት፣ "
            "በዓላት፣ አጽዋማት፣ ቅዱሳን እና ሥርዓት በትሕትና የሚጠይቀውን ጥያቄ "
            "በመንፈሳዊ መንፈስ ለመመለስ ዝግጁ ነኝ።"
        )

    ai_reply = _call_gemini_orthodox_ai(q)
    if ai_reply:
        return f"🙏 ተዋሕዶ AI\n\n{ai_reply}"

    return (
        "⚠️ የAI ምላሽ ማግኘት አልተቻለም። እባክዎ GEMINI_API_KEY በትክክል መገባቱንና "
        "የኢንተርኔት ግንኙነትዎን ያረጋግጡ።"
    )


# ==========================================
# 2. የቻናል አባልነት ማረጋገጫ
# ==========================================
async def is_user_in_channel(bot, user_id: int) -> bool:
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_USERNAME, user_id=user_id)
        return member.status in ("member", "administrator", "creator", "owner")
    except Exception as exc:
        logger.warning("Channel check failed for user %s: %s", user_id, exc)
        return False


def join_channel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("📢 ቻናሉን ይቀላቀሉ (Join)", url=CHANNEL_URL)],
        [InlineKeyboardButton("✅ ተቀላቅያለሁ — አረጋግጥ", callback_data="check_channel_join")],
    ])


async def send_welcome_guide(target_message, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["ai_mode"] = False
    await target_message.reply_text(
        "🙏 እንኳን ወደ ኢትዮጵያ ኦርቶዶክስ ተዋሕዶ የመዝሙር ቦት በሰላም መጡ!\n\n"
        "• የመዝሙር ስም፣ የዘማሪ ስም፣ የአልበም ወይም የበዓል ስም ይጻፉ\n"
        "• ከTikTok / Instagram / ሌላ ቦታ ቪዲዮ ወይም ሊንክ ይላኩ\n"
        "• የእምነትና የሥርዓት ጥያቄ ለመጠየቅ 🤖 AI ይንኩ።",
        reply_markup=main_bottom_keyboard(),
    )


async def send_support_message(target_message, context: ContextTypes.DEFAULT_TYPE):
    kb = ai_mode_keyboard() if context.user_data.get("ai_mode") else main_bottom_keyboard()
    await target_message.reply_text(
        "❤️ የበጎ ዓላማ ድጋፍ\n\n"
        "ይህንን መንፈሳዊና የበጎ ዓላማ ሥራ በሚፈልጉት መጠን ማገዝ ይችላሉ፦\n"
        "⭐ Telegram Stars: ከታች ባሉት የStars ቁልፎች በቀጥታ መላክ ይችላሉ\n"
        f"🏦 {SUPPORT_BANK_NAME}: {SUPPORT_ACCOUNT_NUMBER} ({SUPPORT_ACCOUNT_NAME})\n\n"
        "ከዚህ ባለፈ ብዙ ብዙ ሥራዎች አሉን፤ በዚህ በጎ ዓላማ አብረን እንሥራ ከሚሉ፣ "
        f"በTelegram username {CONTACT_USERNAME} ያናግሩን። እግዚአብሔር ይባርክዎ!",
        reply_markup=kb,
    )
    await target_message.reply_text(
        "⭐ በቀጥታ በTelegram Stars መደገፍ ከፈለጉ መጠን ይምረጡ፦",
        reply_markup=stars_support_keyboard(),
    )


async def send_stars_invoice(chat_id: int, bot, stars_amount: int):
    await bot.send_invoice(
        chat_id=chat_id,
        title="የበጎ ዓላማ ድጋፍ (Telegram Stars)",
        description="የኢትዮጵያ ኦርቶዶክስ ተዋሕዶ መንፈሳዊና በጎ ዓላማ አገልግሎት ድጋፍ",
        payload=f"support_stars_{stars_amount}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=f"{stars_amount} Telegram Stars", amount=stars_amount)],
    )


async def send_feedback_message(target_message, context: ContextTypes.DEFAULT_TYPE):
    kb = ai_mode_keyboard() if context.user_data.get("ai_mode") else main_bottom_keyboard()
    await target_message.reply_text(
        "💬 አስተያየት እና ተሳትፎ\n\n"
        "ሃሳብ፣ አስተያየት ወይም በበጎ ዓላማ አብሮ የመሥራት ጥያቄ ካለዎት "
        f"በቀጥታ በTelegram username {CONTACT_USERNAME} ይላኩልን።",
        reply_markup=kb,
    )


async def enter_ai_mode(target_message, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["ai_mode"] = True
    await target_message.reply_text(
        "🤖 የኢትዮጵያ ኦርቶዶክስ ተዋሕዶ AI ረዳት ተከፍቷል\n\n"
        "ይህ ረዳት መዝሙር አይፈልግም፤ ማንኛውም ሰው ስለ ኦርቶዶክስ ተዋሕዶ እምነት፣ በዓላት፣ "
        "አጽዋማት፣ ቅዱሳን እና ሥርዓት በትሕትና የሚጠይቀውን ጥያቄ በመንፈሳዊ መንፈስ ይመልሳል።\n"
        f"ወደ መዝሙር ፍለጋ ለመመለስ {BTN_EXIT_AI} የሚለውን ይጫኑ።",
        reply_markup=ai_mode_keyboard(),
    )


async def broadcast_greeting_message(target_message, context: ContextTypes.DEFAULT_TYPE, greeting_text: str):
    msg = (greeting_text or "").strip() or (
        "🙏 እንኳን አደረሳችሁ!\n"
        "የኢትዮጵያ ኦርቶዶክስ ተዋሕዶ የመዝሙርና የAI ቦት በበረከትና በሰላም ይጠብቃችሁ።"
    )

    sent_channel = False
    try:
        await context.bot.send_message(chat_id=CHANNEL_USERNAME, text=msg)
        sent_channel = True
    except Exception as exc:
        logger.warning("Channel broadcast failed: %s", exc)

    sent_users = 0
    for uid in list(KNOWN_USER_IDS):
        try:
            await context.bot.send_message(chat_id=uid, text=msg)
            sent_users += 1
        except Exception:
            continue

    await target_message.reply_text(
        f"✅ የእንኳን አደረሳችሁ መልዕክት ለሁሉም ተልኳል።\n"
        f"• ቻናል ({CHANNEL_USERNAME}): {'ተሳክቷል' if sent_channel else 'አልተሳካም'}\n"
        f"• የቦት ተጠቃሚዎች: {sent_users}"
    )


# ==========================================
# 3. የሚመሳሰሉ መዝሙሮችን ማምጣት (MULTI-ITEM CACHE + NEXT PAGINATION)
# ==========================================
def _relevance_score(title: str, zemari: str, query: str) -> int:
    q = (query or "").strip().lower()
    t = (title or "").strip().lower()
    z = (zemari or "").strip().lower()
    if not q or not (t or z):
        return 0

    score = 0
    if q == t:
        score += 30
    elif q in t:
        score += 20
    if q in z:
        score += 15

    tokens = [tok for tok in re.split(r"[\s,._\-|]+", q) if len(tok) >= 2]
    if not tokens:
        return score

    matched_tokens = 0
    for tok in tokens:
        if tok in t:
            score += 8
            matched_tokens += 1
        elif tok in z:
            score += 6
            matched_tokens += 1

    if len(tokens) >= 2 and matched_tokens == 0:
        return 0
    if len(tokens) >= 3 and matched_tokens < max(1, len(tokens) // 2):
        score -= 6

    return score


def fetch_matching_mezmurs(query_text: str, limit: int = MAX_RESULTS_PER_QUERY) -> list[dict]:
    q = (query_text or "").strip()
    if not q:
        return []

    candidates: list[dict] = []
    seen_ids: set[str] = set()

    if YOUTUBE_API_KEY and YOUTUBE_API_KEY != "የቀዳኸውን_API_KEY_እዚህ_ለጥፍ":
        url = "https://www.googleapis.com/youtube/v3/search"
        params = {
            "part": "snippet",
            "q": f"{q} ኦርቶዶክስ መዝሙር",
            "type": "video",
            "maxResults": limit,
            "key": YOUTUBE_API_KEY,
        }
        try:
            resp = requests.get(url, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            for item in data.get("items", []):
                vid = (item.get("id") or {}).get("videoId")
                snippet = item.get("snippet") or {}
                if not vid or vid in seen_ids:
                    continue
                seen_ids.add(vid)
                candidates.append({
                    "id": vid,
                    "title": snippet.get("title") or "የተፈቀደ መዝሙር",
                    "zemari": snippet.get("channelTitle") or "",
                    "audio_file_id": None,
                    "audio_url": None,
                    "video_file_id": None,
                    "video_url": f"https://www.youtube.com/watch?v={vid}",
                })
        except Exception as exc:
            logger.warning("YouTube API search failed, falling back to yt_dlp: %s", exc)

    if not candidates:
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
        }
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"ytsearch{limit}:{q} orthodox mezmur", download=False)
                for entry in (info or {}).get("entries") or []:
                    if not entry:
                        continue
                    vid = entry.get("id") or ""
                    unique_key = vid or (entry.get("title") or "")
                    if not unique_key or unique_key in seen_ids:
                        continue
                    seen_ids.add(unique_key)
                    watch_url = entry.get("url") or (f"https://www.youtube.com/watch?v={vid}" if vid else None)
                    if watch_url and not watch_url.startswith("http"):
                        watch_url = f"https://www.youtube.com/watch?v={vid}"
                    candidates.append({
                        "id": unique_key,
                        "title": entry.get("title") or "የተፈቀደ መዝሙር",
                        "zemari": entry.get("uploader") or entry.get("channel") or "",
                        "audio_file_id": None,
                        "audio_url": None,
                        "video_file_id": None,
                        "video_url": watch_url,
                    })
        except Exception as exc:
            logger.warning("yt_dlp search failed: %s", exc)

    if not candidates:
        return []

    scored_entries = []
    for idx, item in enumerate(candidates):
        s = _relevance_score(item.get("title") or "", item.get("zemari") or "", q)
        scored_entries.append((s, idx, dict(item)))

    scored_entries.sort(key=lambda pair: (-pair[0], pair[1]))
    return [entry[2] for entry in scored_entries[:limit]]


def create_search_session(results: list[dict]) -> str:
    session_id = uuid.uuid4().hex[:10]
    SEARCH_CACHE[session_id] = results
    if len(SEARCH_CACHE) > 300:
        oldest_keys = list(SEARCH_CACHE.keys())[:-200]
        for k in oldest_keys:
            SEARCH_CACHE.pop(k, None)
    return session_id


def inspect_social_link_to_mezmurs(url: str) -> list[dict]:
    extracted_hint = ""
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "noplaylist": True, "skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False)
            if info:
                title = (info.get("title") or "").strip()
                desc = (info.get("description") or "").strip()
                uploader = (info.get("uploader") or info.get("channel") or "").strip()
                parts = [p for p in (title, uploader) if p]
                if not parts and desc:
                    parts.append(desc[:80])
                extracted_hint = " ".join(parts).strip()
    except Exception as exc:
        logger.warning("Social link metadata inspection failed for %s: %s", url, exc)

    if extracted_hint:
        items = fetch_matching_mezmurs(extracted_hint)
        if items:
            return items

    tmp_dir = tempfile.mkdtemp(prefix="link_stt_")
    try:
        aud_path = _download_media_sync(url, "audio", tmp_dir)
        if aud_path and os.path.exists(aud_path):
            with open(aud_path, "rb") as af:
                stt_text = transcribe_audio_bytes(af.read(), os.path.basename(aud_path))
            if stt_text:
                items = fetch_matching_mezmurs(stt_text)
                if items:
                    return items
    except Exception as exc:
        logger.warning("Social link audio STT failed for %s: %s", url, exc)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    return []


# ==========================================
# 4. ድምጽን ወደ ጽሑፍ መቀየር (SPEECH-TO-TEXT)
# ==========================================
def _convert_audio_to_wav_bytes(audio_bytes: bytes, file_name: str = "voice.oga") -> bytes:
    tmp_dir = tempfile.mkdtemp(prefix="stt_")
    ext = os.path.splitext(file_name or "voice.oga")[1] or ".oga"
    in_path = os.path.join(tmp_dir, f"input{ext}")
    out_path = os.path.join(tmp_dir, "output.wav")

    try:
        with open(in_path, "wb") as f:
            f.write(audio_bytes)

        ffmpeg_exe = None
        try:
            import imageio_ffmpeg
            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            ffmpeg_exe = shutil.which("ffmpeg")

        if not ffmpeg_exe:
            return b""

        cmd = [
            ffmpeg_exe,
            "-y",
            "-i", in_path,
            "-ar", "16000",
            "-ac", "1",
            out_path,
        ]
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        if os.path.exists(out_path):
            with open(out_path, "rb") as wf:
                return wf.read()
        return b""
    except Exception as exc:
        logger.warning("Audio to WAV conversion failed: %s", exc)
        return b""
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def transcribe_audio_bytes(audio_bytes: bytes, file_name: str = "audio.ogg") -> str:
    if not audio_bytes:
        return ""

    wav_bytes = _convert_audio_to_wav_bytes(audio_bytes, file_name=file_name)
    source_bytes = wav_bytes if wav_bytes else audio_bytes

    recognizer = sr.Recognizer()
    try:
        with sr.AudioFile(io.BytesIO(source_bytes)) as source:
            audio_data = recognizer.record(source)

        for lang in ("am-ET", "en-US"):
            try:
                text = recognizer.recognize_google(audio_data, language=lang)
                if text and text.strip():
                    logger.info("Transcribed (%s): %s", lang, text.strip())
                    return text.strip()
            except sr.UnknownValueError:
                continue
            except sr.RequestError as exc:
                logger.warning("Google STT request error (%s): %s", lang, exc)
                break
    except Exception as exc:
        logger.warning("SpeechRecognition failed: %s", exc)

    return ""


# ==========================================
# 5. የመዝሙር ማውረጃ (VIDEO + AUDIO BOTH) & መላኪያ
# ==========================================
def _download_media_sync(url: str, mode: str, tmp_dir: str) -> str | None:
    prefix = "vid_" if mode == "video" else "aud_"
    out_tmpl = os.path.join(tmp_dir, f"{prefix}mezmur.%(ext)s")
    if mode == "video":
        ydl_opts = {
            "outtmpl": out_tmpl,
            "format": "best[ext=mp4][filesize<50M]/best[filesize<50M]/best[ext=mp4]/best",
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 20,
        }
    else:
        ydl_opts = {
            "outtmpl": out_tmpl,
            "format": "bestaudio[ext=m4a]/bestaudio[ext=mp3]/bestaudio/best",
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "socket_timeout": 20,
        }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            downloaded = ydl.prepare_filename(info) if info else None
            if downloaded and os.path.exists(downloaded):
                return downloaded
            matches = glob.glob(os.path.join(tmp_dir, f"{prefix}mezmur.*"))
            return matches[0] if matches else None
    except Exception as exc:
        logger.warning("yt_dlp %s download failed for %s: %s", mode, url, exc)
        return None


async def _prepare_both_media_paths(url: str, tmp_dir: str) -> tuple[str | None, str | None]:
    vid_task = asyncio.to_thread(_download_media_sync, url, "video", tmp_dir)
    aud_task = asyncio.to_thread(_download_media_sync, url, "audio", tmp_dir)
    vid_path, aud_path = await asyncio.gather(vid_task, aud_task)

    if vid_path and os.path.exists(vid_path) and os.path.getsize(vid_path) > 50 * 1024 * 1024:
        logger.info("Downloaded video exceeds 50MB; prioritizing fast audio fallback.")
        vid_path = None

    return vid_path, aud_path


async def send_full_mezmur(
    message,
    mezmur: dict,
    context: ContextTypes.DEFAULT_TYPE,
    session_id: str | None = None,
    current_index: int = 0,
    total_count: int = 1,
):
    wait_msg = None
    try:
        wait_msg = await message.reply_text("⏳ እባክዎን ትንሽ ይጠብቁ፣ መዝሙሩ እየተዘጋጀ ነው...")
    except Exception:
        pass

    title = mezmur.get("title") or "የተፈቀደ መዝሙር"
    zemari = mezmur.get("zemari") or mezmur.get("artist") or ""

    header = f"🎵 {title}"
    if zemari:
        header += f"\n🎤 ዘማሪ: {zemari}"
    if total_count > 1:
        header += f"\n📌 ውጤት: {current_index + 1} / {total_count}"

    nav_markup = (
        next_mezmur_keyboard(session_id, current_index, total_count)
        if session_id and total_count > 1
        else None
    )

    audio_source = mezmur.get("audio_file_id") or mezmur.get("audio_url")
    video_source = mezmur.get("video_file_id") or mezmur.get("video_url")

    sent_video = False
    sent_audio = False
    tmp_dir = tempfile.mkdtemp(prefix="mezmur_")

    try:
        is_http_link = isinstance(video_source, str) and video_source.startswith(("http://", "https://"))

        if is_http_link and not audio_source and not mezmur.get("video_file_id"):
            vid_path, aud_path = await _prepare_both_media_paths(video_source, tmp_dir)

            if vid_path and os.path.exists(vid_path):
                try:
                    with open(vid_path, "rb") as vf:
                        await message.reply_video(
                            video=vf,
                            caption=f"{header}\n🎬 Video",
                            supports_streaming=True,
                            reply_markup=nav_markup if not aud_path else None,
                        )
                    sent_video = True
                except Exception as exc:
                    logger.warning("Uploading downloaded video failed: %s", exc)

            if aud_path and os.path.exists(aud_path):
                try:
                    with open(aud_path, "rb") as af:
                        await message.reply_audio(
                            audio=af,
                            title=title[:64],
                            performer=zemari[:64] if zemari else None,
                            caption=f"{header}\n🎧 Audio",
                            reply_markup=nav_markup,
                        )
                    sent_audio = True
                except Exception as exc:
                    logger.warning("Uploading downloaded audio failed: %s", exc)
        else:
            if video_source:
                try:
                    await message.reply_video(
                        video=video_source,
                        caption=f"{header}\n🎬 Video",
                        supports_streaming=True,
                        reply_markup=nav_markup if not audio_source else None,
                    )
                    sent_video = True
                except Exception as exc:
                    logger.warning("Direct video send failed: %s", exc)

            if audio_source:
                try:
                    await message.reply_audio(
                        audio=audio_source,
                        title=title[:64],
                        performer=zemari[:64] if zemari else None,
                        caption=f"{header}\n🎧 Audio",
                        reply_markup=nav_markup,
                    )
                    sent_audio = True
                except Exception as exc:
                    logger.warning("Direct audio send failed: %s", exc)

        if not sent_video and not sent_audio:
            if video_source:
                await message.reply_text(f"{header}\n\n▶️ Link: {video_source}", reply_markup=nav_markup)
            else:
                await message.reply_text(f"{header}\n\nℹ️ ለዚህ መዝሙር ፋይል ወይም ሊንክ አልተገኘም።", reply_markup=nav_markup)
    finally:
        if wait_msg:
            try:
                await wait_msg.delete()
            except Exception:
                pass
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ==========================================
# 6. HANDLERS
# ==========================================
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user and user.id:
        KNOWN_USER_IDS.add(user.id)

    if not await is_user_in_channel(context.bot, user.id):
        await update.message.reply_text(
            "ቦቱን ለመጠቀም መጀመሪያ የTelegram ቻናላችንን ይቀላቀሉ፤ "
            "ከዚያ «ተቀላቅያለሁ — አረጋግጥ» የሚለውን ይጫኑ።",
            reply_markup=join_channel_keyboard(),
        )
        return

    await send_welcome_guide(update.message, context)


async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user and user.id:
        KNOWN_USER_IDS.add(user.id)

    if not _is_owner_user(update):
        await update.message.reply_text("ይህ ትዕዛዝ ለቦቱ ባለቤት (@biruk4681) ብቻ ነው።")
        return
    msg = " ".join(context.args or []).strip()
    await broadcast_greeting_message(update.message, context, msg)


async def stars_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user and user.id:
        KNOWN_USER_IDS.add(user.id)
    await send_stars_invoice(update.effective_chat.id, context.bot, 25)


async def precheckout_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.pre_checkout_query.answer(ok=True)


async def successful_payment_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    payment = update.message.successful_payment
    stars = payment.total_amount if payment else 0
    await update.message.reply_text(
        f"🙏 በጣም እናመሰግናለን! {stars} Telegram Stars በበጎ ዓላማ ድጋፍ ተቀብለናል። እግዚአብሔር ይባርክዎ!",
        reply_markup=main_bottom_keyboard(),
    )


async def on_callback_query(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    if query.from_user and query.from_user.id:
        KNOWN_USER_IDS.add(query.from_user.id)

    if data == "check_channel_join":
        if await is_user_in_channel(context.bot, query.from_user.id):
            try:
                await query.message.delete()
            except Exception:
                pass
            await send_welcome_guide(query.message, context)
        else:
            await query.message.reply_text(
                "⚠️ ገና ቻናሉን የተቀላቀሉ አልመሰለም። መጀመሪያ Join ይበሉና እንደገና ይጫኑ።",
                reply_markup=join_channel_keyboard(),
            )
        return

    if data.startswith("send_stars:"):
        try:
            amount = int(data.split(":", 1)[1])
            if amount > 0:
                await send_stars_invoice(query.message.chat_id, context.bot, amount)
        except ValueError:
            pass
        return

    if data.startswith("next_mezmur:"):
        parts = data.split(":")
        if len(parts) != 3:
            return
        session_id = parts[1]
        try:
            next_idx = int(parts[2])
        except ValueError:
            return

        results = SEARCH_CACHE.get(session_id)
        if not results:
            await query.message.reply_text(
                "ℹ️ የፍለጋው ውጤት ጊዜው አልፏል። እባክዎ የዘማሪውን ወይም የመዝሙሩን ስም እንደገና ይጻፉ።",
                reply_markup=main_bottom_keyboard(),
            )
            return

        if next_idx < 0 or next_idx >= len(results):
            await query.message.reply_text(
                "✅ ሌላ ተጨማሪ መዝሙር የለም። አዲስ ስም ወይም ቃል ጽፈው መፈለግ ይችላሉ።",
                reply_markup=main_bottom_keyboard(),
            )
            return

        try:
            await query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        await send_full_mezmur(
            query.message,
            results[next_idx],
            context,
            session_id=session_id,
            current_index=next_idx,
            total_count=len(results),
        )


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user and user.id:
        KNOWN_USER_IDS.add(user.id)

    if not await is_user_in_channel(context.bot, user.id):
        await update.message.reply_text(
            "መጀመሪያ የTelegram ቻናላችንን ይቀላቀሉ።",
            reply_markup=join_channel_keyboard(),
        )
        return

    text = (update.message.text or "").strip()

    if text == BTN_AI:
        await enter_ai_mode(update.message, context)
        return

    if text == BTN_EXIT_AI:
        context.user_data["ai_mode"] = False
        await update.message.reply_text(
            "🎵 ወደ መዝሙር ፍለጋ ተመልሰዋል። የመዝሙር ስም ወይም የዘማሪ ስም ይጻፉ።",
            reply_markup=main_bottom_keyboard(),
        )
        return

    if text == BTN_SUPPORT:
        await send_support_message(update.message, context)
        return

    if text == BTN_FEEDBACK:
        await send_feedback_message(update.message, context)
        return

    if context.user_data.get("ai_mode"):
        wait_msg = None
        try:
            wait_msg = await update.message.reply_text("⏳ እባክዎን ትንሽ ይጠብቁ፣ AI እየመለሰ ነው...")
        except Exception:
            pass

        reply = await asyncio.to_thread(answer_orthodox_ai_question, text)
        if wait_msg:
            try:
                await wait_msg.delete()
            except Exception:
                pass

        await update.message.reply_text(
            reply,
            reply_markup=ai_mode_keyboard(),
        )
        return

    any_url = _extract_any_url(text)
    if any_url:
        wait_msg = None
        try:
            wait_msg = await update.message.reply_text("⏳ ከሊንኩ የሚመሳሰሉ መዝሙሮችን እየፈለግሁ ነው...")
        except Exception:
            pass

        matched_list = await asyncio.to_thread(inspect_social_link_to_mezmurs, any_url)
        if wait_msg:
            try:
                await wait_msg.delete()
            except Exception:
                pass

        if matched_list:
            session_id = create_search_session(matched_list)
            await send_full_mezmur(
                update.message,
                matched_list[0],
                context,
                session_id=session_id,
                current_index=0,
                total_count=len(matched_list),
            )
        else:
            await update.message.reply_text(
                "ከዚህ ሊንክ ጋር የሚመሳሰል መዝሙር ማግኘት አልተቻለም። እባክዎ የመዝሙሩን ስም በጽሑፍ ይላኩ።",
                reply_markup=main_bottom_keyboard(),
            )
        return

    wait_msg = None
    try:
        wait_msg = await update.message.reply_text("⏳ እባክዎን ትንሽ ይጠብቁ፣ እየፈለግሁ ነው...")
    except Exception:
        pass

    matched_list = await asyncio.to_thread(fetch_matching_mezmurs, text)
    if wait_msg:
        try:
            await wait_msg.delete()
        except Exception:
            pass

    if matched_list:
        session_id = create_search_session(matched_list)
        await send_full_mezmur(
            update.message,
            matched_list[0],
            context,
            session_id=session_id,
            current_index=0,
            total_count=len(matched_list),
        )
        return

    await update.message.reply_text(
        "ይቅርታ፤ ለዚህ ፍለጋ የሚመሳሰል መዝሙር አልተገኘም። የመዝሙር ወይም የዘማሪ ስም ይጻፉ ወይም ለእምነት ጥያቄ 🤖 AI ይንኩ።",
        reply_markup=main_bottom_keyboard(),
    )


async def handle_media_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user and user.id:
        KNOWN_USER_IDS.add(user.id)

    if not await is_user_in_channel(context.bot, user.id):
        await update.message.reply_text(
            "መጀመሪያ የTelegram ቻናላችንን ይቀላቀሉ።",
            reply_markup=join_channel_keyboard(),
        )
        return

    wait_msg = None
    try:
        wait_msg = await update.message.reply_text("⏳ እባክዎን ትንሽ ይጠብቁ፣ የሚመሳሰለውን መዝሙር እየፈለግሁ ነው...")
    except Exception:
        pass

    msg = update.message
    hint = (msg.caption or "").strip()

    if not hint and msg.audio and msg.audio.title:
        hint = msg.audio.title.strip()

    if not hint and msg.video and msg.video.file_name:
        cleaned_name = os.path.splitext(msg.video.file_name)[0].replace("_", " ").replace("-", " ").strip()
        if cleaned_name and not cleaned_name.lower().startswith(("video", "tiktok", "ig", "snap", "download", "file")):
            hint = cleaned_name

    if not hint and (msg.voice or msg.audio or msg.video or msg.video_note):
        tg_file_obj = msg.voice or msg.audio or msg.video or msg.video_note
        file_name = (
            getattr(msg.audio, "file_name", None)
            or getattr(msg.video, "file_name", None)
            or ("video.mp4" if (msg.video or msg.video_note) else "voice.ogg")
        )
        try:
            tg_file = await context.bot.get_file(tg_file_obj.file_id)
            buf = io.BytesIO()
            await tg_file.download_to_memory(out=buf)
            hint = await asyncio.to_thread(transcribe_audio_bytes, buf.getvalue(), file_name)
            hint = (hint or "").strip()
        except Exception as exc:
            logger.warning("Media download/transcription failed: %s", exc)
            hint = ""

    matched_list = await asyncio.to_thread(fetch_matching_mezmurs, hint) if hint else []

    if wait_msg:
        try:
            await wait_msg.delete()
        except Exception:
            pass

    if matched_list:
        session_id = create_search_session(matched_list)
        await send_full_mezmur(
            update.message,
            matched_list[0],
            context,
            session_id=session_id,
            current_index=0,
            total_count=len(matched_list),
        )
    else:
        await update.message.reply_text(
            "የላኩትን ቪዲዮ ወይም ድምጽ የሚመስል መዝሙር ማግኘት አልተቻለም። "
            "እባክዎ የመዝሙሩን ስም ወይም የዘማሪውን ስም በጽሑፍ ይላኩ።",
            reply_markup=main_bottom_keyboard(),
        )


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error("Unhandled bot exception: %s", context.error)


def main():
    if not BOT_TOKEN or BOT_TOKEN == "YOUR_BOT_TOKEN_HERE":
        raise RuntimeError("እባክዎ BOT_TOKEN ያዋቅሩ።")

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .connect_timeout(30.0)
        .read_timeout(60.0)
        .write_timeout(60.0)
        .build()
    )
    app.add_error_handler(error_handler)
    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("broadcast", broadcast_command))
    app.add_handler(CommandHandler("stars", stars_command))
    app.add_handler(PreCheckoutQueryHandler(precheckout_callback))
    app.add_handler(MessageHandler(filters.SUCCESSFUL_PAYMENT, successful_payment_callback))
    app.add_handler(CallbackQueryHandler(on_callback_query))
    app.add_handler(
        MessageHandler(
            filters.VIDEO | filters.VIDEO_NOTE | filters.VOICE | filters.AUDIO,
            handle_media_message,
        )
    )
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))

    logger.info("Starting Orthodox Tewahedo Telegram Bot...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()

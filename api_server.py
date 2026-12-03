"""
NEXUS — API Server
LINE/Meta Bot สำหรับร้านค้า + BotKit (หน้าขาย/เดโม) + Job Hunter ดักงานฟรีแลนซ์

⚠️ 22 ก.ค. 2026 — ถอดฟีเจอร์ Forex/สัญญาณเทรดออกทั้งหมด (ความเสี่ยง ก.ล.ต.:
   ให้คำแนะนำการลงทุนต่อสาธารณะโดยไม่มีใบอนุญาต) ห้ามเพิ่มกลับเข้ามาอีก
"""
import os, re, json, requests, traceback, hmac, hashlib, base64
from datetime import datetime
from flask import Flask, jsonify, request, session, redirect
from flask_cors import CORS
import anthropic
import secrets as _secrets

import fastwork_hunter
import rss_hunter
import dialysis_api
import seo_tracker
import ai_guard
import meta_bot
import promptpay
import blog
import learn

app  = Flask(__name__)
CORS(app)

# ====== ENV CONFIG ======
ANTHROPIC_API_KEY   = os.environ.get("ANTHROPIC_API_KEY", "")
LINE_TOKEN          = os.environ.get("LINE_TOKEN", "")
LINE_USER_ID        = os.environ.get("LINE_USER_ID", "")
LINE_CHANNEL_SECRET = os.environ.get("LINE_CHANNEL_SECRET", "")

# ---- ช่องแจ้งเตือนสำรองของเราเอง (เพิ่ม 30 ส.ค. 2026) ----
# LINE OA ฟรีส่ง push ได้ 300 ข้อความ/เดือนต่อ 1 OA · วันที่โควตาของ SiriAriyaMate เต็ม
# Job Hunter แจ้งงานไม่ออกเลยสักงาน และ "ตั้ง token ไว้" ก็ยังเขียวอยู่ดี หาสาเหตุไม่เจอ
# แต่ละ OA มีโควตาแยกกันคนละถัง → มีสำรอง = เพดานรวมเพิ่มเป็นเท่าตัว
# ℹ️ userId ผูกกับ "คน × provider" — OA หลายตัวใต้ provider เดียวกันใช้ userId ตัวเดิมได้ (วัดแล้ว 30 ส.ค. 2026)
#    ต้องใช้คนละตัวก็ต่อเมื่ออยู่คนละ provider
#    ⚠️ ที่พลาดกันจริงคือหยิบ "Bot basic ID" (@xxxx, 9 ตัว, แท็บ Messaging API) มาใส่แทน
#       "Your user ID" (U+32 ตัว = 33 ตัว, แท็บ Basic settings ล่างสุด) — เช็คจำนวนตัวอักษรก่อนเสมอ
LINE_TOKEN_2        = os.environ.get("LINE_TOKEN_2", "")
LINE_USER_ID_2      = os.environ.get("LINE_USER_ID_2", "")

# เรียงตามลำดับที่จะลอง — ช่องแรกคือช่องหลัก เติมช่องที่ 3 ได้โดยต่อท้ายลิสต์
def _alert_channels() -> list:
    """คืน [(ชื่อ, token, user_id)] เฉพาะช่องที่ตั้งค่าครบ"""
    raw = [("หลัก", LINE_TOKEN, LINE_USER_ID),
           ("สำรอง", LINE_TOKEN_2, LINE_USER_ID_2)]
    return [c for c in raw if c[1] and c[2]]
# ---- ที่อยู่สาธารณะของเซิร์ฟเวอร์นี้ ----
# เดิมเขียน URL ตายตัวไว้ 8 จุดกระจายทั้งไฟล์ พอจะเปลี่ยนโดเมนทีต้องไล่แก้ทีละที่
# และมีจุดที่ลืมง่ายมาก (เช็ก Referer ของ seo_tracker) รวบมาไว้ตัวเดียวตรงนี้
# ค่าเริ่มต้น = URL เดิมเป๊ะ ถ้าไม่ตั้ง env อะไรเลย พฤติกรรมเหมือนเดิมทุกอย่าง
# เปลี่ยนโดเมนเมื่อไหร่: ตั้ง PUBLIC_BASE_URL บน Render อย่างเดียว ไม่ต้องแตะโค้ด
BASE_URL  = os.environ.get("PUBLIC_BASE_URL", "https://forex-ai-demo.onrender.com").rstrip("/")
BASE_HOST = BASE_URL.split("://", 1)[-1]     # ใช้ตอนพิมพ์ให้คนอ่าน ไม่ต้องมี https://
# ---- Google tag (Google Ads / GA4) — 15 ก.ย. 2026 สนามฝึก Google Ads ของ thailinebot.com ----
# GTAG_IDS = "AW-xxxxxxxxx" หรือ "AW-xxxxxxxxx,G-xxxxxxxxxx" (คั่นด้วยจุลภาค) · ว่าง = ไม่แทรกอะไรเลย
# GOOGLE_ADS_CONV_ORDER = "AW-xxxxxxxxx/LABEL" ของ conversion action "BotKit Order" — ยิงตอนฟอร์มสั่งซื้อสำเร็จ
# ทั้งคู่ตั้งบน Render เท่านั้น ห้าม hardcode (local/เทสต์จะไม่มี tag = พฤติกรรมเดิม)
GTAG_IDS = [x.strip() for x in os.environ.get("GTAG_IDS", "").split(",") if x.strip()]
GOOGLE_ADS_CONV_ORDER = os.environ.get("GOOGLE_ADS_CONV_ORDER", "").strip()
# ---- หน้าแรกเป็นอะไร (24 ต.ค. 2026 — เปลี่ยนเว็บไปทางบทความ + AdSense) ----
# "blog" (ดีฟอลต์) = หน้าแรกเป็นหน้ารวมบทความ · หน้าขาย BotKit ย้ายไปอยู่ /botkit
# "botkit"         = ย้อนกลับเป็นแบบเดิมทันที (หน้าแรก = หน้าขาย, /botkit 301 มา /) ไม่ต้องแก้โค้ด
HOME_MODE = os.environ.get("HOME_MODE", "blog").strip().lower()


def _gtag_snippet() -> str:
    """สคริปต์ gtag.js สำหรับแทรกใน <head> ทุกหน้าที่เป็น landing/conversion ของแอด
    - ไม่มี GTAG_IDS → คืนสตริงว่าง (หน้าเว็บเหมือนเดิมทุกไบต์)
    - ส่ง config ให้ทุก ID (Ads + GA4 ใช้สคริปต์เดียว) และฝาก label conversion ไว้ที่ window.__adsConvOrder
      ให้ submitOrder() ใน botkit.html ยิง gtag('event','conversion') เอง
    - คลิกลิงก์ที่ชี้ fastwork.co → event 'fastwork_click' (micro-conversion ไว้ import จาก GA4 ทีหลัง)"""
    if not GTAG_IDS:
        return ""
    configs = "".join(f"gtag('config','{i}');" for i in GTAG_IDS)
    return (
        f'<script async src="https://www.googletagmanager.com/gtag/js?id={GTAG_IDS[0]}"></script>\n'
        "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
        f"gtag('js',new Date());{configs}"
        f"window.__adsConvOrder={json.dumps(GOOGLE_ADS_CONV_ORDER)};"
        "document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('a[href*=\"fastwork.co\"]');"
        "if(a){gtag('event','fastwork_click',{link_url:a.href});}});</script>\n"
    )
# ---- รับเงินด้วย PromptPay ----
# เบอร์มือถือหรือเลขบัตรประชาชนที่ผูกพร้อมเพย์ไว้ — ตั้งบน Render เป็น env ห้าม hardcode
# ไม่ตั้ง = ระบบจ่ายเงินปิดเงียบ ๆ (ฟอร์มสั่งซื้อยังทำงานเหมือนเดิมทุกอย่าง)
PROMPTPAY_ID = os.environ.get("PROMPTPAY_ID", "").strip()


def _is_own_referer(referer: str | None) -> bool:
    """คนที่กดมาจากหน้าอื่นของเว็บเราเอง (ไม่ใช่มาจาก Google/FB ข้างนอก)

    ใช้ตัดสินว่าจะเขียนคุกกี้ 'มาจากไหน' ของ seo_tracker ไหม — ถ้ามาจากหน้าเราเอง
    ไม่ต้องเขียนทับ ไม่งั้นแหล่งที่มาจริงตอนเข้าครั้งแรกจะหายไป

    เทียบกับ host ที่กำลังให้บริการอยู่จริง (request.host) ไม่ใช่ชื่อโดเมนตายตัว
    เพราะ Render ให้ผูกได้หลายโดเมนพร้อมกัน — ทั้ง *.onrender.com เดิมและโดเมนใหม่
    ชี้มาที่ service เดียวกันได้ ถ้าเช็กแค่ชื่อเดียวจะนับ traffic ข้ามโดเมนของตัวเอง
    เป็น traffic จากข้างนอก
    """
    if not referer:
        return False
    host = referer.split("://", 1)[-1].split("/", 1)[0].lower()
    return host in {request.host.lower(), BASE_HOST.lower()}
# ---- session secret (สำหรับ TikTok OAuth state/PKCE) — ตั้ง FLASK_SECRET_KEY บน Render ถ้ามี ไม่งั้น derive จาก ANTHROPIC_API_KEY ชั่วคราว ----
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or hashlib.sha256((ANTHROPIC_API_KEY or "forex-ai-demo-fallback").encode()).hexdigest()
# ---- TikTok Content Posting API (แอป Claude ใน TikTok Developer Portal) ----
TIKTOK_CLIENT_KEY    = os.environ.get("TIKTOK_CLIENT_KEY", "")
TIKTOK_CLIENT_SECRET = os.environ.get("TIKTOK_CLIENT_SECRET", "")
# ---- Meta (Facebook Messenger + Instagram) ----
META_VERIFY_TOKEN   = os.environ.get("META_VERIFY_TOKEN", "")
META_PAGE_TOKEN     = os.environ.get("META_PAGE_TOKEN", "")
META_APP_SECRET     = os.environ.get("META_APP_SECRET", "")
META_SLUG           = os.environ.get("META_SLUG", "lullabell")
META_PAGE_ID        = os.environ.get("META_PAGE_ID", "783393614867196")  # เพจ Lullabell
N8N_POST_SECRET     = os.environ.get("N8N_POST_SECRET", "")  # กัน endpoint โพสต์ FB ถูกยิงมั่ว
# ---- Lullabell แยกดีพลอย (21 ก.ค. 2026) — forward event ของเพจนี้ไปยัง service เดี่ยวแทนที่จะ
# handle เองที่นี่ (ปลอดภัยขึ้น: secret/deploy lifecycle ของลูกค้าจริงไม่ผูกกับฟีเจอร์ทดลองอื่น)
# Callback URL ที่ตั้งไว้กับ Meta ยังเป็นของ service นี้เหมือนเดิม (Messenger รองรับแค่ 1 URL ต่อ 1 App)
# hybrid: ตั้ง LULLABELL_FORWARD_URL = แบบ A (แยก service); เว้นว่าง = แบบ B (ตอบในนี้ผ่าน multi-tenant) ----
LULLABELL_PAGE_ID    = os.environ.get("LULLABELL_PAGE_ID", "783393614867196")  # เพจ Lullabell (ค่าเดียวกับ META_PAGE_ID เดิม)
LULLABELL_FORWARD_URL = os.environ.get("LULLABELL_FORWARD_URL", "")  # เช่น https://lullabell-bot.onrender.com/webhook/meta
# ---- คิลสวิตช์ Hunter/RSS (21 ก.ค. 2026, แก้ 22 ก.ค.) ----
# เดิมคุม autotrade ด้วย แต่ autotrade ถูกลบทั้งฟีเจอร์แล้ว เหลือคุมแค่ Hunter
# 🔴 บทเรียน 22 ก.ค. 2026: เดิมตอนปิดอยู่ route คืน **200** → cron-job.org เห็นว่าสำเร็จ
#    ไม่เตือนอะไรเลย ผลคือ Hunter หยุดหาลูกค้าไป 22+ ชม. โดยไม่มีใครรู้
#    (แพทเทิร์นเดียวกับเคส API key expire 18 ก.ค. — ของพังต้องส่งเสียง)
#    ตอนนี้คืน 503 แทน เพื่อให้ cron เห็นว่าล้มเหลวและส่งเมลเตือน
HUNTERS_ENABLED = os.environ.get("HUNTERS_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")
_HUNTERS_OFF_MSG = {"success": False, "disabled": True,
                    "error": "Hunter ปิดอยู่ — ตั้ง HUNTERS_ENABLED=1 บน Render เพื่อเปิดคืน"}
_HUNTERS_OFF_CODE = 503   # ห้ามเปลี่ยนกลับเป็น 200 (ดูเหตุผลด้านบน)
# ---- LINE OA ของ "ร้านลูกค้า" (เช่น @lullabell) — คนละตัวกับ LINE_TOKEN/LINE_CHANNEL_SECRET ด้านบนซึ่งเป็นของ ForexAI Pro เอง ----
LULLABELL_LINE_CHANNEL_SECRET = os.environ.get("LULLABELL_LINE_CHANNEL_SECRET", "")
LULLABELL_LINE_CHANNEL_TOKEN  = os.environ.get("LULLABELL_LINE_CHANNEL_TOKEN", "")
# ---- LINE OA ของ "รังกาแฟ" (ร้านจำลองคุมเอง — เดโม/เคสศึกษานกน้อยเปิดรัง, 23 ก.ค. 2026) ----
RANGKAFAE_LINE_CHANNEL_SECRET = os.environ.get("RANGKAFAE_LINE_CHANNEL_SECRET", "")
RANGKAFAE_LINE_CHANNEL_TOKEN  = os.environ.get("RANGKAFAE_LINE_CHANNEL_TOKEN", "")
# ---- E-commerce admin proxy (แทน anon key ที่เคยฝังใน dashboard) ----
EC_ADMIN_PIN        = os.environ.get("EC_ADMIN_PIN", "")
# ========================

registered_users = []  # userId ที่ลงทะเบียนผ่าน /webhook — cache ในแรม + sync กับ Supabase (กันหายเวลา restart)


def _sb_ready() -> bool:
    return bool(seo_tracker.SUPABASE_URL and seo_tracker.SUPABASE_KEY)


def _sb_headers(extra: dict = None) -> dict:
    h = {"apikey": seo_tracker.SUPABASE_KEY,
         "Authorization": f"Bearer {seo_tracker.SUPABASE_KEY}",
         "Content-Type": "application/json"}
    if extra:
        h.update(extra)
    return h


def _load_registered_users() -> None:
    """โหลด registered_users จาก Supabase ตอน boot — กัน list ว่างเปล่าหลัง Render restart"""
    if not _sb_ready():
        return
    try:
        r = requests.get(f"{seo_tracker.SUPABASE_URL}/rest/v1/registered_line_users?select=user_id",
                          headers=_sb_headers(), timeout=10)
        if r.ok:
            for row in r.json():
                uid = row.get("user_id")
                if uid and uid not in registered_users:
                    registered_users.append(uid)
            print(f"[api_server] โหลด registered_users จาก Supabase: {len(registered_users)} คน", flush=True)
    except Exception as e:
        print(f"[api_server] โหลด registered_users ล้มเหลว (ใช้ list ว่างไปก่อน): {e}", flush=True)


def _save_registered_user(user_id: str) -> None:
    """เขียนลง Supabase ทันทีที่มีคนลงทะเบียนใหม่ — best-effort ไม่บล็อกการตอบ LINE"""
    if not _sb_ready():
        return
    try:
        requests.post(f"{seo_tracker.SUPABASE_URL}/rest/v1/registered_line_users",
                      headers=_sb_headers({"Prefer": "resolution=ignore-duplicates,return=minimal"}),
                      json={"user_id": user_id}, timeout=8)
    except Exception as e:
        print(f"[api_server] บันทึก registered_user ลง Supabase ล้มเหลว: {e}", flush=True)


_load_registered_users()  # เรียกตอน import module — กู้ registered_users คืนหลัง restart

# ---- Visitor tracking (in-memory, รีเซ็ตเมื่อ restart) ----
visit_stats = {
    "total":       0,      # ครั้งทั้งหมดตั้งแต่ boot
    "today":       0,      # ครั้งของวันนี้ (UTC)
    "today_date":  "",     # วันที่ของ counter today
    "unique_ips":  set(),  # IP ไม่ซ้ำตั้งแต่ boot
    "last_visit":  "",     # เวลา visit ล่าสุด
}


def _track_visit():
    from datetime import timezone
    now   = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    if visit_stats["today_date"] != today:
        visit_stats["today_date"] = today
        visit_stats["today"] = 0
    visit_stats["total"] += 1
    visit_stats["today"] += 1
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "?").split(",")[0].strip()
    visit_stats["unique_ips"].add(ip)
    visit_stats["last_visit"] = now.strftime("%H:%M UTC")
    # บันทึกว่าคนนี้มาจากไหน — ใช้พิสูจน์ว่า SEO ทำงาน + ยิง LINE ตอนคนแรกมาจาก Google
    try:
        seo_tracker.log(request, push_fn=_push_line, line_user_id=LINE_USER_ID)
    except Exception as e:
        print(f"[SEO] log fail: {e}", flush=True)


# ---------- LINE Helpers ----------

def _line_messages(text: str, buttons: dict = None) -> list:
    """ข้อความ LINE + (ถ้ามี) การ์ดปุ่มต่อท้าย — 9 ต.ค. 2026 สำหรับ Job Hunter

    buttons = {"copy": "<ข้อเสนอ>", "url": "<ลิงก์งาน>"} — ใส่อันไหนก็ได้
      copy → ปุ่ม 📋 action "clipboard" = แตะทีเดียวคัดลอกข้อเสนอ (LINE 14.0+, สูงสุด 1,000 ตัว)
      url  → ปุ่ม 🔗 เปิดหน้างาน
    ทำเป็น Flex ไม่ใช่ quick reply เพราะ quick reply โชว์แค่ข้อความล่าสุด — แจ้ง 2 งานติดกัน
    ปุ่มของงานแรกจะหายไป · ส่งใน push เดียวกับข้อความหลัก (LINE นับโควตาต่อครั้งที่ส่ง ไม่ใช่ต่อกล่อง)"""
    msgs = [{"type": "text", "text": text[:5000]}]
    if not buttons:
        return msgs
    btns = []
    copy = (buttons.get("copy") or "").strip()
    url = (buttons.get("url") or "").strip()
    if copy:
        btns.append({"type": "button", "style": "primary", "height": "sm", "color": "#06C755",
                     "action": {"type": "clipboard", "label": "📋 คัดลอกข้อเสนอ",
                                "clipboardText": copy[:1000]}})
    if url.startswith("http"):
        btns.append({"type": "button", "style": "secondary", "height": "sm",
                     "action": {"type": "uri", "label": "🔗 เปิดหน้างาน", "uri": url[:1000]}})
    if btns:
        msgs.append({"type": "flex", "altText": "ปุ่มคัดลอกข้อเสนอ / เปิดหน้างาน",
                     "contents": {"type": "bubble", "size": "kilo",
                                  "body": {"type": "box", "layout": "vertical",
                                           "spacing": "sm", "contents": btns}}})
    return msgs


def _push_line(user_id: str, text: str, buttons: dict = None) -> bool:
    """Push message ไปยัง user_id

    🔴 บทเรียน 30 ส.ค. 2026 — เดิมบรรทัดสุดท้ายคือ `return r.status_code == 200` เฉยๆ
    LINE ปฏิเสธก็ **เงียบสนิท** ไม่มี log ไม่มี error เคสจริง: Job Hunter แจ้งไม่ออก 6 งานติด
    (alerted:false ทุกตัว) แต่หาสาเหตุไม่ได้เลยเพราะไม่มีอะไรถูกบันทึกไว้
    ตอนนี้ log status + body ทุกครั้งที่ไม่ผ่าน → แยกออกทันทีว่า
    โควตาเดือนหมด (429) / token เสียหรือถูก revoke (401) / ข้อความผิดรูป (400)
    """
    if _push_via(LINE_TOKEN, user_id, text, "หลัก", buttons):
        return True

    # ช่องหลักส่งไม่ออก (ส่วนใหญ่คือโควตาเดือนเต็ม = 429) → สลับไปช่องสำรอง
    # ทำเฉพาะข้อความที่ส่งหา "ตัวเราเอง" เท่านั้น — ข้อความของบอทลูกค้าห้ามข้ามช่องเด็ดขาด
    # เพราะ userId ของลูกค้าใช้กับ OA อื่นไม่ได้ (ผูกกับช่อง) และผิดตัวผิดร้านด้วย
    if not user_id or user_id != LINE_USER_ID:
        return False
    for name, tok, uid in _alert_channels()[1:]:
        if _push_via(tok, uid, text, name, buttons):
            print(f"[LINE] ส่งผ่านช่อง{name}แทน (ช่องหลักส่งไม่ออก)", flush=True)
            return True
    print("[LINE] ส่งไม่ออกทุกช่องที่ตั้งค่าไว้", flush=True)
    return False


def _push_via(token: str, user_id: str, text: str, name: str = "", buttons: dict = None) -> bool:
    """ยิง push ผ่าน token ที่ระบุ — ตัวจริงที่คุยกับ LINE

    🔴 บทเรียน 30 ส.ค. 2026 — เดิมบรรทัดสุดท้ายคือ `return r.status_code == 200` เฉยๆ
    LINE ปฏิเสธก็ **เงียบสนิท** ไม่มี log ไม่มี error เคสจริง: Job Hunter แจ้งไม่ออก 6 งานติด
    (alerted:false ทุกตัว) แต่หาสาเหตุไม่ได้เลยเพราะไม่มีอะไรถูกบันทึกไว้
    ตอนนี้ log status + body ทุกครั้งที่ไม่ผ่าน → แยกออกทันทีว่า
    โควตาเดือนหมด (429) / token เสียหรือถูก revoke (401) / ข้อความผิดรูป (400)
    """
    if not token or not user_id:
        return False
    try:
        r = requests.post(
            "https://api.line.me/v2/bot/message/push",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type":  "application/json",
            },
            json={"to": user_id, "messages": _line_messages(text, buttons)},
            timeout=10,
        )
        if r.status_code == 400 and buttons:
            # การ์ดปุ่มผิดรูป (เช่น LINE เปลี่ยนสเปก) ห้ามทำให้แจ้งงานไม่ออก → ส่งข้อความล้วนแทน
            print(f"[LINE:{name}] การ์ดปุ่มถูกปฏิเสธ ส่งข้อความล้วนแทน: {r.text[:200]}", flush=True)
            r = requests.post(
                "https://api.line.me/v2/bot/message/push",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"to": user_id, "messages": _line_messages(text)},
                timeout=10,
            )
    except Exception as e:
        # เดิมไม่ดักไว้ → exception ทะลุขึ้นไปทำให้ทั้งรอบของ Hunter ล้ม (คืน 500)
        print(f"[LINE:{name}] push ล้ม (network): {e}", flush=True)
        return False
    if r.status_code != 200:
        print(f"[LINE:{name}] push ถูกปฏิเสธ HTTP {r.status_code}: {r.text[:300]}", flush=True)
        return False
    return True


def _reply_line(reply_token: str, text: str):
    """ตอบกลับผ่าน reply token"""
    if not reply_token or not LINE_TOKEN:
        return
    try:
        requests.post(
            "https://api.line.me/v2/bot/message/reply",
            headers={
                "Authorization": f"Bearer {LINE_TOKEN}",
                "Content-Type":  "application/json",
            },
            json={"replyToken": reply_token, "messages": [{"type": "text", "text": text}]},
            timeout=10,
        )
    except Exception as e:
        print(f"[WARN] Reply failed: {e}", flush=True)


# ---------- API Routes ----------
# หมายเหตุ 22 ก.ค. 2026: /api/prices, /api/analyze, /api/history, /api/send-line
# ถูกลบออกพร้อมฟีเจอร์ Forex ทั้งหมด (ความเสี่ยง ก.ล.ต.) — ห้ามเพิ่มกลับ

@app.route("/webhook", methods=["POST"])
def line_webhook():
    """LINE Webhook — auto-register userId เมื่อ follow หรือพิมพ์ /start"""
    body_bytes = request.get_data()
    body_str   = body_bytes.decode("utf-8")

    # ตรวจ signature (ถ้าตั้ง LINE_CHANNEL_SECRET)
    if LINE_CHANNEL_SECRET:
        sig      = request.headers.get("X-Line-Signature", "")
        digest   = hmac.new(
            LINE_CHANNEL_SECRET.encode("utf-8"), body_bytes, hashlib.sha256
        ).digest()
        expected = base64.b64encode(digest).decode()
        if sig != expected:
            return jsonify({"message": "invalid signature"}), 400

    try:
        events = json.loads(body_str).get("events", [])
    except Exception:
        return jsonify({"message": "bad json"}), 400

    for ev in events:
        user_id     = ev.get("source", {}).get("userId", "")
        etype       = ev.get("type", "")
        reply_token = ev.get("replyToken", "")
        already_reg = (user_id == LINE_USER_ID) or (user_id in registered_users)

        if etype == "follow":
            # ผู้ใช้ Add OA → register อัตโนมัติ
            if user_id and not already_reg:
                registered_users.append(user_id)
                _save_registered_user(user_id)
            _reply_line(
                reply_token,
                "👋 ยินดีต้อนรับครับ!\n\n"
                "✅ ลงทะเบียนเรียบร้อย\n\n"
                "🤖 เรารับทำ LINE Bot / บอทตอบแชท Facebook-Instagram\n"
                "ระบบจองคิว และงาน automation ให้ธุรกิจ\n\n"
                f"💡 ดูตัวอย่างผลงานจริง: {BASE_HOST}/portfolio\n"
                "สนใจแบบไหน พิมพ์บอกได้เลยครับ",
            )

        elif etype == "message":
            msg_text = ev.get("message", {}).get("text", "").strip().lower()
            if msg_text in ["/start", "start", "/register", "register", "เริ่ม", "สมัคร"]:
                if user_id and not already_reg:
                    registered_users.append(user_id)
                    _save_registered_user(user_id)
                    _reply_line(
                        reply_token,
                        "✅ ลงทะเบียนเรียบร้อย!\n\n"
                        "🤖 รับทำ LINE Bot · บอทตอบแชท FB/IG · ระบบจองคิว · automation\n\n"
                        f"💡 ผลงานจริง: {BASE_HOST}/portfolio",
                    )
                elif already_reg:
                    _reply_line(reply_token, "✅ คุณลงทะเบียนไว้แล้วครับ — สนใจงานแบบไหน พิมพ์บอกได้เลย")
            else:
                _reply_line(
                    reply_token,
                    "🤖 รับทำ LINE Bot & AI Agent สำหรับธุรกิจ\n\n"
                    f"ดูผลงาน: {BASE_HOST}/portfolio\n"
                    "พิมพ์ /start เพื่อลงทะเบียน",
                )

    return jsonify({"message": "ok"})


@app.route("/api/line-users", methods=["GET"])
def get_line_users():
    """จำนวน LINE users ที่ลงทะเบียนไว้"""
    env_count = 1 if (LINE_USER_ID and LINE_USER_ID not in registered_users) else 0
    total     = len(registered_users) + env_count
    return jsonify({
        "success":       True,
        "registered":    len(registered_users),
        "total_targets": total,
    })


@app.route("/api/health")
def health():
    return jsonify({
        "status":              "ok",
        "anthropic_key":       bool(ANTHROPIC_API_KEY),
        "line_token":          bool(LINE_TOKEN),
        "line_user_id":        bool(LINE_USER_ID),
        "line_channel_secret": bool(LINE_CHANNEL_SECRET),
        "lullabell_line_ready": bool(LULLABELL_LINE_CHANNEL_SECRET and LULLABELL_LINE_CHANNEL_TOKEN),
        "registered_users":    len(registered_users),
        "hunter_log_count":    len(fastwork_hunter.get_hunter_log()),
    })


# ---------- FastWork Job Hunter ----------

@app.route("/api/hunter/check", methods=["GET", "POST"])
def hunter_check():
    """ดักจับงาน FastWork ที่ตรงสกิล → AI วิเคราะห์ + ร่างข้อเสนอ → LINE
    เรียกจาก cron ภายนอก (cron-job.org) ทุก 30 นาที

    22 ก.ค. 2026: Hunter ใช้ tier="free" (Gemini→Groq) แล้ว จึง **ไม่บังคับ ANTHROPIC_API_KEY**
    อีกต่อไป — เดิมบังคับไว้ ทำให้เปิด Hunter ไม่ได้เลยตอนเครดิต Claude หมด"""
    if not HUNTERS_ENABLED:
        return jsonify(_HUNTERS_OFF_MSG), _HUNTERS_OFF_CODE   # 503 ให้ cron เห็นว่าล้ม (22 ก.ค. 2026)
    if not LINE_TOKEN or not LINE_USER_ID:
        return jsonify({"success": False, "error": "missing LINE env keys"}), 500
    try:
        # 9 ต.ค. 2026: มี ANTHROPIC_API_KEY = Hunter ใช้ Claude Haiku 5.5 (fastwork_hunter.HUNTER_MODEL)
        # ไม่มี key = กลับไปใช้ tier="free" (Gemini→Groq) แบบเดิมอัตโนมัติ
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY) if ANTHROPIC_API_KEY else None
        result = fastwork_hunter.run_hunter(client, _push_line, LINE_USER_ID)
        _save_hunter_status(result)   # เก็บสถานะล่าสุดลง Supabase (โชว์บน Monitor)

        # 9 ต.ค. 2026: สแกน RSS (Reddit / ฟอรัม n8n — งาน USD) ในรอบเดียวกันเลย
        # เดิม /api/hunter/rss ไม่มี cron ตัวไหนยิง = RSS Hunter ไม่เคยวิ่งจริง
        # ห่อ try แยก — RSS ล้มต้องไม่ทำให้ผล FastWork ที่สแกนเสร็จแล้วกลายเป็น 500
        try:
            rss = rss_hunter.run(client, _push_line, LINE_USER_ID)
        except Exception as e:
            traceback.print_exc()
            rss = {"success": False, "error": str(e)[:200]}
        return jsonify({"success": True, **result, "rss": rss})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


def _save_hunter_status(result: dict) -> None:
    """บันทึกสรุปการสแกนล่าสุดลง Supabase (persist ข้าม redeploy)"""
    if not (seo_tracker.SUPABASE_URL and seo_tracker.SUPABASE_KEY):
        return
    from datetime import timezone
    try:
        requests.patch(
            f"{seo_tracker.SUPABASE_URL}/rest/v1/hunter_status?id=eq.1",
            headers={"apikey": seo_tracker.SUPABASE_KEY,
                     "Authorization": f"Bearer {seo_tracker.SUPABASE_KEY}",
                     "Content-Type": "application/json", "Prefer": "return=minimal"},
            json={"last_check": datetime.now(timezone.utc).isoformat(),
                  "checked":      result.get("checked", 0),
                  "new_matching": result.get("new_matching", 0),
                  "triaged_out":  result.get("triaged_out", 0),
                  "analyzed":     result.get("analyzed", 0),
                  "alerts_sent":  result.get("alerts_sent", 0)},
            timeout=10)
    except Exception:
        pass  # เก็บสถานะพลาดไม่ควรทำให้ Hunter ล้ม


def _hunter_status_data() -> dict:
    """สถานะ Hunter ล่าสุด (อ่านจาก Supabase) — คืน dict ธรรมดา

    22 ก.ค. 2026 เพิ่ม enabled + stale_minutes เพื่อให้ Monitor แยกออกว่า
    "ปิดสวิตช์อยู่" ต่างจาก "เปิดอยู่แต่ไม่ได้สแกนมานาน" — เดิมทั้งสองกรณีหน้าตาเหมือนกันหมด
    ทำให้ Hunter หยุดไป 22 ชม. โดยไม่มีใครสังเกต

    25 ส.ค. 2026 แยกออกมาจาก view เพื่อให้ /morning-brief เรียกใช้ได้ด้วย (ไม่ก๊อปโค้ดซ้ำ)"""
    from datetime import timezone
    try:
        r = requests.get(
            f"{seo_tracker.SUPABASE_URL}/rest/v1/hunter_status?id=eq.1&select=*",
            headers={"apikey": seo_tracker.SUPABASE_KEY,
                     "Authorization": f"Bearer {seo_tracker.SUPABASE_KEY}"},
            timeout=10)
        rows = r.json() if r.ok else []
        st = rows[0] if rows else {}
    except Exception:
        st = {}

    stale = None
    last = st.get("last_check")
    if last:
        try:
            t = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            stale = int((datetime.now(timezone.utc) - t).total_seconds() // 60)
        except Exception:
            pass

    return {"success": True, **st,
            "enabled": HUNTERS_ENABLED,
            "stale_minutes": stale}


@app.route("/api/hunter/status", methods=["GET"])
def hunter_status():
    """สถานะ Hunter ล่าสุด (สำหรับการ์ดบน Monitor)"""
    return jsonify(_hunter_status_data())


@app.route("/api/hunter/log", methods=["GET"])
def hunter_log():
    """ประวัติงานที่ตรวจล่าสุด (FastWork + RSS รวมกัน)"""
    log = fastwork_hunter.get_hunter_log() + rss_hunter.get_log()
    log.sort(key=lambda e: e.get("time", ""), reverse=True)
    return jsonify({"success": True, "log": log[:20]})


@app.route("/api/hunter/rss", methods=["GET", "POST"])
def hunter_rss():
    """ดักงานจากทั้งเน็ตผ่าน Google Alerts RSS (cron ยิงทุก 30 นาที)"""
    if not HUNTERS_ENABLED:
        return jsonify(_HUNTERS_OFF_MSG), _HUNTERS_OFF_CODE   # 503 ให้ cron เห็นว่าล้ม (22 ก.ค. 2026)
    if not rss_hunter.is_configured():
        return jsonify({"success": False, "error": "ยังไม่ได้ตั้ง RSS_FEEDS"}), 503
    if not LINE_TOKEN or not LINE_USER_ID:
        return jsonify({"success": False, "error": "missing LINE env keys"}), 500
    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY) if ANTHROPIC_API_KEY else None
        return jsonify(rss_hunter.run(client, _push_line, LINE_USER_ID))
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/stats", methods=["GET"])
def get_stats():
    """สถิติรวมสำหรับ Desktop Widget"""
    return jsonify({
        "success":          True,
        "visits_total":     visit_stats["total"],
        "visits_today":     visit_stats["today"],
        "unique_visitors":  len(visit_stats["unique_ips"]),
        "last_visit":       visit_stats["last_visit"],
        "line_users":       len(registered_users) + (1 if LINE_USER_ID else 0),
        "hunter_checked":   len(fastwork_hunter.get_hunter_log()),
        "hunter_alerts":    sum(1 for e in fastwork_hunter.get_hunter_log() if e.get("alerted")),
    })


@app.route("/api/roadmap", methods=["GET"])
def get_roadmap():
    """แผนงานระยะสั้น-กลาง-ยาว (โชว์ใน NEXUS Monitor)"""
    try:
        p = os.path.join(os.path.dirname(__file__), "roadmap.json")
        with open(p, "r", encoding="utf-8") as f:
            return jsonify({"success": True, **json.load(f)})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 404


@app.route("/api/status", methods=["GET"])
def get_status_card():
    """การ์ดสถานะงาน (Garuda สร้าง data → SiriAriyaMate render)"""
    try:
        p = os.path.join(os.path.dirname(__file__), "status_card_data.json")
        with open(p, "r", encoding="utf-8") as f:
            return jsonify({"success": True, **json.load(f)})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 404


@app.route("/hunter")
def hunter_tracker():
    """Reverse Hunter — ตัวช่วยหาร้าน + จดร้านที่ทัก + สคริปต์ (เครื่องมือภายใน)"""
    p = os.path.join(os.path.dirname(__file__), "hunter_tracker.html")
    with open(p, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/monitor")
def monitor():
    """NEXUS Monitor — Dashboard สำหรับแท็บเล็ต/มือถือ (PWA)"""
    html_path = os.path.join(os.path.dirname(__file__), "monitor.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/chat-demo")
def chat_demo():
    """ลิงก์เดิมที่ส่งลูกค้าไปแล้ว — ชี้ต่อไปที่ตัวแอปจริงซึ่งย้ายไป /chatapp/
    (ต้องมี trailing slash เพื่อให้ manifest/service worker/ไอคอนหาไฟล์แบบ relative เจอ)"""
    from flask import redirect
    return redirect("/chatapp/", code=302)


@app.route("/.well-known/assetlinks.json")
def assetlinks():
    """Digital Asset Links — ไฟล์ที่ทำให้แอป APK (TWA) เปิดแบบเต็มจอไม่มีแถบ URL ของเบราว์เซอร์
    ถ้าไม่มีไฟล์นี้หรือ fingerprint ไม่ตรง แอปจะโชว์แถบ URL คาไว้ หรือแย่กว่านั้นคือเปิดแล้วปิดตัวเอง
    วิธีใช้: เอาไฟล์ assetlinks.json ที่ได้จาก zip ของ PWABuilder มาวางที่ chatapp/assetlinks.json"""
    # โดเมนเดียวมีไฟล์นี้ได้ไฟล์เดียว → รวมทุกแอปที่มี APK (chatapp + tarot) เป็น array เดียว
    import json as _json
    entries = []
    for sub in ("chatapp", "tarot"):
        p = os.path.join(os.path.dirname(__file__), sub, "assetlinks.json")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                data = _json.load(f)
            entries.extend(data if isinstance(data, list) else [data])
    if not entries:
        return ('{"error":"ยังไม่ได้วางไฟล์ assetlinks.json จาก PWABuilder"}', 404,
                {"Content-Type": "application/json; charset=utf-8"})
    return _json.dumps(entries, ensure_ascii=False, indent=1), 200, {"Content-Type": "application/json; charset=utf-8"}


@app.route("/chatapp/", defaults={"sub": "index.html"})
@app.route("/chatapp/<path:sub>")
def chatapp(sub):
    """Chat Mockup Maker (PWA) — ติดตั้งเป็นแอปได้ทั้ง Android และ iPhone
    noindex: เป็นงานส่งลูกค้าเฉพาะราย ไม่ใช่หน้าขายสาธารณะ"""
    from flask import send_from_directory
    d = os.path.join(os.path.dirname(__file__), "chatapp")
    resp = send_from_directory(d, sub)
    if sub.endswith(".apk"):
        # ถ้าไม่ตั้ง mimetype นี้ Android บางรุ่นจะเปิดไฟล์เป็นข้อความแทนที่จะติดตั้ง
        resp.headers["Content-Type"] = "application/vnd.android.package-archive"
        resp.headers["Content-Disposition"] = 'attachment; filename="ChatMockupMaker.apk"'
    elif sub.endswith("sw.js"):
        # service worker ต้องไม่ถูกแคชนาน ไม่งั้นผู้ใช้ค้างเวอร์ชันเก่าถาวร
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Service-Worker-Allowed"] = "/chatapp/"
    elif sub.endswith("manifest.json"):
        resp.headers["Content-Type"] = "application/manifest+json; charset=utf-8"
    return resp


@app.route("/tarot")
def tarot_redirect():
    return redirect("/tarot/", code=301)


@app.route("/tarot/", defaults={"sub": "index.html"})
@app.route("/tarot/<path:sub>")
def tarot(sub):
    """Nocturne — ไพ่ทาโรต์สายมู (PWA ติดตั้งเป็นแอปได้) · ต้นฉบับอยู่ Ai Agen/nocturne-tarot/
    แก้ที่ต้นฉบับแล้วรัน tools/deploy_copy.py ก่อน push เสมอ
    ภาพไพ่ = Rider-Waite-Smith 1909 (สาธารณสมบัติ) ดู tarot/cards/credits.json"""
    from flask import send_from_directory, abort
    d = os.path.join(os.path.dirname(__file__), "tarot")
    if sub == "assetlinks.json":
        abort(404)   # เสิร์ฟผ่าน /.well-known/assetlinks.json เท่านั้น
    resp = send_from_directory(d, sub)
    if sub.endswith(".apk"):
        resp.headers["Content-Type"] = "application/vnd.android.package-archive"
        resp.headers["Content-Disposition"] = 'attachment; filename="NocturneTarot.apk"'
    elif sub.endswith("sw.js"):
        resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        resp.headers["Service-Worker-Allowed"] = "/tarot/"
    elif sub.endswith("manifest.json"):
        resp.headers["Content-Type"] = "application/manifest+json; charset=utf-8"
    elif sub.endswith(".webp") or sub.startswith("icons/"):
        resp.headers["Cache-Control"] = "public, max-age=2592000"   # ภาพไพ่ไม่เปลี่ยน แคช 30 วัน
    return resp


@app.route("/fourcrowns")
def fourcrowns_redirect():
    return redirect("/fourcrowns/", code=301)


@app.route("/fourcrowns/", defaults={"sub": "index.html"})
@app.route("/fourcrowns/<path:sub>")
def fourcrowns(sub):
    """FOUR CROWNS · ศึกสี่มงกุฎ — เกมหมากรุกไทย 4 คน ลายพู่กัน (three.js ทำงานฝั่งเบราว์เซอร์ล้วน)
    ⚠️ ไฟล์ใน fourcrowns/ เป็นผล build — ต้นฉบับอยู่ AiWork01/Four-Crowns (repo Jakkar77/four-crowns)
       แก้ที่ต้นฉบับ → `npm run build:tlb` → copy dist-tlb/ มาทับโฟลเดอร์นี้ ห้ามแก้ไฟล์ที่นี่ด้วยมือ"""
    from flask import send_from_directory
    d = os.path.join(os.path.dirname(__file__), "fourcrowns")
    resp = send_from_directory(d, sub)
    if sub.endswith(".html"):
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"      # ต้องได้ตัวใหม่ทันทีหลัง deploy
    elif sub.startswith("assets/"):
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"   # ชื่อไฟล์มี hash เปลี่ยนทุก build
    return resp


@app.route("/routewise")
def routewise_app():
    """RouteWise — แอปจัดสายวิ่งเซลล์ (ทำงานฝั่งเบราว์เซอร์ล้วน ข้อมูลลูกค้าไม่ออกจากเครื่องผู้ใช้)
    ⚠️ ไฟล์ที่เสิร์ฟตรงนี้ต้องผ่าน store-map/verify_demo.py (ด่านตรวจ 7 ข้อ) ก่อนทุกครั้ง
       เพราะข้อมูลต้นฉบับ 898 ร้านเป็นของนายจ้างเดิม ห้ามหลุดออกสาธารณะเด็ดขาด"""
    from flask import send_from_directory
    _track_visit()
    return send_from_directory(
        os.path.join(os.path.dirname(__file__), "static", "works"), "routewise.html")


@app.route("/routewise/map")
def routewise_map_demo():
    """แผนที่ผลลัพธ์ 898 จุดที่ล้างข้อมูลแล้ว — เปิดดูได้ทันทีโดยไม่ต้องอัปโหลดไฟล์เอง
    (ชื่อร้านสมมติ · ไม่มีเบอร์/ผู้ติดต่อ · พิกัดถูกเลื่อน 303–899 ม.)"""
    from flask import send_from_directory
    return send_from_directory(
        os.path.join(os.path.dirname(__file__), "static", "works"), "routewise-map-demo.html")


@app.route("/moto")
def moto_demo():
    """MotoCare — เดโมแอปธุรกิจมอเตอร์ไซค์ (เช่ารถ / จองคิวศูนย์บริการ / ติดตามสถานะซ่อม)
    ทำไว้ตอบลูกค้าที่ประกาศหาคนทำ App / Mini Program ให้ธุรกิจมอเตอร์ไซค์ (28 ส.ค. 2026)
    รองรับ 3 ภาษา ไทย/จีน/อังกฤษ เพราะโจทย์ลูกค้าระบุ 小程序 = กลุ่มผู้ใช้จีนด้วย
    ทำงานฝั่งเบราว์เซอร์ล้วน ไม่มี backend/ฐานข้อมูล — ข้อมูลในเดโมเป็นตัวอย่างทั้งหมด"""
    from flask import send_from_directory
    _track_visit()
    resp = send_from_directory(
        os.path.join(os.path.dirname(__file__), "static", "works"), "motoshop.html")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.route("/carrent")
def car_rental_demo():
    """ขับดี คาร์เร้นท์ — เดโมเว็บรถเช่า + หน้าชำระเงิน (QR พร้อมเพย์ / แนบสลิป / บัตร) (14 พ.ย. 2026)
    ทำงานฝั่งเบราว์เซอร์ล้วน ไม่มี backend — ร้านและข้อมูลสมมติ, QR ในหน้าเป็นข้อความเดโม สแกนจ่ายไม่ได้
    บทความคู่กัน: /blog/car-rental-website-payment"""
    from flask import send_from_directory
    _track_visit()
    resp = send_from_directory(
        os.path.join(os.path.dirname(__file__), "static", "works"), "car-rental.html")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.route("/digishop")
def digital_shop_demo():
    """FileKlang — เดโมเว็บขายไฟล์/โปรแกรมดิจิทัล: ล็อกอิน เติมเครดิต (QR) ซื้อด้วยเครดิต จำกัดสต็อก + หลังบ้าน (14 พ.ย. 2026)
    ทำไว้ตอบโพสต์หาคนทำเว็บขายไฟล์แบบเติมเครดิต — ทำงานฝั่งเบราว์เซอร์ล้วน ไม่มี backend, สินค้าและข้อมูลเป็นตัวอย่าง"""
    from flask import send_from_directory
    _track_visit()
    resp = send_from_directory(
        os.path.join(os.path.dirname(__file__), "static", "works"), "digishop.html")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.route("/giftshop")
def gift_shop_demo():
    """Hugbox — เดโมเว็บร้านของขวัญ: ช่อดอกไม้ + ทำของขวัญออนไลน์ (จดหมาย เพลง โฟโต้บูธ) ส่งเป็นลิงก์ (14 พ.ย. 2026)
    ทำงานฝั่งเบราว์เซอร์ล้วน ไม่มี backend — ร้าน/สินค้าสมมติ, QR เป็นข้อความเดโม สแกนจ่ายไม่ได้"""
    from flask import send_from_directory
    _track_visit()
    resp = send_from_directory(
        os.path.join(os.path.dirname(__file__), "static", "works"), "giftshop.html")
    resp.headers["Cache-Control"] = "no-cache, must-revalidate"
    return resp


@app.route("/shop")
def shop_demo_shortlink():
    """ทางลัดสำหรับใช้ในรูปโปรโมท/โพสต์: thailinebot.com/shop
    เดโมร้านศิลาดลอยู่คนละ service (Next.js) จึงเป็น redirect ไม่ใช่ proxy
    ทำไมต้องมี: ลิงก์ siladon-shop-demo.onrender.com ยาวและจำยาก
    แปะในรูปแล้วคนพิมพ์ตามไม่ไหว — ถ้าย้ายที่อยู่เดโมวันหลัง แก้บรรทัดเดียวจบ
    รูปที่แจกไปแล้วยังใช้ได้เหมือนเดิม"""
    from flask import redirect
    _track_visit()
    return redirect("https://siladon-shop-demo.onrender.com/", code=302)


@app.route("/chatmaker/", defaults={"sub": "index.html"})
@app.route("/chatmaker/<path:sub>")
def chatmaker(sub):
    """ตัวเดโมของ Chat Mockup Maker — ให้ว่าที่ลูกค้าลองเล่นก่อนซื้อ
    ต่างจาก /chatapp/ (แอปเต็มของลูกค้าที่จ่ายเงินแล้ว) ตรงที่: บันทึกภาพไม่ได้ + ภาพมีลายน้ำ
    ⚠️ ไฟล์ในโฟลเดอร์ chatdemo/ ถูก "ปั๊มออกมา" จากต้นทางด้วย chat-mockup-maker/make_demo.py
       ห้ามแก้ด้วยมือ — แก้ต้นทางแล้วรันสคริปต์ใหม่เสมอ ไม่งั้นแก้ครั้งหน้าจะทับหาย"""
    from flask import send_from_directory
    d = os.path.join(os.path.dirname(__file__), "chatdemo")
    resp = send_from_directory(d, sub)
    if sub.endswith(".html"):
        # หน้าเดโมต้องได้ตัวใหม่เสมอ (ไม่มี service worker ช่วยอัปเดตให้เหมือนตัวแอปเต็ม)
        resp.headers["Cache-Control"] = "no-cache, must-revalidate"
        # canonical ผ่าน HTTP header (ห้ามแก้ไฟล์ chatdemo/ ที่ปั๊มจากสคริปต์) — Google รองรับ
        if sub == "index.html":
            resp.headers["Link"] = f'<{BASE_URL}/chatmaker/>; rel="canonical"'
    return resp


@app.route("/pitch/chef")
def pitch_chef():
    """Demo พรีเซนต์ลูกค้า AI Executive Assistant (Chef/Restaurant) — เปิดได้ทั้ง PC/แท็บเล็ต"""
    html_path = os.path.join(os.path.dirname(__file__), "pitch_chef.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/pitch/chef/notes")
def pitch_chef_notes():
    """Cheat sheet มือถือ/แท็บเล็ต คู่กับ /pitch/chef สำหรับดูระหว่างพรีเซนต์สด"""
    html_path = os.path.join(os.path.dirname(__file__), "pitch_chef_notes.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/manifest.json")
def manifest():
    return jsonify({
        "name": "NEXUS Monitor",
        "short_name": "NEXUS",
        "start_url": "/monitor",
        "display": "standalone",
        "background_color": "#060a16",
        "theme_color": "#060a16",
        "icons": [{
            "src": "https://storage.googleapis.com/fastwork-asset/web/images/logo/fastwork/v2/default.svg",
            "sizes": "any", "type": "image/svg+xml"
        }],
    })


def _load_demo_configs() -> dict:
    p = os.path.join(os.path.dirname(__file__), "demo_configs.json")
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _render_demo(biz: str) -> str:
    """สร้างหน้า demo จาก template เดียว + config ของแต่ละธุรกิจ"""
    cfg = _load_demo_configs()[biz]
    # แปลง services list → map ที่ frontend ใช้
    cfg["services_map"] = {
        s["name"]: {"emoji": s["emoji"], "price": s["price"], "bg": s["bg"],
                    "img": s.get("img", "")}   # รูปจริงต่อบริการ (ไม่บังคับ — ไม่มี = อีโมจิเหมือนเดิม)
        for s in cfg["services"]
    }
    tpl_path = os.path.join(os.path.dirname(__file__), "demo_generic.html")
    with open(tpl_path, "r", encoding="utf-8") as f:
        html = f.read()
    return (html
            .replace("__CONFIG_JSON__", json.dumps(cfg, ensure_ascii=False))
            .replace("__BIZ_NAME__", cfg["biz_name"])
            .replace("__EMOJI__", cfg["emoji"])
            .replace("__TAGLINE__", cfg["tagline"]))


@app.route("/demo/dialysis")
def demo_dialysis():
    """Demo ระบบบันทึกฟอกไต — flow ต่างจาก demo อื่น (พยาบาลบันทึก ไม่ใช่ลูกค้าจอง)"""
    _track_visit()
    p = os.path.join(os.path.dirname(__file__), "demo_dialysis.html")
    with open(p, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


# ---------- Dialysis API (ต่อ Supabase จริง) ----------

def _pin_ok() -> bool:
    """ตรวจรหัสศูนย์จาก header — กันคนนอกเข้าถึงข้อมูลคนไข้"""
    if not dialysis_api.CENTER_PIN:
        return True  # ยังไม่ตั้งรหัส = โหมดเปิด (ต้องตั้งก่อนใช้จริง)
    return request.headers.get("X-Center-Pin", "") == dialysis_api.CENTER_PIN


def _need_pin():
    return jsonify({"success": False, "error": "unauthorized", "need_pin": True}), 401


@app.route("/api/dialysis/config", methods=["GET"])
def dialysis_config():
    """บอก frontend ว่าต่อ DB ได้ไหม + ต้องใส่รหัสไหม + ค่าคงที่ของศูนย์"""
    return jsonify({
        "success": True,
        "db_connected": dialysis_api.is_configured(),
        "pin_required": bool(dialysis_api.CENTER_PIN),
        "filters": dialysis_api.FILTERS,
        "cutoff_pct": dialysis_api.CUTOFF_PCT,
        "max_reuse": dialysis_api.MAX_REUSE,
    })


@app.route("/api/dialysis/login", methods=["POST"])
def dialysis_login():
    """ตรวจรหัสศูนย์ + ชื่อผู้บันทึก"""
    d = request.get_json(force=True) or {}
    pin = str(d.get("pin", ""))
    nurse = str(d.get("nurse", "")).strip()
    if not nurse:
        return jsonify({"success": False, "error": "กรุณาระบุชื่อผู้บันทึก"}), 400
    if dialysis_api.CENTER_PIN and pin != dialysis_api.CENTER_PIN:
        return jsonify({"success": False, "error": "รหัสไม่ถูกต้อง"}), 401
    return jsonify({"success": True, "nurse": nurse[:60]})


@app.route("/api/dialysis/patients", methods=["GET"])
def dialysis_patients():
    if not _pin_ok():
        return _need_pin()
    if not dialysis_api.is_configured():
        return jsonify({"success": False, "error": "ยังไม่ได้ตั้งค่า Supabase"}), 503
    try:
        return jsonify({"success": True, "patients": dialysis_api.list_patients()})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/dialysis/patients", methods=["POST"])
def dialysis_create_patient():
    if not _pin_ok():
        return _need_pin()
    if not dialysis_api.is_configured():
        return jsonify({"success": False, "error": "ยังไม่ได้ตั้งค่า Supabase"}), 503
    try:
        d = request.get_json(force=True) or {}
        p = dialysis_api.create_patient(
            name=d.get("name", ""), hn=d.get("hn", ""),
            schedule=d.get("schedule", ""), note=d.get("note", ""),
        )
        return jsonify({"success": True, "patient": p})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/dialysis/patients/<patient_id>", methods=["PATCH"])
def dialysis_update_patient(patient_id):
    """แก้วันฟอกไตคนไข้เดิม (ก่อนหน้านี้ตั้งได้แค่ตอนสร้างคนไข้ใหม่)"""
    if not _pin_ok():
        return _need_pin()
    if not dialysis_api.is_configured():
        return jsonify({"success": False, "error": "ยังไม่ได้ตั้งค่า Supabase"}), 503
    try:
        d = request.get_json(force=True) or {}
        p = dialysis_api.update_patient_schedule(patient_id, d.get("schedule", ""))
        return jsonify({"success": True, "patient": p})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/dialysis/visits", methods=["POST"])
def dialysis_save_visit():
    if not _pin_ok():
        return _need_pin()
    if not dialysis_api.is_configured():
        return jsonify({"success": False, "error": "ยังไม่ได้ตั้งค่า Supabase"}), 503
    try:
        saved = dialysis_api.save_visit(request.get_json(force=True) or {})
        return jsonify({"success": True, "visit": saved})
    except ValueError as e:
        return jsonify({"success": False, "error": str(e)}), 400
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/dialysis/visits", methods=["GET"])
def dialysis_recent_visits():
    if not _pin_ok():
        return _need_pin()
    if not dialysis_api.is_configured():
        return jsonify({"success": False, "error": "ยังไม่ได้ตั้งค่า Supabase"}), 503
    try:
        return jsonify({"success": True, "visits": dialysis_api.recent_visits()})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/dialysis/tomorrow", methods=["GET"])
def dialysis_tomorrow():
    """พรุ่งนี้ใครมาบ้าง"""
    if not dialysis_api.is_configured():
        return jsonify({"success": False, "error": "ยังไม่ได้ตั้งค่า Supabase"}), 503
    try:
        return jsonify({"success": True, "patients": dialysis_api.tomorrow_list()})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ---------- Shop Admin — หน้าจัดการโปรโมชั่นเอง (25 ก.ค. 2026, งานลูกค้า Lullabell ฿6,000) ----------
# PIN เก็บใน cfg["admin_pin"] เอง (ไม่ใช่ env var) ให้ scale ไปร้านอื่นได้โดยไม่ต้อง redeploy ต่อร้าน
# ต่างจาก _pin_ok() ของ dialysis ตรงที่ "ไม่ตั้ง PIN" ต้องปิดเสมอ (403) ไม่ fallback เป็นเปิดฟรี
# เพราะ endpoint นี้แก้ราคาที่ลูกค้าจริงเห็นในบอท ไม่ใช่เครื่องมือภายในแบบพยาบาล

def _shop_admin_pin_ok(cfg: dict) -> bool:
    admin_pin = cfg.get("admin_pin", "")
    if not admin_pin:
        return False
    return request.headers.get("X-Shop-Admin-Pin", "") == admin_pin


def _shop_admin_promo_categories(cfg: dict) -> list:
    """คืนเฉพาะ categories ล้วนๆ (ไม่มี admin_pin/ข้อมูลอื่นปนมา) พร้อม idx ต่อ item
    ให้ frontend อ้างอิงตำแหน่งตอน save ได้ตรงๆ ไม่ต้องพึ่งชื่อ (ชื่อซ้ำกันได้)"""
    out = []
    for cat in cfg.get("categories", []):
        groups = []
        for g_idx, grp in enumerate(cat.get("groups", [])):
            items = []
            for i_idx, it in enumerate(grp.get("items", [])):
                items.append({"idx": i_idx, "n": it.get("n", ""), "p": it.get("p", ""), "d": it.get("d", "")})
            groups.append({"group_idx": g_idx, "name": grp.get("name", ""), "hot": bool(grp.get("hot")), "items": items})
        out.append({"id": cat.get("id", ""), "name": cat.get("name", ""), "emoji": cat.get("emoji", ""), "groups": groups})
    return out


@app.route("/api/shop-admin/<slug>/config", methods=["GET"])
def shop_admin_config(slug):
    """บอก frontend ว่าร้านนี้ตั้งค่า admin ไว้หรือยัง — public ไม่ต้องใส่ PIN (เหมือน dialysis_config)"""
    try:
        cfg = meta_bot.load_cfg(slug)
    except Exception:
        return jsonify({"success": False, "error": "ไม่พบร้านนี้"}), 404
    return jsonify({
        "success": True,
        "biz_name": cfg.get("biz_name", ""),
        "configured": bool(cfg.get("admin_pin")),
        "pin_required": True,
    })


@app.route("/api/shop-admin/<slug>/login", methods=["POST"])
def shop_admin_login(slug):
    try:
        cfg = meta_bot.load_cfg(slug)
    except Exception:
        return jsonify({"success": False, "error": "ไม่พบร้านนี้"}), 404
    admin_pin = cfg.get("admin_pin", "")
    if not admin_pin:
        return jsonify({"success": False, "error": "ร้านนี้ยังไม่ได้ตั้งค่าระบบแก้ราคาเอง ติดต่อผู้ดูแลระบบ"}), 403
    d = request.get_json(force=True) or {}
    pin = str(d.get("pin", ""))
    if pin != admin_pin:
        return jsonify({"success": False, "error": "รหัสไม่ถูกต้อง"}), 401
    return jsonify({"success": True})


@app.route("/api/shop-admin/<slug>/promos", methods=["GET"])
def shop_admin_get_promos(slug):
    try:
        cfg = meta_bot.load_cfg(slug)
    except Exception:
        return jsonify({"success": False, "error": "ไม่พบร้านนี้"}), 404
    if not _shop_admin_pin_ok(cfg):
        return jsonify({"success": False, "error": "unauthorized"}), 403
    return jsonify({"success": True, "categories": _shop_admin_promo_categories(cfg),
                     "bot_enabled": cfg.get("bot_enabled", True),
                     "promo_show_details": cfg.get("promo_show_details", True),
                     "fields": _shop_admin_fields(cfg),
                     "advisor_rules": (cfg.get("advisor") or {}).get("rules", [])})


_PROMO_ITEMS_PER_GROUP_MAX = 30  # กันเมนูบวมจนข้อความลิสต์โปรยาวเกินลิมิต Messenger
_PROMO_CATS_MAX = 12
_PROMO_GROUPS_PER_CAT_MAX = 12
_CAT_ID_RE = re.compile(r"^[a-z0-9_-]{1,20}$")

# ข้อความอิสระที่ไม่ใช่รายการเมนู แต่บอทเอาไปพูดในหัวข้อ "สิทธิพิเศษ/ของแถม" (meta_bot._system_prompt)
# 18 ก.ย. 2026 — ลูกค้า Lullabell แจ้งว่า "พาเพื่อนมาลด 5%" เลิกไปแล้วแต่บอทยังพูดอยู่ เพราะฟิลด์พวกนี้
# เดิมแก้ได้แค่ผ่าน DB ตรงๆ ไม่มีทางแก้เองจากหน้า shop-admin เลย
_SHOP_ADMIN_TEXT_FIELDS = ("gift", "perks", "friend_promo", "topup_promo", "coming_soon", "promo_end", "hours")
_SHOP_ADMIN_TEXT_MAX = 1000
# ฟิลด์แบบรายการ (18 ก.ย. 2026 รอบค่ำ — เจ้าของร้าน Lullabell ส่ง "สคริปต์ตอบแชต" มาให้บอทตอบตามนั้น):
# style_rules = กติกาเพิ่มเติมของร้าน · reply_scripts = สคริปต์ตัวอย่างต่อสถานการณ์ · close_lines = ประโยคชวนจอง
# ค่า = (จำนวนรายการสูงสุด, ความยาวต่อรายการ)
_SHOP_ADMIN_LIST_FIELDS = {"style_rules": (30, 400), "reply_scripts": (40, 1000), "close_lines": (10, 300)}
_ADVISOR_RULES_MAX = 30


def _shop_admin_fields(cfg: dict) -> dict:
    out = {k: str(cfg.get(k) or "") for k in _SHOP_ADMIN_TEXT_FIELDS}
    for k in _SHOP_ADMIN_LIST_FIELDS:
        v = cfg.get(k) or []
        out[k] = [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
    return out


def _clean_advisor_rules(rules):
    """ตรวจรูปแบบ advisor.rules ที่ส่งมาแก้ทั้งชุด — คืน (list สะอาด, None) หรือ (None, error)
    รูปแบบต่อข้อ: {"if": [คำที่ลูกค้าพูด...], "say": "ประโยคอธิบาย", "rec": ["บริการ ราคา", ...], "handoff": bool}"""
    if not isinstance(rules, list):
        return None, "advisor_rules ต้องเป็นรายการ"
    if len(rules) > _ADVISOR_RULES_MAX:
        return None, f"advisor_rules มีได้ไม่เกิน {_ADVISOR_RULES_MAX} ข้อ"
    out = []
    for i, r in enumerate(rules):
        if not isinstance(r, dict):
            return None, f"advisor_rules ข้อ {i + 1} ไม่ใช่ object"
        ifs = r.get("if")
        if not isinstance(ifs, list) or not ifs or not all(isinstance(x, str) and x.strip() for x in ifs):
            return None, f"advisor_rules ข้อ {i + 1}: 'if' ต้องเป็นรายการคำอย่างน้อย 1 คำ"
        recs = r.get("rec", [])
        if not isinstance(recs, list) or not all(isinstance(x, str) for x in recs):
            return None, f"advisor_rules ข้อ {i + 1}: 'rec' ต้องเป็นรายการข้อความ"
        say = r.get("say", "")
        if not isinstance(say, str):
            return None, f"advisor_rules ข้อ {i + 1}: 'say' ต้องเป็นข้อความ"
        clean = {"if": [x.strip()[:40] for x in ifs][:20],
                 "rec": [x.strip()[:200] for x in recs if x.strip()][:10]}
        if say.strip():
            clean["say"] = say.strip()[:300]
        if r.get("handoff"):
            clean["handoff"] = True
        out.append(clean)
    return out, None


def _apply_field_ops(cfg: dict, fields: dict):
    """ตั้งค่าฟิลด์ข้อความอิสระ (gift/perks/friend_promo/topup_promo/coming_soon) และ advisor_rules ใน cfg
    pure เหมือน _apply_promo_ops — ส่งเฉพาะ key ที่จะแก้ · ค่าว่าง = ลบข้อความนั้น (บอทจะเลิกพูดถึง)"""
    if not isinstance(fields, dict) or not fields:
        return False, "ไม่มีฟิลด์ที่แก้ไข"
    for k, v in fields.items():
        if k in _SHOP_ADMIN_TEXT_FIELDS:
            if v is None:
                v = ""
            if not isinstance(v, str):
                return False, f"'{k}' ต้องเป็นข้อความ"
            v = v.strip()
            if len(v) > _SHOP_ADMIN_TEXT_MAX:
                return False, f"'{k}' ยาวเกิน {_SHOP_ADMIN_TEXT_MAX} ตัวอักษร"
            if k == "promo_end" and v and meta_bot.parse_promo_end(v) is None:
                return False, "วันหมดเขตโปรต้องเป็นวันที่ที่อ่านได้ เช่น 31 ตุลาคม 2569 / 31 ต.ค. 2569 / 2026-10-31"
            cfg[k] = v
        elif k in _SHOP_ADMIN_LIST_FIELDS:
            n_max, len_max = _SHOP_ADMIN_LIST_FIELDS[k]
            if v is None:
                v = []
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                return False, f"'{k}' ต้องเป็นรายการข้อความ"
            clean = [x.strip() for x in v if x.strip()]
            if len(clean) > n_max:
                return False, f"'{k}' มีได้ไม่เกิน {n_max} รายการ"
            if any(len(x) > len_max for x in clean):
                return False, f"'{k}' แต่ละรายการยาวเกิน {len_max} ตัวอักษร"
            cfg[k] = clean
        elif k == "advisor_rules":
            clean, err = _clean_advisor_rules(v)
            if err:
                return False, err
            adv = cfg.get("advisor")
            if not isinstance(adv, dict):
                adv = {}
                cfg["advisor"] = adv
            adv["rules"] = clean
        else:
            return False, f"ไม่รู้จักฟิลด์ '{k}'"
    return True, None


def _apply_promo_ops(cfg: dict, changes: list):
    """ปรับเมนูใน cfg ตาม changes — แต่ละตัวมี op: "edit" (default) / "add" / "del"
    แยกเป็นฟังก์ชัน pure (ไม่แตะ DB/request) เพื่อเทสออฟไลน์ได้ · mutate cfg ตรงๆ แล้วคืน (ok, error)
    ผู้เรียกต้องส่ง cfg ที่ deep-copy มาแล้วเท่านั้น — ถ้า batch พังกลางทางให้ทิ้งสำเนาไปทั้งก้อน

    ลำดับประมวลผล: add_cat → add_group → edit → del (item_idx มาก→น้อย) → add
    หมวด/หมวดย่อยใหม่เกิดก่อน (18 ก.ย. 2026) ให้ op add ในชุดเดียวกันชี้ถึงได้ · edit ไม่ขยับตำแหน่ง
    · del เรียงถอยหลังทำให้ index จาก snapshot หน้าเว็บยังชี้ถูกตัวเสมอ · add ต่อท้าย group ไม่ชนใคร"""
    cats_by_id = {c.get("id"): c for c in cfg.get("categories", [])}

    def _group_of(ch):
        cat = cats_by_id.get(ch.get("cat_id"))
        if cat is None:
            return None, f"ไม่พบหมวด {ch.get('cat_id')}"
        groups = cat.get("groups", [])
        g_idx = ch.get("group_idx")
        if not isinstance(g_idx, int) or not (0 <= g_idx < len(groups)):
            return None, "ตำแหน่งหมวดย่อยไม่ถูกต้อง (หน้าอาจไม่ตรงกับข้อมูลล่าสุด ลองโหลดใหม่)"
        return groups[g_idx], None

    def _clean_npd(ch):
        n = str(ch.get("n", "")).strip()[:120]
        if not n:
            return None, "ชื่อรายการห้ามเว้นว่าง"
        p = str(ch.get("p", "")).strip()[:120]
        if not p:
            return None, "ราคาห้ามเว้นว่าง"
        return {"n": n, "p": p, "d": str(ch.get("d", "")).strip()[:300]}, None

    edits, dels, adds, cat_adds, group_adds = [], [], [], [], []
    for ch in changes:
        if not isinstance(ch, dict):
            return False, "รูปแบบรายการแก้ไขไม่ถูกต้อง"
        op = ch.get("op", "edit")
        if op == "edit":
            edits.append(ch)
        elif op == "del":
            dels.append(ch)
        elif op == "add":
            adds.append(ch)
        elif op == "add_cat":
            cat_adds.append(ch)
        elif op == "add_group":
            group_adds.append(ch)
        else:
            return False, f"ไม่รู้จักคำสั่ง '{op}'"

    # หมวดใหม่ (add_cat) — id ต้องเป็น a-z/0-9/_/- สั้นๆ เพราะใช้อ้างอิงใน op อื่นและใน _detect_promo_category
    cats = cfg.setdefault("categories", [])
    for ch in cat_adds:
        cid = str(ch.get("id", "")).strip().lower()
        if not _CAT_ID_RE.match(cid):
            return False, "รหัสหมวด (id) ต้องเป็นตัวอักษร a-z ตัวเลข _ หรือ - ไม่เกิน 20 ตัว"
        if cid in cats_by_id:
            return False, f"มีหมวด '{cid}' อยู่แล้ว"
        if len(cats) >= _PROMO_CATS_MAX:
            return False, f"หมวดบริการมีได้ไม่เกิน {_PROMO_CATS_MAX} หมวด"
        name = str(ch.get("name", "")).strip()[:40]
        if not name:
            return False, "ชื่อหมวดห้ามเว้นว่าง"
        cat = {"id": cid, "name": name, "emoji": str(ch.get("emoji", "")).strip()[:8],
               "desc": str(ch.get("desc", "")).strip()[:200], "groups": []}
        note = str(ch.get("note", "")).strip()[:300]
        if note:
            cat["note"] = note
        cats.append(cat)
        cats_by_id[cid] = cat

    # หมวดย่อยใหม่ (add_group) — hot=true คือกลุ่มโปรฮอตที่ _render_promo_list/ปุ่ม "ดูราคา" หยิบไปโชว์
    for ch in group_adds:
        cat = cats_by_id.get(ch.get("cat_id"))
        if cat is None:
            return False, f"ไม่พบหมวด {ch.get('cat_id')}"
        groups = cat.setdefault("groups", [])
        if len(groups) >= _PROMO_GROUPS_PER_CAT_MAX:
            return False, f"หมวดย่อยในหมวดนี้มีได้ไม่เกิน {_PROMO_GROUPS_PER_CAT_MAX} กลุ่ม"
        name = str(ch.get("name", "")).strip()[:60]
        if not name:
            return False, "ชื่อหมวดย่อยห้ามเว้นว่าง"
        grp = {"name": name, "items": []}
        if ch.get("hot"):
            grp["hot"] = True
        groups.append(grp)

    for ch in edits:
        grp, err = _group_of(ch)
        if err:
            return False, err
        items = grp.get("items", [])
        i_idx = ch.get("item_idx")
        if not isinstance(i_idx, int) or not (0 <= i_idx < len(items)):
            return False, "ตำแหน่งรายการไม่ถูกต้อง (หน้าอาจไม่ตรงกับข้อมูลล่าสุด ลองโหลดใหม่)"
        # กันแก้ผิดตัวตอนหน้าเว็บค้าง snapshot เก่า — พอมี del แล้ว index ขยับได้ หน้าเว็บรุ่นใหม่จึงแนบ
        # ชื่อ/ราคาเดิมมาเทียบ ไม่ตรง = ปัดทั้ง batch · หน้ารุ่นเก่าไม่แนบมา = ข้ามเช็ค (backward compat)
        if "expected_n" in ch and items[i_idx].get("n", "") != str(ch["expected_n"]):
            return False, "รายการที่แก้ไม่ตรงกับข้อมูลล่าสุด (อาจถูกแก้/ลบจากที่อื่น) โหลดหน้าใหม่แล้วลองอีกครั้ง"
        if "expected_p" in ch and items[i_idx].get("p", "") != str(ch["expected_p"]):
            return False, "รายการที่แก้ไม่ตรงกับข้อมูลล่าสุด (อาจถูกแก้/ลบจากที่อื่น) โหลดหน้าใหม่แล้วลองอีกครั้ง"
        vals, err = _clean_npd(ch)
        if err:
            return False, err
        items[i_idx].update(vals)

    # เรียง index มาก→น้อยก่อนลบ: pop ตัวท้ายก่อนแล้ว index ตัวหน้าจาก snapshot เดิมยังชี้ถูกตัว
    # (ต่างกลุ่มกันเรียงปนกันได้ ไม่กระทบ เพราะ items เป็นคนละ list)
    for ch in sorted(dels, key=lambda c: c.get("item_idx") if isinstance(c.get("item_idx"), int) else -1,
                     reverse=True):
        grp, err = _group_of(ch)
        if err:
            return False, err
        items = grp.get("items", [])
        i_idx = ch.get("item_idx")
        if not isinstance(i_idx, int) or not (0 <= i_idx < len(items)):
            return False, "ตำแหน่งรายการไม่ถูกต้อง (หน้าอาจไม่ตรงกับข้อมูลล่าสุด ลองโหลดใหม่)"
        # กันลบผิดตัวตอนหน้าเว็บค้างข้อมูลเก่า: ชื่อ+ราคาที่หน้าเว็บเห็นตอนกดลบ ต้องตรงของจริงตอนนี้
        # เช็คชื่ออย่างเดียวไม่พอ — ชื่อซ้ำกันได้ (เหตุผลเดียวกับที่ _shop_admin_promo_categories ใช้ idx)
        # เช่นมี "ทำสีผม 500.-" กับ "ทำสีผม 800.-" ลบตัวแรกจากสองเครื่องพร้อมกัน จะพลาดลบตัว 800 ตามไปด้วย
        if items[i_idx].get("n", "") != str(ch.get("expected_n", "")):
            return False, "รายการที่จะลบไม่ตรงกับข้อมูลล่าสุด (อาจถูกแก้จากที่อื่น) โหลดหน้าใหม่แล้วลองอีกครั้ง"
        if "expected_p" in ch and items[i_idx].get("p", "") != str(ch["expected_p"]):
            return False, "รายการที่จะลบไม่ตรงกับข้อมูลล่าสุด (อาจถูกแก้จากที่อื่น) โหลดหน้าใหม่แล้วลองอีกครั้ง"
        items.pop(i_idx)

    for ch in adds:
        grp, err = _group_of(ch)
        if err:
            return False, err
        items = grp.setdefault("items", [])
        if len(items) >= _PROMO_ITEMS_PER_GROUP_MAX:
            return False, f"หมวดย่อยนี้มีรายการครบ {_PROMO_ITEMS_PER_GROUP_MAX} แล้ว ลบรายการที่ไม่ใช้ก่อนจึงเพิ่มใหม่ได้"
        vals, err = _clean_npd(ch)
        if err:
            return False, err
        items.append(vals)
    return True, None


@app.route("/api/shop-admin/<slug>/promos", methods=["POST"])
def shop_admin_save_promos(slug):
    """แก้/เพิ่ม/ลบรายการเมนูผ่าน changes[].op: edit (default, backward compat) / add / del
    (4 ส.ค. 2026 — เปิดเพิ่ม/ลบตามที่ลูกค้า Lullabell ขอ จากเดิมล็อกไว้แก้ค่า item เดิมอย่างเดียว)"""
    try:
        cfg = meta_bot.load_cfg(slug)
    except Exception:
        return jsonify({"success": False, "error": "ไม่พบร้านนี้"}), 404
    if not _shop_admin_pin_ok(cfg):
        return jsonify({"success": False, "error": "unauthorized"}), 403
    d = request.get_json(force=True) or {}
    changes = d.get("changes", [])
    if not isinstance(changes, list) or not changes:
        return jsonify({"success": False, "error": "ไม่มีรายการที่แก้ไข"}), 400
    # ทำงานบน "สำเนา" เสมอ — cfg จาก load_cfg คืออ็อบเจกต์ตัวเดียวกับในแคชแรม ถ้า mutate แล้ว
    # batch พังกลางทาง แคชจะเพี้ยนทั้งที่ DB ไม่ถูกบันทึก (ค้างจน TTL 60 วิหมด) — เดิมมี wart นี้อยู่
    new_cfg = json.loads(json.dumps(cfg))
    ok, err = _apply_promo_ops(new_cfg, changes)
    if not ok:
        return jsonify({"success": False, "error": err}), 400
    ok, err = meta_bot.save_config(slug, new_cfg)
    if not ok:
        traceback.print_exc()
        return jsonify({"success": False, "error": f"บันทึกไม่สำเร็จ: {err}"}), 502
    return jsonify({"success": True})


@app.route("/api/shop-admin/<slug>/fields", methods=["POST"])
def shop_admin_save_fields(slug):
    """แก้ข้อความ "สิทธิพิเศษ/โปรพิเศษ" ที่ไม่ใช่รายการเมนู (gift/perks/friend_promo/topup_promo/coming_soon)
    และ advisor_rules (คำแนะนำตามอาการ) — body: {"fields": {key: value, ...}} ส่งเฉพาะ key ที่จะแก้
    ค่าว่าง = ลบข้อความนั้นออก บอทจะเลิกพูดถึงทันที (18 ก.ย. 2026 — ตามที่ลูกค้า Lullabell แจ้งว่าโปรเก่าเลิกแล้ว)"""
    try:
        cfg = meta_bot.load_cfg(slug)
    except Exception:
        return jsonify({"success": False, "error": "ไม่พบร้านนี้"}), 404
    if not _shop_admin_pin_ok(cfg):
        return jsonify({"success": False, "error": "unauthorized"}), 403
    d = request.get_json(force=True) or {}
    new_cfg = json.loads(json.dumps(cfg))   # สำเนาเสมอ เหตุผลเดียวกับ shop_admin_save_promos
    ok, err = _apply_field_ops(new_cfg, d.get("fields"))
    if not ok:
        return jsonify({"success": False, "error": err}), 400
    ok, err = meta_bot.save_config(slug, new_cfg)
    if not ok:
        traceback.print_exc()
        return jsonify({"success": False, "error": f"บันทึกไม่สำเร็จ: {err}"}), 502
    return jsonify({"success": True, "fields": _shop_admin_fields(new_cfg),
                    "advisor_rules": (new_cfg.get("advisor") or {}).get("rules", [])})


@app.route("/api/shop-admin/<slug>/bot-toggle", methods=["POST"])
def shop_admin_bot_toggle(slug):
    """สวิตช์เปิด/ปิดบอทตอบอัตโนมัติทั้งร้าน — ปิดอยู่ = handle() ข้ามทุกข้อความเงียบๆ ให้แอดมินตอบเอง
    (28 ก.ค. 2026 — ลูกค้าขอเป็นทางออกเวลาแอดมินอยากคุยเองสด ไม่อยากให้บอทแทรก/ถามซ้ำที่คุยกันไปแล้ว)"""
    try:
        cfg = meta_bot.load_cfg(slug)
    except Exception:
        return jsonify({"success": False, "error": "ไม่พบร้านนี้"}), 404
    if not _shop_admin_pin_ok(cfg):
        return jsonify({"success": False, "error": "unauthorized"}), 403
    d = request.get_json(force=True) or {}
    cfg["bot_enabled"] = bool(d.get("enabled", True))
    ok, err = meta_bot.save_config(slug, cfg)
    if not ok:
        traceback.print_exc()
        return jsonify({"success": False, "error": f"บันทึกไม่สำเร็จ: {err}"}), 502
    return jsonify({"success": True, "bot_enabled": cfg["bot_enabled"]})


@app.route("/api/shop-admin/<slug>/promo-details-toggle", methods=["POST"])
def shop_admin_promo_details_toggle(slug):
    """สวิตช์แสดง/ซ่อน "รายละเอียด" (d) ในลิสต์ราคา/โปรโมชั่นรวมที่บอทตอบลูกค้า — ปิด = ลูกค้าเห็นแค่ชื่อ+ราคา
    รายละเอียดยังอยู่ครบใน config ให้ AI ใช้ตอบตอนลูกค้าถามเจาะจงบริการนั้น
    (4 ส.ค. 2026 — ลูกค้า Lullabell ขอ "เอาไว้เป็นแค่ detail เวลาลูกค้าถาม")"""
    try:
        cfg = meta_bot.load_cfg(slug)
    except Exception:
        return jsonify({"success": False, "error": "ไม่พบร้านนี้"}), 404
    if not _shop_admin_pin_ok(cfg):
        return jsonify({"success": False, "error": "unauthorized"}), 403
    d = request.get_json(force=True) or {}
    cfg["promo_show_details"] = bool(d.get("enabled", True))
    ok, err = meta_bot.save_config(slug, cfg)
    if not ok:
        traceback.print_exc()
        return jsonify({"success": False, "error": f"บันทึกไม่สำเร็จ: {err}"}), 502
    return jsonify({"success": True, "promo_show_details": cfg["promo_show_details"]})


@app.route("/api/shop-admin/<slug>/seed-from-file", methods=["POST"])
def shop_admin_seed_from_file(slug):
    """ขั้นตอนครั้งเดียวก่อนส่งมอบลูกค้า — ย้ายราคาจากไฟล์ configs/{slug}.json เข้า Supabase shop_configs
    แล้วตั้ง admin_pin ให้ครั้งแรก ป้องกันไม่ให้ทับร้านที่ seed ไปแล้ว (guard สำคัญ กันเผลอรีเซ็ต PIN/ข้อมูลจริง)
    ใช้ META_VERIFY_TOKEN คนละสิทธิ์กับ PIN ของเจ้าของร้าน — นี่คือ dev-only operation ครั้งเดียว"""
    token = request.headers.get("X-Admin-Pin", "")
    if not token or token != META_VERIFY_TOKEN:
        return jsonify({"success": False, "error": "unauthorized"}), 403
    if meta_bot._load_cfg_from_db(slug) is not None:
        return jsonify({"success": False, "error": f"'{slug}' seed ไปแล้ว ป้องกันการเผลอทับข้อมูล/PIN เดิม"}), 409
    d = request.get_json(force=True) or {}
    pin = str(d.get("pin", "")).strip()
    if not pin:
        return jsonify({"success": False, "error": "ต้องระบุ pin ที่จะตั้งให้เจ้าของร้าน"}), 400
    try:
        cfg = meta_bot._load_cfg_from_file(slug)
    except FileNotFoundError:
        return jsonify({"success": False, "error": f"ไม่พบไฟล์ configs/{slug}.json"}), 404
    cfg["admin_pin"] = pin
    ok, err = meta_bot.save_config(slug, cfg)
    if not ok:
        traceback.print_exc()
        return jsonify({"success": False, "error": f"seed ไม่สำเร็จ: {err}"}), 502
    return jsonify({"success": True, "categories": _shop_admin_promo_categories(cfg)})


_INBOX_REPLY_WINDOW = 24 * 3600   # Meta standard messaging window — ตอบได้ภายใน 24 ชม. หลังลูกค้าทักล่าสุด
_INBOX_REPLY_MAX = 900


@app.route("/api/shop-admin/<slug>/inbox", methods=["GET"])
def shop_admin_inbox(slug):
    """บทสนทนาล่าสุดของร้าน (ในแรม) สำหรับหน้า Inbox — ล็อกด้วย PIN เดียวกับหน้าจัดการราคา"""
    try:
        cfg = meta_bot.load_cfg(slug)
    except Exception:
        return jsonify({"success": False, "error": "shop not found"}), 404
    if not _shop_admin_pin_ok(cfg):
        return jsonify({"success": False, "error": "unauthorized"}), 403
    return jsonify({"success": True, "biz_name": cfg.get("biz_name", slug),
                    "bot_enabled": cfg.get("bot_enabled", True),
                    "reply_window_sec": _INBOX_REPLY_WINDOW, "now": _time.time(),
                    "threads": meta_bot.inbox_threads(slug)})


@app.route("/api/shop-admin/<slug>/inbox/reply", methods=["POST"])
def shop_admin_inbox_reply(slug):
    """แอดมินตอบลูกค้าจากหน้า Inbox → ส่งผ่าน Send API ด้วย page token ของร้านนั้นเท่านั้น
    ตอบได้เฉพาะลูกค้าที่อยู่ใน Inbox ของร้านนี้ และภายใน 24 ชม. หลังข้อความล่าสุดของลูกค้า (ตามนโยบาย Meta)"""
    try:
        cfg = meta_bot.load_cfg(slug)
    except Exception:
        return jsonify({"success": False, "error": "shop not found"}), 404
    if not _shop_admin_pin_ok(cfg):
        return jsonify({"success": False, "error": "unauthorized"}), 403
    d = request.get_json(force=True, silent=True) or {}
    psid = str(d.get("psid", "")).strip()
    text = str(d.get("text", "")).strip()
    if not psid or not text:
        return jsonify({"success": False, "error": "psid and text are required"}), 400
    if len(text) > _INBOX_REPLY_MAX:
        return jsonify({"success": False, "error": f"message too long (max {_INBOX_REPLY_MAX})"}), 400
    last_in = meta_bot.inbox_last_inbound(slug, psid)
    if not last_in:
        return jsonify({"success": False, "error": "this customer is not in this shop's inbox"}), 404
    if _time.time() - last_in > _INBOX_REPLY_WINDOW:
        return jsonify({"success": False, "error": "outside the 24-hour messaging window"}), 409
    token = meta_bot.page_token_for_slug(slug, META_PAGE_TOKEN, META_SLUG)
    if not token:
        return jsonify({"success": False, "error": "this shop has no page token"}), 409
    status, resp = meta_bot.send_message(token, psid, text)
    if status != 200:
        return jsonify({"success": False, "error": f"Meta Send API error ({status})",
                        "detail": str(resp)[:200]}), 502
    meta_bot.inbox_log(slug, psid, "agent", text)
    meta_bot.pause_for_admin(slug, psid, meta_bot._pause_hours(cfg))   # แอดมินตอบเอง → บอทหยุดตอบคนนี้
    return jsonify({"success": True})


@app.route("/shop-admin/<slug>/inbox")
def shop_inbox_page(slug):
    _track_visit()
    p = os.path.join(os.path.dirname(__file__), "shop-inbox.html")
    with open(p, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/shop-admin/<slug>")
def shop_admin_page(slug):
    _track_visit()
    p = os.path.join(os.path.dirname(__file__), "shop-admin.html")
    with open(p, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/demo/<biz>")
def demo_by_biz(biz):
    """Demo ตามประเภทธุรกิจ: /demo/beauty /demo/clinic /demo/restaurant /demo/spa"""
    _track_visit()
    try:
        return _render_demo(biz), 200, {"Content-Type": "text/html; charset=utf-8"}
    except KeyError:
        avail = ", ".join(_load_demo_configs().keys())
        return f"ไม่พบ demo '{biz}' — ที่มี: {avail}", 404
    except Exception as e:
        traceback.print_exc()
        return f"error: {e}", 500


botkit_orders = []  # cache ในแรม — source of truth จริงคือ Supabase table botkit_orders (กันหายเวลา restart)


_ORDER_CORE_FIELDS = ("source", "shop_name", "biz_type", "contact_name",
                      "contact", "plan", "page", "need", "status")
_ORDER_PAY_FIELDS = ("pay_amount", "pay_status", "pay_note")


def _save_botkit_order(order: dict) -> None:
    """เขียน order ลง Supabase ทันที — best-effort ไม่บล็อกการแจ้ง LINE

    ⚠️ ถ้าตารางยังไม่มีคอลัมน์ฝั่งจ่ายเงิน (pay_amount/pay_status/pay_note) PostgREST
    จะปฏิเสธ **ทั้งแถว** ไม่ใช่แค่เมินคอลัมน์ที่ไม่รู้จัก → order หายทั้งใบทั้งที่ลูกค้ากรอกมาแล้ว
    จึงลองบันทึกแบบเต็มก่อน ถ้าไม่ผ่านค่อยถอยไปบันทึกเฉพาะฟิลด์เดิมที่มีแน่ ๆ
    และ print บอกให้ชัดว่าต้องไปเพิ่มคอลัมน์ (ไม่ปล่อยพังเงียบ)
    """
    if not _sb_ready():
        return
    url = f"{seo_tracker.SUPABASE_URL}/rest/v1/botkit_orders"
    full = {k: order.get(k) for k in _ORDER_CORE_FIELDS + _ORDER_PAY_FIELDS if order.get(k) is not None}
    try:
        r = requests.post(url, headers=_sb_headers({"Prefer": "return=minimal"}), json=full, timeout=8)
        if r.ok:
            return
        print(f"[api_server] บันทึก order แบบเต็มไม่ผ่าน (HTTP {r.status_code}): {r.text[:200]}", flush=True)
        print("[api_server] ⚠️ ตาราง botkit_orders น่าจะยังไม่มีคอลัมน์ pay_amount/pay_status/pay_note "
              "— ดู SQL ใน docs/PAYMENT-SETUP.md แล้วรันบน Supabase", flush=True)
        core = {k: order.get(k) for k in _ORDER_CORE_FIELDS}
        r2 = requests.post(url, headers=_sb_headers({"Prefer": "return=minimal"}), json=core, timeout=8)
        if not r2.ok:
            print(f"[api_server] บันทึกแบบไม่มีฟิลด์จ่ายเงินก็ไม่ผ่าน: {r2.text[:200]}", flush=True)
    except Exception as e:
        print(f"[api_server] บันทึก botkit_order ลง Supabase ล้มเหลว: {e}", flush=True)


# ราคาต่อเดือนของแต่ละแพ็กเกจ — ต้องตรงกับที่โชว์ในหน้าขาย (botkit.html)
PLAN_PRICE = {"Starter": 590, "Pro": 1290, "Business": 2900}


def _unique_pay_amount(base: int) -> float:
    """เติมเศษสตางค์ให้ยอดไม่ซ้ำกับออเดอร์อื่นที่ยังรอจ่ายอยู่

    ทำไมต้องมี: PromptPay แบบเบอร์/เลขบัตร **ไม่มีช่องใส่เลขอ้างอิงที่ธนาคารส่งกลับมาให้เรา**
    (จะมีได้ต้องเป็น Bill Payment ซึ่งต้องขอ Biller ID จากธนาคารก่อน) เศษสตางค์จึงทำหน้าที่
    เป็นเลขอ้างอิงแทน — เห็นเงินเข้า 590.37 ในแอปธนาคาร = รู้ทันทีว่าเป็นออเดอร์ไหน

    ข้อจำกัดที่ยอมรับ: ชนกันได้ถ้ามีออเดอร์ค้างจ่ายเกิน 99 ใบ *ของแพ็กเกจเดียวกัน* พร้อมกัน
    ถ้าสุ่มไม่ได้จริง ๆ คืนยอดเต็มบาท (ยอมให้ซ้ำ ดีกว่าปฏิเสธไม่ให้ลูกค้าจ่าย)
    """
    used = set()
    for o in _load_botkit_orders(50):
        try:
            if o.get("pay_status") in ("awaiting", "slip_sent") and o.get("pay_amount"):
                amt = float(o["pay_amount"])
                if int(amt) == base:
                    used.add(round((amt - base) * 100))
        except (TypeError, ValueError):
            continue
    for _ in range(40):
        cents = _secrets.randbelow(99) + 1
        if cents not in used:
            return round(base + cents / 100, 2)
    return float(base)


def _load_botkit_orders(limit: int = 10) -> list:
    """อ่าน order ล่าสุดจาก Supabase (source of truth) — ถ้า Supabase ใช้ไม่ได้ fallback ไป list ในแรม"""
    if _sb_ready():
        try:
            r = requests.get(
                f"{seo_tracker.SUPABASE_URL}/rest/v1/botkit_orders"
                f"?select=*&order=created_at.desc&limit={limit}",
                headers=_sb_headers(), timeout=10)
            if r.ok:
                return r.json()
        except Exception as e:
            print(f"[api_server] อ่าน botkit_orders จาก Supabase ล้มเหลว, ใช้ cache ในแรมแทน: {e}", flush=True)
    return botkit_orders[:limit]


def _count_botkit_orders_new() -> int:
    if _sb_ready():
        try:
            r = requests.get(
                f"{seo_tracker.SUPABASE_URL}/rest/v1/botkit_orders?select=id&status=eq.new",
                headers=_sb_headers({"Prefer": "count=exact"}), timeout=10)
            if r.ok:
                return int(r.headers.get("Content-Range", "0").split("/")[-1] or 0)
        except Exception as e:
            print(f"[api_server] นับ botkit_orders ใหม่จาก Supabase ล้มเหลว, ใช้ cache ในแรมแทน: {e}", flush=True)
    return len([o for o in botkit_orders if o.get("status") == "new"])

BIZ_LABEL = {
    "beauty": "ร้านเสริมสวย", "clinic": "คลินิกความงาม",
    "spa": "สปา/นวด", "restaurant": "ร้านอาหาร",
    "booking": "ธุรกิจที่ต้องจองคิว/นัดหมาย",
    "general": "ธุรกิจทั่วไป / LINE Bot ตอบแชท",
    "automation": "n8n Automation / AI Agent",
    "other": "อื่นๆ",
}

SRC_LABEL = {
    "google": "🔍 Google (SEO ทำงาน!)", "bing": "🔎 Bing (SEO ทำงาน!)",
    "facebook": "📘 Facebook", "line": "💬 LINE", "x": "✕ X",
    "fastwork": "💼 FastWork", "direct": "🔗 พิมพ์ลิงก์ตรง", "other": "🌐 อื่นๆ",
}


# BASE_URL ย้ายไปนิยามที่หัวไฟล์ (ENV CONFIG) แล้ว

# หน้า landing ตามคำค้นหา (SEO) — เนื้อหาต่างกัน แต่ชี้มาที่ /botkit
SEO_PAGES = {
    "line-bot": {
        "h1": "รับทำ LINE Bot สำหรับธุรกิจ",
        "title": "รับทำ LINE Bot ราคาเริ่ม ฿590/เดือน | ตอบแชท + จองคิวอัตโนมัติ",
        "desc": "รับทำ LINE Bot / LINE OA สำหรับร้านค้า คลินิก ร้านอาหาร ตอบแชทอัตโนมัติ 24 ชม. รับจองคิว แจ้งเตือนเข้า LINE ลองฟรีก่อนตัดสินใจ",
        "kw": "รับทำ line bot, line oa, line messaging api, บอทไลน์, ไลน์บอทร้านค้า, "
              "จ้างทำ line bot ราคาถูก, line oa ตอบแชทอัตโนมัติ, บอทไลน์ร้านค้าออนไลน์, "
              "สร้างแชทบอท line, line bot สำหรับธุรกิจขนาดเล็ก",
        "lead": "ให้ LINE ของร้านตอบลูกค้าเองได้ 24 ชม. — ถามราคา ดูบริการ จองคิว ครบจบในแชท",
        "points": [
            ("💬", "ตอบแชทอัตโนมัติทันที ไม่ต้องมีคนเฝ้า"),
            ("📅", "รับจองคิว เก็บชื่อ-เบอร์-เวลา ส่งให้แอดมิน"),
            ("🎨", "Rich Menu + Flex Message สวยงาม"),
            ("🔗", "เชื่อม LINE OA ที่มีอยู่แล้วได้เลย"),
        ],
        "sections": [
            {
                "h2": "😩 ทำไมเพจ/LINE ของธุรกิจถึงตอบแชทไม่ทัน",
                "body": """
<p><strong>คนเดียวทำทุกอย่าง</strong> — เจ้าของร้านต้องขาย ต้องผลิต ต้องส่งของ
มือถือเด้งแจ้งเตือนทั้งวัน กว่าจะเปิดอ่านอีกที ลูกค้าถามไปหลายเจ้าแล้วเลือกเจ้าที่ตอบก่อน</p>

<p><strong>คำถามซ้ำเดิมทุกวัน</strong> — "ราคาเท่าไหร่", "มีของไหม", "ส่งยังไง", "เปิดกี่โมง"
วันนึงพิมพ์คำตอบเดิมเป็นสิบรอบ เสียเวลาที่ควรเอาไปโฟกัสงานจริง</p>

<p><strong>ทักตอนดึก ตอบตอนเช้า</strong> — พฤติกรรมคนไทยส่วนใหญ่ทักถามตอนกลางคืน
ก่อนนอน แต่ร้านนอนไปแล้ว พอตื่นมาตอบ ลูกค้าเปลี่ยนใจไปที่อื่นแล้วครึ่งนึง</p>

<div class="note">💡 LINE Bot ไม่ได้มาแทนคน — มันมาตอบแทนตอนที่คนตอบไม่ทัน
แล้วส่งต่อเคสที่ต้องคุยจริงจังให้เจ้าของร้านทันที</div>
""",
            },
            {
                "h2": "🤖 LINE Bot ของเราต่างจากบอทตอบอัตโนมัติทั่วไปยังไง",
                "body": """
<p><strong>ไม่ใช่แค่ auto-reply</strong> — บอททั่วไปตอบข้อความคีย์เวิร์ดตายตัว
แต่บอทของเราเข้าใจสิ่งที่ลูกค้าพิมพ์แบบธรรมชาติ ถามเป็นประโยคก็ยังตอบตรงประเด็นได้</p>

<p><strong>เก็บข้อมูลลูกค้าให้ครบ</strong> — จองคิว สั่งของ สอบถาม ทุกอย่างถูกบันทึกเป็นระเบียบ
ไม่ใช่แชทกระจัดกระจายที่ตามหาทีหลังไม่เจอ</p>

<p><strong>Rich Menu ใช้งานง่าย</strong> — ลูกค้าเปิดแชทมาเจอเมนูปุ่มกดสวยงาม
กดดูราคา กดจองคิว กดดูที่อยู่ ได้เลยโดยไม่ต้องพิมพ์อะไร</p>
""",
            },
            {
                "h2": "🛠 เริ่มใช้งานยังไง",
                "body": """
<p>ไม่ต้องมีความรู้เทคนิคเลยครับ ระบบรันฝั่งเรา ร้านแค่ใช้ LINE OA ตามปกติ</p>
<p><strong>เตรียมแค่:</strong> LINE OA ของร้าน (ไม่มีสมัครฟรีได้), ข้อมูลสินค้า/บริการ + ราคา,
คำถามที่ลูกค้าถามบ่อยที่สุด 5-10 ข้อ</p>
<p><strong>ขั้นตอน:</strong> ส่งข้อมูลมา → ตั้งค่าให้ 2-3 วัน → ทดลองก่อนเปิดใช้จริง</p>
""",
            },
            {
                "h2": "📌 ไม่ใช่แค่ Mockup — มีระบบที่ใช้งานจริงอยู่ตอนนี้",
                "body": """
<p><strong>ระบบเดียวกันนี้กำลังตอบลูกค้าจริงอยู่</strong> บน Facebook Messenger ของร้านค้าออนไลน์
รายหนึ่งที่เราดูแลอยู่ — บอทตอบคำถามสินค้า ราคา โปรโมชั่น และที่อยู่ร้านให้ลูกค้าเองตลอด 24 ชม.
ไม่ต้องมีแอดมินเฝ้าตลอดเวลา</p>
<p>ทดสอบใช้งานจริงต่อเนื่องหลายรอบ ทั้งข้อความ รูปแผนที่ และโปรโมชั่นแบบยาว — ตอบถูกต้องทุกครั้ง
ตลอดการใช้งานจริง</p>
<div class="note">💡 เดโมที่ให้ลองเล่นด้านบนคือตัวอย่างระบบ ส่วนนี้คือหลักฐานว่าเราส่งระบบจริงให้ลูกค้าใช้งาน
ได้จริง ไม่ใช่แค่ทฤษฎี</div>
""",
            },
        ],
        "chat": [
            ("n", "23:10 น. — เจ้าของร้านนอนแล้ว"),
            ("u", "สวัสดีครับ สนใจสินค้าตัวนี้ครับ มีของไหม"),
            ("b", "สวัสดีค่ะ 😊 ตอนนี้มีของพร้อมส่งค่ะ<br>"
                  "ราคา 590 บาท ส่งฟรีเมื่อซื้อครบ 1,000 บาทค่ะ"),
            ("u", "สั่งได้เลยไหมครับ"),
            ("b", "ได้เลยค่ะ 🛍️ ขอชื่อ ที่อยู่ และเบอร์โทรหน่อยนะคะ"),
            ("u", "สมชาย 08x-xxx-xxxx กรุงเทพฯ ครับ"),
            ("b", "รับออเดอร์เรียบร้อยค่ะ ✅<br>คุณสมชาย · 1 ชิ้น · 590฿<br>"
                  "แอดมินจะทักยืนยันและแจ้งเลขพัสดุอีกทีนะคะ ขอบคุณค่ะ 🙏"),
            ("n", "⚡ LINE เจ้าของร้านเด้งแจ้งเตือนทันที"),
            ("b", "🔔 มีออเดอร์ใหม่!<br>คุณสมชาย · 590฿ · 08x-xxx-xxxx"),
            ("n", "เช้าวันถัดมา เจ้าของร้านเปิดมาเจอออเดอร์รอแล้ว 📦"),
        ],
        "plans": [
            ("Starter", "฿590", "ตอบแชทอัตโนมัติ + ส่งข้อมูลสินค้า/บริการ"),
            ("Pro ⭐", "฿1,290", "เพิ่มรับจองคิว/รับออเดอร์ (นิยมสุด)"),
            ("Business", "฿2,900", "หลายทีม/หลายสาขา แยกการจัดการได้"),
        ],
        "faq": [
            ("ต้องมี LINE OA มาก่อนไหม",
             "ไม่จำเป็นครับ ถ้ายังไม่มีเราสอนสมัครให้ฟรีใช้เวลา 10 นาที "
             "ถ้ามีอยู่แล้วก็เชื่อมของเดิมได้เลย ไม่ต้องเปลี่ยนไลน์ใหม่"),
            ("บอทตอบผิดจะแก้ยังไง",
             "แจ้งเรามาได้ตลอดครับ ปกติแก้ให้ภายในวันเดียวกัน ไม่มีค่าใช้จ่ายเพิ่ม"),
            ("เหมาะกับธุรกิจแบบไหน",
             "เหมาะกับร้านค้า/บริการที่มีคำถามซ้ำๆ เยอะ เช่น ราคา สต็อก เวลาเปิด-ปิด "
             "ไม่ว่าจะขายของ รับจองคิว หรือให้บริการก็ปรับให้ตรงกับธุรกิจได้"),
            ("ราคาเริ่มต้นเท่าไหร่ มีค่าติดตั้งไหม",
             "เริ่ม ฿590/เดือน ไม่มีค่าติดตั้ง ไม่มีสัญญาผูกมัด ยกเลิกได้ทุกเมื่อ"),
            ("ใช้เวลาติดตั้งกี่วัน",
             "ปกติ 2-3 วัน นับจากวันที่ส่งข้อมูลสินค้า/บริการมาให้ครบ"),
            ("มีค่าใช้จ่ายเพิ่มจาก LINE ไหม",
             "LINE OA มีโควตาข้อความฟรี 300 ข้อความ/เดือน เพียงพอสำหรับร้านทั่วไป "
             "ถ้าเกินจะมีค่าใช้จ่ายฝั่ง LINE เอง เราแจ้งให้ทราบล่วงหน้าเสมอ"),
            ("ขอทดลองก่อนได้ไหม",
             "ได้เลยครับ กดดูตัวอย่างระบบจริงด้านบนได้เลย ไม่ต้องสมัคร ไม่ต้องให้เบอร์"),
            ("ราคาถูกกว่าจ้างแอดมินเพิ่มไหม",
             "ถูกกว่ามากครับ จ้างแอดมินเพิ่ม 1 คนเริ่มต้นหลักหมื่นบาท/เดือน "
             "แต่ LINE Bot เริ่มแค่ ฿590/เดือน ทำงานได้ 24 ชม. ไม่ต้องพักไม่ต้องลา"),
            ("ธุรกิจขนาดเล็กมากๆ ใช้ได้ไหม",
             "ใช้ได้ครับ ไม่จำกัดขนาดธุรกิจ ร้านค้าเล็กๆ ที่มีคนเดียวดูแลทุกอย่าง "
             "ได้ประโยชน์มากที่สุดเพราะช่วยแบ่งเบาภาระตอบแชทได้จริง"),
            ("ต่างจากบริการตอบแชทอัตโนมัติทั่วไปยังไง",
             "บริการตอบแชทอัตโนมัติทั่วไปมักตอบตามคีย์เวิร์ดตายตัวเท่านั้น "
             "แต่ LINE Bot ของเราเข้าใจประโยคธรรมชาติ และเชื่อมกับระบบจองคิว/เก็บข้อมูลได้ในตัว"),
        ],
    },
    "line-bot-raka": {
        "h1": "LINE Bot ราคาเท่าไหร่",
        "title": "ราคา LINE Bot / LINE OA จ่ายเท่าไหร่ | เทียบครบทุกแพ็กเกจ เริ่ม ฿590/เดือน",
        "desc": "สรุปราคา LINE Bot ตรงไปตรงมา: รายเดือนเริ่ม ฿590 จ้างทำระบบเฉพาะ ฿5,000-30,000 "
                "พร้อมวิธีเลือกแพ็กเกจให้ตรงกับร้าน ไม่มีค่าติดตั้ง ไม่มีค่าแอบแฝง ลองฟรีก่อนจ่าย",
        "kw": "line bot ราคา, ราคา line bot, line oa ราคา, จ้างทำ line bot ราคาถูก, "
              "ทำ line bot ราคาเท่าไหร่, ราคาแชทบอท, chatbot ราคา, ค่าบริการ line oa, "
              "จ้างเขียนบอทไลน์ ราคา, line bot รายเดือน",
        "lead": "รวมราคาจริงทุกแบบไว้หน้าเดียว — รายเดือนเท่าไหร่ จ้างทำครั้งเดียวเท่าไหร่ และอะไรทำให้ราคาต่างกัน",
        "points": [
            ("💰", "รายเดือนเริ่ม ฿590 ไม่มีค่าติดตั้ง"),
            ("🧾", "ไม่มีค่าแอบแฝง ไม่มีสัญญาผูกมัด"),
            ("⚖️", "เทียบรายเดือน vs จ้างทำครั้งเดียวชัดๆ"),
            ("🎁", "ลองเดโมฟรีก่อนตัดสินใจทุกแพ็กเกจ"),
        ],
        "og_tagline": "เทียบราคาครบทุกแพ็กเกจ",
        "og_sub": "รายเดือน ฿590-2,900 · ระบบเฉพาะ ฿5,000-30,000 · ไม่มีค่าติดตั้ง",
        "plans_label": "ราคา",
        "price_line": "รายเดือนเริ่ม ฿590 · ระบบเฉพาะเริ่ม ฿5,000",
        "sections": [
            {
                "h2": "💳 ราคาแบบรายเดือน — จ่ายเบา เริ่มไว",
                "body": """
<p><strong>Starter ฿590/เดือน</strong> — บอทตอบแชทอัตโนมัติ ส่งข้อมูลสินค้า/บริการ ราคา
เวลาเปิด-ปิด เหมาะกับร้านที่อยากหยุดตอบคำถามซ้ำๆ ก่อน</p>

<p><strong>Pro ฿1,290/เดือน</strong> — เพิ่มระบบรับจองคิว/รับออเดอร์ในแชท พร้อมเก็บข้อมูลลูกค้า
เป็นระเบียบ ร้านส่วนใหญ่จบที่ตัวนี้เพราะคุ้มสุดเทียบราคา</p>

<p><strong>Business ฿2,900/เดือน</strong> — หลายสาขา หลายทีม แยกการจัดการได้
สำหรับธุรกิจที่โตแล้วต้องการระบบรวมศูนย์</p>

<div class="note">💡 ทุกแพ็กเกจรวมค่าดูแลระบบ + แก้คำตอบ/เพิ่มข้อมูลให้ฟรีตลอดอายุใช้งาน
ไม่มีค่าติดตั้ง ไม่มีสัญญาผูกมัด ยกเลิกได้ทุกเมื่อ</div>
""",
            },
            {
                "h2": "🧱 จ้างทำระบบเฉพาะครั้งเดียว ฿5,000-30,000",
                "body": """
<p>บางงานไม่ใช่บอทมาตรฐาน แต่เป็นระบบที่ออกแบบตามสโคปเฉพาะร้าน — แบบนี้คิดราคาครั้งเดียวจบ:</p>

<p><strong>เริ่ม ฿5,000</strong> — งาน automation ชิ้นเล็ก เช่น workflow n8n เชื่อมระบบที่ใช้อยู่
ให้ทำงานอัตโนมัติ 1 เรื่อง</p>

<p><strong>ราว ฿10,000</strong> — LINE Bot เริ่มต้นแบบสร้างเฉพาะ หรือบอทร้านค้าออนไลน์
ที่ต้องการ flow สั่งซื้อของตัวเอง</p>

<p><strong>ถึง ฿30,000</strong> — ระบบใหญ่ เช่น ระบบบันทึกข้อมูลคนไข้สำหรับคลินิก
หรือเว็บแอปพลิเคชันที่ทำงานคู่กับบอท</p>

<div class="note">💡 ไม่แน่ใจว่างานของคุณอยู่ช่วงไหน ทักมาเล่าสโคปก่อนได้
ประเมินราคาให้ฟรี ไม่มีข้อผูกมัด</div>
""",
            },
            {
                "h2": "⚖️ อะไรทำให้ราคา LINE Bot แต่ละเจ้าต่างกัน",
                "body": """
<p><strong>จำนวนฟีเจอร์</strong> — แค่ตอบแชท กับ ตอบแชท+จองคิว+เก็บข้อมูล+หลายสาขา
คนละราคากันแน่นอน เลือกจ่ายเฉพาะที่ร้านใช้จริงจะคุ้มสุด</p>

<p><strong>ความฉลาดของบอท</strong> — บอทคีย์เวิร์ดตายตัวราคาถูกกว่า แต่ลูกค้าถามนอกสคริปต์แล้วเงียบ
บอทที่เข้าใจประโยคธรรมชาติตอบได้ตรงประเด็นกว่า ลูกค้าไม่หนีไปกลางแชท</p>

<p><strong>การดูแลหลังส่งงาน</strong> — บางเจ้าคิดค่าแก้บอทครั้งละหลายร้อยถึงหลักพัน
ของเรารวมในค่ารายเดือนแล้ว แจ้งแก้ได้ตลอด ปกติเสร็จภายในวันเดียวกัน</p>

<p><strong>การเชื่อมระบบอื่น</strong> — ต้องต่อกับระบบหลังบ้าน สต็อก หรือ API ภายนอก
เป็นงานเฉพาะทางที่ทำให้ราคาขยับเป็นงานสร้างเฉพาะ</p>
""",
            },
            {
                "h2": "🕵️ ค่าใช้จ่ายแฝงที่ควรเช็คก่อนจ้างทุกเจ้า",
                "body": """
<p><strong>ค่า API</strong> — LINE / Facebook / Instagram API ใช้ฟรี
ถ้ามีใครเก็บ "ค่า API รายเดือน" แยกต่างหาก ให้ถามรายละเอียดดีๆ (ของเราไม่มี)</p>

<p><strong>โควตาข้อความ LINE OA</strong> — LINE OA มีข้อความฟรี 300 ข้อความ/เดือน
เพียงพอสำหรับร้านทั่วไป ถ้าเกินจะเป็นค่าใช้จ่ายฝั่ง LINE โดยตรง ไม่ใช่ค่าบริการของผู้พัฒนา
เจ้าไหนไม่บอกเรื่องนี้ล่วงหน้าให้ระวัง</p>

<p><strong>ค่าติดตั้ง / ค่าแก้งาน</strong> — เช็คให้ชัดว่ามีค่าแรกเข้าไหม แก้บอทครั้งละเท่าไหร่
ของเราไม่มีทั้งสองอย่าง จ่ายค่ารายเดือนอย่างเดียวจบ</p>

<div class="note">💡 คำถามเดียวที่ช่วยกันงบบานปลาย: "ราคานี้รวมอะไรบ้าง และอะไรที่ต้องจ่ายเพิ่ม"
— เจ้าที่ตอบชัดเจนคือเจ้าที่วางใจได้</div>
""",
            },
        ],
        "chat": [
            ("n", "ถามเรื่องราคากับเราได้ตรงๆ แบบนี้เลย"),
            ("u", "ร้านผมขายเสื้อผ้าออนไลน์ อยากได้บอทตอบแชท ราคาเท่าไหร่ครับ"),
            ("b", "เคสนี้ Starter ฿590/เดือน พอเลยค่ะ 😊<br>"
                  "ตอบราคา สต็อก วิธีสั่งซื้อ ได้ครบ ไม่ต้องมีคนเฝ้าแชท"),
            ("u", "ถ้าอยากให้รับออเดอร์ในแชทด้วยล่ะครับ"),
            ("b", "อัปเป็น Pro ฿1,290/เดือนค่ะ ได้ระบบรับออเดอร์ + เก็บข้อมูลลูกค้าให้เลย"),
            ("u", "มีค่าติดตั้งเพิ่มไหมครับ"),
            ("b", "ไม่มีค่ะ ✅ จ่ายรายเดือนอย่างเดียว ยกเลิกได้ทุกเมื่อ<br>"
                  "ลองเล่นเดโมฟรีก่อนตัดสินใจได้เลยค่ะ"),
        ],
        "plans": [
            ("Starter", "฿590/เดือน", "ตอบแชทอัตโนมัติ + ส่งข้อมูลสินค้า/บริการ"),
            ("Pro ⭐", "฿1,290/เดือน", "เพิ่มรับจองคิว/รับออเดอร์ (ร้านส่วนใหญ่เลือกตัวนี้)"),
            ("Business", "฿2,900/เดือน", "หลายสาขา/หลายทีม แยกการจัดการได้"),
            ("ระบบเฉพาะ", "฿5,000+ ครั้งเดียว", "สร้างตามสโคป เช่น ระบบคลินิก/เชื่อม API/เว็บแอป"),
        ],
        "faq": [
            ("มีค่าติดตั้งหรือค่าแรกเข้าไหม",
             "ไม่มีครับ แพ็กเกจรายเดือนจ่ายแค่ค่ารายเดือนอย่างเดียว เริ่มใช้ได้ใน 2-3 วัน "
             "ไม่มีสัญญาผูกมัด ยกเลิกได้ทุกเมื่อ"),
            ("ทำไมบางเจ้าคิดหลักหมื่นถึงหลักแสน",
             "งานหลักหมื่นขึ้นไปมักเป็นการเขียนระบบเฉพาะตามสโคป ซึ่งเราก็รับทำ (เริ่ม ฿5,000) "
             "แต่ร้านทั่วไปที่ต้องการบอทตอบแชท/จองคิว ใช้แพ็กเกจรายเดือน ฿590 ก็ครอบคลุมแล้ว "
             "ไม่จำเป็นต้องจ่ายก้อนใหญ่"),
            ("จ่ายรายเดือนแล้วได้อะไรบ้าง",
             "ได้ระบบบอทพร้อมใช้ + เราดูแลเซิร์ฟเวอร์ให้ทั้งหมด + แก้คำตอบ/เพิ่มข้อมูลให้ฟรีตลอดอายุใช้งาน "
             "ปกติแก้ให้ภายในวันเดียวกัน"),
            ("มีค่าใช้จ่ายเพิ่มจาก LINE ไหม",
             "LINE OA มีโควตาข้อความฟรี 300 ข้อความ/เดือน เพียงพอสำหรับร้านทั่วไป "
             "ถ้าเกินจะเป็นค่าใช้จ่ายฝั่ง LINE เอง เราแจ้งให้ทราบล่วงหน้าเสมอ ฝั่งเราไม่เก็บเพิ่ม"),
            ("เลือกรายเดือนหรือจ้างทำครั้งเดียวดี",
             "อยากได้บอทตอบแชท/จองคิวมาตรฐาน เลือกรายเดือน เริ่มไวกว่าและมีคนดูแลตลอด "
             "ต้องการระบบเฉพาะ เช่น เชื่อมระบบหลังบ้านเดิม หรือ workflow เฉพาะทาง "
             "ค่อยจ้างทำครั้งเดียวตามสโคป"),
            ("อัปเกรด/ดาวน์เกรดแพ็กเกจทีหลังได้ไหม",
             "ได้ครับ ทักแจ้งได้เลย ปรับให้มีผลรอบเดือนถัดไป ไม่มีค่าปรับ ไม่ต้องเริ่มระบบใหม่"),
            ("เทียบกับจ้างแอดมินเพิ่มคนนึงอันไหนคุ้มกว่า",
             "จ้างแอดมินเพิ่ม 1 คนเริ่มต้นหลักหมื่นบาท/เดือน และตอบได้ทีละแชท "
             "บอทเริ่ม ฿590/เดือน ตอบพร้อมกันได้ไม่จำกัด ตลอด 24 ชม. "
             "แล้วส่งต่อเคสที่ต้องคุยจริงจังให้คนดูแลต่อ"),
            ("ขอประเมินราคาก่อนได้ไหม",
             "ได้เลยครับ กดเล่นเดโมฟรีด้านบนก่อน แล้วทักมาเล่าประเภทร้านกับสิ่งที่อยากได้ "
             "เดี๋ยวแนะนำแพ็กเกจที่เหมาะให้ฟรี ไม่มีข้อผูกมัด"),
        ],
    },
    "bot-jongkiw": {
        "h1": "รับทำระบบจองคิวออนไลน์",
        "title": "รับทำระบบจองคิวออนไลน์ ผ่าน LINE/Facebook | เริ่ม ฿590/เดือน",
        "desc": "ระบบจองคิวอัตโนมัติผ่านแชท ลูกค้าจองเองได้ 24 ชม. เก็บข้อมูลครบ แจ้งเตือนแอดมินทันที เหมาะกับร้านเสริมสวย คลินิก สปา",
        "kw": "ระบบจองคิว, จองคิวออนไลน์, ระบบนัดหมาย, booking system, จองคิวผ่านไลน์, "
              "ระบบจองคิวร้านนวด, ระบบจองคิวคลินิกความงาม, แอปจองคิวออนไลน์, "
              "จองคิวผ่านเฟซบุ๊ก, ระบบนัดหมายอัตโนมัติราคาถูก",
        "lead": "ลูกค้าจองคิวเองได้ตลอด 24 ชม. — ไม่มีคิวหลุด ไม่ต้องนั่งเฝ้าแชท",
        "points": [
            ("🗓️", "ลูกค้าเลือกบริการ-วัน-เวลาเองในแชท"),
            ("📋", "เก็บชื่อ เบอร์ บริการ อัตโนมัติ"),
            ("🔔", "แจ้งเตือนเจ้าของร้านทันทีที่มีคนจอง"),
            ("📊", "ดูคิวทั้งหมดในหน้าเดียว"),
        ],
        "sections": [
            {
                "h2": "😩 ปัญหาของระบบจองคิวแบบเดิม",
                "body": """
<p><strong>โทรจอง แต่สายไม่ว่าง</strong> — ช่วงพีคคนโทรเข้ามาพร้อมกัน รับสายไม่ทัน
ลูกค้าโทรไม่ติดก็โทรหาที่อื่นแทน เสียคิวไปฟรีๆ</p>

<p><strong>จดคิวมือ คิวชนกัน</strong> — จดในสมุดหรือแชทกระจัดกระจาย
บางทีลืมจด บางทีจดผิดเวลา สุดท้ายคิวชนกัน ลูกค้าคนนึงต้องรอ</p>

<p><strong>ลูกค้าลืมว่าจองไว้</strong> — จองแล้วไม่มีการเตือน พอถึงวันนัดไม่มา
เก้าอี้ว่าง เวลาที่ควรได้ลูกค้าคนอื่นก็เสียไปฟรี</p>

<div class="note">💡 ระบบจองคิวออนไลน์ตัดปัญหาพวกนี้ทั้งหมด — ลูกค้าจองเอง เห็นคิวที่ว่างจริง
ระบบเตือนก่อนถึงวันนัด และเจ้าของร้านเห็นคิวทั้งหมดในที่เดียว</div>
""",
            },
            {
                "h2": "🤖 ระบบทำงานยังไง",
                "body": """
<p><strong>ลูกค้าจองเองในแชท</strong> — เลือกบริการ เลือกวัน เลือกเวลาที่ว่าง
กรอกชื่อ-เบอร์ ระบบยืนยันทันที ไม่ต้องรอใครมารับสาย</p>

<p><strong>กันคิวชนอัตโนมัติ</strong> — เวลาที่มีคนจองแล้วจะไม่โผล่ให้คนอื่นเลือกซ้ำ
ไม่มีทางที่สองคิวจะชนกันอีกต่อไป</p>

<p><strong>เตือนก่อนถึงวันนัด</strong> — ส่งข้อความเตือนลูกค้าก่อนถึงเวลานัด
ลดอัตราการไม่มาตามนัด (no-show) ได้มาก</p>
""",
            },
            {
                "h2": "🛠 ติดตั้งใช้เวลาแค่ไหน",
                "body": """
<p>เตรียมแค่รายการบริการที่เปิดให้จอง + เวลาทำการที่รับคิว ส่งมาให้เรา
ตั้งค่าเสร็จภายใน 2-3 วัน ทดลองก่อนเปิดใช้จริงกับลูกค้า</p>
<p>ปรับเวลา เพิ่ม/ลดบริการทีหลังได้ตลอด ไม่มีค่าใช้จ่ายเพิ่ม</p>
""",
            },
        ],
        "chat": [
            ("n", "ช่วงเที่ยง — สายเข้าพร้อมกัน 3 คู่"),
            ("u", "สวัสดีค่ะ อยากจองคิวพรุ่งนี้ค่ะ"),
            ("b", "สวัสดีค่ะ 😊 พรุ่งนี้ว่างช่วง 10:00, 13:30 และ 16:00 น. ค่ะ<br>"
                  "สนใจช่วงไหนคะ"),
            ("u", "ขอ 13:30 ค่ะ"),
            ("b", "ได้ค่ะ ✅ ขอชื่อกับเบอร์ติดต่อหน่อยนะคะ"),
            ("u", "แนน 08x-xxx-xxxx ค่ะ"),
            ("b", "จองเรียบร้อยค่ะ 🎉<br>คุณแนน · พรุ่งนี้ 13:30 น.<br>"
                  "ระบบจะส่งข้อความเตือนอีกครั้งก่อนถึงเวลานัดค่ะ"),
            ("n", "⚡ เจ้าของร้านเห็นคิวใหม่ทันทีในหน้าจัดการคิว"),
            ("b", "🔔 มีคิวใหม่! คุณแนน · 13:30 น. พรุ่งนี้"),
            ("n", "ก่อนถึงเวลานัด 1 ชม. — ระบบส่งเตือนอัตโนมัติ"),
            ("b", "⏰ แจ้งเตือน: คุณแนนมีนัด 13:30 น. อีก 1 ชม.ค่ะ"),
        ],
        "plans": [
            ("Starter", "฿590", "จองคิวพื้นฐาน 1 บริการ/ตาราง"),
            ("Pro ⭐", "฿1,290", "หลายบริการ + เตือนก่อนนัด (นิยมสุด)"),
            ("Business", "฿2,900", "หลายสาขา/หลายคิวพร้อมกัน"),
        ],
        "faq": [
            ("ลูกค้าจองซ้อนกันได้ไหม",
             "ไม่ได้ครับ ระบบล็อกเวลาที่มีคนจองแล้วทันที คนอื่นจะไม่เห็นช่วงเวลานั้นให้เลือกซ้ำ"),
            ("ยกเลิก/เลื่อนคิวได้ไหม",
             "ได้ครับ ลูกค้าทักแจ้งในแชทได้เลย หรือเจ้าของร้านจัดการให้จากฝั่งแอดมินก็ได้"),
            ("ต้องมีเว็บไซต์ก่อนไหม",
             "ไม่ต้องครับ จองผ่านแชท LINE/Facebook ได้เลย ไม่ต้องมีเว็บหรือแอปแยก"),
            ("ราคาเท่าไหร่",
             "เริ่ม ฿590/เดือน ไม่มีค่าติดตั้ง ยกเลิกได้ทุกเมื่อ"),
            ("รองรับกี่คิวต่อวัน",
             "ไม่จำกัดครับ ระบบรองรับได้ตามจำนวนช่วงเวลาที่ร้านเปิดให้จอง"),
            ("ใช้เวลาติดตั้งกี่วัน",
             "2-3 วัน นับจากวันที่ส่งรายการบริการและเวลาทำการมาให้"),
            ("เหมาะกับธุรกิจแบบไหนบ้าง",
             "เหมาะกับธุรกิจที่ต้องนัดหมายล่วงหน้า เช่น ร้านเสริมสวย คลินิก สปา ร้านซ่อม "
             "หรือบริการให้คำปรึกษาต่างๆ"),
            ("ใช้แทนแอปจองคิวสำเร็จรูปได้ไหม",
             "ได้ครับ ต่างจากแอปสำเร็จรูปตรงที่ลูกค้าจองผ่านแชทที่คุ้นเคยอยู่แล้ว (LINE/Facebook) "
             "ไม่ต้องโหลดแอปใหม่ อัตราการจองสำเร็จเลยสูงกว่า"),
            ("รองรับหลายสาขาได้ไหม",
             "ได้ครับ แพ็กเกจ Business รองรับหลายสาขา/หลายทีมแยกคิวกันได้ในระบบเดียว"),
            ("ลูกค้ายกเลิก/เลื่อนนัดเองได้ไหม",
             "ได้ครับ ตั้งค่าให้ลูกค้ากดยกเลิกหรือขอเลื่อนผ่านแชทได้เอง "
             "ระบบแจ้งเตือนแอดมินทันทีที่มีการเปลี่ยนแปลง"),
        ],
    },
    "chatbot-clinic": {
        "h1": "รับทำ Chatbot สำหรับคลินิก",
        "title": "รับทำ Chatbot คลินิก + ระบบนัดหมาย | ตอบคำถามคนไข้อัตโนมัติ",
        "desc": "Chatbot สำหรับคลินิกความงาม ทันตกรรม กายภาพ ตอบราคาฟิลเลอร์ โบท็อกซ์ เลเซอร์ ร้อยไหม "
                "คัดกรองคนไข้ นัดหมาย+เตือนนัดอัตโนมัติ ออกแบบให้ปลอดภัยสำหรับสถานพยาบาล",
        "kw": "chatbot คลินิก, ระบบคลินิก, บอทคลินิกความงาม, ระบบนัดหมายคนไข้, "
              "แชทบอทคลินิกความงาม, ระบบนัดหมายทันตกรรม, บอทตอบคำถามคนไข้, "
              "line oa คลินิก, ระบบคิวโรงพยาบาลขนาดเล็ก",
        "lead": "ให้บอทตอบคำถามราคา คัดกรองคนไข้ และนัดหมายแทนแอดมิน",
        "points": [
            ("💊", "ตอบคำถามราคา/บริการ ที่ถูกถามซ้ำๆ"),
            ("🩺", "คัดกรองคนไข้ก่อนส่งต่อให้แพทย์"),
            ("⏰", "ระบบนัดหมาย + เตือนก่อนถึงวันนัด"),
            ("📁", "มีระบบบันทึกข้อมูลคนไข้ให้ด้วย (ออปชั่น)"),
        ],
        "sections": [
            {
                "h2": "😩 ทำไมคลินิกถึงเสียคนไข้ให้คู่แข่ง",
                "body": """
<p><strong>คำถามราคาที่ถามซ้ำทุกวัน</strong> — "โบท็อกซ์ราคาเท่าไหร่", "ฟิลเลอร์แพงไหม"
แอดมินต้องพิมพ์คำตอบเดิมวันละหลายสิบครั้ง เวลาที่ควรใช้ดูแลคนไข้หน้าคลินิกกลับหมดไปกับการตอบแชท</p>

<p><strong>คนไข้ถามตอนดึก ตัดสินใจตอนนั้น</strong> — คนส่วนใหญ่หาข้อมูลคลินิกความงามตอนกลางคืน
ถ้าไม่มีคนตอบทันที เขาเลื่อนไปดูคลินิกถัดไปในเฟซบุ๊กทันที</p>

<p><strong>นัดหมายสับสน คนไข้ลืมนัด</strong> — จดนัดในสมุดหรือแชท ไม่มีระบบเตือน
คนไข้ลืมมาตามนัด เวลาที่จองไว้ก็เสียไปฟรีๆ</p>

<div class="note">💡 บอทคลินิกไม่ได้มาแทนแพทย์หรือพยาบาล — มันมาตอบคำถามพื้นฐานและคัดกรองเบื้องต้น
เพื่อให้ทีมงานโฟกัสกับคนไข้ที่พร้อมตัดสินใจจริงๆ</div>
""",
            },
            {
                "h2": "🤖 บอทช่วยคลินิกตรงไหนบ้าง",
                "body": """
<p><strong>ตอบราคา/บริการแทน</strong> — ส่งเมนูบริการพร้อมราคาให้ลูกค้าดูเองได้ทันที
ไม่ต้องรอแอดมินว่าง</p>

<p><strong>คัดกรองคนไข้เบื้องต้น</strong> — ถามอาการ/ความต้องการเบื้องต้นก่อนส่งต่อให้แพทย์
ทำให้แพทย์คุยกับคนไข้ที่มีข้อมูลพร้อมแล้ว ประหยัดเวลาทั้งสองฝ่าย</p>

<p><strong>นัดหมาย + เตือนอัตโนมัติ</strong> — คนไข้จองคิวเอง ระบบเตือนก่อนถึงวันนัด
ลดอัตราคนไข้ไม่มาตามนัดได้มาก</p>

<div class="note">⚠️ บอทจะไม่ตอบคำถามทางการแพทย์เฉพาะเจาะจง (เช่น "หน้าแบบหนูควรทำอะไร")
คำถามลักษณะนี้จะถูกส่งต่อให้แพทย์/พยาบาลตอบเองทันที เพื่อความปลอดภัยของคนไข้</div>
""",
            },
            {
                "h2": "🏥 ใช้ได้กับคลินิกแบบไหนบ้าง",
                "body": """
<p><strong>คลินิกความงาม</strong> — ตอบราคาโบท็อกซ์ ฟิลเลอร์ เลเซอร์ พร้อมโปรโมชั่นประจำเดือน
คัดกรองความสนใจก่อนส่งต่อให้ที่ปรึกษาปิดการขาย</p>

<p><strong>คลินิกทันตกรรม</strong> — ตอบค่าขูดหินปูน อุดฟัน ราคาจัดฟันเบื้องต้น
พร้อมรับนัดหมายและเตือนก่อนถึงวันนัด ลดปัญหาคนไข้ลืมนัดที่เจอกันทุกคลินิก</p>

<p><strong>คลินิกกายภาพบำบัด / คลินิกเฉพาะทาง</strong> — รับนัดต่อเนื่องเป็นคอร์สการรักษา
เห็นรายการนัดย้อนหลัง ช่วยติดตามให้คนไข้มาตามแผนการรักษาครบ</p>

<div class="note">💡 ระบบเดียวกัน แต่ปรับชุดคำถาม-คำตอบให้ตรงกับสาขาความเชี่ยวชาญของแต่ละคลินิก
ไม่ใช่บอทสำเร็จรูปที่ตอบเหมือนกันทุกที่</div>
""",
            },
            {
                "h2": "🛠 ติดตั้งยังไง ต้องเตรียมอะไร",
                "body": """
<p>เตรียม 3 อย่าง: เมนูบริการ+ราคา, คำถามที่คนไข้ถามบ่อยที่สุด, เวลาทำการที่รับนัด
ส่งมาให้เรา ตั้งค่าเสร็จภายใน 2-3 วัน ทดลองก่อนเปิดใช้จริง</p>
<p>ต้องการระบบบันทึกข้อมูลคนไข้เพิ่มเติม (ประวัติการรักษา) มีเป็นออปชั่นเสริมแยกต่างหาก</p>
""",
            },
            {
                "h2": "🔐 ข้อมูลคนไข้กับ PDPA",
                "body": """
<p><strong>เก็บเท่าที่จำเป็น</strong> — บอทเก็บเฉพาะข้อมูลติดต่อพื้นฐานสำหรับการนัดหมาย
(ชื่อ เบอร์โทร บริการที่สนใจ เวลานัด) ไม่เก็บข้อมูลสุขภาพผ่านแชท</p>

<p><strong>ข้อมูลเป็นของคลินิก</strong> — รายชื่อคนไข้และรายการนัดเป็นของคลินิกทั้งหมด
ต้องการดึงข้อมูลออกหรือให้ลบเมื่อไหร่ แจ้งได้ตลอด</p>

<p><strong>คำถามเชิงการแพทย์ไม่ผ่านบอท</strong> — อาการหรือแผนการรักษาเฉพาะบุคคล
บอทส่งต่อให้แพทย์/พยาบาลตอบเองเสมอ ไม่เดาคำตอบทางการแพทย์</p>

<div class="note">💡 ต้องการระบบบันทึกประวัติการรักษาเต็มรูปแบบ
มีเป็นระบบเสริมแยกต่างหาก กำหนดสิทธิ์การเข้าถึงข้อมูลของทีมงานแต่ละคนได้</div>
""",
            },
            {
                "h2": "🆚 บอทคลินิกของเราต่างจากบอททั่วไปอย่างไร",
                "body": """
<p><strong>บอททั่วไปตอบได้แค่คำถามง่าย</strong> — "ราคาเท่าไหร่" "เปิดกี่โมง" พอไหว
แต่พอคนไข้ถามเชิงเปรียบเทียบ เช่น "โบท็อกซ์มีกี่แบบ ต่างกันยังไง อยู่ได้นานต่างกันไหม"
มักตอบไม่ตรงคำถาม แล้วโยนกลับไปที่ "รอแอดมินตอบนะคะ" เหมือนเดิม</p>

<p><strong>คนที่ถามละเอียด คือคนที่ใกล้ตัดสินใจที่สุด</strong> — คำถามเชิงเปรียบเทียบ
ไม่ใช่คำถามกวนใจ แต่เป็นสัญญาณว่าคนไข้กำลังชั่งใจเลือกจริงๆ
ปล่อยให้รอคำตอบนานเท่ากับส่งลูกค้าที่พร้อมที่สุดให้คลินิกคู่แข่ง</p>

<p><strong>บอทของเราคุยเป็นบทสนทนา</strong> — เข้าใจคำถามเปรียบเทียบ
อธิบายความต่างของแต่ละบริการได้จริงจากข้อมูลที่คลินิกกำหนดไว้
แล้วชวนต่อไปที่การนัดหมายในแชทเดียวกัน</p>

<div class="note">💡 ธุรกิจความงามสายอื่นก็ใช้แนวทางเดียวกันได้ —
ดู <a href="/bot-ran-serm-suay">บอทร้านเสริมสวย</a> · <a href="/bot-spa">บอทร้านสปา &amp; นวด</a>
หรือเช็ค <a href="/line-bot-raka">ราคา LINE Bot ทุกแพ็กเกจ</a></div>
""",
            },
            {
                "h2": "🛡️ ปลอดภัยสำหรับสถานพยาบาล",
                "body": """
<p><strong>คลินิกเวชกรรมอยู่ภายใต้ใบอนุญาต</strong> — ทุกข้อความที่ระบบพิมพ์ออกไป
ถือเป็นความรับผิดชอบของคลินิก บอทสำหรับสถานพยาบาลจึงออกแบบแบบ "ตอบไปก่อน"
เหมือนบอทร้านค้าทั่วไปไม่ได้</p>

<p><strong>บอทถูกล็อกขอบเขตไว้ชัดเจน</strong> — ตอบได้เฉพาะราคา คิวว่าง เวลาทำการ
ที่ตั้งคลินิก และคำอธิบายบริการตามข้อมูลที่คลินิกอนุมัติไว้เท่านั้น ไม่ตอบเรื่องการรักษา</p>

<p><strong>คำถามเชิงการแพทย์ส่งต่อทันที</strong> — เช่น "หน้าแบบนี้ควรฉีดอะไร"
บอทจะไม่วินิจฉัยหรือแนะนำหัตถการเอง แต่ส่งต่อให้เจ้าหน้าที่ของคลินิกตอบ
เพื่อให้คำแนะนำทางการแพทย์มาจากผู้มีใบอนุญาตเสมอ</p>

<div class="note">⚕️ หลักคิดข้อเดียว: บอทช่วยงานหน้าบ้านให้เร็วขึ้น
ส่วนการตัดสินใจทางการแพทย์อยู่กับทีมแพทย์ของคลินิก 100% เสมอ</div>
""",
            },
        ],
        "chat": [
            ("n", "21:30 น. — คลินิกปิดแล้ว"),
            ("u", "สวัสดีค่ะ อยากทราบราคาโบท็อกซ์ค่ะ"),
            ("b", "สวัสดีค่ะ 😊 โบท็อกซ์ของคลินิกมีดังนี้ค่ะ<br>"
                  "• หน้าผาก 3,500฿<br>• หางตา 2,500฿<br>• กราม 4,500฿<br>"
                  "<br>สนใจจุดไหนคะ"),
            ("u", "อยากทำหน้าผากค่ะ เจ็บไหมคะ"),
            ("b", "เจ็บเล็กน้อยค่ะ ใช้เวลาประมาณ 15 นาที ไม่ต้องพักฟื้น "
                  "หากมีคำถามเรื่องอาการเฉพาะบุคคล แพทย์จะให้คำแนะนำอีกครั้งตอนปรึกษาค่ะ"),
            ("u", "ขอจองคิวพรุ่งนี้บ่ายค่ะ"),
            ("b", "ได้ค่ะ ✅ ขอชื่อกับเบอร์ติดต่อหน่อยนะคะ"),
            ("u", "แนน 08x-xxx-xxxx ค่ะ"),
            ("b", "จองเรียบร้อยค่ะ 🎉<br>คุณแนน · โบท็อกซ์หน้าผาก · พรุ่งนี้บ่าย<br>"
                  "ทีมงานจะทักยืนยันอีกครั้งนะคะ"),
            ("n", "⚡ แอดมินเห็นนัดใหม่ทันทีในระบบ"),
            ("b", "🔔 มีนัดใหม่! คุณแนน · โบท็อกซ์หน้าผาก · พรุ่งนี้บ่าย"),
        ],
        "plans": [
            ("Starter", "฿590", "ตอบราคา/บริการ + คัดกรองเบื้องต้น"),
            ("Pro ⭐", "฿1,290", "เพิ่มระบบนัดหมาย + เตือนก่อนนัด (นิยมสุด)"),
            ("Business", "฿2,900", "หลายสาขา/หลายแพทย์ แยกคิวได้"),
        ],
        "faq": [
            ("บอทตอบคำถามทางการแพทย์ได้ไหม",
             "บอทตอบได้เฉพาะคำถามทั่วไป เช่น ราคา ขั้นตอนคร่าวๆ เวลาทำการ "
             "คำถามที่ต้องใช้ดุลยพินิจทางการแพทย์จะส่งต่อให้แพทย์/พยาบาลตอบเองทันที"),
            ("ข้อมูลคนไข้ปลอดภัยไหม",
             "ข้อมูลที่เก็บผ่านแชทเป็นข้อมูลติดต่อพื้นฐาน (ชื่อ เบอร์ บริการที่สนใจ) เท่านั้น "
             "หากต้องการระบบบันทึกประวัติการรักษาแบบเต็มรูปแบบ มีแพ็กเกจเสริมแยกต่างหาก"),
            ("ราคาเริ่มต้นเท่าไหร่",
             "เริ่ม ฿590/เดือน ไม่มีค่าติดตั้ง คลินิกส่วนใหญ่เลือก Pro ฿1,290 เพราะได้ระบบนัดหมายด้วย"),
            ("ใช้เวลาติดตั้งกี่วัน",
             "2-3 วัน นับจากวันที่ส่งเมนูบริการและคำถามที่พบบ่อยมาให้"),
            ("เชื่อมกับ LINE OA ที่มีคนไข้เก่าอยู่แล้วได้ไหม",
             "ได้ครับ เชื่อมของเดิมได้เลย ไม่ต้องสร้าง LINE OA ใหม่ คนไข้เก่าไม่หาย"),
            ("แก้ราคาหรือบริการทีหลังได้ไหม",
             "ได้ตลอดครับ ทักแจ้งได้เลย ไม่มีค่าใช้จ่ายเพิ่ม ปกติแก้ให้ภายในวันเดียวกัน"),
            ("ขอทดลองก่อนได้ไหม",
             "ได้เลยครับ กดดูตัวอย่างระบบจริงด้านบนได้เลย ไม่ต้องสมัคร"),
            ("ใช้กับคลินิกทันตกรรม/กายภาพบำบัดได้ไหม",
             "ได้ครับ ปรับคำถาม/ขั้นตอนบอทให้ตรงกับแต่ละสาขาความเชี่ยวชาญได้ "
             "ไม่ใช่แค่คลินิกความงามอย่างเดียว"),
            ("มี Rich Menu ให้คนไข้กดดูราคา/นัดหมายเองไหม",
             "มีครับ ตั้ง Rich Menu ปุ่มลัดให้คนไข้กดดูราคา จองคิว หรือดูที่อยู่คลินิกได้โดยไม่ต้องพิมพ์"),
            ("รองรับหลายสาขาคลินิกไหม",
             "รองรับครับ เลือกแยกคิว/ข้อมูลแต่ละสาขา หรือรวมศูนย์บริหารที่เดียวก็ได้"),
            ("ระบบเตือนนัดส่งถึงคนไข้ทางไหน",
             "ส่งเข้า LINE ของคนไข้โดยตรงก่อนถึงวันนัด และแจ้งทีมงานคลินิกพร้อมกัน "
             "ไม่ต้องโทรไล่ตามยืนยันทีละคน"),
            ("รับนัดนอกเวลาทำการได้ไหม",
             "ได้ครับ บอทรับนัดได้ 24 ชม. โดยเปิดให้เลือกเฉพาะช่วงเวลาที่คลินิกกำหนดไว้ "
             "คนไข้ทักตอนดึกก็จองคิวของวันถัดไปได้เลย ไม่ต้องรอคลินิกเปิด"),
            ("ต่างจากจ้างแอดมินเพิ่มยังไง",
             "แอดมิน 1 คนเริ่มต้นหลักหมื่นบาท/เดือน และตอบได้ทีละแชท "
             "บอทเริ่ม ฿590/เดือน ตอบพร้อมกันได้ไม่จำกัดตลอด 24 ชม. "
             "แล้วส่งต่อเคสที่ต้องใช้ดุลยพินิจให้ทีมงานตัวจริง"),
            ("คนไข้ขอเลื่อนหรือยกเลิกนัดผ่านบอทได้ไหม",
             "ได้ครับ แจ้งเลื่อน/ยกเลิกในแชทได้เลย ระบบบันทึกและแจ้งทีมงานทันที "
             "คิวที่ว่างลงก็เปิดให้คนไข้รายอื่นจองต่อได้ ไม่เสียช่วงเวลานั้นฟรี"),
            ("ใช้ได้ทั้ง LINE และ Facebook ไหม",
             "ได้ครับ รองรับทั้ง LINE OA และ Facebook Messenger เลือกใช้ช่องทางเดียว "
             "หรือใช้คู่กันก็ได้ คำถามคนไข้และรายการนัดรวมมาที่ทีมงานที่เดียว"),
        ],
    },
    "bot-ran-serm-suay": {
        "h1": "รับทำบอทตอบแชทร้านเสริมสวย",
        "title": "รับทำบอทร้านเสริมสวย ตอบแชท + จองคิว | ร้านทำผม เล็บ ขนตา",
        "desc": "บอทตอบแชทสำหรับร้านเสริมสวย ร้านทำผม ร้านเล็บ ต่อขนตา ตอบราคา ส่งรูปผลงาน รับจองคิวอัตโนมัติ 24 ชม. เริ่ม ฿590/เดือน",
        "kw": "บอทร้านเสริมสวย, บอทร้านทำผม, บอทร้านเล็บ, จองคิวร้านเสริมสวย, ระบบร้านทำผม, "
              "line oa ร้านเสริมสวย, บอทร้านสปา, ระบบจองคิวร้านเล็บ, "
              "แชทบอทร้านทำผมราคาถูก, จองคิวร้านนวดผ่านไลน์",
        "lead": "ลูกค้าทักตอนดึก ตอนคิวเต็มมือ ก็มีคนตอบ — บอทส่งราคา ผลงาน และรับจองคิวให้",
        "points": [
            ("💇", "ส่งเมนูบริการ + ราคา ให้ลูกค้าดูเอง"),
            ("🖼️", "ส่งรูปผลงานเป็นแคตตาล็อกเลื่อนดูได้"),
            ("📅", "รับจองคิว เก็บชื่อ-เบอร์-วัน-เวลา"),
            ("🔔", "แจ้งเตือนเจ้าของร้านทันทีที่มีคนจอง"),
        ],
        # ---- เนื้อหาลึก (ตอบคำถามจริงของเจ้าของร้าน ไม่ใช่โฆษณา) ----
        "sections": [
            {
                "h2": "😩 ร้านเสริมสวยเสียลูกค้าตอนไหน — 3 ช่วงนี้",
                "body": """
<p><strong>1. ตอนมือไม่ว่าง</strong> — กำลังสระผม ทำสี ต่อขนตาอยู่ มือเปียก มือถือวางไกล
ลูกค้าทักมาถามราคา ตอบไม่ได้ กว่าจะว่างอีก 40 นาที เขาไปร้านอื่นแล้ว</p>

<p><strong>2. ตอนกลางคืน</strong> — คนส่วนใหญ่เลือกร้านเสริมสวยตอน 3-5 ทุ่ม
ก่อนนอนเลื่อนเจอเพจ ทักถามราคา แต่ร้านปิดไปแล้ว ตอบเช้าอีกที เขาจองร้านอื่นไปแล้ว</p>

<p><strong>3. วันหยุดร้าน</strong> — ร้านหยุดจันทร์ แต่ลูกค้าไม่รู้ ทักมาเงียบไป 1 วัน
เขาไม่ได้คิดว่า "ร้านหยุด" เขาคิดว่า <em>"ร้านนี้ไม่สนใจลูกค้า"</em></p>

<div class="note">💡 <strong>ลองนับดูเล่นๆ</strong> — เดือนนึงมีลูกค้าทักมาแล้วเราตอบช้ากี่คน?
สมมติ 10 คน ตัดครึ่งว่าจะจองจริง 5 คน × ค่าบริการเฉลี่ย 800 บาท =
<strong>เดือนละ 4,000 บาทที่หลุดมือ</strong> ทั้งที่ลูกค้าเดินมาหาถึงหน้าประตูแล้ว</div>
""",
            },
            {
                "h2": "🤖 บอทเข้ามาช่วยตรงไหน",
                "body": """
<p>บอทไม่ได้มาแทนช่างครับ — <strong>มันมาทำงานที่ช่างทำไม่ได้ตอนมือไม่ว่าง</strong> เท่านั้น</p>

<p><strong>ตอบราคาแทน</strong> — ลูกค้าถาม "ทำสีเท่าไหร่คะ" บอทส่งเมนูราคาทั้งหมดให้เลือกดูเอง
ไม่ต้องพิมพ์ซ้ำวันละ 20 รอบ</p>

<p><strong>ส่งรูปผลงานแทน</strong> — "มีแบบไหนบ้างคะ" บอทส่งแคตตาล็อกรูปเลื่อนดูได้
ลูกค้าเลือกแบบที่ชอบแล้วกดจองต่อได้เลยในแชทเดียว</p>

<p><strong>รับจองคิวแทน</strong> — เก็บชื่อ เบอร์ บริการ วัน เวลา ครบ
แล้ว<strong>เด้งเข้า LINE เจ้าของร้านทันที</strong> — เจ้าของแค่รอรับคิวที่จองเข้ามา</p>

<p><strong>ตอบเรื่องจุกจิกแทน</strong> — ร้านอยู่ไหน จอดรถตรงไหน เปิดกี่โมง หยุดวันไหน
รับบัตรไหม มีที่จอดไหม — คำถามพวกนี้กินเวลาวันละหลายสิบนาที บอทจัดการได้หมด</p>

<div class="note">⚠️ <strong>สิ่งที่บอททำไม่ได้ — บอกตรงๆ</strong><br>
ลูกค้าที่อยากปรึกษาว่า "หน้าแบบหนูเหมาะกับผมทรงไหน" ต้องให้ช่างตอบเองครับ
บอทจะส่งต่อให้เจ้าของทันที ไม่พยายามตอบมั่ว — เพราะตอบมั่วเสียลูกค้ายิ่งกว่าไม่ตอบ</div>
""",
            },
            {
                "h2": "🛠 ติดตั้งยังไง ต้องเตรียมอะไรบ้าง",
                "body": """
<p>เจ้าของร้าน<strong>ไม่ต้องมีความรู้เทคนิคเลย</strong> ไม่ต้องลงโปรแกรม ไม่ต้องซื้อเซิร์ฟเวอร์
ระบบรันอยู่ฝั่งเรา ร้านแค่ใช้ LINE ตามปกติ</p>

<p><strong>สิ่งที่ต้องเตรียม มีแค่ 3 อย่าง:</strong></p>
<ul>
<li>LINE OA ของร้าน (ไม่มีก็สมัครฟรีได้ เราสอนให้ 10 นาทีเสร็จ)</li>
<li>เมนูบริการ + ราคา (ส่งมาเป็นรูป เป็นข้อความ หรือพิมพ์ในแชทก็ได้)</li>
<li>รูปผลงาน 5-10 รูป (ดึงจากเพจร้านได้เลย)</li>
</ul>

<p><strong>ขั้นตอน:</strong> ส่งข้อมูลมา → เราตั้งค่าให้ 2-3 วัน →
ส่งลิงก์ให้ทดลองก่อน → พอใจแล้วค่อยเปิดใช้จริงกับลูกค้า</p>

<p>อยากแก้ราคา เพิ่มบริการ เปลี่ยนรูปทีหลัง — ทักมาบอกได้ตลอด ไม่คิดเพิ่ม</p>
""",
            },
        ],
        # ตัวอย่างบทสนทนา — ให้เห็นภาพว่าจริงๆ มันทำงานยังไง
        "chat": [
            ("n", "22:40 น. — ร้านปิดไปแล้ว 2 ชั่วโมง"),
            ("u", "สวัสดีค่ะ ทำสีผมราคาเท่าไหร่คะ"),
            ("b", "สวัสดีค่ะ 😊 ทำสีผมของร้านเรามีดังนี้ค่ะ<br>"
                  "• ทำสีทั้งหัว 1,200฿<br>• ไฮไลท์ 1,800฿<br>• ย้อมโคน 700฿<br>"
                  "<br>สนใจแบบไหนคะ กดดูรูปผลงานได้เลยค่ะ 👇"),
            ("u", "ขอดูไฮไลท์หน่อยค่ะ"),
            ("b", "ได้เลยค่ะ 💇‍♀️ [ส่งแคตตาล็อกรูป 8 แบบ เลื่อนดูได้]<br>"
                  "ชอบแบบไหนกดจองคิวได้เลยนะคะ"),
            ("u", "จองวันเสาร์บ่าย 2 ได้ไหมคะ"),
            ("b", "ได้ค่ะ ✅ ขอชื่อกับเบอร์ติดต่อหน่อยนะคะ"),
            ("u", "แนน 08x-xxx-xxxx ค่ะ"),
            ("b", "จองเรียบร้อยค่ะ 🎉<br>คุณแนน · ไฮไลท์ · เสาร์ 14:00 น.<br>"
                  "เดี๋ยวร้านทักยืนยันอีกทีนะคะ ขอบคุณค่ะ 🙏"),
            ("n", "⚡ ขณะเดียวกัน — LINE เจ้าของร้านเด้งทันที"),
            ("b", "🔔 มีคิวจองใหม่!<br>คุณแนน · ไฮไลท์ 1,800฿<br>เสาร์ 14:00 น. · 08x-xxx-xxxx"),
            ("n", "เจ้าของร้านนอนหลับอยู่ — แต่คิวเข้ามาแล้ว 💰"),
        ],
        "plans": [
            ("Starter", "฿590", "ร้านเล็ก ตอบราคา + ส่งผลงาน"),
            ("Pro ⭐", "฿1,290", "ร้านที่ต้องการรับจองคิวด้วย (นิยมสุด)"),
            ("Business", "฿2,900", "หลายสาขา / หลายช่าง แยกคิวได้"),
        ],
        "faq": [
            ("บอทตอบแทนหมดเลยเหรอ ลูกค้าจะรู้สึกไม่ดีไหม",
             "บอทตอบเฉพาะคำถามซ้ำๆ อย่างราคา รูปผลงาน เวลาเปิด-ปิด จองคิว ครับ "
             "ถ้าลูกค้าถามอะไรที่ต้องให้ช่างตอบ บอทจะส่งต่อให้เจ้าของทันที "
             "จากประสบการณ์ ลูกค้าชอบมากกว่าเดิมด้วยซ้ำ เพราะได้คำตอบทันทีไม่ต้องรอ"),
            ("ต้องมี LINE OA ก่อนไหม ไม่มีทำยังไง",
             "ไม่มีก็ได้ครับ สมัครฟรี ใช้เวลา 10 นาที เราสอนให้ทีละขั้น "
             "หรือถ้ามี LINE OA อยู่แล้วก็เชื่อมของเดิมได้เลย ไม่ต้องสร้างใหม่ ลูกค้าเก่าไม่หาย"),
            ("ราคาเท่าไหร่ มีค่าติดตั้งไหม",
             "เริ่ม ฿590/เดือน ไม่มีค่าติดตั้ง ไม่มีค่าแรกเข้า ยกเลิกได้ทุกเมื่อ ไม่มีสัญญาผูกมัด "
             "แพ็กเกจที่ร้านเสริมสวยเลือกมากสุดคือ Pro ฿1,290 เพราะรับจองคิวได้ด้วย"),
            ("ใช้เวลากี่วันถึงใช้งานได้",
             "2-3 วันครับ นับจากวันที่ส่งเมนูราคากับรูปผลงานมาให้ "
             "เราจะส่งลิงก์ให้ทดลองก่อน พอใจแล้วค่อยเปิดใช้จริง"),
            ("แก้ราคาหรือเพิ่มบริการทีหลังได้ไหม",
             "ได้ตลอดครับ ทักมาบอกได้เลย ไม่คิดเงินเพิ่ม ปกติแก้ให้ภายในวันเดียวกัน"),
            ("มีค่า LINE API เพิ่มไหม",
             "LINE OA มีโควตาข้อความฟรี 300 ข้อความ/เดือน ซึ่งพอสำหรับร้านทั่วไป "
             "ถ้าเกินมีค่าใช้จ่ายฝั่ง LINE เอง เราจะแจ้งก่อนเสมอ ไม่มีบวกเพิ่มจากเรา"),
            ("ร้านผมมีหลายสาขา / หลายช่าง ทำได้ไหม",
             "ได้ครับ แพ็กเกจ Business ฿2,900 แยกคิวตามสาขาหรือตามช่างได้ "
             "ลูกค้าเลือกช่างที่ชอบได้เลย และแต่ละคนเห็นเฉพาะคิวตัวเอง"),
            ("ขอลองก่อนได้ไหม",
             "ได้เลยครับ กดปุ่ม 💇 Demo ด้านบนได้เลย ทักคุยเหมือนเป็นลูกค้าจริง "
             "ไม่ต้องสมัคร ไม่ต้องให้เบอร์ ลองเล่นได้เต็มที่ครับ"),
            ("จองผ่าน Instagram ได้ไหม",
             "ตอนนี้รองรับ LINE และ Facebook Messenger เป็นหลักครับ "
             "ถ้าต้องการเชื่อม Instagram DM เพิ่มเติม คุยรายละเอียดเพิ่มได้เลย"),
            ("ลูกค้าดูราคาก่อนจองได้ไหม",
             "ได้ครับ ตั้ง Rich Menu ปุ่มดูราคา/บริการทั้งหมดไว้ให้กดดูก่อนตัดสินใจจองได้เลย"),
            ("ถ้าร้านมีโปรโมชั่นบ่อยๆ อัปเดตยังไง",
             "แจ้งมาได้เลยครับ ปกติอัปเดตข้อความ/ราคาในบอทให้ภายในวันเดียวกัน ไม่ต้องรอคิวนาน"),
        ],
    },
    "bot-spa": {
        "h1": "รับทำ LINE Bot ร้านสปา & นวด",
        "title": "รับทำ LINE Bot ร้านสปา นวดแผนไทย | รับจองคิวอัตโนมัติ ฿590/เดือน",
        "desc": "บอทตอบแชทร้านสปา นวดแผนไทย นวดน้ำมัน ตอบราคาคอร์ส รับจองคิว เลือกหมอนวด "
                "เตือนก่อนถึงเวลานัด ลูกค้าจองได้แม้ทั้งร้านกำลังติดคอร์สอยู่ ลองฟรีก่อนตัดสินใจ",
        "kw": "บอทร้านสปา, line bot สปา, line oa ร้านนวด, ระบบจองคิวร้านนวด, "
              "บอทจองคิวสปา, แชทบอทนวดแผนไทย, ระบบจองคิวหมอนวด, บอทตอบแชทร้านนวด, "
              "line bot ร้านนวดแผนไทย, ระบบคิวร้านสปา",
        "lead": "มือกำลังนวดอยู่ ตอบแชทไม่ได้ — ให้บอทตอบราคาคอร์ส จองคิว เลือกเวลาแทน ลูกค้าไม่หลุดไปร้านอื่น",
        "points": [
            ("💆", "ตอบราคาคอร์สนวด/สปาอัตโนมัติ"),
            ("📅", "จองคิว เลือกเวลา-หมอนวดได้ในแชท"),
            ("🔔", "เตือนก่อนถึงเวลานัด ลดลูกค้าเทนัด"),
            ("🌿", "Rich Menu เมนูคอร์สสวยงาม กดดูได้เลย"),
        ],
        "sections": [
            {
                "h2": "😩 ทำไมร้านสปา/นวดถึงตอบแชทช้ากว่าธุรกิจอื่น",
                "body": """
<p><strong>มือไม่ว่างจริงๆ</strong> — คอร์สนวดหนึ่งรอบกินเวลา 1-2 ชั่วโมงเต็ม
ระหว่างนั้นไม่มีใครหยิบมือถือได้เลย กว่าจะว่างมาตอบ ลูกค้าจองร้านอื่นไปแล้ว</p>

<p><strong>ลูกค้าสปาตัดสินใจไว</strong> — คนอยากนวดคือคนที่เมื่อยตอนนี้
ถามร้านไหนตอบก่อนก็ไปร้านนั้น ไม่รอคำตอบข้ามชั่วโมง</p>

<p><strong>คิวซ้อนเพราะจดมือ</strong> — รับจองผ่านแชทแล้วจดใส่สมุด
พอลูกค้าหลายคนทักพร้อมกัน เวลาชนกันโดยไม่รู้ตัว เสียลูกค้าทั้งสองคิว</p>

<div class="note">💡 บอทไม่ได้มาแทนหมอนวด — มันมารับแชทตอนที่ทั้งร้านติดคอร์สอยู่
แล้วเก็บคิวให้เป็นระเบียบ ไม่ให้ลูกค้าหลุดมือไปเฉยๆ</div>
""",
            },
            {
                "h2": "🤖 บอทช่วยร้านสปา/นวดตรงไหนบ้าง",
                "body": """
<p><strong>ตอบเมนูคอร์ส + ราคาแทน</strong> — นวดไทย นวดน้ำมัน สครับ แพ็กเกจคู่
ลูกค้าถามแบบไหนบอทก็ดึงราคาจากเมนูจริงของร้านมาตอบทันที</p>

<p><strong>รับจองคิวในแชท</strong> — ลูกค้าเลือกคอร์ส เลือกเวลา ระบุจำนวนคนได้เอง
ระบบบันทึกเป็นระเบียบ แอดมินเห็นคิวใหม่ทันทีโดยไม่ต้องวางมือจากลูกค้าตรงหน้า</p>

<p><strong>เตือนนัดอัตโนมัติ</strong> — แจ้งเตือนลูกค้าก่อนถึงเวลานัด
ลดปัญหาจองแล้วไม่มา ที่ทำให้เตียงว่างฟรีทั้งชั่วโมง</p>

<p><strong>เก็บข้อมูลลูกค้าประจำ</strong> — ใครชอบคอร์สไหน มาบ่อยแค่ไหน
มีข้อมูลพร้อมทำโปรโมชั่นชวนกลับมาใช้บริการ</p>
""",
            },
            {
                "h2": "🛠 เริ่มใช้งานยังไง ต้องเตรียมอะไร",
                "body": """
<p>เตรียม 3 อย่าง: เมนูคอร์ส+ราคา, ตารางเวลาที่รับคิวได้ (จำนวนเตียง/หมอนวด),
คำถามที่ลูกค้าถามบ่อยที่สุด — ส่งมาให้เรา ตั้งค่าเสร็จภายใน 2-3 วัน ทดลองก่อนเปิดใช้จริง</p>
<p>มี LINE OA อยู่แล้วเชื่อมของเดิมได้เลย ลูกค้าเก่าไม่หาย ยังไม่มีก็สมัครฟรีได้ เราสอนให้</p>
""",
            },
        ],
        "chat": [
            ("n", "20:45 น. — หมอนวดทุกคนกำลังติดคอร์ส ไม่มีใครว่างตอบแชท"),
            ("u", "สวัสดีค่ะ นวดน้ำมันคู่ พรุ่งนี้เย็นว่างไหมคะ"),
            ("b", "สวัสดีค่ะ 🌿 นวดน้ำมันอโรม่า 90 นาที คู่ละ 1,590฿ ค่ะ<br>"
                  "พรุ่งนี้เย็นมีคิวว่าง 17:00 กับ 19:30 ค่ะ สะดวกเวลาไหนคะ"),
            ("u", "19:30 ค่ะ"),
            ("b", "ได้ค่ะ ✅ ขอชื่อกับเบอร์ติดต่อหน่อยนะคะ"),
            ("u", "ฝน 08x-xxx-xxxx ค่ะ"),
            ("b", "จองเรียบร้อยค่ะ 🎉<br>คุณฝน · นวดน้ำมันคู่ 90 นาที · พรุ่งนี้ 19:30<br>"
                  "ก่อนถึงเวลานัดระบบจะแจ้งเตือนอีกครั้งนะคะ"),
            ("n", "⚡ แอดมินเห็นคิวใหม่ทันที ไม่ต้องวางมือจากลูกค้าตรงหน้า"),
        ],
        "plans": [
            ("Starter", "฿590", "ตอบราคาคอร์ส/เวลาเปิด + ข้อมูลร้าน"),
            ("Pro ⭐", "฿1,290", "เพิ่มระบบจองคิว + เตือนนัด (นิยมสุด)"),
            ("Business", "฿2,900", "หลายหมอนวด/หลายสาขา แยกคิวได้"),
        ],
        "faq": [
            ("ร้านมีหมอนวดหลายคน แยกคิวแต่ละคนได้ไหม",
             "ได้ครับ แพ็กเกจ Business รองรับแยกคิวรายหมอนวด/รายห้อง "
             "หรือจะรวมเป็นคิวกลางของร้านก็ได้ แล้วแต่วิธีทำงานของร้าน"),
            ("ลูกค้าจองแล้วไม่มา ระบบช่วยอะไรได้บ้าง",
             "ระบบแจ้งเตือนลูกค้าก่อนถึงเวลานัดอัตโนมัติ ช่วยลดอัตราเทนัดได้มาก "
             "และแอดมินเห็นรายการนัดล่วงหน้าทั้งหมด จะโทรยืนยันเฉพาะคิวสำคัญเพิ่มก็ได้"),
            ("มี LINE OA อยู่แล้ว ลูกค้าเก่าจะหายไหม",
             "ไม่หายครับ เชื่อมบอทเข้ากับ LINE OA เดิมได้เลย ลูกค้าเก่าอยู่ครบ "
             "ไม่ต้องย้ายไลน์ใหม่"),
            ("คอร์สเยอะ ราคาหลายแบบ บอทจำไหวไหม",
             "ไหวครับ ใส่เมนูได้ไม่จำกัด ทั้งนวดไทย นวดน้ำมัน สครับ แพ็กเกจคู่ "
             "บอทตอบราคาถูกตัวเสมอเพราะดึงจากเมนูที่ตั้งไว้ตรงๆ ไม่ได้เดา"),
            ("ปรับราคา/เพิ่มโปรโมชั่นทีหลังได้ไหม",
             "ได้ตลอดครับ ทักแจ้งได้เลย ไม่มีค่าใช้จ่ายเพิ่ม ปกติแก้ให้ภายในวันเดียวกัน"),
            ("ราคาเริ่มต้นเท่าไหร่",
             "เริ่ม ฿590/เดือน ไม่มีค่าติดตั้ง ร้านสปาส่วนใหญ่เลือก Pro ฿1,290 "
             "เพราะได้ระบบจองคิว + เตือนนัดด้วย"),
            ("ใช้เวลาติดตั้งกี่วัน",
             "2-3 วัน นับจากวันที่ส่งเมนูคอร์ส ราคา และตารางเวลาที่รับคิวมาให้"),
            ("มี Rich Menu ให้ลูกค้ากดจองเองไหม",
             "มีครับ ตั้งปุ่มลัด ดูคอร์ส-ราคา จองคิว ดูแผนที่ร้าน "
             "ลูกค้ากดได้เลยไม่ต้องพิมพ์อะไร"),
            ("ขอทดลองก่อนได้ไหม",
             "ได้เลยครับ กดเล่นเดโมร้านสปาด้านบนได้เลย เหมือนเป็นลูกค้าจริง ไม่ต้องสมัคร"),
        ],
    },
    "bot-ran-ahan": {
        "h1": "รับทำบอทตอบแชทร้านอาหาร",
        "title": "รับทำบอทร้านอาหาร จองโต๊ะ + สั่งกลับบ้าน | ตอบแชทอัตโนมัติ",
        "desc": "บอทตอบแชทร้านอาหาร คาเฟ่ ส่งเมนู รับจองโต๊ะ รับออเดอร์กลับบ้าน ตอบคำถามที่จอด เวลาเปิด-ปิด อัตโนมัติ 24 ชม.",
        "kw": "บอทร้านอาหาร, จองโต๊ะออนไลน์, ระบบร้านอาหาร, บอทคาเฟ่, รับออเดอร์อัตโนมัติ, "
              "line oa ร้านอาหาร, บอทรับออเดอร์ผ่านไลน์, ระบบจองโต๊ะร้านอาหารราคาถูก, "
              "แชทบอทร้านกาแฟ, เมนูอาหารผ่านไลน์",
        "lead": "ช่วงพีคมือไม่ว่าง — ให้บอทส่งเมนู รับจองโต๊ะ ตอบคำถามซ้ำๆ แทน",
        "points": [
            ("🍽️", "ส่งเมนู + ราคา ให้ลูกค้าดูในแชท"),
            ("🪑", "รับจองโต๊ะ เก็บชื่อ-เบอร์-จำนวนคน-เวลา"),
            ("🥡", "รับออเดอร์กลับบ้าน"),
            ("💬", "ตอบคำถามซ้ำๆ (ที่จอด เวลาเปิด โปร)"),
        ],
        "sections": [
            {
                "h2": "😩 ช่วงพีคร้านอาหาร — ตอนที่เสียลูกค้ามากที่สุด",
                "body": """
<p><strong>ช่วงเที่ยง/เย็น มือไม่ว่างเลย</strong> — ครัวยุ่ง โต๊ะเต็ม พนักงานวิ่งเสิร์ฟ
ไม่มีใครว่างมาตอบแชทถามเมนู ราคา หรือรับจองโต๊ะ</p>

<p><strong>ลูกค้าอยากจองโต๊ะแต่โทรไม่ติด</strong> — ช่วงพีคสายเข้าเยอะ รับไม่ทัน
ลูกค้าโทรไม่ติดก็เปลี่ยนใจไปร้านอื่นที่จองง่ายกว่า</p>

<p><strong>คำถามเดิมทุกวัน</strong> — "มีที่จอดรถไหม" "รับเด็กไหม" "วันนี้เปิดกี่โมง"
พนักงานต้องตอบซ้ำๆ ทั้งที่ควรโฟกัสกับลูกค้าในร้าน</p>

<div class="note">💡 บอทช่วยรับภาระตรงนี้แทน — ส่งเมนู รับจองโต๊ะ ตอบคำถามจุกจิก
ให้พนักงานโฟกัสกับลูกค้าที่อยู่ในร้านได้เต็มที่</div>
""",
            },
            {
                "h2": "🤖 บอทช่วยร้านอาหารตรงไหนบ้าง",
                "body": """
<p><strong>ส่งเมนูพร้อมราคา</strong> — ลูกค้าถาม "มีเมนูอะไรบ้าง" บอทส่งเมนูทั้งหมดให้ดู
เลือกได้เองไม่ต้องรอพนักงานว่าง</p>

<p><strong>รับจองโต๊ะอัตโนมัติ</strong> — เก็บชื่อ เบอร์ จำนวนคน วัน เวลา
แจ้งเตือนร้านทันทีที่มีคนจอง ไม่ต้องรับสายเอง</p>

<p><strong>รับออเดอร์กลับบ้าน</strong> — ลูกค้าสั่งอาหารผ่านแชทได้เลย
ระบุเมนู จำนวน เวลามารับ ครบในที่เดียว</p>
""",
            },
            {
                "h2": "🛠 ติดตั้งใช้เวลาแค่ไหน",
                "body": """
<p>เตรียมเมนู+ราคา, จำนวนโต๊ะที่รับจองได้ต่อรอบ, คำถามที่ลูกค้าถามบ่อย
ส่งมาให้เรา ตั้งค่าเสร็จภายใน 2-3 วัน ทดลองก่อนเปิดใช้จริง</p>
<p>เปลี่ยนเมนู ปรับราคา เพิ่มโปรโมชั่นทีหลังได้ตลอด ไม่มีค่าใช้จ่ายเพิ่ม</p>
""",
            },
        ],
        "chat": [
            ("n", "ศุกร์เย็น — ร้านเต็มทุกโต๊ะ"),
            ("u", "สวัสดีค่ะ ขอจองโต๊ะพรุ่งนี้เย็น 4 คนค่ะ"),
            ("b", "สวัสดีค่ะ 😊 พรุ่งนี้เย็นว่างช่วง 18:00 และ 19:30 น. ค่ะ<br>"
                  "สนใจช่วงไหนคะ"),
            ("u", "ขอ 18:00 ค่ะ"),
            ("b", "ได้ค่ะ ✅ ขอชื่อกับเบอร์ติดต่อหน่อยนะคะ"),
            ("u", "แนน 08x-xxx-xxxx ค่ะ"),
            ("b", "จองเรียบร้อยค่ะ 🎉<br>คุณแนน · โต๊ะ 4 ที่นั่ง · พรุ่งนี้ 18:00 น.<br>"
                  "ขอบคุณที่เลือกร้านเรานะคะ 🙏"),
            ("n", "⚡ ทางร้านเห็นการจองใหม่ทันที"),
            ("b", "🔔 มีการจองโต๊ะใหม่! คุณแนน · 4 ที่นั่ง · พรุ่งนี้ 18:00 น."),
            ("n", "พนักงานเตรียมโต๊ะไว้ล่วงหน้าได้เลย ไม่ต้องรับสาย"),
        ],
        "plans": [
            ("Starter", "฿590", "ส่งเมนู + ตอบคำถามพื้นฐาน"),
            ("Pro ⭐", "฿1,290", "เพิ่มรับจองโต๊ะ + รับออเดอร์กลับบ้าน (นิยมสุด)"),
            ("Business", "฿2,900", "หลายสาขา แยกคิว/โต๊ะแต่ละสาขาได้"),
        ],
        "faq": [
            ("รับจองโต๊ะได้กี่โต๊ะพร้อมกัน",
             "ไม่จำกัดครับ ตั้งค่าตามจำนวนโต๊ะจริงของร้าน ระบบกันโต๊ะชนกันอัตโนมัติ"),
            ("รับออเดอร์กลับบ้านผ่านบอทได้เลยไหม",
             "ได้ครับ อยู่ในแพ็กเกจ Pro ขึ้นไป ลูกค้าสั่งอาหาร ระบุเวลามารับได้ในแชทเดียว"),
            ("เปลี่ยนเมนูบ่อยๆ ได้ไหม",
             "ได้ตลอดครับ ทักแจ้งได้เลย ไม่มีค่าใช้จ่ายเพิ่ม ปกติแก้ให้ภายในวันเดียวกัน"),
            ("ราคาเริ่มต้นเท่าไหร่",
             "เริ่ม ฿590/เดือน ไม่มีค่าติดตั้ง ยกเลิกได้ทุกเมื่อ"),
            ("ใช้เวลาติดตั้งกี่วัน",
             "2-3 วัน นับจากวันที่ส่งเมนูและข้อมูลร้านมาให้ครบ"),
            ("รองรับหลายสาขาไหม",
             "รองรับครับ แพ็กเกจ Business แยกการจองและเมนูตามแต่ละสาขาได้"),
            ("ขอทดลองก่อนได้ไหม",
             "ได้เลยครับ กดดูตัวอย่างระบบจริงด้านบนได้เลย ไม่ต้องสมัคร"),
            ("รับออเดอร์แบบมีรูปเมนูได้ไหม",
             "ได้ครับ ใช้ Flex Message โชว์เมนูพร้อมรูปสวยงามในแชท ลูกค้ากดเลือกได้เลย "
             "ไม่ต้องพิมพ์ชื่อเมนู"),
            ("เชื่อมกับระบบสั่งอาหารเดลิเวอรีที่มีอยู่ได้ไหม",
             "เชื่อมได้บางส่วนครับ ขึ้นอยู่กับว่าระบบเดิมเปิด API ให้เชื่อมหรือไม่ "
             "แนะนำให้ปรึกษารายละเอียดก่อนเริ่มทำ"),
            ("ใช้กับร้านที่ไม่มีหน้าร้าน (คลาวด์คิทเช่น) ได้ไหม",
             "ได้ครับ เหมาะมากเพราะลูกค้าสั่งผ่านแชทได้โดยตรง ไม่ต้องพึ่งแอปเดลิเวอรีอย่างเดียว"),
        ],
    },
    "n8n-automation": {
        "h1": "รับทำ n8n Automation + AI",
        "title": "รับทำ n8n Automation + AI Agent | ลดงานซ้ำซาก แจ้งเตือน LINE",
        "desc": "รับสร้างระบบ automation ด้วย n8n + AI (Claude) เชื่อม Google Sheet, LINE, API ลดงาน manual แจ้งเตือนอัตโนมัติ เริ่ม ฿1,500",
        "kw": "n8n, automation, รับทำ automation, ระบบอัตโนมัติ, make.com, zapier, ai agent, rpa, "
              "รับทำ workflow automation, เชื่อม google sheet กับ line, ระบบแจ้งเตือนอัตโนมัติ, "
              "ai agent ทำงานแทนคน, รับวาง n8n self-hosted",
        "lead": "เปลี่ยนงานซ้ำซากให้เป็นระบบที่ AI คิดและตัดสินใจให้ — ทำงานแทนคุณ 24 ชม.",
        "points": [
            ("🔄", "เชื่อม Google Form/Sheet → LINE/Email อัตโนมัติ"),
            ("🤖", "AI (Claude) วิเคราะห์และสรุปข้อมูลให้"),
            ("🕸️", "ดักจับข้อมูลจากเว็บ/API → ส่งรายงานเข้า LINE"),
            ("⚠️", "แจ้งเตือน error + retry อัตโนมัติ"),
        ],
        "sections": [
            {
                "h2": "😩 งานซ้ำซากที่กินเวลาทุกวันโดยไม่รู้ตัว",
                "body": """
<p><strong>Copy-paste ข้อมูลข้ามระบบ</strong> — ข้อมูลจาก Google Form ต้องเอาไปกรอกใน Sheet
แล้วเอาไปแจ้งทีมใน LINE อีกที ทำมือทุกครั้ง เสียเวลาและพลาดง่าย</p>

<p><strong>เช็คข้อมูล/สต็อก/ราคาด้วยมือ</strong> — ต้องเข้าไปเช็คเว็บหรือระบบซ้ำๆ ทุกวัน
เพื่อดูว่ามีอะไรเปลี่ยนแปลงบ้าง ทั้งที่งานนี้ให้ระบบทำแทนได้</p>

<p><strong>แจ้งเตือนทีมช้า</strong> — เหตุการณ์สำคัญเกิดขึ้นแล้วแต่กว่าจะมีคนเห็นและแจ้งทีม
ผ่านไปหลายชั่วโมง โอกาสตอบสนองทันเวลาก็หายไป</p>

<div class="note">💡 งานพวกนี้ไม่ต้องใช้คนทำซ้ำทุกวัน — เขียนระบบ automation ครั้งเดียว
ให้มันทำงานแทนตลอดไป แจ้งเตือนเฉพาะตอนที่คนต้องตัดสินใจจริงๆ</div>
""",
            },
            {
                "h2": "🤖 n8n + AI Agent ช่วยอะไรได้บ้าง",
                "body": """
<p><strong>เชื่อมระบบต่างๆ เข้าด้วยกัน</strong> — Google Form/Sheet, LINE, Email, API ภายนอก
ไหลข้อมูลถึงกันอัตโนมัติ ไม่ต้อง copy-paste มือ</p>

<p><strong>AI วิเคราะห์และสรุปให้</strong> — ใช้ Claude อ่านข้อมูลที่เข้ามา สรุปประเด็นสำคัญ
หรือแม้แต่ตัดสินใจเบื้องต้นตามเงื่อนไขที่ตั้งไว้ ก่อนส่งรายงานเข้า LINE</p>

<p><strong>ดักจับความเปลี่ยนแปลงอัตโนมัติ</strong> — เฝ้าดูเว็บ/API แทนคน
พอมีอะไรเปลี่ยนแปลงที่ตรงเงื่อนไข ส่งแจ้งเตือนเข้า LINE ทันที ไม่ต้องรอใครมาเช็ค</p>

<p><strong>จัดการ error ให้เอง</strong> — ถ้าขั้นตอนไหนล้มเหลว ระบบ retry อัตโนมัติ
และแจ้งเตือนถ้ายังแก้ไม่ได้ ไม่ปล่อยให้งานหายไปเงียบๆ</p>
""",
            },
            {
                "h2": "🛠 เริ่มต้นยังไง",
                "body": """
<p>เล่าให้เราฟังว่างานซ้ำซากที่อยากให้ระบบทำแทนคืออะไร มีระบบ/แหล่งข้อมูลอะไรที่ต้องเชื่อมกันบ้าง
เราจะประเมินและออกแบบ workflow ให้ ใช้เวลาตั้งค่า 2-5 วันแล้วแต่ความซับซ้อน</p>
<p>ทดลองใช้งานจริงก่อน ปรับแก้เงื่อนไขได้จนกว่าจะตรงกับที่ต้องการ</p>
""",
            },
        ],
        "chat": [
            ("n", "ทุกเช้า 8 โมง — ระบบทำงานให้อัตโนมัติ"),
            ("u", "มีลูกค้ากรอกฟอร์มสนใจสินค้าเข้ามาใหม่"),
            ("b", "🤖 ตรวจพบข้อมูลใหม่ใน Google Form"),
            ("b", "📊 บันทึกลง Sheet เรียบร้อย + วิเคราะห์ด้วย AI แล้ว"),
            ("b", "🔔 สรุปส่งเข้า LINE ทีมขาย:<br>"
                  "ลูกค้า: คุณแนน · สนใจ: แพ็กเกจ Pro<br>"
                  "งบประมาณ: 1,000-1,500฿/เดือน · ความเร่งด่วน: สูง"),
            ("n", "ทีมขายเห็นทันที ไม่ต้องเปิด Sheet เช็คเอง"),
            ("u", "(ตัวอย่างอีกเคส) ราคาสินค้าคู่แข่งเปลี่ยนบนเว็บ"),
            ("b", "🤖 ระบบดักจับความเปลี่ยนแปลงบนเว็บที่ตั้งเฝ้าไว้"),
            ("b", "🔔 แจ้งเตือน: ราคาคู่แข่งลดลง 10% — ส่งเข้า LINE ทีมทันที"),
        ],
        "plans": [
            ("Starter", "฿1,500", "Automation 1 workflow (เช่น Form → LINE)"),
            ("Pro ⭐", "฿3,500", "หลาย workflow + AI วิเคราะห์/สรุปข้อมูล (นิยมสุด)"),
            ("Business", "฿7,900", "ระบบซับซ้อน หลายระบบเชื่อมกัน + ดูแลต่อเนื่อง"),
        ],
        "faq": [
            ("n8n คืออะไร ต่างจาก Zapier/Make ยังไง",
             "n8n คือเครื่องมือสร้างระบบอัตโนมัติเชื่อมต่อแอปต่างๆ เข้าด้วยกัน คล้าย Zapier/Make "
             "แต่ยืดหยุ่นกว่า ปรับแต่ง logic ซับซ้อนได้มากกว่า และรวม AI Agent เข้าไปในขั้นตอนได้โดยตรง"),
            ("ต้องมีความรู้เขียนโค้ดไหม",
             "ไม่ต้องครับ ฝั่งคุณแค่บอกว่าต้องการให้ระบบทำอะไร เราออกแบบและตั้งค่า workflow ให้ทั้งหมด"),
            ("เชื่อมกับระบบที่มีอยู่แล้วได้ไหม",
             "ได้ครับ n8n เชื่อมต่อได้กับแอป/API ส่วนใหญ่ เช่น Google Workspace, LINE, Facebook, "
             "ฐานข้อมูล, ระบบบัญชี และ API ที่เขียนขึ้นเอง"),
            ("ราคาขึ้นอยู่กับอะไร",
             "ขึ้นอยู่กับความซับซ้อนของ workflow และจำนวนระบบที่ต้องเชื่อมกัน "
             "เริ่มต้น ฿1,500 สำหรับ workflow เดียว ไปจนถึง Business สำหรับระบบที่ซับซ้อนหลายส่วน"),
            ("ใช้เวลาสร้างนานแค่ไหน",
             "2-5 วันแล้วแต่ความซับซ้อน งานง่ายๆ เช่น Form → LINE ทำเสร็จได้ใน 2 วัน"),
            ("ถ้าระบบ error จะรู้ได้ยังไง",
             "ระบบ retry อัตโนมัติก่อน ถ้ายังไม่สำเร็จจะแจ้งเตือนเข้า LINE ทันที ไม่ปล่อยให้งานหายเงียบๆ"),
            ("แก้ไข workflow ทีหลังได้ไหม",
             "ได้ครับ ปรับเงื่อนไข เพิ่ม/ลดขั้นตอนทีหลังได้ตลอด มีค่าใช้จ่ายตามความซับซ้อนของงานที่แก้"),
            ("ขอคุยรายละเอียดงานก่อนได้ไหม",
             "ได้เลยครับ ทักมาอธิบายงานที่ต้องการ เราจะประเมินและเสนอแนวทางให้ก่อนเริ่มทำ"),
            ("ใช้ n8n แบบ self-hosted ได้ไหม",
             "ได้ครับ วางระบบ n8n แบบ self-hosted บนเซิร์ฟเวอร์ของคุณเองก็ได้ "
             "ถ้าต้องการควบคุมข้อมูลเต็มรูปแบบ หรือจะใช้ cloud ของเราก็ได้เช่นกัน"),
            ("ต่างจากการจ้างโปรแกรมเมอร์เขียนเองยังไง",
             "n8n ทำได้เร็วกว่าและถูกกว่าการเขียนโค้ดตั้งแต่ศูนย์มาก เพราะมี node สำเร็จรูป "
             "เชื่อมต่อระบบส่วนใหญ่ให้แล้ว เหมาะกับ workflow ที่ไม่ซับซ้อนระดับ enterprise"),
            ("มีระบบแจ้งเตือนถ้า workflow พังไหม",
             "มีครับ ตั้งค่าแจ้งเตือนเข้า LINE ทันทีถ้า workflow ไหนล้มเหลวหรือหยุดทำงาน "
             "ไม่ต้องคอยเข้าไปเช็คเอง"),
        ],
    },
    "portfolio-website": {
        "h1": "รับทำเว็บไซต์ Portfolio สมัครงาน",
        "title": "รับทำเว็บไซต์ Portfolio สมัครงาน อ่านง่าย ทันสมัย | เริ่ม ฿1,200",
        "desc": "รับทำเว็บไซต์ Portfolio สำหรับสมัครงาน/แนะนำตัว จัดวางข้อมูลอ่านง่าย ดีไซน์ทันสมัยแบบมืออาชีพ ปรับให้ตรงกับสายงานที่สมัคร ส่งงาน 3-5 วัน",
        "kw": "ทำเว็บ portfolio สมัครงาน, เว็บไซต์ resume ส่วนตัว, รับทำเว็บพอร์ตโฟลิโอ, portfolio website, ทำเว็บแนะนำตัว, เว็บสมัครงานออนไลน์, ทำเว็บส่วนตัวราคาถูก",
        "lead": "เว็บไซต์ Portfolio ที่เปิดดูได้ทันทีจากลิงก์ อ่านง่าย ดีไซน์ทันสมัย แต่ยังดูมืออาชีพน่าเชื่อถือ — ไม่ใช่แค่ไฟล์ PDF",
        "points": [
            ("📐", "จัดวางข้อมูลเป็นระบบ อ่านง่าย เข้าใจได้ในไม่กี่วินาที"),
            ("✨", "ดีไซน์ทันสมัยแบบ Gen Z แต่ไม่ใส่ลูกเล่นเกินจำเป็น"),
            ("🎯", "ปรับให้เหมาะกับสายงานที่คุณสมัคร ไม่ใช่เทมเพลตสำเร็จรูป"),
            ("📱", "รองรับมือถือ 100% เปิดจากมือถือก็สวย"),
        ],
        "price_line": "เริ่มต้น ฿1,200 (จ่ายครั้งเดียว)",
        "price_note": "ไม่มีค่ารายเดือน · ส่งไฟล์ + ลิงก์พร้อมใช้ · ปรับแก้ได้ตามแพ็กเกจ",
        "price_value": "1200",
        "plans_label": "ราคา",
        "og_tagline": "เว็บพร้อมใช้ใน 3-5 วัน",
        "og_sub": "จัดวางข้อมูลอ่านง่าย ดีไซน์ทันสมัย ปรับให้ตรงกับสายงานที่สมัคร",
        "og_price_pill": "เริ่ม ฿1,200",
        "cta_url": "https://fastwork.co/byob/TtC8gpKfYN",
        "cta_label": "ดูแพ็กเกจ/สั่งซื้อบน FastWork →",
        "sections": [
            {
                "h2": "😩 ทำไมเรซูเม่แบบ PDF อย่างเดียวไม่พอแล้ว",
                "body": """
<p><strong>HR เปิดดูแค่ไม่กี่วินาที</strong> — ไฟล์ PDF หน้าตาเดิมๆ ต้องเลื่อนอ่านทีละหน้า
ถ้าจัดวางไม่ดี ข้อมูลสำคัญอาจถูกมองข้ามไปเลยตั้งแต่ 5 วินาทีแรก</p>

<p><strong>เปิดจากมือถือไม่สะดวก</strong> — คนเปิดดูใบสมัครจากมือถือเยอะขึ้นเรื่อยๆ
แต่ PDF ส่วนใหญ่ไม่ได้ออกแบบมาให้อ่านง่ายบนจอเล็ก ต้องซูมเข้าซูมออกตลอด</p>

<p><strong>ไม่มีอะไรให้จดจำ</strong> — เรซูเม่หน้าตาเหมือนกันหมดแยกไม่ออกว่าใครเป็นใคร
เว็บ Portfolio ที่ออกแบบมาให้ตรงตัวตนคุณ ช่วยให้จำได้และดูน่าเชื่อถือกว่า</p>

<div class="note">💡 เว็บ Portfolio ไม่ได้มาแทนเรซูเม่ — มันมาเสริมให้ผู้พิจารณาเห็นตัวตนคุณชัดขึ้น
ก่อนตัดสินใจนัดสัมภาษณ์</div>
""",
            },
            {
                "h2": "🎨 เว็บ Portfolio ของเราต่างจากเทมเพลตทั่วไปยังไง",
                "body": """
<p><strong>ไม่ใช่เทมเพลตสำเร็จรูป</strong> — ออกแบบให้ตรงกับตัวตนและสายงานที่คุณสมัคร
ไม่ใช่แค่เปลี่ยนชื่อในเทมเพลตเดิมที่ใครก็ใช้ซ้ำกันได้</p>

<p><strong>จัดลำดับข้อมูลตามหลัก UX</strong> — เรียงเนื้อหาให้คนอ่านเจอสิ่งสำคัญก่อนเสมอ
ไม่ใช่ยัดทุกอย่างไว้หน้าเดียวจนอ่านยาก</p>

<p><strong>ใช้ได้กว้างกว่าแค่สมัครงาน</strong> — ปรับใช้เป็นเว็บแนะนำตัวสำหรับฟรีแลนซ์
หรือธุรกิจส่วนตัวก็ได้ในโครงสร้างเดียวกัน</p>
""",
            },
            {
                "h2": "🛠 เริ่มใช้งานยังไง",
                "body": """
<p><strong>เตรียมแค่:</strong> ประวัติ/ผลงานที่มีอยู่แล้ว (ไม่ต้องเรียบเรียงเองก่อนส่งมา)
และสายงานที่กำลังจะสมัคร</p>
<p><strong>ขั้นตอน:</strong> ส่งข้อมูลมา → ออกแบบ+พัฒนา → ส่งลิงก์พรีวิวให้ดูก่อน →
ปรับแก้ตามที่ต้องการ → ส่งไฟล์ + ลิงก์พร้อมใช้ ใช้เวลารวม 3-5 วันทำการ</p>
""",
            },
        ],
        "chat": [
            ("n", "กำลังหางานสาย Content Marketing"),
            ("u", "อยากได้เว็บ Portfolio อ่านง่าย ทันสมัย ราคาเท่าไหร่ครับ"),
            ("b", "เริ่มต้น 1,200 บาทครับ 😊 ส่งประวัติ/ผลงานที่มีมาได้เลย "
                  "ออกแบบให้ตรงกับสายงานที่สมัคร"),
            ("u", "ส่งงานไวไหมครับ"),
            ("b", "3-5 วันทำการครับ ระหว่างทำมีลิงก์พรีวิวให้ดูก่อนด้วย ปรับแก้ได้จนพอใจ"),
            ("n", "⚡ 4 วันต่อมา — ลิงก์เว็บพร้อมใช้งาน"),
            ("b", "เว็บพร้อมแล้วครับ 🎉 เปิดจากมือถือก็สวย ส่งแนบไปกับใบสมัครได้เลย"),
        ],
        "plans": [
            ("Basic", "฿1,200", "หน้าเดียว (One-page) ครบทุกส่วนสำคัญ"),
            ("Standard ⭐", "฿2,500", "เพิ่มหลายหน้า + ตั้งค่าโดเมนของตัวเอง (นิยมสุด)"),
            ("Premium", "฿4,500", "ออกแบบพิเศษเฉพาะคุณ + ปรับไม่จำกัดใน 30 วัน"),
        ],
        "faq": [
            ("ต้องส่งข้อมูลอะไรให้บ้าง",
             "ส่งประวัติ/ผลงานที่มีอยู่แล้ว พร้อมบอกสายงานที่จะสมัคร "
             "ไม่ต้องเรียบเรียงเองก่อนส่งมาก็ได้ เดี๋ยวช่วยจัดลำดับให้อ่านง่ายขึ้น"),
            ("ไม่มีผลงานเยอะ ทำได้ไหม",
             "ได้ครับ ออกแบบให้เน้นจุดแข็งที่มี เช่น ทักษะ การศึกษา หรือโปรเจกต์เล็กๆ ที่เคยทำ "
             "ไม่จำเป็นต้องมีพอร์ตใหญ่มาก่อน"),
            ("ได้โดเมนของตัวเองไหม",
             "แพ็กเกจ Standard ขึ้นไปช่วยตั้งค่าโดเมนให้ (เช่น yourname.com) "
             "ถ้าไม่ต้องการโดเมนก็ใช้ลิงก์ที่ให้ได้ฟรีเลย"),
            ("แก้ไขทีหลังได้ไหม",
             "ได้ครับ ตามจำนวนครั้งในแต่ละแพ็กเกจ หลังจากนั้นมีค่าใช้จ่ายเพิ่มเติมเล็กน้อยตามความซับซ้อน"),
            ("ใช้เวลาทำนานแค่ไหน",
             "3-5 วันทำการ นับจากวันที่ได้ข้อมูล/ผลงานครบ"),
            ("เหมาะกับสายงานไหนบ้าง",
             "ทุกสายงานครับ ทั้งสาย Creative, Marketing, Developer, Designer "
             "หรือใครที่อยากมีเว็บแนะนำตัวส่วนตัวก็ได้"),
            ("มีค่าใช้จ่ายรายเดือนไหม",
             "ไม่มีครับ จ่ายครั้งเดียวจบ ยกเว้นถ้าเลือกจดโดเมน/โฮสต์เอง "
             "ซึ่งเป็นค่าใช้จ่ายปีละเล็กน้อยจากผู้ให้บริการโดเมนโดยตรง ไม่ใช่ค่าใช้จ่ายกับเรา"),
            ("ขอดูตัวอย่างก่อนได้ไหม",
             "ได้เลยครับ มีตัวอย่างจริงให้ดูก่อนตัดสินใจ ทักมาขอลิงก์ตัวอย่างได้เลย"),
        ],
    },
}


def _rich_blocks(p: dict) -> tuple:
    """
    เนื้อหาลึกเฉพาะหน้า — มีเฉพาะหน้าที่เขียนจริงจังแล้ว
    หน้าที่ยังไม่มี key พวกนี้จะ render แบบเดิม (ไม่พัง)
    """
    # 1) เนื้อหาบทความ (ตอบคำถามจริงของลูกค้า ไม่ใช่โฆษณา)
    secs = "".join(
        f"<h2>{s['h2']}</h2>{s['body']}" for s in p.get("sections", [])
    )

    # 2) ตัวอย่างบทสนทนาจริง — ให้เห็นภาพว่าบอททำงานยังไง
    chat = ""
    if p.get("chat"):
        bubbles = "".join(
            f'<div class="msg {who}">{txt}</div>' for who, txt in p["chat"]
        )
        chat = (f'<h2>💬 ลูกค้าทักมาตอน 4 ทุ่ม — บอทตอบให้แบบนี้</h2>'
                f'<div class="chat">{bubbles}</div>')

    # 3) ตารางราคา
    tbl = ""
    if p.get("plans"):
        rows = "".join(
            f'<tr><td><b>{n}</b></td><td class="pr">{pr}</td><td>{d}</td></tr>'
            for n, pr, d in p["plans"]
        )
        plans_label = p.get("plans_label", "ราคา/เดือน")
        tbl = ('<h2>💰 ราคา</h2><table class="tb">'
               f'<tr><th>แพ็กเกจ</th><th>{plans_label}</th><th>เหมาะกับ</th></tr>'
               f'{rows}</table>')

    # 4) FAQ + JSON-LD FAQPage (ช่วยให้ Google โชว์คำถามใต้ผลค้นหา)
    faq_html, faq_ld = "", ""
    if p.get("faq"):
        items = "".join(
            f'<div class="q">{q}</div><div class="a">{a}</div>' for q, a in p["faq"]
        )
        faq_html = f'<h2>❓ คำถามที่เจ้าของร้านถามบ่อย</h2><div class="faq">{items}</div>'
        qa = ",".join(
            json.dumps({
                "@type": "Question", "name": q,
                "acceptedAnswer": {"@type": "Answer", "text": re.sub(r"<[^>]+>", "", a)},
            }, ensure_ascii=False)
            for q, a in p["faq"]
        )
        faq_ld = ('<script type="application/ld+json">'
                  f'{{"@context":"https://schema.org","@type":"FAQPage","mainEntity":[{qa}]}}'
                  '</script>')
    return secs, chat, tbl, faq_html, faq_ld


# slug ของหน้า SEO → biz_type ที่ตรงกัน (ใช้พรีเซ็ตฟอร์ม /botkit#order ให้ตรงบริบทที่ลูกค้ามาจาก)
SEO_SLUG_BIZ = {
    "line-bot": "general", "bot-jongkiw": "booking", "chatbot-clinic": "clinic",
    "bot-ran-serm-suay": "beauty", "bot-ran-ahan": "restaurant", "n8n-automation": "automation",
    "line-bot-raka": "general", "bot-spa": "spa",
}

# สีประจำหน้า (ac = สีเน้น, ink = สีตัวอักษรบนปุ่มสีเน้น, glow = แสงเรืองพื้นหลัง)
# ทำไมแยกสี: 6 หน้าเคยหน้าตาเหมือนกันหมดจนแยกไม่ออก ให้แต่ละธุรกิจมีสีของตัวเอง
# ทำไมเก็บ rgba สำเร็จรูป: เลี่ยง color-mix() ใน CSS ที่เบราว์เซอร์เก่าไม่รองรับ
SEO_ACCENT = {
    "line-bot":          ("#00e47a", "#03130b", "rgba(0,228,122,.13)"),
    "bot-jongkiw":       ("#38bdf8", "#04131c", "rgba(56,189,248,.13)"),
    "chatbot-clinic":    ("#22d3ee", "#04151a", "rgba(34,211,238,.13)"),
    "bot-ran-serm-suay": ("#f472b6", "#1a0512", "rgba(244,114,182,.13)"),
    "bot-ran-ahan":      ("#fb923c", "#1a0c02", "rgba(251,146,60,.13)"),
    "n8n-automation":    ("#a78bfa", "#100726", "rgba(167,139,250,.13)"),
    "portfolio-website": ("#fbbf24", "#1a1204", "rgba(251,191,36,.13)"),
    "line-bot-raka":     ("#a3e635", "#101803", "rgba(163,230,53,.13)"),
    "bot-spa":           ("#2dd4bf", "#03151a", "rgba(45,212,191,.13)"),
}
SEO_ACCENT_DEFAULT = ("#00e47a", "#03130b", "rgba(0,228,122,.13)")


def _seo_page(slug: str) -> str:
    p = SEO_PAGES[slug]
    ac, ac_ink, glow = SEO_ACCENT.get(slug, SEO_ACCENT_DEFAULT)
    og_img = f"{BASE_URL}/static/og/{slug}.png"   # ต้องเป็น URL เต็ม ไม่งั้น FB อ่านไม่เจอ
    breadcrumb_ld = (
        '<script type="application/ld+json">'
        + json.dumps({
            "@context": "https://schema.org", "@type": "BreadcrumbList",
            "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": "หน้าแรก", "item": BASE_URL},
                {"@type": "ListItem", "position": 2, "name": p["h1"], "item": f"{BASE_URL}/{slug}"},
            ],
        }, ensure_ascii=False)
        + "</script>"
    )
    pts = "".join(
        f'<div class="card"><span class="ic">{icon}</span><b>{txt}</b></div>'
        for icon, txt in p["points"]
    )
    botkit_url = f"/botkit?biz={SEO_SLUG_BIZ.get(slug, '')}#order" if SEO_SLUG_BIZ.get(slug) else "/botkit"
    # ราคา/ปุ่ม CTA ปรับต่อหน้าได้ (ดีฟอลต์ = ค่าเดิมของ 6 หน้าแรกที่เป็นแพ็กเกจรายเดือน ฿590 ทุกตัวอักษร)
    cta_url = p.get("cta_url", botkit_url)
    cta_label = p.get("cta_label", "ดูแพ็กเกจทั้งหมด →")
    price_line = p.get("price_line", "เริ่มต้น ฿590/เดือน")
    price_note = p.get("price_note", "ไม่มีค่าติดตั้ง · ยกเลิกได้ทุกเมื่อ · ไม่ผูกมัด")
    price_value = p.get("price_value", "590")
    secs, chat, tbl, faq_html, faq_ld = _rich_blocks(p)
    # Service JSON-LD: สร้างผ่าน json.dumps กัน escape พัง (แบบเดียวกับ breadcrumb)
    # hasOfferCatalog ดึงจากตารางราคาจริงของหน้า (p["plans"]) — ราคาเลยตรงกับที่ตาเห็นเสมอ
    catalog_offers = []
    for _pname, _pprice, _pfit in p.get("plans", []):
        _digits = re.sub(r"[^0-9]", "", _pprice)
        if _digits:
            catalog_offers.append({
                "@type": "Offer", "name": _pname.replace("⭐", "").strip(),
                "price": _digits, "priceCurrency": "THB", "description": _pfit,
            })
    service_obj = {
        "@context": "https://schema.org", "@type": "Service",
        "name": p["h1"], "serviceType": p["h1"], "description": p["desc"],
        "url": f"{BASE_URL}/{slug}", "image": og_img,
        "areaServed": {"@type": "Country", "name": "Thailand"},
        "provider": {"@type": "Person", "name": "Jark",
                     "jobTitle": "LINE Bot & AI Agent Developer"},
        "offers": {"@type": "Offer", "price": price_value, "priceCurrency": "THB"},
    }
    if catalog_offers:
        service_obj["hasOfferCatalog"] = {
            "@type": "OfferCatalog", "name": "แพ็กเกจและราคา",
            "itemListElement": catalog_offers,
        }
    service_ld = ('<script type="application/ld+json">'
                  + json.dumps(service_obj, ensure_ascii=False) + "</script>")
    # ลิงก์ลงหน้าเทียบราคา (internal link) — ทุกหน้ายกเว้นหน้า line-bot-raka เอง
    price_link = ("" if slug == "line-bot-raka" else
                  '<br><a href="/line-bot-raka">เทียบราคาละเอียดทุกแพ็กเกจ →</a>')
    demos = "".join(
        f'<a class="d" href="/demo/{k}" target="_blank">{v["emoji"]} {v["biz_name"]}</a>'
        for k, v in _load_demo_configs().items()
    )
    # ลิงก์ไปหน้าอื่น (internal linking ช่วย SEO)
    others = "".join(
        f' · <a href="/{k}">{v["h1"]}</a>'
        for k, v in SEO_PAGES.items() if k != slug
    )
    return f"""<!DOCTYPE html><html lang="th"><head>
<meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1">
{_gtag_snippet()}<title>{p['title']}</title>
<meta name="description" content="{p['desc']}">
<meta name="keywords" content="{p['kw']}">
<link rel="canonical" href="{BASE_URL}/{slug}">
<meta name="robots" content="index, follow">
<meta name="theme-color" content="{ac}">
<meta property="og:type" content="website">
<meta property="og:locale" content="th_TH">
<meta property="og:site_name" content="BotKit by Jark">
<meta property="og:title" content="{p['title']}">
<meta property="og:description" content="{p['desc']}">
<meta property="og:url" content="{BASE_URL}/{slug}">
<meta property="og:image" content="{og_img}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{p['title']}">
<meta name="twitter:description" content="{p['desc']}">
<meta name="twitter:image" content="{og_img}">
{service_ld}
{faq_ld}
{breadcrumb_ld}
<style>
:root{{--ac:{ac};--ink:{ac_ink};--glow:{glow};
      --surface:linear-gradient(160deg,#101a2e,#0b1223);--line:#1e2a45}}
*{{margin:0;padding:0;box-sizing:border-box;font-family:'Segoe UI',system-ui,Tahoma,sans-serif}}
/* พื้นหลัง: แสงเรืองสีประจำหน้า 2 จุดบนหัวหน้า ไล่เข้มลงล่าง — CSS ล้วน ไม่มีไฟล์รูป */
body{{color:#e6edf8;line-height:1.75;background:
  radial-gradient(900px 520px at 12% -10%,var(--glow),transparent 60%),
  radial-gradient(760px 440px at 92% 6%,rgba(43,58,143,.20),transparent 62%),
  linear-gradient(#070b18,#05070f);
  background-attachment:fixed}}
.w{{max-width:760px;margin:0 auto;padding:52px 22px 72px}}
h1{{font-size:clamp(27px,5vw,39px);font-weight:800;margin-bottom:16px;line-height:1.32;letter-spacing:-.3px}}
h1 span{{color:var(--ac)}}
.lead{{font-size:17.5px;color:#a8b8d6;margin-bottom:28px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:24px 0 30px}}
.card{{background:var(--surface);border:1px solid var(--line);border-radius:16px;padding:22px;
      box-shadow:0 10px 30px rgba(0,0,0,.28)}}
.card .ic{{font-size:24px;margin-bottom:10px;display:block}}
.card b{{display:block;font-size:15.5px;color:#fff;line-height:1.5;font-weight:700}}
@media (max-width:520px){{.grid{{grid-template-columns:1fr}}}}
h2{{font-size:21px;color:#fff;margin:44px 0 14px;padding-left:13px;
   border-left:4px solid var(--ac);border-radius:2px;line-height:1.45}}
p{{color:#cbd6ea;font-size:16.5px;margin:14px 0}}
strong{{color:var(--ac)}}
p a,.note a{{color:var(--ac);text-decoration:underline;text-underline-offset:3px}}
.demos{{display:flex;gap:10px;flex-wrap:wrap;margin:16px 0 30px}}
.d{{background:var(--surface);border:1px solid var(--line);border-radius:12px;padding:12px 16px;
   text-decoration:none;color:#e6edf8;font-weight:600;font-size:14px;
   transition:border-color .18s,transform .18s}}
.d:hover{{border-color:var(--ac);transform:translateY(-1px)}}
.cta{{display:inline-block;background:var(--ac);color:var(--ink);padding:16px 34px;border-radius:12px;
     font-weight:800;text-decoration:none;font-size:16px;margin-top:8px;
     box-shadow:0 8px 26px var(--glow);transition:transform .18s,box-shadow .18s}}
.cta:hover{{transform:translateY(-1px);box-shadow:0 12px 32px var(--glow)}}
.price{{background:var(--surface);border:1px solid var(--line);border-radius:16px;padding:20px;margin:26px 0;
       box-shadow:0 10px 30px rgba(0,0,0,.28)}}
.price b{{color:var(--ac);font-size:22px}}
.price a{{color:var(--ac);text-decoration:none;font-size:14.5px;font-weight:600}}
.price a:hover{{text-decoration:underline}}
footer{{margin-top:48px;padding-top:24px;border-top:1px solid var(--line);color:#6a7b9d;font-size:13px;line-height:1.9}}
footer a{{color:var(--ac);text-decoration:none}}
footer a:hover{{text-decoration:underline}}
/* ตัวอย่างแชท */
.chat{{background:var(--surface);border:1px solid var(--line);border-radius:16px;padding:18px;margin:18px 0;
      box-shadow:0 10px 30px rgba(0,0,0,.28)}}
.msg{{max-width:80%;padding:11px 15px;border-radius:14px;margin:9px 0;font-size:15px;line-height:1.6}}
.msg.u{{background:#1f2b47;color:#e6edf8;margin-left:auto;border-bottom-right-radius:4px}}
.msg.b{{background:var(--ac);color:var(--ink);border-bottom-left-radius:4px;font-weight:500}}
.msg.n{{background:none;color:#6a7b9d;font-size:12.5px;text-align:center;max-width:100%;padding:5px}}
/* ตารางราคา */
.tb{{width:100%;border-collapse:collapse;margin:18px 0;font-size:15px}}
.tb th{{text-align:left;padding:12px;border-bottom:2px solid var(--line);color:#a8b8d6;font-size:13px}}
.tb td{{padding:13px 12px;border-bottom:1px solid var(--line);color:#cbd6ea}}
.tb .pr{{color:var(--ac);font-weight:800;white-space:nowrap}}
/* FAQ */
.faq{{margin:16px 0}}
.q{{font-weight:700;color:#fff;font-size:16px;margin-top:22px}}
.q::before{{content:"Q. ";color:var(--ac)}}
.a{{color:#a8b8d6;font-size:15.5px;margin-top:6px;padding-left:2px}}
.note{{background:var(--surface);border-left:3px solid var(--ac);border-radius:0 12px 12px 0;
      padding:14px 17px;margin:20px 0;font-size:15.5px;color:#cbd6ea}}
@media (prefers-reduced-motion:reduce){{*{{transition:none!important}}}}
</style></head><body>{blog.site_header_html("svc") if HOME_MODE != "botkit" else ""}<div class="w">
<h1>{p['h1']}<br><span>ลองฟรีก่อนตัดสินใจ</span></h1>
<p class="lead">{p['lead']}</p>
<div class="grid">{pts}</div>

<h2>🎪 ลองเล่นระบบจริงได้เลย</h2>
<p style="color:#a8b8d6;font-size:15px">กดเข้าไปคุยกับบอทได้เลย เหมือนเป็นลูกค้าจริง ไม่ต้องสมัคร</p>
<div class="demos">{demos}</div>

{secs}
{chat}
{tbl}

<div class="price">
  💰 <b>{price_line}</b><br>
  <span style="color:#a8b8d6;font-size:14.5px">{price_note}</span>{price_link}
</div>

<a class="cta" href="{cta_url}">{cta_label}</a>

{faq_html or '''<h2>❓ คำถามที่พบบ่อย</h2>
<ul>
  <li>ไม่ต้องมีเซิร์ฟเวอร์ ไม่ต้องมีความรู้เทคนิค — เราดูแลให้หมด</li>
  <li>ไม่มีค่า API เพิ่ม — Facebook/Instagram/LINE API ฟรี</li>
  <li>ใช้งานได้ภายใน 2-3 วัน</li>
  <li>ยกเลิกได้ทุกเมื่อ ไม่มีสัญญาผูกมัด</li>
</ul>'''}

<footer>
  BotKit by Jark — LINE Bot &amp; AI Agent Developer<br>
  <a href="/botkit">ดูแพ็กเกจทั้งหมด</a>{others}<br>
  <a href="/blog">บทความ</a> · <a href="/about">เกี่ยวกับเรา</a> · <a href="/contact">ติดต่อเรา</a> ·
  <a href="/privacy">นโยบายความเป็นส่วนตัว</a> · <a href="/terms">ข้อกำหนดการใช้งาน</a><br>
  <a href="https://www.facebook.com/profile.php?id=61594739807940" target="_blank" rel="noopener">📘 Anuman (Facebook Page)</a> ·
  <a href="https://www.facebook.com/jakkar.jakkar.39545" target="_blank" rel="noopener">👤 Jark Krit (Facebook)</a><br>
  <span style="opacity:.75">ทะเบียนพาณิชย์เลขที่ 1509900302285 · ชื่อที่ใช้ในการประกอบพาณิชยกิจ: บอทคิท (BOTKIT)</span>
</footer>
</div></body></html>"""


@app.route("/<slug>")
def seo_landing(slug):
    """หน้า landing ตามคำค้นหา (SEO)"""
    if slug not in SEO_PAGES:
        from flask import abort
        abort(404)
    _track_visit()
    return _seo_page(slug), 200, {"Content-Type": "text/html; charset=utf-8"}


# lastmod กลางของ sitemap — bump เป็นวันที่แก้เนื้อหาจริงครั้งล่าสุด (แก้หน้าเดียว: ใส่ "updated" ใน SEO_PAGES หน้านั้นแทน)
# ห้ามกลับไปใช้ datetime.now(): lastmod ที่ขยับทุก request ทั้งที่เนื้อหาไม่เปลี่ยน ทำให้ Google เลิกเชื่อทั้ง sitemap
SITE_UPDATED = "2026-08-20"


# ---- 301 โดเมนเก่า → โดเมนหลัก (15 พ.ย. 2026 — ผลตรวจ QE ก่อน AdSense: เว็บซ้ำ 2 โดเมน) ----
# ย้ายเฉพาะ "หน้าเนื้อหาสาธารณะ" ที่ Google index (GET/HEAD เท่านั้น) — ของที่ยังผูกกับโดเมนเก่าห้ามแตะ:
#   webhook Meta/LINE (POST) · /api/* (pg_cron ยิง hunter) · /monitor (PWA ติดตั้งแล้ว) · /chatapp (TWA)
#   ไฟล์ยืนยัน GSC · /.well-known · /beauty /portfolio และลิงก์ที่ส่งลูกค้า
#   /privacy /terms /data-deletion (กรอกไว้ใน Meta App — มี canonical ชี้โดเมนหลักแล้ว)
# BASE_URL ยังเป็นโดเมนเก่า (เช่น รันในเครื่อง/ไม่ตั้ง env) = ปิดตัวเองอัตโนมัติ
_OLD_HOST = "forex-ai-demo.onrender.com"
_MOVED_EXACT = {"/", "/blog", "/about", "/contact", "/botkit", "/chatmaker/"}


@app.before_request
def _redirect_old_host():
    if request.method not in ("GET", "HEAD"):
        return None
    if request.host.split(":")[0].lower() != _OLD_HOST or BASE_HOST.lower() == _OLD_HOST:
        return None
    p = request.path
    if p in _MOVED_EXACT or p.startswith("/blog/") or p.lstrip("/") in SEO_PAGES:
        qs = request.query_string.decode("utf-8", "ignore")
        return redirect(f"{BASE_URL}{p}" + (f"?{qs}" if qs else ""), code=301)
    return None


@app.route("/sitemap.xml")
def sitemap():
    # "/botkit" ไม่อยู่ในนี้แล้ว — มัน 301 มา "/" ซึ่งมีอยู่แล้ว (กัน duplicate content)
    # /demo/* เป็นหน้าเดโม (noindex) — ไม่ใส่ใน sitemap กัน thin/duplicate
    # /chatmaker/ ถอดออก 15 พ.ย. 2026 — เป็นหน้าเครื่องมือเต็มจอ ข้อความน้อย (thin) ยังเปิด/ลิงก์ได้ตามเดิม
    # /privacy /terms ใส่เพิ่ม 15 พ.ย. 2026 — หน้านโยบายที่ AdSense ตรวจ
    # หน้า SEO_PAGES (landing บริการ 9 หน้า) ถอดออก 2 ธ.ค. 2026 — AdSense ปฏิเสธรอบ 2 "เนื้อหาคุณค่าต่ำ"
    # หน้าเหล่านี้สั้น เนื้อหาคล้ายกัน และเน้นขาย → ตั้ง noindex แล้ว (ดู _noindex_non_core) ยังเปิดได้ตามเดิม
    urls = [("/", SITE_UPDATED), ("/privacy", SITE_UPDATED), ("/terms", SITE_UPDATED)]
    # ส่วนบทความ (24 ต.ค. 2026) — /botkit เข้า sitemap เฉพาะตอนที่มันเป็นหน้าจริง (HOME_MODE=blog)
    if HOME_MODE != "botkit":
        urls.append(("/botkit", SITE_UPDATED))
    urls += blog.sitemap_urls()
    urls += learn.sitemap_urls()
    items = "".join(
        f"<url><loc>{BASE_URL}{u}</loc><lastmod>{lastmod}</lastmod>"
        f"<changefreq>weekly</changefreq>"
        f"<priority>{'1.0' if u == '/' else '0.8'}</priority></url>"
        for u, lastmod in urls
    )
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           f'{items}</urlset>')
    return xml, 200, {"Content-Type": "application/xml; charset=utf-8"}


@app.after_request
def _stamp_source(resp):
    """
    ปั๊ม cookie จำ 'แหล่งแรกที่รู้จักเรา' ไว้ 30 วัน
    ทำไมต้องมี: ตอนลูกค้ากดสั่งซื้อ referrer จะเป็นเว็บเราเอง → ไม่รู้ว่าเขามาจาก Google
    cookie นี้เก็บแค่ชื่อแหล่ง (google/facebook/...) ไม่มีข้อมูลส่วนตัวใดๆ
    """
    try:
        if not request.cookies.get(seo_tracker.SRC_COOKIE) and not request.path.startswith("/api"):
            src = seo_tracker.classify(request.headers.get("Referer", "") or "")
            if not _is_own_referer(request.headers.get("Referer")):
                resp.set_cookie(seo_tracker.SRC_COOKIE, src, max_age=86400 * seo_tracker.COOKIE_DAYS,
                                samesite="Lax", secure=True)
    except Exception:
        pass
    return resp


# ---- noindex หน้าที่ไม่ใช่เนื้อหาหลักของเว็บ (26 พ.ย. 2026 — AdSense ปฏิเสธ "เนื้อหาคุณค่าต่ำ") ----
# AdSense/Google ประเมินทั้งโดเมน: แอปไพ่ทาโรต์ เกม ร้านเดโม หน้าเสนองานลูกค้ารายเดียว = เนื้อหาบาง/นอกเรื่อง
# หน้าเหล่านี้ยังเปิดและส่งลิงก์ให้ลูกค้าได้ตามเดิม แค่ไม่ให้ Google เก็บเข้าดัชนี
# เนื้อหาหลักที่ต้อง index: / /blog* /about /contact /privacy /terms /botkit (SEO_PAGES เป็น noindex แล้ว)
_NOINDEX_PREFIXES = (
    "/tarot", "/fourcrowns", "/routewise", "/moto", "/carrent", "/digishop", "/giftshop",
    "/chatmaker", "/pitch/", "/posttoday", "/portfolio", "/opennest", "/beauty",
    "/demo/", "/preview/", "/shop-admin/", "/chatapp", "/chat-demo", "/monitor",
    "/hunter", "/morning-brief", "/data-deletion", "/shop",
)
# landing บริการ (SEO_PAGES) — noindex ตั้งแต่ 2 ธ.ค. 2026 ให้บทความเป็นเนื้อหาหลักของโดเมน
_NOINDEX_EXACT = {f"/{k}" for k in SEO_PAGES}


@app.after_request
def _noindex_non_core(resp):
    try:
        p = request.path
        if (p.startswith(_NOINDEX_PREFIXES) or p.rstrip("/") in _NOINDEX_EXACT) and "X-Robots-Tag" not in resp.headers:
            resp.headers["X-Robots-Tag"] = "noindex, follow"
    except Exception:
        pass
    return resp


# ---------- Auto-Execution: ลบออกแล้ว 22 ก.ค. 2026 ----------
# /api/autotrade/tick, /api/autotrade/state, /demo/autotrade และโฟลเดอร์ auto_execution/
# ถูกลบพร้อมฟีเจอร์ Forex ทั้งหมด (ความเสี่ยง ก.ล.ต.) — ห้ามเพิ่มกลับ


# ---------- Demo ลูกค้าจริง (config แยกร้าน) ----------

@app.route("/static/<path:sub>")
def client_static(sub):
    """รูปผลงานของลูกค้า"""
    from flask import send_from_directory
    return send_from_directory(os.path.join(os.path.dirname(__file__), "static"), sub)


@app.route("/demo/client/<slug>")
def demo_client(slug):
    """
    Demo ของลูกค้าจริง — อ่าน configs/<slug>.json แล้วยัดเข้า demo_salon.html
    เพิ่มร้านใหม่ = เพิ่มไฟล์ config ไฟล์เดียว ไม่ต้องแตะโค้ด
    """
    from flask import abort
    base = os.path.dirname(__file__)
    # อ่าน config ผ่าน meta_bot (DB-first + file fallback) — ร้านใหม่ที่มีแค่ config ใน DB เปิด demo ได้เลย
    if "/" in slug or ".." in slug or not meta_bot.cfg_exists(slug):
        abort(404)
    _track_visit()
    cfg = meta_bot.load_cfg(slug)
    with open(os.path.join(base, "demo_salon.html"), "r", encoding="utf-8") as f:
        html = f.read()
    for k, v in {
        "__BIZ_NAME__": cfg.get("biz_name", ""),
        "__TAGLINE__": cfg.get("tagline", ""),
        "__EMOJI__": cfg.get("emoji", "✨"),
        "__ACCENT__": cfg.get("accent", "#c08268"),
        "__ACCENT_SOFT__": cfg.get("accent_soft", "#f6ece6"),
        "__CONFIG__": json.dumps(cfg, ensure_ascii=False),
    }.items():
        html = html.replace(k, v)
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/demo/chat/<slug>")
def demo_chat_page(slug):
    """
    Demo แชทจำลองหน้าจอ LINE — ใช้ AI จริงตัวเดียวกับที่ตอบลูกค้าจริง (ผ่าน meta_bot)
    ต่างจาก /demo/client/<slug> (demo_salon.html) ตรงที่นี่เป็น AI จริง ไม่ใช่สคริปต์ปุ่มกด
    """
    from flask import abort
    base = os.path.dirname(__file__)
    # อ่าน config ผ่าน meta_bot (DB-first + file fallback) — preview ร้านใหม่จาก DB ได้ทันทีหลังกรอกฟอร์ม
    if "/" in slug or ".." in slug or not meta_bot.cfg_exists(slug):
        abort(404)
    _track_visit()
    cfg = meta_bot.load_cfg(slug)
    with open(os.path.join(base, "demo_chat_template.html"), "r", encoding="utf-8") as f:
        html = f.read()
    for k, v in {
        "{{BIZ_NAME}}": cfg.get("biz_name", ""),
        "{{TAGLINE}}": cfg.get("tagline", ""),
        "{{EMOJI}}": cfg.get("emoji", "✨"),
        "{{ACCENT}}": cfg.get("accent", "#06C755"),
        "{{ACCENT_SOFT}}": cfg.get("accent_soft", "#e3f2e1"),
        "{{SLUG}}": slug,
        "{{GREETING_JSON}}": json.dumps(cfg.get("greeting", "สวัสดีค่ะ"), ensure_ascii=False),
        "{{VOICE_ENABLED}}": "true" if cfg.get("voice_enabled") else "false",
    }.items():
        html = html.replace(k, v)
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/api/demo/chat/<slug>", methods=["POST"])
def demo_chat_api(slug):
    """
    รับข้อความจากหน้า demo แชท → ตอบด้วย AI จริง (ใช้ advisor logic เดียวกับ meta_bot)
    ⚠️ endpoint นี้เปิดสาธารณะ = ทุกครั้งที่ถูกเรียก เราจ่ายเงิน — ต้องมี rate limit เสมอ
    """
    # อ่าน config ผ่าน meta_bot (DB-first + file fallback) — demo แชทของร้านใหม่จาก DB ใช้ได้ทันที
    if "/" in slug or ".." in slug or not meta_bot.cfg_exists(slug):
        return jsonify({"success": False, "error": "ไม่พบร้านนี้"}), 404
    if not ANTHROPIC_API_KEY:
        return jsonify({"success": False, "error": "ไม่ได้ตั้ง ANTHROPIC_API_KEY"}), 400

    ok, left = ai_guard.rate_limit(ai_guard.client_ip(request) + f":demo:{slug}",
                                   limit=int(os.environ.get("DEMO_CHAT_LIMIT", "20")))
    if not ok:
        return jsonify({
            "success": False,
            "error": "ลองพิมพ์ไปเยอะแล้ววันนี้ครับ 😊 พรุ่งนี้ลองใหม่ได้ หรือทักเราคุยต่อได้เลย",
            "rate_limited": True,
        }), 429

    d = request.get_json(force=True) or {}
    user_text = (d.get("message") or "").strip()[:500]
    session_id = (d.get("session_id") or "anon").strip()[:80]
    if not user_text:
        return jsonify({"success": False, "error": "ไม่มีข้อความ"}), 400

    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        cfg = meta_bot.load_cfg(slug)
        reply, promo_choices = meta_bot.generate_reply(client, cfg, f"demo:{slug}:{session_id}", user_text,
                                        notify_fn=_push_line, line_user_id=LINE_USER_ID, slug=slug)
        return jsonify({"success": True, "reply": reply, "promo_choices": promo_choices or []})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": "ขออภัยค่ะ ระบบขัดข้องชั่วคราว"}), 500


@app.route("/api/demo/chat/<slug>/voice", methods=["POST"])
def demo_chat_voice_api(slug):
    """
    ฟีเจอร์เสียงทดลอง (23 ก.ค. 2026) — เฉพาะ config ที่เปิด "voice_enabled": true เท่านั้น
    (ตอนนี้มีแค่ configs/rangkafae.json) ไม่แตะ webhook Messenger จริงของร้านไหนเลย
    รับไฟล์เสียง → ai_guard.transcribe_audio() → meta_bot.generate_reply() (ฟังก์ชันเดียวกับ
    /api/demo/chat/<slug> และ Lullabell จริง) → ai_guard.text_to_speech() → คืน JSON พร้อม audio base64
    """
    if "/" in slug or ".." in slug or not meta_bot.cfg_exists(slug):
        return jsonify({"success": False, "error": "ไม่พบร้านนี้"}), 404
    cfg = meta_bot.load_cfg(slug)
    if not cfg.get("voice_enabled"):
        return jsonify({"success": False, "error": "ร้านนี้ยังไม่เปิดฟีเจอร์เสียง"}), 404
    if not ANTHROPIC_API_KEY:
        return jsonify({"success": False, "error": "ไม่ได้ตั้ง ANTHROPIC_API_KEY"}), 400

    # จำกัดคนละส่วนกับข้อความ (DEMO_CHAT_LIMIT) — เสียง (Gemini audio + TTS) แพงกว่าต่อครั้ง
    ok, left = ai_guard.rate_limit(ai_guard.client_ip(request) + f":demo-voice:{slug}",
                                   limit=int(os.environ.get("DEMO_VOICE_LIMIT", "10")))
    if not ok:
        return jsonify({
            "success": False,
            "error": "ลองส่งเสียงไปเยอะแล้ววันนี้ครับ 😊 พรุ่งนี้ลองใหม่ได้ หรือพิมพ์คุยต่อได้เลย",
            "rate_limited": True,
        }), 429

    audio_file = request.files.get("audio")
    session_id = (request.form.get("session_id") or "anon").strip()[:80]
    if not audio_file:
        return jsonify({"success": False, "error": "ไม่มีไฟล์เสียง"}), 400

    try:
        audio_bytes = audio_file.read()
        mime_type = audio_file.mimetype or "audio/webm"
        transcript = ai_guard.transcribe_audio(audio_bytes, mime_type)
        if not transcript:
            return jsonify({"success": False, "error": "ฟังไม่ออกค่ะ ลองพูดใหม่อีกทีได้ไหมคะ"}), 200

        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        reply, promo_choices = meta_bot.generate_reply(
            client, cfg, f"demo-voice:{slug}:{session_id}", transcript,
            notify_fn=_push_line, line_user_id=LINE_USER_ID, slug=slug)

        audio_reply = ai_guard.text_to_speech(reply)
        audio_b64 = base64.b64encode(audio_reply).decode("ascii") if audio_reply else ""

        return jsonify({
            "success": True,
            "transcript": transcript,
            "reply": reply,
            "promo_choices": promo_choices or [],
            "audio_base64": audio_b64,
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": "ขออภัยค่ะ ระบบขัดข้องชั่วคราว"}), 500


@app.route("/api/links")
def api_links():
    """ประตูทุกบานที่ต้องเข้าไปทำงาน (แก้ที่ links.json)"""
    try:
        p = os.path.join(os.path.dirname(__file__), "links.json")
        with open(p, "r", encoding="utf-8") as f:
            return jsonify({"ok": True, **json.load(f)})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:200]}), 200


@app.route("/api/board")
def api_board():
    """เงินเข้า-ออก + งานค้าง (แก้ที่ board.json)"""
    try:
        p = os.path.join(os.path.dirname(__file__), "board.json")
        with open(p, "r", encoding="utf-8") as f:
            d = json.load(f)
        d["orders_new"] = _count_botkit_orders_new()
        return jsonify({"ok": True, **d})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:200]}), 200


@app.route("/api/pulse")
def api_pulse():
    """
    ไฟสถานะระบบทั้งหมดในที่เดียว — เขียว/แดง รู้ทันทีว่ามีอะไรตายไหม
    เกิดจากบทเรียน 18 ก.ค.: Job Hunter ตายเงียบ 1 วันเต็มโดยไม่มีใครรู้
    """
    from datetime import timezone
    h = ai_guard.health()
    out = {"ok": True, "checks": []}

    # 1) AI ยังหายใจไหม — ตัวนี้ตาย = ทุกอย่างตายตาม
    out["checks"].append({
        "name": "AI (Claude)", "ok": bool(ANTHROPIC_API_KEY) and h["ok"],
        "detail": ("ปกติ" if h["ok"] else f"ล้มเหลว: {(h.get('last_error') or '')[:60]}")
                  if ANTHROPIC_API_KEY else "ไม่ได้ตั้ง key",
        "fix": "https://platform.claude.com/settings/billing",
    })

    # 2) SEO ถึงขั้นไหน
    try:
        s = seo_tracker.summary()
        out["checks"].append({
            "name": "SEO", "ok": bool(s.get("ok")),
            "detail": s.get("label", "-") if s.get("ok") else "ยังไม่พร้อม",
        })
    except Exception:
        out["checks"].append({"name": "SEO", "ok": False, "detail": "-"})

    # 4) Supabase ต่อติดไหม
    out["checks"].append({
        "name": "ฐานข้อมูล", "ok": seo_tracker.is_configured(),
        "detail": "Supabase เชื่อมแล้ว" if seo_tracker.is_configured() else "ไม่ได้ตั้งค่า",
    })

    out["all_ok"] = all(c["ok"] for c in out["checks"])
    out["ai_calls"] = h.get("calls", 0)
    out["ai_fails"] = h.get("fails", 0)
    return jsonify(out)


# ────────────────────────────────────────────────────────────────────────────
# ☀️ /morning-brief — สถานะสดทุกระบบ เรนเดอร์เป็น "หน้า HTML" (25 ส.ค. 2026)
#
# ทำไมต้องมี ทั้งที่มี /api/* ครบอยู่แล้ว:
#   งานตั้งเวลา 7:00 (nexus-monitor-morning-update) ใช้ web_fetch ไปอ่าน
#   /api/hunter/status, /api/seo, /api/meta-health แล้ว "ได้ค่าว่างทุกเช้า"
#   (อ่าน JSON ไม่ได้ — อ่านได้แต่หน้า HTML เช่น /posttoday) ส่วน /monitor ก็ใช้แทน
#   ไม่ได้ เพราะมันดึงข้อมูลด้วย JS ตอนหน้าโหลด และ web_fetch ไม่รัน JS
#   จึงเห็นแต่โครงหน้าเปล่าเหมือนกัน
#
# กฎ 3 ข้อของหน้านี้ — ผิดข้อไหนก็กลับไปว่างเหมือนเดิม:
#   1. ค่าทุกตัวต้องเรนเดอร์ฝังใน HTML จากฝั่งเซิร์ฟเวอร์ ห้ามใช้ JS ดึงข้อมูลมาเติมทีหลัง
#   2. ทุกการ์ดหุ้ม try/except ของตัวเอง — การ์ดเดียวพังต้องไม่ทำให้ทั้งหน้าว่าง
#   3. ห้ามพ่น token/key/ความลับออกมา (หน้านี้เปิดสาธารณะเหมือน /monitor)
# ────────────────────────────────────────────────────────────────────────────
_TH_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
              "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
_TH_TZ_HOURS = 7


def _mins_ago(iso_str):
    """timestamp ISO → ผ่านมากี่นาทีแล้ว (None ถ้าไม่มีค่า/อ่านไม่ได้)"""
    from datetime import timezone
    if not iso_str:
        return None
    try:
        t = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return int((datetime.now(timezone.utc) - t).total_seconds() // 60)
    except Exception:
        return None


def _human_ago(iso_str, empty="ยังไม่เคยมี"):
    """เขียนเวลาแบบคนอ่านรู้เรื่องทันที ไม่ต้องเอา timestamp ไปคิดต่อเอง"""
    m = _mins_ago(iso_str)
    if m is None:
        return empty
    if m < 60:
        return f"{m} นาทีที่แล้ว"
    if m < 60 * 24:
        return f"{m // 60} ชม.ที่แล้ว"
    return f"{m // (60 * 24)} วันที่แล้ว"


@app.route("/morning-brief")
def morning_brief():
    """สรุปสถานะสดทุกระบบเป็นหน้า HTML — ทำไว้ให้งานตั้งเวลาตอนเช้าอ่านได้จริง
    (อ่านกฎ 3 ข้อในหมายเหตุด้านบนก่อนแก้)"""
    from html import escape as _esc
    from datetime import timezone, timedelta

    th_tz = timezone(timedelta(hours=_TH_TZ_HOURS))
    now_th = datetime.now(th_tz)
    stamp = (f"{now_th.day} {_TH_MONTHS[now_th.month - 1]} {now_th.year} "
             f"{now_th:%H:%M} น. (เวลาไทย)")

    cards = []   # (ok, ชื่อการ์ด, บรรทัดสรุป, [รายละเอียด])

    # ── 1) Job Hunter — ดักงานฟรีแลนซ์ ────────────────────────────────
    try:
        h = _hunter_status_data()
        stale = h.get("stale_minutes")
        if not h.get("enabled"):
            ok, head = False, "ปิดสวิตช์อยู่ (env HUNTERS_ENABLED ไม่ได้เปิด) — ไม่ได้ดักงานให้เลย"
        elif stale is None:
            ok, head = False, "เปิดสวิตช์อยู่ แต่ไม่มีบันทึกการสแกนเลยสักครั้ง"
        elif stale > 120:
            ok, head = False, f"เปิดอยู่ แต่ไม่ได้สแกนมา {stale} นาทีแล้ว (ปกติทุก 30 นาที = ค้าง)"
        else:
            ok, head = True, f"ปกติ — สแกนล่าสุด {stale} นาทีที่แล้ว"
        detail = [
            f"สแกนล่าสุด: {h.get('last_check') or 'ไม่มีข้อมูล'}",
            f"รอบล่าสุด: ตรวจ {h.get('checked', 0)} งาน · เข้าเกณฑ์ {h.get('new_matching', 0)} งาน "
            f"· คัดออก {h.get('triaged_out', 0)} งาน · แจ้งเตือนไลน์ {h.get('alerts_sent', 0)} ครั้ง",
        ]
    except Exception as e:
        ok, head, detail = False, f"อ่านสถานะไม่ได้: {str(e)[:120]}", []
    cards.append((ok, "Job Hunter (ดักงานฟรีแลนซ์)", head, detail))

    # ── 2) SEO — คนหาเราเจอใน Google หรือยัง ──────────────────────────
    try:
        s = seo_tracker.summary()
        if s.get("ok"):
            ok = True
            head = f"ขั้นที่ {s.get('stage')}/{s.get('stage_max')} — {s.get('label')}"
            kws = ", ".join(k.get("kw", "") for k in (s.get("keywords") or [])[:5])
            detail = [
                f"7 วันล่าสุด: คนจริง {s.get('humans_7d', 0)} คน "
                f"· มาจาก Google/Bing {s.get('organic_7d', 0)} คน "
                f"· บอทเก็บข้อมูล {s.get('bot_hits_7d', 0)} ครั้ง",
                f"Googlebot มาล่าสุด: {_human_ago(s.get('last_crawl'), 'ยังไม่เคยมา')}",
                f"คนแรกที่มาจาก Google: {_human_ago(s.get('first_organic'), 'ยังไม่มี')}",
                f"คำค้นที่พาคนมา: {kws or 'ยังไม่มีข้อมูลคำค้น'}",
                f"ออเดอร์ 7 วัน: {s.get('orders_7d', 0)} รายการ "
                f"(มาจาก Google/Bing {s.get('organic_orders_7d', 0)}) "
                f"· กดปุ่มทักไลน์ {s.get('line_clicks_7d', 0)} ครั้ง",
                f"ส่ง sitemap มาแล้ว {s.get('days_since_sitemap', 0)} วัน",
            ]
        else:
            ok, head, detail = False, f"ยังไม่พร้อม: {s.get('error', '-')}", []
    except Exception as e:
        ok, head, detail = False, f"อ่านสถานะไม่ได้: {str(e)[:120]}", []
    cards.append((ok, "SEO (คนหาเจอใน Google)", head, detail))

    # ── 3) บอท Lullabell (Facebook Messenger) ─────────────────────────
    try:
        m = _meta_health_data()
        detail = []
        if m.get("ok"):
            ok = True
            head = f"token ใช้ได้ — ต่อกับเพจ {m.get('page') or '(ไม่ทราบชื่อ)'}"
            exp = m.get("expires_at")
            if exp == 0:
                detail.append("อายุ token: ไม่มีกำหนด (ถาวร)")
            elif exp:
                try:
                    t_exp = datetime.fromtimestamp(int(exp), th_tz)
                    left = (t_exp - now_th).days
                    detail.append(f"token หมดอายุ: {t_exp.day} {_TH_MONTHS[t_exp.month - 1]} "
                                  f"{t_exp.year} (อีก {left} วัน)")
                    if left <= 14:
                        ok = False
                        head += f" ⚠️ แต่เหลืออีกแค่ {left} วันจะหมดอายุ"
                except Exception:
                    pass
            if "has_publish_scope" in m:
                detail.append("สิทธิ์โพสต์ลงเพจ (pages_manage_posts): "
                              + ("มี" if m.get("has_publish_scope") else "ไม่มี"))
        else:
            ok = False
            err = m.get("error") or "ไม่ทราบสาเหตุ"
            head = ("ยังไม่ได้ตั้ง META_PAGE_TOKEN บนเซิร์ฟเวอร์"
                    if err == "no META_PAGE_TOKEN" else f"token ใช้ไม่ได้: {err}")
    except Exception as e:
        ok, head, detail = False, f"เช็คไม่ได้: {str(e)[:120]}", []
    cards.append((ok, "บอท Lullabell (Facebook Messenger)", head, detail))

    # ── 4) AI (Claude) — ตัวนี้ตาย ทุกอย่างตายตาม ─────────────────────
    try:
        a = ai_guard.health()
        has_key = bool(ANTHROPIC_API_KEY)
        ok = has_key and bool(a.get("ok"))
        if not has_key:
            head = "ยังไม่ได้ตั้ง ANTHROPIC_API_KEY บนเซิร์ฟเวอร์"
        elif a.get("ok"):
            head = "ปกติ"
        else:
            head = f"ล้มเหลว: {str(a.get('last_error') or '')[:150]}"
        detail = [
            f"เรียก AI ไปแล้ว {a.get('calls', 0)} ครั้ง · พลาด {a.get('fails', 0)} ครั้ง",
            f"สำเร็จล่าสุด: {_human_ago(a.get('last_ok'), 'ยังไม่เคยเรียกสำเร็จ')}",
        ]
        if a.get("last_error_at"):
            detail.append(f"พลาดล่าสุด: {_human_ago(a.get('last_error_at'))}")
    except Exception as e:
        ok, head, detail = False, f"เช็คไม่ได้: {str(e)[:120]}", []
    cards.append((ok, "AI (Claude)", head, detail))

    # ── 5) หน้า TikTok /posttoday (ที่ยื่นให้ TikTok ตรวจ) ─────────────
    try:
        page_ok = os.path.exists(os.path.join(os.path.dirname(__file__), "posttoday.html"))
        key_ok = bool(TIKTOK_CLIENT_KEY)
        ok = page_ok and key_ok
        if not page_ok:
            head = "หน้า /posttoday หายไปจากเซิร์ฟเวอร์ (ไม่พบไฟล์ posttoday.html)"
        elif not key_ok:
            head = "หน้าขึ้นแล้ว แต่ยังไม่ได้ตั้ง TIKTOK_CLIENT_KEY (เชื่อมบัญชี TikTok ไม่ได้)"
        else:
            head = "หน้าขึ้นแล้ว และตั้งค่า TikTok ครบ"
        detail = [
            f"4 URL ที่ต้องกรอกในแอป TikTok: {BASE_URL}/posttoday · /posttoday/privacy "
            f"· /posttoday/terms · /posttoday/callback",
        ]
    except Exception as e:
        ok, head, detail = False, f"เช็คไม่ได้: {str(e)[:120]}", []
    cards.append((ok, "หน้า TikTok /posttoday", head, detail))

    # ── 6) ฐานข้อมูล Supabase ─────────────────────────────────────────
    try:
        ok = seo_tracker.is_configured()
        head = "เชื่อมต่อแล้ว" if ok else "ยังไม่ได้ตั้งค่า Supabase (SEO/Hunter จะว่างทั้งคู่)"
        detail = []
    except Exception as e:
        ok, head, detail = False, f"เช็คไม่ได้: {str(e)[:120]}", []
    cards.append((ok, "ฐานข้อมูล Supabase", head, detail))

    # ── สรุปบรรทัดเดียว (ให้อ่านจบตั้งแต่บรรทัดแรก) ───────────────────
    bad = [c[1] for c in cards if not c[0]]
    verdict_short = f"{len(cards) - len(bad)} ปกติ / {len(bad)} มีปัญหา"
    verdict = verdict_short + (" — ทุกระบบปกติ" if not bad
                               else " — ต้องดู: " + ", ".join(bad))

    body = []
    for c_ok, c_name, c_head, c_detail in cards:
        rows = "".join(f"<li>{_esc(str(x))}</li>" for x in c_detail)
        body.append(
            f'<section class="card {"ok" if c_ok else "bad"}">'
            f'<h2>{"✅" if c_ok else "❌"} {_esc(c_name)} — '
            f'{"ปกติ" if c_ok else "มีปัญหา"}</h2>'
            f'<p class="head">{_esc(str(c_head))}</p>'
            + (f"<ul>{rows}</ul>" if rows else "")
            + "</section>")

    page = f"""<!DOCTYPE html>
<html lang="th"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="description" content="{_esc(verdict)}">
<title>สรุปสถานะเช้า NEXUS — {_esc(verdict_short)}</title>
<style>
 body{{margin:0;padding:20px;background:#0f1420;color:#e8edf7;
      font-family:'Segoe UI',Tahoma,sans-serif;line-height:1.65;max-width:820px}}
 h1{{font-size:1.5rem;margin:0 0 4px}}
 .stamp{{color:#8fa3c8;margin:0 0 14px}}
 .verdict{{background:#1b2336;border-left:4px solid #4a9eff;padding:10px 14px;
          border-radius:6px;font-weight:600;margin:0 0 20px}}
 .card{{background:#161d2e;border-radius:10px;padding:14px 18px;margin:0 0 14px;
       border-left:4px solid #2a3550}}
 .card.ok{{border-left-color:#35c46a}} .card.bad{{border-left-color:#ff5c5c}}
 .card h2{{font-size:1.05rem;margin:0 0 6px}}
 .head{{margin:0 0 8px}}
 ul{{margin:0;padding-left:20px;color:#b9c7e0;font-size:.94rem}}
 hr{{border:0;border-top:1px solid #2a3550;margin:22px 0 12px}}
 .foot{{color:#7e90b3;font-size:.88rem}} a{{color:#6cb3ff}}
</style></head>
<body>
<h1>☀️ สรุปสถานะเช้า — NEXUS</h1>
<p class="stamp">ข้อมูลสด ณ {_esc(stamp)}</p>
<p class="verdict">สรุป: {_esc(verdict)}</p>
{"".join(body)}
<hr>
<p class="foot">หน้านี้เรนเดอร์ค่าทั้งหมดจากฝั่งเซิร์ฟเวอร์ (ไม่มี JS ดึงข้อมูล)
ทำไว้ให้งานตั้งเวลาตอนเช้าอ่านค่าได้จริง — ถ้าเห็นหน้านี้แปลว่าเซิร์ฟเวอร์ตื่นแล้ว ·
ดูรายละเอียดเต็มที่ <a href="/monitor">/monitor</a></p>
</body></html>"""

    return page, 200, {"Content-Type": "text/html; charset=utf-8",
                       "X-Robots-Tag": "noindex, nofollow",
                       "Cache-Control": "no-store"}


def _build_daily_summary_text() -> str:
    """รวมสถานะธุรกิจสั้นๆ — เงิน/ดีล, roadmap, hunter, SEO, AI health"""
    lines = ["📊 สรุปสถานะธุรกิจวันนี้", "━━━━━━━━━━━━"]

    try:
        p = os.path.join(os.path.dirname(__file__), "board.json")
        with open(p, "r", encoding="utf-8") as f:
            board = json.load(f)
        won = [d for d in board.get("deals", []) if d.get("state") == "won"]
        won_total = sum(d.get("amount", 0) for d in won)
        urgent = [x for x in board.get("pending", []) if x.get("urgent")]
        lines.append(f"💰 ปิดแล้ว {len(won)} ดีล (฿{won_total:,}) · ค้างด่วน {len(urgent)} เรื่อง")
        for u in urgent[:3]:
            lines.append(f"  ⚠️ {(u.get('t') or '')[:60]}")
    except Exception:
        lines.append("💰 อ่าน board.json ไม่ได้")

    try:
        p = os.path.join(os.path.dirname(__file__), "roadmap.json")
        with open(p, "r", encoding="utf-8") as f:
            roadmap = json.load(f)
        active = next((ph for ph in roadmap.get("phases", []) if ph.get("status") == "active"), None)
        if active:
            lines.append(f"🎯 เป้าตอนนี้: {(active.get('goal') or '')[:70]}")
    except Exception:
        pass

    try:
        checked = len(fastwork_hunter.get_hunter_log())
        alerts = sum(1 for e in fastwork_hunter.get_hunter_log() if e.get("alerted"))
        lines.append(f"🕵️ Job Hunter: เช็คแล้ว {checked} งาน · แจ้งเตือน {alerts} งาน")
    except Exception:
        pass

    try:
        s = seo_tracker.summary()
        lines.append(f"🔍 SEO: {s.get('label', '-') if s.get('ok') else 'ยังไม่พร้อม'}")
    except Exception:
        pass

    try:
        h = ai_guard.health()
        lines.append(f"🤖 AI: {'ปกติ ✅' if h.get('ok') else '❌ มีปัญหา — เช็คด่วน'}")
    except Exception:
        pass

    lines.append("━━━━━━━━━━━━")
    lines.append("เปิด /monitor เพื่อดูรายละเอียดเต็ม")
    return "\n".join(lines)


@app.route("/api/daily-summary", methods=["GET", "POST"])
def daily_summary():
    """สรุปสถานะธุรกิจประจำวัน ส่ง LINE ให้เจ้าของ — เรียกจาก scheduled task ทุกเช้า"""
    if not LINE_TOKEN or not LINE_USER_ID:
        return jsonify({"success": False, "error": "missing LINE env keys"}), 500
    try:
        text = _build_daily_summary_text()
        ok = _push_line(LINE_USER_ID, text)
        return jsonify({"success": ok, "message": text})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/page-diag")
def api_page_diag():
    """ดูว่ามี page_id ไหนยิงเข้า webhook มาบ้างจริงๆ (22 ก.ค. 2026) — เอาเลขจากตรงนี้ไปใส่
    env META_ALLOWED_PAGE_IDS ตอนพร้อมล็อก token ให้ตอบเฉพาะเพจร้านทำผม
    ⚠️ ก่อนล็อก ต้องรอให้ unknown_seen ว่างก่อน ไม่งั้น IG ของร้าน (คนละ id กับ FB) จะโดนบล็อกเอง
    ไม่คืน token ออกไป คืนแค่ page_id กับสถิติ"""
    try:
        return jsonify(meta_bot.page_diag(default_page_id=LULLABELL_PAGE_ID))
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:300]}), 500


@app.route("/api/gemini-diag")
def api_gemini_diag():
    """วินิจฉัย Gemini 404 (22 ก.ค. 2026) — ถาม Google ตรงๆ ว่า key นี้ใช้โมเดลไหนได้บ้าง
    แล้วเทียบกับที่เราตั้งไว้ ตอบได้ทันทีว่าปัญหาอยู่ที่ "ชื่อโมเดลล้าสมัย" หรือ "key/โปรเจกต์"
    — ไม่คืนค่า key ออกไป คืนแค่ชื่อโมเดลกับ error message"""
    try:
        return jsonify(ai_guard.gemini_diag())
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:300]}), 500


@app.route("/api/line-diag")
def api_line_diag():
    """LINE ยังส่งข้อความออกได้ไหม — ถาม LINE ตรงๆ โดย **ไม่ส่งข้อความสักข้อความ**

    ทำไมต้องมี (30 ส.ค. 2026): /api/health บอกได้แค่ "LINE_TOKEN ถูกตั้งไว้" ซึ่ง
    *ตั้งไว้ ≠ ใช้ได้* วันที่ Hunter แจ้งไม่ออก 6 งานติด health ยังเขียวสนิททุกช่อง
    แพทเทิร์นเดียวกับ gemini-diag ที่ ListModels เขียวแต่ generate ตาย

    อ่าน 3 อย่างจาก LINE Messaging API (ทั้งหมดเป็น GET ไม่คิดโควตา):
      /v2/bot/info                    → token ใช้ได้จริงไหม (401 = เสีย/ถูก revoke)
      /v2/bot/message/quota           → โควตาส่งต่อเดือนเท่าไหร่
      /v2/bot/message/quota/consumption → ใช้ไปแล้วเท่าไหร่ (เต็ม = push คืน 429)
    ไม่คืนค่า token ออกไป"""
    chans = _alert_channels()
    if not chans:
        return jsonify({"ok": False, "error": "ยังไม่มีช่องไหนตั้งค่าครบ (ต้องมีทั้ง token และ user id)"}), 500

    def _get(token, path):
        try:
            r = requests.get(f"https://api.line.me{path}",
                             headers={"Authorization": f"Bearer {token}"}, timeout=10)
            try:
                return r.status_code, r.json()
            except Exception:
                return r.status_code, r.text[:200]
        except Exception as e:
            return 0, str(e)[:200]

    def _mask(v: str) -> str:
        """โชว์พอให้เทียบกับที่ก๊อปมาได้ แต่ไม่เปิดค่าเต็ม"""
        return f"{v[:6]}…{v[-4:]} ({len(v)} ตัว)" if v and len(v) > 12 else f"({len(v or '')} ตัว)"

    results = []
    for name, token, uid in chans:
        ch = {"channel": name, "user_id_configured": bool(uid),
              # เซิร์ฟเวอร์เห็นค่าอะไรอยู่จริง — ไว้เทียบกับที่กรอกใน Render
              # (เพิ่ม 30 ส.ค. 2026 หลังเสียเวลาไปหลายรอบกับ "แก้แล้วแต่ค่าไม่เปลี่ยน")
              "user_id_masked": _mask(uid),
              # ใช้ id เดียวกับช่องหลักไหม — ปกติ *ถูกต้อง* ถ้าอยู่ provider เดียวกัน
              # (เก็บไว้เป็นข้อมูลเฉยๆ ไม่ได้ใช้ตัดสิน usable)
              "same_id_as_primary": bool(uid and uid == LINE_USER_ID and name != "หลัก")}

        code, info = _get(token, "/v2/bot/info")
        ch["token_http"] = code
        ch["token_ok"] = (code == 200)
        if code == 200 and isinstance(info, dict):
            ch["bot_name"] = info.get("displayName")
            ch["basic_id"] = info.get("basicId")     # เช่น @377fjobt — ไว้ยืนยันว่าใส่ token ถูกตัว
        else:
            ch["token_error"] = info

        code, q = _get(token, "/v2/bot/message/quota")
        ch["quota_http"] = code
        if isinstance(q, dict):
            ch["quota_type"] = q.get("type")     # "limited" = มีเพดาน | "none" = ไม่จำกัด
            ch["quota_limit"] = q.get("value")

        code, c = _get(token, "/v2/bot/message/quota/consumption")
        if isinstance(c, dict):
            ch["quota_used"] = c.get("totalUsage")

        limit, used = ch.get("quota_limit"), ch.get("quota_used")
        if isinstance(limit, int) and isinstance(used, int):
            ch["quota_left"] = limit - used
            ch["quota_exhausted"] = used >= limit

        # userId ใช้กับ token ตัวนี้ได้จริงไหม — ถามโปรไฟล์ดู (GET ไม่กินโควตา ไม่ส่งข้อความ)
        # เคสจริง 30 ส.ค. 2026: ใส่ Bot basic ID (@199gfwfd) แทน user ID → LINE คืน
        # "The value for the 'userId' parameter is invalid" ซึ่งหน้าตาเหมือน "token เสีย" ทั้งที่ token ดี
        # ไม่ผ่าน = userId ผิดรูป / คนละ provider / หรือยังไม่ได้เป็นเพื่อนกับ OA ตัวนี้
        code, prof = _get(token, f"/v2/bot/profile/{uid}")
        ch["user_http"] = code
        ch["user_ok"] = (code == 200)
        if code == 200 and isinstance(prof, dict):
            ch["user_name"] = prof.get("displayName")
        else:
            ch["user_error"] = prof

        ch["usable"] = (bool(ch.get("token_ok")) and bool(ch.get("user_ok"))
                        and not ch.get("quota_exhausted"))
        results.append(ch)

    usable = [c for c in results if c["usable"]]
    out = {
        "ok": bool(usable),                       # ยังส่งออกได้ไหม (ขอแค่ช่องใดช่องหนึ่งพอ)
        "channels": results,
        "channels_configured": len(results),
        "channels_usable": len(usable),
        "next_channel": usable[0]["channel"] if usable else None,
        "quota_left_total": sum(c.get("quota_left") or 0 for c in usable),
    }
    if not out["ok"]:
        out["hint"] = ("ส่งไม่ออกทุกช่อง — token_ok=false → สร้าง Channel access token ใหม่ที่ "
                       "LINE Developers แล้วอัปเดต env บน Render | "
                       "user_ok=false → userId ไม่ใช่ของช่องนี้ (เอามาจาก OA อื่น) หรือยังไม่ได้ "
                       "เพิ่ม OA ตัวนี้เป็นเพื่อนในแอป LINE | "
                       "quota_exhausted=true ทุกช่อง → โควตาเดือนนี้หมดหมด "
                       "ต้องรอต้นเดือนใหม่ อัปแพ็กเกจ หรือเพิ่มอีกช่อง")
    return jsonify(out)


@app.route("/api/ai-health")
def api_ai_health():
    """AI ยังหายใจอยู่ไหม — ใช้ดูบน Monitor + ให้ cron เช็คได้
    ?slug=lullabell = ดูเฉพาะร้านนั้น | ?all=1 = ดูแยกทุกร้าน {slug: health} | ไม่ใส่ = สรุปรวมทุกร้าน (ของเดิม)"""
    if request.args.get("all"):
        out = ai_guard.health_all()
        out["has_key"] = bool(ANTHROPIC_API_KEY)
        out["model_smart"] = ai_guard.MODEL_SMART
        out["model_cheap"] = ai_guard.MODEL_CHEAP
        return jsonify(out)
    slug = request.args.get("slug") or None
    h = ai_guard.health(slug)
    h["has_key"] = bool(ANTHROPIC_API_KEY)
    h["model_smart"] = ai_guard.MODEL_SMART
    h["model_cheap"] = ai_guard.MODEL_CHEAP
    return jsonify(h)


@app.route("/api/seo")
def api_seo():
    """สถานะ SEO — คนมาจาก Google กี่คน, Googlebot มาแล้วยัง"""
    try:
        return jsonify(seo_tracker.summary())
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:200]}), 200


@app.route("/robots.txt")
def robots():
    txt = (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /monitor\n"          # จอภายใน ไม่ให้ index
        "Disallow: /hunter\n"           # เครื่องมือภายใน
        "Disallow: /chat-demo\n"        # เดโมส่งลูกค้าเฉพาะราย ไม่ใช่หน้าขาย
        "Disallow: /chatapp/\n"         # ตัวแอปจริงของลูกค้ารายนี้
        "Disallow: /demo/dialysis\n"    # มีข้อมูลคนไข้ ห้าม index เด็ดขาด
        "Disallow: /api/\n"
        f"\nSitemap: {BASE_URL}/sitemap.xml\n"
    )
    return txt, 200, {"Content-Type": "text/plain; charset=utf-8"}


# ไฟล์ยืนยันความเป็นเจ้าของเว็บ ของ Google Search Console — ห้ามลบ!
GSC_TOKEN = "google4f947fb5ceb78f37"


@app.route(f"/{GSC_TOKEN}.html")
def google_verify():
    return (f"google-site-verification: {GSC_TOKEN}.html", 200,
            {"Content-Type": "text/html; charset=utf-8"})


# ไฟล์ยืนยันความเป็นเจ้าของเว็บ ของ TikTok Developer Portal (แอป Claude) — ห้ามลบ!
TIKTOK_VERIFY_FILE = "tiktokBmkFqhvxApalltojJvDf2rJpKZwVGl7O.txt"
TIKTOK_VERIFY_TOKEN = "BmkFqhvxApalltojJvDf2rJpKZwVGl7O"


@app.route(f"/{TIKTOK_VERIFY_FILE}")
def tiktok_verify():
    return (f"tiktok-developers-site-verification={TIKTOK_VERIFY_TOKEN}", 200,
            {"Content-Type": "text/plain; charset=utf-8"})


def _meta_health_data() -> dict:
    """เช็คสุขภาพ token บอท Meta (Lullabell) — คืน dict ธรรมดา
    ถ้าตั้ง META_APP_SECRET จะบอกวันหมดอายุ token ด้วย

    25 ส.ค. 2026 แยกออกมาจาก view เพื่อให้ /morning-brief เรียกใช้ได้ด้วย (ไม่ก๊อปโค้ดซ้ำ)"""
    if not META_PAGE_TOKEN:
        return {"ok": False, "error": "no META_PAGE_TOKEN"}
    out = {"ok": False}
    try:
        # 12 ก.ย. 2026: token จากแอปใหม่ (dev mode) ไม่มี pages_read_engagement → /me?fields=name
        # ตอบ (#100) ทั้งที่ส่งข้อความได้ปกติ จึงขอแค่ id ก่อน แล้วค่อยลองขอ name แยก (ไม่บังคับ)
        r = requests.get(f"{meta_bot.GRAPH}/me",
                         params={"access_token": META_PAGE_TOKEN, "fields": "id"},
                         timeout=10)
        d = r.json()
        if r.ok:
            out["ok"] = True
            out["page_id"] = d.get("id")
            rn = requests.get(f"{meta_bot.GRAPH}/me",
                              params={"access_token": META_PAGE_TOKEN, "fields": "name"},
                              timeout=10)
            if rn.ok:
                out["page"] = rn.json().get("name")
            else:
                out["page_note"] = "อ่านชื่อเพจไม่ได้ (ไม่มี pages_read_engagement) — ไม่กระทบการตอบแชท"
        else:
            out["error"] = ((d.get("error") or {}).get("message") or "")[:200]
        # ถ้ามี app secret → ถาม Meta ตรงๆ ว่า token หมดอายุเมื่อไหร่ (0 = ไม่มีกำหนด)
        # ค่าดีฟอลต์ = แอปใหม่ ThaiLineBot Chat (24 ส.ค. 2026) — แอปเก่า 1558681259271673 ตายไปกับบัญชี FB เก่า
        if META_APP_SECRET:
            app_id = os.environ.get("META_APP_ID", "918453644145747")
            rd = requests.get(f"{meta_bot.GRAPH}/debug_token",
                              params={"input_token": META_PAGE_TOKEN,
                                      "access_token": f"{app_id}|{META_APP_SECRET}"},
                              timeout=10)
            dd = (rd.json().get("data") or {}) if rd.ok else {}
            out["expires_at"] = dd.get("expires_at")                    # 0 = never
            out["data_access_expires_at"] = dd.get("data_access_expires_at")
            out["scopes"] = dd.get("scopes", [])
            out["has_publish_scope"] = "pages_manage_posts" in out["scopes"]
            out["can_message"] = "pages_messaging" in out["scopes"]
            if out["scopes"]:
                # token ที่มีแค่ pages_messaging เรียก /me ไม่ได้เลย (แม้ขอ id) แต่ส่งข้อความได้
                # → ตัดสิน ok จาก scope ที่ Meta รับรองผ่าน debug_token แทน
                if out["can_message"]:
                    if not out["ok"]:
                        out["me_note"] = out.pop("error", "")
                    out["ok"] = True
                else:
                    out["ok"] = False
                    out["error"] = "token ไม่มี pages_messaging"
    except Exception as e:
        out["error"] = str(e)[:200]
    return out


# ---- 12 ก.ย. 2026: ร่องรอย webhook Meta ล่าสุด (in-memory, หายเมื่อ restart) ----
# ไว้พิสูจน์ว่า "ลูกค้าทักแล้วบอทตอบจริงไหม" โดยไม่ต้องเปิด Render logs (บัญชี jarkkitni ซึ่งเครื่องอื่นเข้าไม่ถึง)
# เก็บแค่ปลายทาง PSID 4 ตัวท้าย + หัวข้อความ 40 ตัว — ไม่เก็บโทเค็น/ข้อความเต็ม
import collections as _collections
import time as _time
META_TRACE = _collections.deque(maxlen=60)


def _trace(kind: str, **kw):
    kw["t"] = _time.strftime("%Y-%m-%d %H:%M:%S", _time.gmtime()) + "Z"
    kw["kind"] = kind
    META_TRACE.append(kw)


_orig_send_message = meta_bot.send_message


def _traced_send_message(page_token, recipient_id, text, quick_replies=None):
    status, resp = _orig_send_message(page_token, recipient_id, text, quick_replies=quick_replies)
    _trace("send", to="…" + str(recipient_id)[-4:], status=status,
           ok=(status == 200), head=(text or "")[:40],
           err=None if status == 200 else str(resp)[:160])
    return status, resp


meta_bot.send_message = _traced_send_message


@app.route("/api/meta-trace")
def meta_trace():
    """ร่องรอย webhook/การส่งล่าสุด — ล็อกด้วย META_VERIFY_TOKEN (ของที่มีอยู่แล้ว)"""
    token = request.args.get("token", "")
    if not token or token != META_VERIFY_TOKEN or not META_VERIFY_TOKEN:
        return jsonify({"ok": False, "error": "unauthorized"}), 403
    return jsonify({"ok": True, "count": len(META_TRACE), "events": list(META_TRACE)})


@app.route("/api/ai-diag")
def api_ai_diag():
    """ยิง AI จริง 1 ครั้งตาม tier ของร้าน (คำตอบสั้นมาก) — พิสูจน์ว่า "generate ได้" ไม่ใช่แค่ key อยู่
    บทเรียน 21 ส.ค. 2026: /api/ai-health เขียวได้ทั้งที่เครดิต Gemini หมด (ListModels ผ่านแต่ generate 429)
    ล็อกด้วย META_VERIFY_TOKEN เหมือน /api/meta-trace · ?slug=lullabell (ค่าเริ่มต้น)"""
    token = request.args.get("token", "")
    if not token or token != META_VERIFY_TOKEN or not META_VERIFY_TOKEN:
        return jsonify({"ok": False, "error": "unauthorized"}), 403
    slug = request.args.get("slug", "lullabell")
    t0 = _time.time()
    # ?discover=1 → ถาม ListModels สดๆ ว่าโปรเจกต์นี้ใช้โมเดลอะไรได้บ้าง (ไว้เลือกตัวแรกของลิสต์ให้ถูก)
    if request.args.get("discover"):
        models = ai_guard._gemini_discover_models(force=True)
        return jsonify({"ok": bool(models), "gemini_available": models[:20],
                        "error": ai_guard._gemini_discovered.get("error", ""),
                        "ms": int((_time.time() - t0) * 1000)})
    # ?model=<gemini model> → ยิงโมเดลนั้นตัวเดียวตรงๆ (วัดความเร็ว/ใช้ได้ไหม ก่อนเอาขึ้นเป็นตัวแรกของลิสต์)
    one_model = request.args.get("model", "")
    if one_model:
        try:
            text = ai_guard._call_gemini("ตอบสั้นๆ แค่คำว่า OK", 64, slug=slug, models=[one_model])
            return jsonify({"ok": True, "model": one_model, "reply": (text or "")[:40],
                            "ms": int((_time.time() - t0) * 1000)})
        except Exception as e:
            return jsonify({"ok": False, "model": one_model, "error": str(e)[:300],
                            "ms": int((_time.time() - t0) * 1000)}), 502
    try:
        cfg = meta_bot.load_cfg(slug)
        tier = cfg.get("ai_tier", "smart")
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY) if ANTHROPIC_API_KEY else None
        # max_tokens 64 ไม่ใช่ 8 — โมเดลที่ยังคิดในใจแม้สั่ง thinkingBudget=0 จะกินโควตาจนคำตอบว่าง (เจอ 12 ก.ย.)
        text = ai_guard.call(client, "ตอบสั้นๆ แค่คำว่า OK", max_tokens=64, smart=False,
                             tier=tier, slug=slug)
        b = ai_guard.health(slug)
        return jsonify({"ok": True, "slug": slug, "tier": tier, "provider": b.get("last_provider"),
                        "reply": (text or "")[:40], "ms": int((_time.time() - t0) * 1000),
                        "gemini_trace": list(ai_guard.LAST_GEMINI_TRACE),
                        "gemini_models": ai_guard.GEMINI_MODELS,
                        "gemini_discovered": list(ai_guard._gemini_discovered.get("models", []))[:12]})
    except Exception as e:
        b = ai_guard.health(slug)
        return jsonify({"ok": False, "slug": slug, "error": str(e)[:300],
                        "last_error": b.get("last_error"), "ms": int((_time.time() - t0) * 1000),
                        "gemini_trace": list(ai_guard.LAST_GEMINI_TRACE)}), 502


@app.route("/api/meta-health")
def meta_health():
    """เช็คสุขภาพ token บอท Meta (Lullabell) — ใช้บนการ์ด Monitor"""
    return jsonify(_meta_health_data())


@app.route("/api/n8n/facebook-post", methods=["POST"])
def n8n_facebook_post():
    """n8n เรียกมาเพื่อโพสต์แคปชั่นลงเพจ Facebook ตรงผ่าน Graph API
    บายพาส Postiz (มีบั๊ก hardcode scope เก่า read_insights ที่ Meta เลิกรองรับแล้ว)
    ต้องส่ง secret ให้ตรงกับ N8N_POST_SECRET ที่ตั้งไว้บน Render"""
    if not N8N_POST_SECRET:
        return jsonify({"success": False, "error": "N8N_POST_SECRET ยังไม่ได้ตั้งบน Render"}), 503
    body = request.get_json(silent=True) or {}
    got_secret = (body.get("secret") or "").strip()
    if got_secret != N8N_POST_SECRET.strip():
        # ไม่โชว์ค่าจริงเพื่อความปลอดภัย แต่บอกความยาวช่วย debug เคส copy-paste เผลอมีช่องว่าง/ตัดตัวอักษร
        return jsonify({
            "success": False, "error": "invalid secret",
            "hint": f"ได้รับ {len(got_secret)} ตัวอักษร ต้องการ {len(N8N_POST_SECRET.strip())} ตัวอักษร"
        }), 403
    message = (body.get("message") or "").strip()
    if not message:
        return jsonify({"success": False, "error": "missing message"}), 400
    ok, result = meta_bot.post_to_facebook_page(
        META_PAGE_TOKEN, META_PAGE_ID, message, link=body.get("link"))
    if ok:
        return jsonify({"success": True, "post_id": result})
    return jsonify({"success": False, "error": result}), 502


@app.route("/webhook/meta", methods=["GET", "POST"])
def meta_webhook():
    """Facebook Messenger + Instagram DM webhook สำหรับบอทร้านลูกค้า (Lullabell)"""
    # --- GET: ยืนยัน webhook (hub challenge) ---
    if request.method == "GET":
        if (request.args.get("hub.mode") == "subscribe"
                and request.args.get("hub.verify_token") == META_VERIFY_TOKEN
                and META_VERIFY_TOKEN):
            return request.args.get("hub.challenge", ""), 200
        return "forbidden", 403

    # --- POST: รับ event ข้อความ ---
    body = request.get_data()
    sig = request.headers.get("X-Hub-Signature-256", "")
    if not meta_bot.verify_signature(META_APP_SECRET, body, sig):
        _trace("bad_signature", has_header=bool(sig))
        return "bad signature", 403
    try:
        data = json.loads(body or b"{}")
    except Exception:
        return "bad json", 400
    try:
        _entries = data.get("entry", []) or []
        _trace("post", obj=data.get("object"), entries=len(_entries),
               fmt=",".join(sorted({k for _e in _entries for k in ("messaging", "changes", "standby")
                                    if _e.get(k)})) or "other")
        for _e in _entries:
            for _m in _e.get("messaging", []) or []:
                _msg = _m.get("message") or {}
                _trace("in", obj=data.get("object"), page=str(_e.get("id", "")),
                       frm="…" + str((_m.get("sender") or {}).get("id", ""))[-4:],
                       head=(_msg.get("text") or ("[attachment]" if _msg.get("attachments") else
                             ("[postback]" if _m.get("postback") else "")))[:40],
                       echo=bool(_msg.get("is_echo")))
    except Exception:
        pass

    # ---- Lullabell แยกดีพลอยแล้ว (21 ก.ค. 2026): ถ้า event นี้มาจากเพจ Lullabell ให้ forward
    # raw body + signature ไปยัง service เดี่ยวแทน ไม่ handle เองที่นี่ (กันตอบซ้ำ 2 รอบ)
    # ลายเซ็นยัง valid ที่ปลายทางเพราะ META_APP_SECRET เป็นค่าเดียวกัน (App เดียวกัน)
    # ทำงานเฉพาะเมื่อตั้ง LULLABELL_FORWARD_URL — ถ้าไม่ตั้ง Lullabell ตอบในนี้ตามปกติ (multi-tenant)
    if LULLABELL_FORWARD_URL:
        entry_ids = {str(e.get("id", "")) for e in data.get("entry", [])}
        if LULLABELL_PAGE_ID in entry_ids:
            # 22 ก.ค. 2026 — เดิม timeout=8 วิ + กลืน error เงียบ + ตอบ Meta ว่า 200 สำเร็จ
            # บน Render free tier service ที่หลับอยู่ใช้เวลาตื่น ~50 วิ → ข้อความแรกหลังไม่มีคนทัก
            # 15 นาที จะ timeout ทุกครั้ง แล้ว Meta ก็ไม่ส่งซ้ำเพราะเราตอบ 200 ไปแล้ว
            # = ข้อความลูกค้าหายเงียบ ไม่มีใครรู้ (ตระกูลเดียวกับบทเรียน key หมดอายุ 18 ก.ค.)
            # แก้: timeout ยาวขึ้น + ลองซ้ำ 1 ครั้ง (เผื่อครั้งแรกไปปลุกเครื่องให้ตื่นพอดี) + พลาดจริงเด้ง LINE
            fwd_headers = {"X-Hub-Signature-256": sig,
                           "Content-Type": request.headers.get("Content-Type", "application/json")}
            last_err = ""
            for attempt in (1, 2):
                try:
                    fr = requests.post(LULLABELL_FORWARD_URL, data=body,
                                       headers=fwd_headers, timeout=25)
                    if fr.status_code < 400:
                        last_err = ""
                        break
                    last_err = f"HTTP {fr.status_code}: {fr.text[:120]}"
                except Exception as e:
                    last_err = f"{type(e).__name__}: {str(e)[:150]}"
                if attempt == 1:
                    print(f"[meta_webhook] forward ครั้งที่ 1 พลาด ({last_err}) — ลองใหม่อีกครั้ง",
                          flush=True)
            if last_err:
                traceback.print_exc()
                msg = ("🔴 ข้อความลูกค้าร้านทำผมอาจหาย!\n"
                       f"forward ไป lullabell-bot ไม่สำเร็จ 2 ครั้ง\n{last_err}\n"
                       "เช็ค: lullabell-bot.onrender.com/ (อาจหลับอยู่)\n"
                       "แก้ด่วน: ลบ env LULLABELL_FORWARD_URL ออก = กลับมาตอบที่ service นี้ทันที")
                print("[meta_webhook]", msg, flush=True)
                try:
                    _push_line(LINE_USER_ID, msg)
                except Exception as e2:
                    print("[meta_webhook] เตือน LINE ก็ไม่สำเร็จ:", str(e2)[:150], flush=True)
            return "EVENT_RECEIVED", 200

    # ตอบเฉพาะ object ที่เกี่ยวกับข้อความ (page = Messenger, instagram = IG DM)
    if data.get("object") in ("page", "instagram"):
        try:
            client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
            meta_bot.handle(data, client, page_token=META_PAGE_TOKEN,
                            slug=META_SLUG, notify_fn=_push_line,
                            line_user_id=LINE_USER_ID,
                            # 22 ก.ค. 2026: บอกว่าเลขนี้คือเพจหลักของเรา (ร้านทำผม) เพจอื่นที่ไม่ได้
                            # ลงทะเบียนใน shop_pages = แปลกหน้า → เตือน (หรือบล็อกถ้าตั้ง allowlist แล้ว)
                            default_page_id=LULLABELL_PAGE_ID)
        except Exception as e:
            traceback.print_exc()
            # ตอบ 200 เสมอ ไม่งั้น Meta จะ retry รัวๆ
            print("[meta_webhook] error:", str(e)[:200])
    return "EVENT_RECEIVED", 200


@app.route("/api/admin/warm-attachment")
def api_admin_warm_attachment():
    """อัปโหลดรูป (เช่น การ์ดแผนที่ร้าน) เข้า Meta แบบ reusable ครั้งเดียว ได้ attachment_id กลับมา
    ใส่ใน config (contact.map_attachment_id) แทนการส่ง url ตรงๆ ทุกครั้ง — กัน Meta fetch url เราไม่ทัน
    ตอน Render free tier เพิ่งตื่นจาก spin-down (สาเหตุ error #100/2018007 'Upload failed' ที่เจอ 20 ก.ค.)
    เรียกครั้งเดียวตอนตั้งค่า ป้องกันด้วย META_VERIFY_TOKEN เดิม (ของที่มีอยู่แล้ว ไม่ต้องเพิ่ม secret ใหม่)
    รองรับ ?image_url=<url> override เพื่อ diagnose ว่าปัญหาเจาะจงกับ url ของเรา หรือเป็นที่ token/permission ฝั่ง Meta
    self_fetch = เราลองโหลด url นั้นเองก่อน (เห็น status/content-type/size จริงตามที่ Meta น่าจะเห็น)"""
    token = request.args.get("token", "")
    if not token or token != META_VERIFY_TOKEN or not META_VERIFY_TOKEN:
        return jsonify({"ok": False, "error": "unauthorized"}), 403
    slug = request.args.get("slug", "lullabell")
    override_url = request.args.get("image_url", "")
    # platform=instagram → อัปโหลดแยกสำหรับ IG โดยเฉพาะ (attachment_id ปกติ/ไม่ระบุ platform ผูกกับ FB
    # เท่านั้น IG resolve ไม่ได้ — เจอจริง 21 ก.ค. รูปขึ้น FB แต่ไม่ขึ้น IG)
    platform = request.args.get("platform", "")
    # multi-tenant (21 ก.ค. 2026): ร้านใหม่ที่ไม่ใช่ Lullabell ต้อง warm ด้วย page_token ของร้านตัวเอง
    # ไม่ใช่ META_PAGE_TOKEN — ถ้าไม่ใส่ ?page_token= มา ใช้ META_PAGE_TOKEN เดิม (พฤติกรรมเดิมเป๊ะ)
    override_token = request.args.get("page_token", "") or META_PAGE_TOKEN
    try:
        cfg = meta_bot.load_cfg(slug)
        image_url = override_url or cfg.get("contact", {}).get("map_image", "")
        if not image_url:
            return jsonify({"ok": False, "error": "no map_image in config"}), 400

        self_fetch = {}
        try:
            hr = requests.get(image_url, timeout=15, headers={"User-Agent": "facebookexternalhit/1.1"})
            self_fetch = {
                "status": hr.status_code,
                "content_type": hr.headers.get("Content-Type"),
                "content_length": hr.headers.get("Content-Length") or len(hr.content),
            }
        except Exception as e:
            self_fetch = {"error": str(e)[:200]}

        status, resp = meta_bot.upload_reusable_attachment(override_token, image_url, platform=platform)
        ok = status == 200
        attachment_id = None
        if ok:
            try:
                attachment_id = json.loads(resp).get("attachment_id")
            except Exception:
                pass
        return jsonify({"ok": ok, "status": status, "response": resp, "attachment_id": attachment_id,
                         "image_url": image_url, "self_fetch": self_fetch})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:300]}), 500


@app.route("/api/admin/token-info")
def api_admin_token_info():
    """เช็ค scope/สิทธิ์จริงของ META_PAGE_TOKEN ผ่าน Meta debug_token API
    ตั้งใจ diagnose error (#100) Upload failed / 2018007 ที่เกิดกับทุก url (แม้ url ภายนอกที่รู้ว่า
    ใช้ได้แน่ๆ ก็พังเหมือนกัน — ตัดปัจจัย url/hosting ของเราทิ้งไปแล้ว 20 ก.ค.) เหลือทางที่เป็นไปได้คือ
    token หมด scope/permission สำหรับส่ง attachment (pages_messaging ระดับ Advanced Access)
    ป้องกันด้วย META_VERIFY_TOKEN เดิม"""
    token = request.args.get("token", "")
    if not token or token != META_VERIFY_TOKEN or not META_VERIFY_TOKEN:
        return jsonify({"ok": False, "error": "unauthorized"}), 403
    # multi-tenant (21 ก.ค. 2026): เช็ค token ของร้านอื่นได้ด้วย ?page_token= override (ไม่ใส่ = META_PAGE_TOKEN เดิม)
    check_token = request.args.get("page_token", "") or META_PAGE_TOKEN
    try:
        r = requests.get(f"{meta_bot.GRAPH}/debug_token",
                          params={"input_token": check_token, "access_token": check_token},
                          timeout=15)
        return jsonify({"status": r.status_code, "data": r.json()})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)[:300]}), 500


@app.route("/api/admin/add-shop-page", methods=["POST"])
def api_admin_add_shop_page():
    """ลงทะเบียน page_id ใหม่ -> slug/page_token ในตาราง shop_pages (multi-tenant routing,
    นกน้อยพิมพ์รัง เฟส 2 — 21 ก.ค. 2026) ทำให้รับร้านใหม่ = แค่เพิ่มแถวข้อมูล ไม่ต้อง deploy
    service ใหม่/ตั้ง env var ชุดใหม่ต่อร้านอีกต่อไป (แต่ configs/{slug}.json ยังต้อง commit เข้า repo
    เหมือนเดิม — ยังไม่ได้ย้าย config เข้า DB รอบนี้)
    ป้องกันด้วย META_VERIFY_TOKEN เดิม (ของที่มีอยู่แล้ว ไม่ต้องเพิ่ม secret ใหม่)
    body: {"token": "...", "page_id": "...", "slug": "...", "page_token": "...",
           "platform": "facebook|instagram" (ไม่บังคับ), "note": "..." (ไม่บังคับ)}"""
    body = request.get_json(silent=True) or {}
    token = request.args.get("token", "") or body.get("token", "")
    if not token or token != META_VERIFY_TOKEN or not META_VERIFY_TOKEN:
        return jsonify({"ok": False, "error": "unauthorized"}), 403
    page_id = (body.get("page_id") or "").strip()
    slug = (body.get("slug") or "").strip()
    page_token = (body.get("page_token") or "").strip()
    if not (page_id and slug and page_token):
        return jsonify({"ok": False, "error": "need page_id, slug, page_token"}), 400
    ok, err = meta_bot.upsert_page_mapping(
        page_id, slug, page_token,
        platform=body.get("platform", ""), note=body.get("note", ""))
    return jsonify({"ok": ok, "error": err or None})


@app.route("/api/admin/list-shop-pages")
def api_admin_list_shop_pages():
    """ดู mapping page_id -> slug ปัจจุบันทั้งหมดใน shop_pages — ไว้เช็คตอนตั้งค่า/ดีบัก
    ป้องกันด้วย META_VERIFY_TOKEN เดิม (ตัด page_token จริงออกจาก response กันหลุด แสดงแค่ 8 ตัวท้าย)"""
    token = request.args.get("token", "")
    if not token or token != META_VERIFY_TOKEN or not META_VERIFY_TOKEN:
        return jsonify({"ok": False, "error": "unauthorized"}), 403
    rows = meta_bot.list_page_mappings()
    safe_rows = [{**r, "page_token": f"...{(r.get('page_token') or '')[-8:]}"} for r in rows]
    return jsonify({"ok": True, "count": len(safe_rows), "shops": safe_rows})


@app.route("/api/admin/reload-page-map", methods=["POST"])
def api_admin_reload_page_map():
    """บังคับรีเฟรช cache ในแรมของ page map ทันที (ข้าม TTL 5 นาที) — เรียกทันทีหลัง add-shop-page
    ตอนตั้งค่าร้านใหม่ จะได้ไม่ต้องรอ ป้องกันด้วย META_VERIFY_TOKEN เดิม"""
    token = request.args.get("token", "")
    if not token or token != META_VERIFY_TOKEN or not META_VERIFY_TOKEN:
        return jsonify({"ok": False, "error": "unauthorized"}), 403
    meta_bot._load_page_map(force=True)
    return jsonify({"ok": True, "loaded": len(meta_bot._page_map)})


@app.route("/webhook/line/lullabell", methods=["POST"])
def lullabell_line_webhook():
    """LINE OA webhook ของร้านลูกค้า (@lullabell) — ใช้ AI advisor ตัวเดียวกับ /webhook/meta
    คนละ endpoint กับ /webhook เดิม (นั่นคือ LINE OA ของ ForexAI Pro เอง — คนละ Channel Secret/Token)"""
    body = request.get_data()
    sig = request.headers.get("X-Line-Signature", "")
    if not meta_bot.verify_line_signature(LULLABELL_LINE_CHANNEL_SECRET, body, sig):
        return jsonify({"message": "invalid signature"}), 403
    try:
        data = json.loads(body or b"{}")
    except Exception:
        return jsonify({"message": "bad json"}), 400

    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        meta_bot.handle_line(data, client, channel_token=LULLABELL_LINE_CHANNEL_TOKEN,
                              slug=META_SLUG, notify_fn=_push_line,
                              line_user_id=LINE_USER_ID)
    except Exception as e:
        traceback.print_exc()
        print("[lullabell_line_webhook] error:", str(e)[:200])
    return jsonify({"message": "ok"}), 200


@app.route("/webhook/line/rangkafae", methods=["POST"])
def rangkafae_line_webhook():
    """LINE OA webhook ของ "รังกาแฟ" (ร้านจำลองคุมเอง — เดโม/เคสศึกษานกน้อยเปิดรัง, 23 ก.ค. 2026)
    ก๊อปแพทเทิร์นจาก lullabell_line_webhook ตรงๆ ต่างกันแค่ channel secret/token + slug คงที่
    (ไม่ใช้ META_SLUG เพราะตัวนั้นเป็นค่า default ของร้านหลัก/lullabell)"""
    body = request.get_data()
    sig = request.headers.get("X-Line-Signature", "")
    if not meta_bot.verify_line_signature(RANGKAFAE_LINE_CHANNEL_SECRET, body, sig):
        return jsonify({"message": "invalid signature"}), 403
    try:
        data = json.loads(body or b"{}")
    except Exception:
        return jsonify({"message": "bad json"}), 400

    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        meta_bot.handle_line(data, client, channel_token=RANGKAFAE_LINE_CHANNEL_TOKEN,
                              slug="rangkafae", notify_fn=_push_line,
                              line_user_id=LINE_USER_ID)
    except Exception as e:
        traceback.print_exc()
        print("[rangkafae_line_webhook] error:", str(e)[:200])
    return jsonify({"message": "ok"}), 200


# ===== E-commerce admin proxy (ปลอดภัย: service role + PIN แทน anon key) =====
def _ec_pin_ok() -> bool:
    pin = request.args.get("pin", "") or (request.get_json(silent=True) or {}).get("pin", "")
    return bool(EC_ADMIN_PIN) and pin == EC_ADMIN_PIN


def _ec_sb_headers() -> dict:
    return {"apikey": seo_tracker.SUPABASE_KEY,
            "Authorization": f"Bearer {seo_tracker.SUPABASE_KEY}",
            "Content-Type": "application/json"}


@app.route("/api/ec/orders")
def ec_orders():
    if not _ec_pin_ok():
        return jsonify({"error": "unauthorized"}), 403
    r = requests.get(f"{seo_tracker.SUPABASE_URL}/rest/v1/ec_orders?select=*&order=created_at.desc",
                     headers=_ec_sb_headers(), timeout=15)
    return (r.text, r.status_code, {"Content-Type": "application/json"})


@app.route("/api/ec/order-items")
def ec_order_items():
    if not _ec_pin_ok():
        return jsonify({"error": "unauthorized"}), 403
    oid = re.sub(r"[^0-9]", "", request.args.get("order_id", ""))
    if not oid:
        return jsonify({"error": "bad order_id"}), 400
    r = requests.get(f"{seo_tracker.SUPABASE_URL}/rest/v1/ec_order_items?order_id=eq.{oid}&select=*",
                     headers=_ec_sb_headers(), timeout=15)
    return (r.text, r.status_code, {"Content-Type": "application/json"})


@app.route("/api/ec/products")
def ec_products_proxy():
    if not _ec_pin_ok():
        return jsonify({"error": "unauthorized"}), 403
    r = requests.get(f"{seo_tracker.SUPABASE_URL}/rest/v1/ec_products?select=*&order=id.asc",
                     headers=_ec_sb_headers(), timeout=15)
    return (r.text, r.status_code, {"Content-Type": "application/json"})


@app.route("/api/ec/order-status", methods=["POST"])
def ec_order_status():
    if not _ec_pin_ok():
        return jsonify({"error": "unauthorized"}), 403
    d = request.get_json(force=True) or {}
    oid = re.sub(r"[^0-9]", "", str(d.get("id", "")))
    status = d.get("status", "")
    if not oid or status not in ("pending", "confirmed", "shipping", "delivered", "cancelled"):
        return jsonify({"error": "bad id/status"}), 400
    r = requests.patch(f"{seo_tracker.SUPABASE_URL}/rest/v1/ec_orders?id=eq.{oid}",
                       headers={**_ec_sb_headers(), "Prefer": "return=minimal"},
                       json={"status": status}, timeout=15)
    return (r.text or "{}", r.status_code, {"Content-Type": "application/json"})


def _policy_html(fname: str, path: str) -> str:
    """หน้านโยบาย + canonical + แถบเมนูเว็บ (15 พ.ย. 2026 — ผลตรวจ QE ก่อน AdSense)
    เติมตอนเสิร์ฟ ไม่แตะเนื้อหาไฟล์ — ข้อความในไฟล์คือฉบับที่ส่ง Meta App Review ไปแล้ว"""
    p = os.path.join(os.path.dirname(__file__), fname)
    with open(p, "r", encoding="utf-8") as f:
        html = f.read()
    if 'rel="canonical"' not in html:
        html = html.replace("</head>", f'<link rel="canonical" href="{BASE_URL}{path}">\n</head>', 1)
    return html.replace("<body>", "<body>" + blog.site_header_html(""), 1)


@app.route("/privacy")
def privacy_page():
    """Privacy Policy — จำเป็นสำหรับ Meta App Review (ห้ามลบ)"""
    return _policy_html("privacy.html", "/privacy"), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/data-deletion")
def data_deletion_page():
    """Data Deletion Instructions — จำเป็นสำหรับ Meta App Review (ห้ามลบ)"""
    p = os.path.join(os.path.dirname(__file__), "data_deletion.html")
    with open(p, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/terms")
def terms_page():
    """Terms of Service — ช่อง "URL ข้อกำหนดของบริการ" ของ Meta App (24 ส.ค. 2026, ห้ามลบ)
    เดิมช่องนั้นชี้ไป https://www.facebook.com/ (ค่าดีฟอลต์ที่ Meta เติมมา) เพราะเรายังไม่มีหน้านี้"""
    return _policy_html("terms.html", "/terms"), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/portfolio")
def portfolio_page():
    """หน้า Portfolio รวมผลงาน (ส่งลูกค้า FastWork) — render จาก portfolio.json · เพิ่มผลงาน = แก้ JSON · ห้ามลบ"""
    base = os.path.dirname(__file__)
    with open(os.path.join(base, "portfolio.html"), "r", encoding="utf-8") as f:
        html = f.read()
    with open(os.path.join(base, "portfolio.json"), "r", encoding="utf-8") as f:
        data = f.read()
    html = html.replace("/*__PORTFOLIO_DATA__*/ {}", data)
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/opennest")
def opennest_page():
    """แผนสอนเวิร์กช็อปนกน้อยเปิดรัง — เปิดจากการ์ดเทคนิคบน /monitor (22 ก.ค. 2026)
    noindex อยู่ในตัวไฟล์แล้ว (มีสคริปต์ขาย/ราคา ไม่ให้ Google เก็บ — แพทเทิร์นเดียวกับ /hunter)"""
    p = os.path.join(os.path.dirname(__file__), "opennest.html")
    with open(p, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/posttoday")
def posttoday_page():
    """Landing สำหรับแอป TikTok Content Posting (Website URL ที่ยื่น App Review) — ห้ามลบ"""
    p = os.path.join(os.path.dirname(__file__), "posttoday.html")
    with open(p, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/posttoday/privacy")
def posttoday_privacy_page():
    """Privacy Policy สำหรับ TikTok App Review — ห้ามลบ"""
    p = os.path.join(os.path.dirname(__file__), "posttoday_privacy.html")
    with open(p, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/posttoday/terms")
def posttoday_terms_page():
    """Terms of Service สำหรับ TikTok App Review — ห้ามลบ"""
    p = os.path.join(os.path.dirname(__file__), "posttoday_terms.html")
    with open(p, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


# ===== TikTok OAuth (PKCE) — Redirect URI ที่ยื่นใน TikTok Developer Portal (แอป Claude) — ห้ามลบ =====
# ต้องตั้ง env vars บน Render: TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET (ค่าเดียวกับใน Developer Portal > Credentials)

@app.route("/posttoday/login")
def posttoday_login():
    """เริ่ม OAuth2 PKCE flow — ปุ่ม 'Connect TikTok' บนเว็บกดมาที่นี่"""
    if not (TIKTOK_CLIENT_KEY):
        return "TikTok ยังไม่ได้ตั้งค่า (ขาด TIKTOK_CLIENT_KEY ใน env)", 500

    state = _secrets.token_urlsafe(16)
    code_verifier = _secrets.token_urlsafe(64)
    code_challenge = hashlib.sha256(code_verifier.encode()).hexdigest()

    session["tiktok_state"] = state
    session["tiktok_code_verifier"] = code_verifier

    redirect_uri = f"{BASE_URL}/posttoday/callback"
    auth_url = "https://www.tiktok.com/v2/auth/authorize/?" + "&".join(
        f"{k}={requests.utils.quote(str(v), safe='')}" for k, v in {
            "client_key": TIKTOK_CLIENT_KEY,
            "scope": "video.publish,video.upload,user.info.basic",
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "state": state,
            "code_challenge": code_challenge,
            "code_challenge_method": "S256",
        }.items()
    )
    return redirect(auth_url)


@app.route("/posttoday/callback")
def posttoday_callback():
    """รับ OAuth callback จาก TikTok → แลก code เป็น token → แสดงผลสำเร็จ — ห้ามลบ (คือ Redirect URI ที่ยื่นไว้)"""
    error = request.args.get("error")
    if error:
        return f"<h2>❌ TikTok ปฏิเสธการเชื่อมต่อ: {error}</h2><a href='/posttoday'>กลับ</a>", 400

    code = request.args.get("code")
    state = request.args.get("state")
    if not code or not state or state != session.get("tiktok_state"):
        return "<h2>❌ state ไม่ตรงกัน หรือไม่มี code (session อาจหมดอายุ ลองเชื่อมต่อใหม่)</h2><a href='/posttoday'>กลับ</a>", 400

    code_verifier = session.get("tiktok_code_verifier", "")
    redirect_uri = f"{BASE_URL}/posttoday/callback"

    try:
        resp = requests.post(
            "https://open.tiktokapis.com/v2/oauth/token/",
            data={
                "client_key": TIKTOK_CLIENT_KEY,
                "client_secret": TIKTOK_CLIENT_SECRET,
                "code": code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
                "code_verifier": code_verifier,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30,
        )
        data = resp.json()
    except Exception as e:
        return f"<h2>❌ แลก token ไม่สำเร็จ: {e}</h2><a href='/posttoday'>กลับ</a>", 500

    if resp.status_code != 200 or "access_token" not in data:
        return f"<h2>❌ แลก token ไม่สำเร็จ</h2><pre>{json.dumps(data, indent=2, ensure_ascii=False)}</pre><a href='/posttoday'>กลับ</a>", 400

    # เคลียร์ state/verifier หลังใช้เสร็จ (แต่เก็บ access_token ไว้ใช้ต่อตอนเลือกวิดีโอ+publish)
    session.pop("tiktok_state", None)
    session.pop("tiktok_code_verifier", None)
    session["tiktok_access_token"] = data["access_token"]
    session["tiktok_open_id"] = data.get("open_id", "")

    display_name = ""
    try:
        u = requests.get(
            "https://open.tiktokapis.com/v2/user/info/",
            params={"fields": "display_name,username"},
            headers={"Authorization": f"Bearer {data['access_token']}"},
            timeout=15,
        ).json().get("data", {}).get("user", {})
        display_name = u.get("display_name", "")
    except Exception:
        pass

    return f"""<!DOCTYPE html><html lang="th"><head><meta charset="UTF-8">
    <title>เชื่อมต่อ TikTok สำเร็จ</title>
    <style>body{{font-family:sans-serif;background:#0d1117;color:#e9edf2;display:flex;height:100vh;align-items:center;justify-content:center;text-align:center}}
    a{{color:#4ea1ff}} .btn{{display:inline-block;margin-top:18px;padding:12px 26px;background:#fe2c55;color:#fff;
    border-radius:999px;text-decoration:none;font-weight:700}}</style></head><body>
    <div><h2>✓ เชื่อมต่อ TikTok สำเร็จ{f' — สวัสดีคุณ {display_name}' if display_name else ''}</h2>
    <a class="btn" href="/posttoday/publish">ถัดไป: เลือกวิดีโอ →</a>
    <p style="margin-top:14px"><a href="/posttoday">กลับหน้าแรก</a></p></div>
    </body></html>""", 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/posttoday/publish", methods=["GET"])
def posttoday_publish_page():
    """หน้าเลือกวิดีโอ + แคปชั่น + privacy level (ดึงตัวเลือกจริงจาก TikTok creator_info) — ห้ามลบ"""
    token = session.get("tiktok_access_token")
    if not token:
        return redirect("/posttoday/login")

    try:
        r = requests.post(
            "https://open.tiktokapis.com/v2/post/publish/creator_info/query/",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"},
            timeout=20,
        )
        cinfo = r.json().get("data", {}) or {}
    except Exception as e:
        return f"<h2>❌ ดึงข้อมูลบัญชี TikTok ไม่สำเร็จ: {e}</h2><a href='/posttoday'>กลับ</a>", 500

    privacy_options = cinfo.get("privacy_level_options") or ["SELF_ONLY"]
    nickname = cinfo.get("creator_nickname", "")
    options_html = "\n".join(
        f'<option value="{p}">{p}</option>' for p in privacy_options
    )

    return f"""<!DOCTYPE html><html lang="th"><head><meta charset="UTF-8">
<title>เลือกวิดีโอ — PostToday</title>
<style>
:root{{--bg:#0e0e14;--card:#181822;--accent:#fe2c55;--accent2:#25f4ee;--text:#f4f4f6;--muted:#a0a0b0}}
*{{box-sizing:border-box}}
body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:var(--bg);color:var(--text);
display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0;padding:24px}}
.card{{background:var(--card);border:1px solid #23232f;border-radius:16px;padding:36px;max-width:460px;width:100%}}
h2{{margin-top:0}}
.muted{{color:var(--muted);font-size:14px;margin-bottom:20px}}
label{{display:block;margin:16px 0 6px;font-size:14px;font-weight:600}}
input[type=text],select{{width:100%;padding:10px;border-radius:8px;border:1px solid #2a2a38;background:#0e0e14;color:var(--text)}}
input[type=file]{{width:100%}}
.chk{{display:flex;align-items:center;gap:8px;margin-top:10px;font-size:14px;color:var(--muted)}}
button{{margin-top:24px;width:100%;padding:13px;border:none;border-radius:999px;background:var(--accent);
color:#fff;font-weight:700;font-size:16px;cursor:pointer}}
.note{{margin-top:14px;font-size:12px;color:var(--muted)}}
</style></head><body>
<div class="card">
  <h2>🎬 เลือกวิดีโอโพสต์{f' — {nickname}' if nickname else ''}</h2>
  <p class="muted">แอปนี้ยังไม่ผ่านการอนุมัติจาก TikTok (unaudited) วิดีโอที่โพสต์จะถูกบังคับให้เป็นแบบส่วนตัว (มองเห็นได้เฉพาะตัวเอง) เสมอ ตามกติกาของ TikTok</p>
  <form action="/posttoday/publish" method="POST" enctype="multipart/form-data">
    <label>ไฟล์วิดีโอ</label>
    <input type="file" name="video" accept="video/*" required>

    <label>แคปชั่น</label>
    <input type="text" name="title" maxlength="150" placeholder="เขียนแคปชั่นสั้นๆ">

    <label>Privacy level</label>
    <select name="privacy_level" required>
      <option value="" disabled selected>-- เลือก --</option>
      {options_html}
    </select>

    <div class="chk"><input type="checkbox" name="disable_comment" id="dc"><label for="dc" style="margin:0">ปิดคอมเมนต์</label></div>
    <div class="chk"><input type="checkbox" name="disable_duet" id="dd"><label for="dd" style="margin:0">ปิด Duet</label></div>
    <div class="chk"><input type="checkbox" name="disable_stitch" id="ds"><label for="ds" style="margin:0">ปิด Stitch</label></div>

    <button type="submit">🚀 Publish ไป TikTok</button>
  </form>
  <p class="note">ใช้ TikTok Content Posting API (video.publish / video.upload) — อัปโหลดตรงไปยังบัญชี TikTok ของคุณเอง</p>
</div>
</body></html>""", 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/posttoday/publish", methods=["POST"])
def posttoday_publish_submit():
    """รับไฟล์วิดีโอ → เรียก TikTok video/init → อัปโหลดไบต์ไปยัง upload_url — ห้ามลบ"""
    token = session.get("tiktok_access_token")
    if not token:
        return redirect("/posttoday/login")

    video_file = request.files.get("video")
    privacy_level = request.form.get("privacy_level", "")
    title = request.form.get("title", "")[:150]
    if not video_file or not video_file.filename:
        return "<h2>❌ ไม่พบไฟล์วิดีโอ</h2><a href='/posttoday/publish'>กลับ</a>", 400
    if not privacy_level:
        return "<h2>❌ ต้องเลือก privacy level</h2><a href='/posttoday/publish'>กลับ</a>", 400

    video_bytes = video_file.read()
    video_size = len(video_bytes)
    if video_size == 0:
        return "<h2>❌ ไฟล์วิดีโอว่างเปล่า</h2><a href='/posttoday/publish'>กลับ</a>", 400

    init_payload = {
        "post_info": {
            "title": title,
            "privacy_level": privacy_level,
            "disable_duet": "disable_duet" in request.form,
            "disable_comment": "disable_comment" in request.form,
            "disable_stitch": "disable_stitch" in request.form,
            "video_cover_timestamp_ms": 1000,
        },
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": video_size,
            "chunk_size": video_size,
            "total_chunk_count": 1,
        },
    }

    try:
        init_resp = requests.post(
            "https://open.tiktokapis.com/v2/post/publish/video/init/",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"},
            json=init_payload,
            timeout=30,
        )
        init_data = init_resp.json()
    except Exception as e:
        return f"<h2>❌ เริ่มโพสต์ไม่สำเร็จ: {e}</h2><a href='/posttoday/publish'>กลับ</a>", 500

    err = init_data.get("error", {})
    if err.get("code") not in (None, "ok"):
        return f"<h2>❌ TikTok ปฏิเสธ: {err.get('code')} — {err.get('message')}</h2><a href='/posttoday/publish'>กลับ</a>", 400

    publish_id = init_data.get("data", {}).get("publish_id", "")
    upload_url = init_data.get("data", {}).get("upload_url", "")
    if not upload_url:
        return f"<h2>❌ ไม่ได้ upload_url กลับมา</h2><pre>{json.dumps(init_data, ensure_ascii=False, indent=2)}</pre><a href='/posttoday/publish'>กลับ</a>", 400

    try:
        put_resp = requests.put(
            upload_url,
            data=video_bytes,
            headers={
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes 0-{video_size - 1}/{video_size}",
            },
            timeout=120,
        )
    except Exception as e:
        return f"<h2>❌ อัปโหลดวิดีโอไม่สำเร็จ: {e}</h2><a href='/posttoday/publish'>กลับ</a>", 500

    if put_resp.status_code >= 300:
        return f"<h2>❌ อัปโหลดวิดีโอไม่สำเร็จ (HTTP {put_resp.status_code})</h2><pre>{put_resp.text[:800]}</pre><a href='/posttoday/publish'>กลับ</a>", 400

    return f"""<!DOCTYPE html><html lang="th"><head><meta charset="UTF-8">
    <title>โพสต์สำเร็จ — PostToday</title>
    <style>body{{font-family:sans-serif;background:#0d1117;color:#e9edf2;display:flex;height:100vh;
    align-items:center;justify-content:center;text-align:center}}a{{color:#4ea1ff}}</style></head><body>
    <div><h2>🚀 อัปโหลดวิดีโอสำเร็จแล้ว!</h2>
    <p>publish_id: <code>{publish_id}</code></p>
    <p style="color:#a0a0b0;font-size:14px;max-width:420px">โพสต์นี้เป็นแบบส่วนตัว (SELF_ONLY) เพราะแอปยังไม่ผ่านการอนุมัติจาก TikTok —
    เปิดแอป TikTok ของคุณเพื่อดูผล (Inbox หรือโปรไฟล์)</p>
    <p style="margin-top:14px"><a href="/posttoday">กลับหน้าแรก</a></p></div>
    </body></html>""", 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/botkit")
def botkit_page():
    """หน้าขาย BotKit
    HOME_MODE=blog (ดีฟอลต์ ตั้งแต่ 24 ต.ค. 2026): หน้าแรกเป็นหน้ารวมบทความ หน้าขายอยู่ที่นี่
    HOME_MODE=botkit: แบบเดิม (22 ก.ค. 2026) — หน้าขายเป็นหน้าแรก /botkit 301 มา / กัน duplicate content
    ลิงก์เก่าที่ส่งลูกค้าไปแล้ว + footer ของ landing SEO ใช้ได้ทั้งสองโหมด"""
    if HOME_MODE == "botkit":
        return redirect("/", code=301)
    _track_visit()
    return _botkit_html("/botkit"), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/api/botkit/order", methods=["POST"])
def botkit_order():
    """รับ order จากฟอร์ม → เด้ง LINE หาเจ้าของทันที"""
    from datetime import timezone
    try:
        d = request.get_json(force=True) or {}
        if not d.get("shop_name") or not d.get("contact"):
            return jsonify({"success": False, "error": "ข้อมูลไม่ครบ"}), 400

        # แหล่งที่พาลูกค้าคนนี้มา (จาก cookie ที่ปั๊มไว้ตอนเข้าเว็บครั้งแรก)
        src = request.cookies.get(seo_tracker.SRC_COOKIE, "direct")

        order = {
            "time":        datetime.now(timezone.utc).isoformat(),
            "source":      src,
            "shop_name":   str(d.get("shop_name", ""))[:100],
            "biz_type":    str(d.get("biz_type", ""))[:30],
            "contact_name": str(d.get("contact_name", ""))[:60],
            "contact":     str(d.get("contact", ""))[:60],
            "plan":        str(d.get("plan", ""))[:30],
            "page":        str(d.get("page", ""))[:200],
            "need":        str(d.get("need", ""))[:500],
            "status":      "new",
        }

        # ---- ฝั่งจ่ายเงิน: สร้าง QR พร้อมเพย์ให้เลยถ้าตั้ง PROMPTPAY_ID ไว้ ----
        # ไม่ได้ตั้ง env = ข้ามทั้งก้อน ฟอร์มสั่งซื้อยังทำงานเหมือนเดิมทุกอย่าง (ไม่พังของเก่า)
        pay = None
        base_price = PLAN_PRICE.get(order["plan"])
        if PROMPTPAY_ID and base_price:
            try:
                amount = _unique_pay_amount(base_price)
                qr = promptpay.make_payment_qr(PROMPTPAY_ID, amount)
                order["pay_amount"] = amount
                order["pay_status"] = "awaiting"
                pay = {
                    "amount": amount,
                    "base": base_price,
                    "qr_image": qr["image"],
                    "note": f"โอนยอด {amount:,.2f} บาท ให้ตรงทศนิยม แล้วกดปุ่มแจ้งโอน",
                }
            except Exception as e:
                # สร้าง QR ไม่ได้ ไม่ควรทำให้ order หลุด — บันทึก order ต่อ แล้วปิดการขายทางแชทแทน
                print(f"[api_server] สร้าง QR พร้อมเพย์ไม่สำเร็จ: {e}", flush=True)

        botkit_orders.insert(0, order)
        del botkit_orders[50:]
        _save_botkit_order(order)                   # persist ลง Supabase กันหายเวลา restart
        seo_tracker.log_order(src, order["plan"])   # นับ conversion

        biz = BIZ_LABEL.get(order["biz_type"], order["biz_type"] or "-")
        demo_url = (f"{BASE_URL}/demo/{order['biz_type']}"
                    if order["biz_type"] in ("beauty", "clinic", "spa", "restaurant")
                    else f"{BASE_URL}/botkit")

        msg = (
            f"🔥 ลูกค้าใหม่จาก BotKit!\n"
            f"━━━━━━━━━━━━\n"
            f"🏪 ร้าน: {order['shop_name']}\n"
            f"📂 ประเภท: {biz}\n"
            f"💳 สนใจ: {order['plan']}\n"
            f"👤 {order['contact_name']} | {order['contact']}\n"
            + (f"📱 เพจ: {order['page']}\n" if order["page"] else "")
            + (f"💬 ต้องการ: {order['need']}\n" if order["need"] else "")
            + f"📡 มาจาก: {SRC_LABEL.get(src, src)}\n"
            + (f"💰 รอโอน: {order['pay_amount']:,.2f} บาท (เศษสตางค์ = เลขอ้างอิงของออเดอร์นี้)\n"
               if pay else "")
            + f"━━━━━━━━━━━━\n"
            f"🎪 demo สายนี้: {demo_url}\n"
            f"⏰ ทักกลับภายใน 24 ชม.!"
        )
        _push_line(LINE_USER_ID, msg)
        return jsonify({"success": True, "pay": pay})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/botkit/orders", methods=["GET"])
def botkit_order_list():
    """รายการ order ล่าสุด (โชว์ใน NEXUS Monitor) — อ่านจาก Supabase ก่อน fallback cache ในแรม"""
    orders = _load_botkit_orders(10)
    return jsonify({"success": True, "count": len(orders), "orders": orders})


def _update_order_pay(amount: float, new_status: str, note: str = "") -> bool:
    """อัปเดตสถานะการจ่ายของออเดอร์ที่ยอดตรงกัน (ยอด+เศษสตางค์ = ตัวระบุออเดอร์)"""
    ok = False
    for o in botkit_orders:                       # cache ในแรมก่อน เผื่อ Supabase ล่ม
        try:
            if o.get("pay_amount") and abs(float(o["pay_amount"]) - amount) < 0.005:
                o["pay_status"] = new_status
                if note:
                    o["pay_note"] = note[:200]
                ok = True
                break
        except (TypeError, ValueError):
            continue
    if _sb_ready():
        try:
            body = {"pay_status": new_status}
            if note:
                body["pay_note"] = note[:200]
            r = requests.patch(
                f"{seo_tracker.SUPABASE_URL}/rest/v1/botkit_orders?pay_amount=eq.{amount}",
                headers=_sb_headers({"Prefer": "return=minimal"}), json=body, timeout=8)
            ok = ok or r.ok
            if not r.ok:
                print(f"[api_server] อัปเดตสถานะจ่ายเงินไม่ผ่าน (HTTP {r.status_code}): {r.text[:150]}", flush=True)
        except Exception as e:
            print(f"[api_server] อัปเดตสถานะจ่ายเงินล้มเหลว: {e}", flush=True)
    return ok


@app.route("/api/pay/slip", methods=["POST"])
def pay_slip():
    """ลูกค้ากด 'โอนแล้ว' — เด้ง LINE บอกเราให้ไปเช็คแอปธนาคาร

    ⚠️ ตั้งใจไม่รับไฟล์สลิปและไม่อ่านสลิปด้วย AI: สลิปปลอมทำง่ายมากและ AI อ่านผิดได้
    เงินเข้าจริงหรือไม่ต้องดูจากแอปธนาคารเท่านั้น endpoint นี้ทำหน้าที่ 'สะกิดเตือน' เฉย ๆ
    """
    try:
        d = request.get_json(force=True) or {}
        amount = float(d.get("amount") or 0)
        if amount <= 0:
            return jsonify({"success": False, "error": "ไม่มียอดเงิน"}), 400
        shop = str(d.get("shop_name", ""))[:100]
        note = str(d.get("note", ""))[:200]
        _update_order_pay(amount, "slip_sent", note)
        _push_line(LINE_USER_ID,
                   f"💸 ลูกค้าแจ้งโอนแล้ว!\n"
                   f"━━━━━━━━━━━━\n"
                   f"🏪 {shop or '-'}\n"
                   f"💰 ยอดที่ต้องเจอในแอปธนาคาร: {amount:,.2f} บาท\n"
                   + (f"📝 {note}\n" if note else "")
                   + f"━━━━━━━━━━━━\n"
                   f"⚠️ เปิดแอปธนาคารเช็คยอดนี้ก่อนเสมอ อย่าเชื่อสลิป\n"
                   f"✅ เงินเข้าจริงแล้วค่อยยืนยัน")
        return jsonify({"success": True})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/api/pay/confirm", methods=["POST"])
def pay_confirm():
    """เรายืนยันว่าเงินเข้าจริงแล้ว (หลังเห็นในแอปธนาคาร) — ป้องกันด้วย META_VERIFY_TOKEN เดิม
    body: {"token": "...", "amount": 590.37}"""
    body = request.get_json(silent=True) or {}
    token = request.args.get("token", "") or body.get("token", "")
    if not token or token != META_VERIFY_TOKEN or not META_VERIFY_TOKEN:
        return jsonify({"success": False, "error": "unauthorized"}), 403
    try:
        amount = float(body.get("amount") or 0)
        if amount <= 0:
            return jsonify({"success": False, "error": "ไม่มียอดเงิน"}), 400
        ok = _update_order_pay(amount, "paid", "ยืนยันจากแอปธนาคาร")
        if ok:
            _push_line(LINE_USER_ID, f"✅ ยืนยันรับเงินแล้ว {amount:,.2f} บาท — เริ่มงานให้ลูกค้าได้เลย")
        return jsonify({"success": ok, "amount": amount,
                        "error": None if ok else "ไม่พบออเดอร์ที่ยอดตรงกัน"})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)}), 500


@app.route("/botkit/setup")
def botkit_setup_page():
    """หน้าฟอร์มกรอกข้อมูลร้าน → สร้างบอทเอง (นกน้อยพิมพ์รัง ชั้น 1 — self-serve provisioning)"""
    _track_visit()
    p = os.path.join(os.path.dirname(__file__), "botkit-setup.html")
    with open(p, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


def _valid_slug(slug: str) -> bool:
    """slug = a-z 0-9 - เท่านั้น ยาว 2-30 (กัน path traversal + ชื่อไฟล์เพี้ยน)"""
    return (2 <= len(slug) <= 30) and all(c.islower() or c.isdigit() or c == "-" for c in slug)


def _build_cfg_from_form(d: dict) -> dict:
    """ประกอบ config dict ตามโครง _TEMPLATE.json จากข้อมูลฟอร์ม
    (22 ก.ค. 2026 ย้ายไฟล์เทมเพลตออกไปนอก repo แล้ว → "Ai Agen/นกน้อยพิมพ์รัง-client-template/
    configs/_TEMPLATE.json" — เป็นแค่เอกสารอ้างอิงตอนเขียนโค้ด ตอนรันจริงไม่ได้อ่านไฟล์นี้)
    การันตี promo path: ถ้าไม่มีกลุ่มไหนถูกติ๊กเป็นโปรเลย ตั้งกลุ่มแรกที่มีรายการให้เป็น hot อัตโนมัติ"""
    contact_in = d.get("contact") or {}
    categories, any_hot = [], False
    for i, c in enumerate(d.get("categories") or []):
        groups = []
        for g in (c.get("groups") or []):
            items = [{"n": str(it.get("n", "")).strip(), "p": str(it.get("p", "")).strip()}
                     for it in (g.get("items") or []) if str(it.get("n", "")).strip()]
            if not items:
                continue
            grp = {"name": (str(g.get("name", "")).strip() or "บริการ"), "items": items}
            if g.get("hot"):
                grp["hot"] = True
                any_hot = True
            groups.append(grp)
        if groups:
            categories.append({
                "id": (str(c.get("id", "")).strip() or f"cat{i+1}"),
                "name": (str(c.get("name", "")).strip() or "บริการ"),
                "emoji": str(c.get("emoji", "")).strip(),
                "groups": groups,
            })
    if categories and not any_hot:
        categories[0]["groups"][0]["hot"] = True   # กันบอทตอบ "ยังไม่มีโปร" ตอนถูกถามหาโปร

    return {
        "_client": str(d.get("_client", "")).strip(),
        "_ai_name": str(d.get("ai_name", "")).strip(),          # underscore = โค้ดไม่อ่าน เก็บไว้อ้างอิง
        "_handoff_cases": str(d.get("handoff_cases", "")).strip(),
        "ai_tier": "free",
        "biz_name": str(d.get("biz_name", "")).strip(),
        "biz_full": str(d.get("biz_full", "")).strip(),
        "emoji": (str(d.get("emoji", "")).strip() or "✨"),
        "tagline": str(d.get("tagline", "")).strip(),
        "accent": (str(d.get("accent", "")).strip() or "#c08268"),
        "accent_soft": (str(d.get("accent_soft", "")).strip() or "#f6ece6"),
        "book_word": (str(d.get("book_word", "")).strip() or "จองคิว"),
        "staff_word": (str(d.get("staff_word", "")).strip() or "ช่าง"),
        "greeting": str(d.get("greeting", "")).strip(),
        "contact": {
            "line": str(contact_in.get("line", "")).strip(),
            "phone": str(contact_in.get("phone", "")).strip(),
            "fb": str(contact_in.get("fb", "")).strip(),
            "ig": str(contact_in.get("ig", "")).strip(),
            "address": str(contact_in.get("address", "")).strip(),
            "map_link": str(contact_in.get("map_link", "")).strip(),
            "parking": str(contact_in.get("parking", "")).strip(),
            "landmarks": [str(x).strip() for x in (contact_in.get("landmarks") or []) if str(x).strip()],
        },
        "gift": str(d.get("gift", "")).strip(),
        "perks": str(d.get("perks", "")).strip(),
        "friend_promo": str(d.get("friend_promo", "")).strip(),
        "categories": categories,
        "works": [],
        "advisor": {
            "intro": (str(d.get("advisor_intro", "")).strip()
                      or "เล่าให้เราฟังได้เลยค่ะ อยากได้บริการแบบไหน เดี๋ยวแนะนำให้"),
            "rules": [],
            "handoff_msg": (str(d.get("handoff_msg", "")).strip()
                            or "ขอส่งต่อให้แอดมินตัวจริงดูแลต่อนะคะ รอสักครู่ค่ะ"),
            "retry_msg": (str(d.get("retry_msg", "")).strip()
                          or "รบกวนรอสักครู่นะคะ กำลังตรวจสอบให้อยู่ค่ะ"),
        },
        "close_lines": [(str(d.get("close_line", "")).strip()
                         or "สนใจบริการไหนบอกได้เลยนะคะ เดี๋ยวจัดคิวให้ค่ะ")],
    }


@app.route("/api/botkit/provision", methods=["POST"])
def botkit_provision():
    """รับข้อมูลร้านจากฟอร์ม → สร้าง config เก็บลง shop_configs (Supabase) → บอทมีเนื้อหาพร้อม preview
    ปลอดภัยแม้เปิดสาธารณะ: config เปล่าๆ ไม่มีผลกับลูกค้าจริงจนกว่า dev จะผูกเพจ Facebook (shop_pages)
    ยังคงต้องเชื่อม Meta แบบ manual เหมือนเดิม — endpoint นี้แค่ตัดงานพิมพ์ JSON ของ dev ออกไป"""
    from datetime import timezone
    try:
        d = request.get_json(force=True) or {}
        slug = str(d.get("slug", "")).strip().lower()
        if not _valid_slug(slug):
            return jsonify({"success": False, "error": "slug ต้องเป็น a-z 0-9 - ยาว 2-30 ตัว"}), 400
        # กัน form สาธารณะเขียนทับร้านที่ dev ดูแลเป็นไฟล์ (เช่น lullabell) — ไฟล์ = dev-managed
        base = os.path.dirname(__file__)
        if os.path.exists(os.path.join(base, "configs", f"{slug}.json")):
            return jsonify({"success": False, "error": f"slug '{slug}' สงวนไว้แล้ว เลือกชื่ออื่น"}), 409
        if not str(d.get("biz_name", "")).strip() or not str(d.get("greeting", "")).strip():
            return jsonify({"success": False, "error": "ต้องกรอกชื่อร้าน + ข้อความทักทาย"}), 400

        cfg = _build_cfg_from_form(d)
        if not cfg["categories"]:
            return jsonify({"success": False, "error": "ต้องมีเมนู/บริการอย่างน้อย 1 รายการ"}), 400

        ok, err = meta_bot.save_config(slug, cfg)
        if not ok:
            return jsonify({"success": False, "error": f"บันทึกไม่สำเร็จ: {err}"}), 502

        base_url = BASE_URL
        chat_url = f"{base_url}/demo/chat/{slug}"
        contact_name = str(d.get("contact_name", "")).strip()
        contact = str(d.get("contact_phone", "")).strip() or cfg["contact"]["line"] or cfg["contact"]["phone"]
        msg = (
            f"🐣 ร้านใหม่กรอกฟอร์มสร้างบอท!\n"
            f"━━━━━━━━━━━━\n"
            f"🏪 {cfg['biz_name']} (slug: {slug})\n"
            f"🍱 เมนู {sum(len(g['items']) for c in cfg['categories'] for g in c['groups'])} รายการ\n"
            + (f"👤 {contact_name} | {contact}\n" if (contact_name or contact) else "")
            + f"━━━━━━━━━━━━\n"
            f"👀 ลอง preview: {chat_url}\n"
            f"⚠️ ยังไม่ผูกเพจ — ต่อ Facebook (admin→token→add-shop-page) ก่อนใช้จริง"
        )
        try:
            _push_line(LINE_USER_ID, msg)
        except Exception:
            pass   # เด้ง LINE พลาดไม่ควรทำให้ provision ล้ม (config บันทึกไปแล้ว)
        return jsonify({"success": True, "slug": slug, "chat_url": chat_url})
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": str(e)[:300]}), 500


@app.route("/api/demos", methods=["GET"])
def list_demos():
    """รายการ demo ทั้งหมด (ไว้โชว์ในหน้ารวม/ส่งลูกค้า)"""
    cfgs = _load_demo_configs()
    demos = [
        {"slug": k, "name": v["biz_name"], "emoji": v["emoji"],
         "tagline": v["tagline"], "url": f"/demo/{k}"}
        for k, v in cfgs.items()
    ]
    # demo พิเศษ (flow ต่างจาก template ทั่วไป)
    demos.append({
        "slug": "dialysis", "name": "ศูนย์ไตเทียม", "emoji": "🏥",
        "tagline": "ฟอกไต · บันทึกรอบ + ติดตามตัวกรอง", "url": "/demo/dialysis",
    })
    return jsonify({"success": True, "demos": demos})


@app.route("/beauty")
def beauty_demo():
    """ลิงก์เดิมที่ส่งลูกค้าไปแล้ว — คงไว้ ห้ามลบ (ชี้ไป /demo/beauty)"""
    _track_visit()
    try:
        return _render_demo("beauty"), 200, {"Content-Type": "text/html; charset=utf-8"}
    except Exception:
        # fallback ไฟล์เดิม เผื่อ template ใหม่พัง
        html_path = os.path.join(os.path.dirname(__file__), "demo_beauty_salon.html")
        with open(html_path, "r", encoding="utf-8") as f:
            return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/preview/roi-jam")
def preview_roi_jam():
    """เดโมร้านทำเล่มภาพ "รอยจำ" — เตรียมเสนอลูกค้า FastWork (nimnim, งาน "หาหาคนทำเว็บไซต์" 24 ก.ค. 2026)
    เป็น one-off client pitch ไม่ใช่ BotKit vertical เลยไม่ผ่านระบบ demo_configs.json/_render_demo"""
    html_path = os.path.join(os.path.dirname(__file__), "roi_jam_demo.html")
    with open(html_path, "r", encoding="utf-8") as f:
        return f.read(), 200, {"Content-Type": "text/html; charset=utf-8"}


@app.route("/go/lullabell-line")
def go_lullabell_line():
    """ปุ่ม "ทักไลน์จริง" ในหน้า /portfolio → นับคลิกแยก (24 ก.ค. 2026 — ไม่ใช้ _track_visit ปกติ
    เพราะ referrer ตอนคลิกจะเป็นเว็บเราเองเสมอ โดน seo_tracker.log() ข้ามทิ้งเป็น "เดินในเว็บ")
    แล้วเด้งไปแอดเพื่อน LINE OA จริงของ Lullabell (@377fjobt)"""
    seo_tracker.log_line_click(source=request.args.get("src", "portfolio"))
    return redirect("https://lin.ee/xHA5ylB", code=302)


@app.route("/")
def index():
    """หน้าแรก = หน้าขาย BotKit (22 ก.ค. 2026)
    เดิมเป็น dashboard.html "ForexAI Pro" ที่แจกสัญญาณเทรด — ถูกลบทั้งไฟล์เพราะความเสี่ยง ก.ล.ต.
    หน้านี้กับ /botkit เป็นเนื้อหาเดียวกัน จึงให้ /botkit 301 มาที่นี่ กัน duplicate content"""
    _track_visit()
    if HOME_MODE != "botkit":          # 24 ต.ค. 2026 — หน้าแรก = หน้ารวมบทความ (ดู HOME_MODE)
        return blog.hub_page(), 200, {"Content-Type": "text/html; charset=utf-8"}
    return _botkit_html("/"), 200, {"Content-Type": "text/html; charset=utf-8"}


def _botkit_html(path: str) -> str:
    """อ่าน botkit.html แล้วเติมโดเมน/Google tag ตอนเสิร์ฟ — path = ที่อยู่ที่หน้านี้ถูกเสิร์ฟ (ใช้ทำ canonical)"""
    p = os.path.join(os.path.dirname(__file__), "botkit.html")
    with open(p, "r", encoding="utf-8") as f:
        html = f.read()
    # canonical/og:url ของหน้านี้ต้องชี้ที่อยู่จริงที่เสิร์ฟ (/ หรือ /botkit) ไม่งั้น Google งงว่าหน้าไหนตัวจริง
    if path != "/":
        for tag in ('<link rel="canonical" href="https://forex-ai-demo.onrender.com/">',
                    '<meta property="og:url" content="https://forex-ai-demo.onrender.com/">'):
            html = html.replace(tag, tag.replace(".com/", ".com" + path))
    # canonical/og:url ใน botkit.html ฮาร์ดโค้ดโดเมนเก่าไว้ → แทนที่ตอนเสิร์ฟให้ตาม BASE_URL เสมอ
    # ทำตรงนี้ที่เดียว เปลี่ยนโดเมนครั้งหน้าตั้ง PUBLIC_BASE_URL อย่างเดียว ไม่ต้องไล่แก้ HTML อีก
    # (ถ้าไม่ตั้ง env ค่า BASE_URL = โดเมนเดิม การแทนที่จะไม่เปลี่ยนอะไร ปลอดภัย)
    html = html.replace("https://forex-ai-demo.onrender.com/", f"{BASE_URL}/")
    # Google tag แทรกตอนเสิร์ฟด้วยวิธีเดียวกัน — ไฟล์ botkit.html ไม่ต้องรู้จัก ID (ว่าง = ไม่เปลี่ยนอะไร)
    if GTAG_IDS:
        html = html.replace("</head>", _gtag_snippet() + "</head>", 1)
    # เสิร์ฟที่ /botkit (หน้าแรกเป็นหน้าบทความ) → แปะเมนูเว็บไว้บนสุด ให้กลับหน้าแรก/บทความได้
    if path != "/":
        html = html.replace("<body>", "<body>" + blog.site_header_html("svc"), 1)
    return html


# ส่วนบทความ /blog /about /contact /ads.txt (24 ต.ค. 2026) — โค้ดอยู่ใน blog.py
blog.init(app, base_url=BASE_URL, head_extra=_gtag_snippet, track=_track_visit,
          hub_is_home=(HOME_MODE != "botkit"))
# หมวดบทเรียน "เรียน AI" /learn (2 ธ.ค. 2026) — โค้ดอยู่ใน learn.py
learn.init(app, track=_track_visit)


if __name__ == "__main__":
    port  = int(os.environ.get("PORT", 5000))
    debug = os.environ.get("RENDER") is None
    print(f"🚀 NEXUS Server — port {port}")
    app.run(debug=debug, port=port, host="0.0.0.0")

"""
meta_bot.py — Facebook Messenger + Instagram DM handler สำหรับบอทร้านลูกค้า
ต่อ advisor จาก configs/<slug>.json เข้ากับ Meta Send API + AI ตอบ (ผ่าน ai_guard)

ENV ที่ใช้:
  META_VERIFY_TOKEN  — token ยืนยัน webhook (ตั้งเองให้ตรงกับที่กรอกในหน้า Meta)
  META_PAGE_TOKEN    — Page Access Token (ใช้ส่งข้อความทั้ง FB + IG ที่ผูกกับเพจ)
  META_APP_SECRET    — App Secret (ตรวจ signature X-Hub-Signature-256)
  META_SLUG          — ชื่อไฟล์ config ที่จะใช้ (ดีฟอลต์ "lullabell")

PAPER-SAFE: ไม่มีการเงิน ไม่มีลบข้อมูล — แค่รับ/ตอบข้อความ
"""
import os, json, hmac, hashlib, time, re, traceback, uuid, base64
from datetime import datetime, timezone
import requests
import seo_tracker  # ใช้ SUPABASE_URL / SUPABASE_KEY ร่วมกัน (multi-tenant page routing, เหมือน fastwork_hunter)

GRAPH = "https://graph.facebook.com/v21.0"
# เก็บ constant นี้แยกจาก BASE_URL ใน api_server.py ตั้งใจ (กัน circular import — api_server import
# meta_bot อยู่แล้ว) ใช้แค่สร้าง URL ไฟล์เสียง .m4a ที่ส่งให้ LINE fetch เท่านั้น
# อ่านจาก env ตัวเดียวกับ api_server.py:BASE_URL จึงตรงกันเองอัตโนมัติแม้เปลี่ยนโดเมน
# ไม่ต้องพึ่งคนจำว่าต้องมาแก้สองที่ (เดิมถ้าลืม เสียงจะเล่นไม่ออกโดยไม่มี error)
_SELF_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "https://forex-ai-demo.onrender.com").rstrip("/")

# ---- ความจำการสนทนาสั้นๆ ต่อผู้ส่ง (in-memory, รีเซ็ตเมื่อ restart) ----
_history: dict = {}      # sender_id -> [(role, text), ...]  เก็บ 8 เทิร์นล่าสุด
_last_turn_at: dict = {}  # sender_id -> epoch ของเทิร์นล่าสุด (ใช้ตัดสินว่า "มีโปรไหม" เป็นคำถามต่อเนื่องหรือไม่)

# ---- Inbox log ต่อร้าน (25 ก.ย. 2026) ----
# Meta ตีกลับ App Review ของ pages_messaging: วิดีโอไม่เห็นข้อความที่ลูกค้าตอบกลับไปโผล่ใน UI ของแอปเรา
# เลยเพิ่มหน้า Inbox (/shop-admin/<slug>/inbox) ให้ร้านเห็นบทสนทนาและตอบเองได้ — เก็บในแรมเท่านั้น
# (ล่าสุด _INBOX_MAX_EVENTS รายการต่อร้าน, หายเมื่อ restart) ไม่เขียนลง DB = ไม่เพิ่มภาระการเก็บข้อมูลส่วนบุคคล
# โปรเซสเดียว (Procfile: python api_server.py) แรมจึงเห็นร่วมกันระหว่าง webhook กับหน้า Inbox
import collections as _collections
import threading as _threading
_INBOX_MAX_EVENTS = 400
_INBOX_TEXT_MAX = 2000
_inbox: dict = {}          # slug -> deque[{psid, dir, text, ts, platform}]
_inbox_lock = _threading.Lock()


def inbox_log(slug: str, psid: str, direction: str, text: str, platform: str = "messenger") -> None:
    """จดข้อความหนึ่งรายการลง Inbox ของร้าน — direction: "in" (ลูกค้า) / "bot" (บอทตอบ) / "agent" (แอดมินตอบจากหน้า Inbox)"""
    if not slug or not psid or not text:
        return
    ev = {"psid": str(psid), "dir": direction, "text": str(text)[:_INBOX_TEXT_MAX],
          "ts": time.time(), "platform": platform or "messenger"}
    with _inbox_lock:
        q = _inbox.get(slug)
        if q is None:
            q = _collections.deque(maxlen=_INBOX_MAX_EVENTS)
            _inbox[slug] = q
        q.append(ev)


def inbox_threads(slug: str, limit: int = 50) -> list:
    """คืนบทสนทนาของร้าน จัดกลุ่มตามลูกค้า (PSID) เรียงล่าสุดก่อน"""
    with _inbox_lock:
        events = list(_inbox.get(slug) or [])
    threads = {}
    for ev in events:
        t = threads.get(ev["psid"])
        if t is None:
            t = {"psid": ev["psid"], "platform": ev["platform"], "messages": [],
                 "last_ts": 0.0, "last_in_ts": 0.0}
            threads[ev["psid"]] = t
        t["messages"].append({"dir": ev["dir"], "text": ev["text"], "ts": ev["ts"]})
        t["last_ts"] = max(t["last_ts"], ev["ts"])
        if ev["dir"] == "in":
            t["last_in_ts"] = max(t["last_in_ts"], ev["ts"])
    out = sorted(threads.values(), key=lambda t: t["last_ts"], reverse=True)
    return out[:max(1, int(limit))]


def inbox_last_inbound(slug: str, psid: str) -> float:
    """เวลาที่ลูกค้าคนนี้ทักเข้ามาล่าสุด (epoch) — 0 ถ้าไม่เคยอยู่ใน Inbox ของร้านนี้"""
    with _inbox_lock:
        events = list(_inbox.get(slug) or [])
    return max((ev["ts"] for ev in events if ev["psid"] == str(psid) and ev["dir"] == "in"), default=0.0)
_hits: dict = {}         # sender_id -> [timestamps]  กัน spam
_MAX_TURNS = 8

# ---- กันตอบซ้ำตอน Meta ส่ง webhook event เดิมมาซ้ำ (in-memory, รีเซ็ตเมื่อ restart) ----
# เจอจริง 21 ก.ค. 2026 (IG): ตอน AI cascade ช้า (Claude/Groq ล่มพร้อมกัน ต้องลองหลาย provider
# กว่าจะจบ) Render ตอบ Meta ไม่ทัน Meta เลยส่ง webhook event เดิมซ้ำมาให้อีก (เห็นจาก log
# "POST /webhook/meta" 3 ครั้งซ้อนกันภายใน 1 วินาที สำหรับข้อความเดียว) — handle() เดิมประมวลผล
# ทุก event ที่เข้ามาโดยไม่เช็คว่าเคยตอบไปแล้วหรือยัง ทำให้ลูกค้าได้คำตอบซ้ำหลายข้อความ (แต่ละครั้ง
# AI สุ่มตอบไม่เหมือนกันด้วย ดูเหมือนบอทเพี้ยน/ตอบมั่ว) Meta เองก็บอกไว้ในเอกสารว่า delivery เป็น
# "at-least-once" ผู้ใช้ต้องกันซ้ำเองด้วย message id (mid) — เพิ่ม dedup ตรงนี้แก้ที่ต้นตอเลย
_processed_events: dict = {}   # event_key -> timestamp ที่ประมวลผล
_DEDUP_TTL = 600                # เก็บ key ไว้ 10 นาทีพอ (Meta ไม่น่า retry นานขนาดนั้น) กันหน่วยความจำบวมไม่จำกัด


def _already_processed(key: str) -> bool:
    """เช็ค+บันทึกว่า event นี้เคยประมวลผลไปแล้วหรือยัง (กัน Meta ส่ง webhook ซ้ำ)
    คืน True ถ้าเคยแล้ว (ให้ข้ามได้เลย), False ถ้ายังไม่เคย (บันทึกไว้แล้วเดินหน้าต่อได้)"""
    if not key:
        return False  # ไม่มี key ให้เช็ค (เช่น event แปลกๆ) — ประมวลผลไปตามปกติ ไม่เสี่ยงบล็อกผิด
    now = time.time()
    # กวาดทิ้ง key เก่าเกิน TTL ทุกครั้งที่เรียก กันหน่วยความจำโตไม่จำกัดโดยไม่ต้องมี background job แยก
    for k in [k for k, t in _processed_events.items() if now - t > _DEDUP_TTL]:
        del _processed_events[k]
    if key in _processed_events:
        return True
    _processed_events[key] = now
    return False

# ---- แท็กจับคิว — AI แปะท้ายข้อความเวลาลูกค้าบอกวัน-เวลาที่ต้องการจอง ----
_BOOKING_RE = re.compile(r'\n?\[\[BOOKING:\s*(.*?)\s*\]\]', re.S)
_BOOKING_FIELDS = ("บริการ", "วันที่", "เวลา", "ชื่อ", "เบอร์")

# ---- แท็กเลือกโปร — AI แปะท้ายข้อความเวลาแนะนำโปร 2 อย่างขึ้นไป ให้ลูกค้ากดเลือกแทนพิมพ์ ----
_PROMO_RE = re.compile(r'\n?\[\[PROMO:\s*(.*?)\s*\]\]', re.S)
_PROMO_TITLE_MAX = 20  # ขีดจำกัด title ปุ่ม quick reply ของ Meta

# ---- Ice Breakers — ปุ่มคำถามให้เลือกกดตอนลูกค้าใหม่เปิดแชทครั้งแรก ----
# question = ข้อความปุ่มที่ลูกค้าเห็น (ตั้งค่าจริงผ่าน setup_ice_breakers.py ยิงไปที่ Meta)
# payload  = รหัสที่ Meta ส่งกลับมาตอนลูกค้ากด (ไม่ใช่ข้อความ ต้อง map เอง)
ICE_BREAKERS = [
    {"question": "ดูราคา/โปรโมชั่น", "payload": "IB_PRICE"},
    {"question": "อยากจองคิว", "payload": "IB_BOOKING"},
    {"question": "ที่อยู่/เวลาเปิด", "payload": "IB_LOCATION"},
    {"question": "มีบริการอะไรบ้าง", "payload": "IB_SERVICES"},
]
# payload -> ข้อความที่จะป้อนให้ AI ประมวลผลต่อ เหมือนลูกค้าพิมพ์เอง
_ICE_BREAKER_TEXT = {
    "IB_PRICE": "ขอดูราคาและโปรโมชั่นทั้งหมดค่ะ",
    "IB_BOOKING": "อยากจองคิวค่ะ",
    "IB_LOCATION": "ขอที่อยู่ร้านและเวลาเปิด-ปิดค่ะ",
    "IB_SERVICES": "มีบริการอะไรบ้างคะ",
}

# ---- Quick Replies — ปุ่มลัด 4 ตัวเลือกเดิม แนบไปกับทุกข้อความที่บอทตอบ ----
# ต่างจาก Ice Breakers (โผล่แค่ตอนเปิดแชทครั้งแรก) ตัวนี้ติดมากับทุกคำตอบ กดแทนพิมพ์ได้ตลอดบทสนทนา
QUICK_REPLIES = [
    {"content_type": "text", "title": qb["question"], "payload": qb["payload"]}
    for qb in ICE_BREAKERS
]

# ---- เวอร์ชันอังกฤษของปุ่มลัด — ใช้ payload เดิมเป๊ะ (แค่ label เปลี่ยน) กันลูกค้าต่างชาติเจอปุ่มไทย ----
ICE_BREAKERS_EN = [
    {"question": "Prices / Promotions", "payload": "IB_PRICE"},
    {"question": "Book an appointment", "payload": "IB_BOOKING"},
    {"question": "Address / Hours", "payload": "IB_LOCATION"},
    {"question": "Our services", "payload": "IB_SERVICES"},
]
_ICE_BREAKER_TEXT_EN = {
    "IB_PRICE": "Please show me all prices and promotions.",
    "IB_BOOKING": "I'd like to book an appointment.",
    "IB_LOCATION": "Can I get the address and opening hours?",
    "IB_SERVICES": "What services do you offer?",
}
QUICK_REPLIES_EN = [
    {"content_type": "text", "title": qb["question"], "payload": qb["payload"]}
    for qb in ICE_BREAKERS_EN
]

_THAI_CHAR_RE = re.compile(r'[฀-๿]')


def _is_thai(text: str) -> bool:
    """เดาภาษาแบบง่ายจากตัวอักษรไทย — ใช้เลือกชุดปุ่ม Quick Reply (ไทย/อังกฤษ) ให้ตรงกับภาษาที่ลูกค้าใช้ล่าสุด
    ไม่มีตัวอักษรไทยเลย = ถือว่าเป็นอังกฤษ (หรือภาษาอื่นที่ AI จะตอบเป็นอังกฤษตามกติกาเริ่มต้น)"""
    return bool(_THAI_CHAR_RE.search(text or ""))


_LOCATION_RE = re.compile(
    r'ที่อยู่|แผนที่|ทางมา|เส้นทาง|เดินทางมา|อยู่ที่ไหน|อยู่ตรงไหน|อยู่ไหน|อยู่แถวไหน|'
    r'\bmap\b|\blocation\b|\baddress\b|\bdirection', re.I
)


def _is_location_query(text: str) -> bool:
    """เดาว่าลูกค้ากำลังถามเรื่องที่อยู่/ทางมาร้านไหม — ใช้ตัดสินใจว่าจะแนบรูปการ์ดแผนที่ (map-card) ไปด้วยหรือเปล่า
    คำตอบพลาด (false positive/negative) ไม่ร้ายแรง แค่ไม่ได้แนบรูป/แนบเกิน ไม่กระทบคำตอบข้อความหลัก"""
    return bool(_LOCATION_RE.search(text or ""))


_PRICE_QUERY_RE = re.compile(
    r'ราคา|โปร|เท่าไหร่|เท่าไร|กี่บาท|เมนู|บริการอะไร|มีอะไรบ้าง|มีบริการ|ทำอะไรได้บ้าง|'
    r'\bprice\b|\bpromotion\b|\bpromo\b|\bcost\b|how much|\bmenu\b', re.I
)


def _is_price_query(text: str) -> bool:
    """เดาว่าลูกค้ากำลังถามราคา/โปรโมชั่น/เมนูไหม — ใช้เฉพาะตอน AI ล่มสนิท (ทั้ง Claude และ Groq ตายพร้อมกัน)
    เพื่อเลือกตอบจาก template ราคาจริงแทนข้อความ "รอสักครู่" เฉยๆ คำตอบพลาด (false positive) ไม่ร้ายแรง
    แค่ได้ราคาแถมมาเกินคำถามจริง ไม่ใช่เรื่องใหญ่"""
    return bool(_PRICE_QUERY_RE.search(text or ""))


# คำว่า "โปร"/"promo" เป๊ะๆ — เข้มกว่า _PRICE_QUERY_RE ด้านบนเจตนา (ซึ่งครอบคลุมกว้างกว่ารวม "ราคา"/"เมนู"/
# "บริการอะไร" ด้วย) ตัวนี้ใช้เฉพาะกรณีต้องการันตีคำตอบ 100% ไม่ผ่าน AI เลย (21 ก.ค. 2026 ตามคำขอ sIRImeta
# "ห้ามเงียบ/ปล่อยว่าง/ตอบแค่รอสักครู่ ตอนลูกค้าถามโปรโมชั่น") ต้องแคบกว่าเดิมเพื่อไม่ไปครอบคำถามราคาเฉพาะ
# บริการที่ควรให้ AI ตอบตามบริบท (เช่น "ทำสีราคาเท่าไหร่" ไม่มีคำว่า "โปร" เลย จะไม่โดนจับ ยังไป AI เหมือนเดิม)
_PROMO_QUERY_RE = re.compile(r'โปร|\bpromo\w*', re.I)


def _is_promo_query(text: str) -> bool:
    """เดาว่าลูกค้าถามหา "โปรโมชั่น" ตรงๆ ไหม (คำว่า โปร/โปรโมชั่น/promo/promotion) — ใช้เป็น fast-path
    การันตีคำตอบ 100% เสมอ ไม่ว่า AI จะปกติ/ล่ม/ตอบห้วน ไม่ใช่แค่ตอน AI ล่มสนิทเหมือน _is_price_query"""
    return bool(_PROMO_QUERY_RE.search(text or ""))


def _detect_promo_category(text: str, cfg: dict) -> str:
    """เดาว่าลูกค้าถามโปรของหมวดไหนเจาะจง (เช่น "ทำผม"/"ทำเล็บ") จากชื่อหมวด (cat['name']) ที่ปรากฏ
    ในข้อความตรงๆ — คืน category id ถ้าเจาะจง หรือ "" ถ้าไม่เจาะจง/ถามรวมทุกหมวด (25 ก.ค. 2026 — เจอเคสจริง
    ลูกค้าถามโปรทำผมแต่ _render_promo_list เดิมโชว์รวมทุกหมวดปนกัน เพราะ regex จับแค่คำว่า "โปร" ล้วนๆ
    ไม่มองบริบทหมวดเลย) ใช้ชื่อหมวดจาก config ตรงๆ แทนการ hardcode คำ กันพังถ้าเพิ่ม/เปลี่ยนหมวดในอนาคต

    28 ก.ค. 2026 — ยังจับไม่ครบ: ชื่อหมวดเต็มคือ "ทำผม"/"ทำเล็บ" แต่ลูกค้าพิมพ์ "ทำสีผม"/"เล็บมาอยู่เลยค่ะ"
    ซึ่งไม่มีคำว่า "ทำผม"/"ทำเล็บ" ต่อกันเป๊ะๆ (มีคำอื่นแทรกกลาง) เลยจับไม่ติด ต้องเติมคำหลักสั้นๆ
    ("ผม"/"เล็บ") เป็นตัวช่วยจับด้วย — เดายังกว้างพอ ไม่ตัด "ทำ" ออกจากทุกหมวด กันหมวดที่ไม่ได้ขึ้นต้นด้วย
    "ทำ" (เช่น "สปามือ-เท้า") หลุดไปเช็คคำสั้นแบบผิดๆ"""
    t = text or ""
    for cat in cfg.get("categories", []):
        name = cat.get("name", "")
        if not name:
            continue
        keywords = [name]
        if name.startswith("ทำ") and len(name) > 2:
            keywords.append(name[2:])   # "ทำผม" -> "ผม", "ทำเล็บ" -> "เล็บ"
        if "สปา" not in keywords and "สปา" in name:
            keywords.append("สปา")
        if any(kw in t for kw in keywords):
            return cat.get("id", "")
    return ""


_BOLD_DIGIT_MAP = str.maketrans("0123456789", "𝟎𝟏𝟐𝟑𝟒𝟓𝟔𝟕𝟖𝟗")


def _bold_price(price_text: str) -> str:
    """แปลงเฉพาะตัวเลขในสตริงราคาให้เป็น Unicode bold digit (เช่น "2,990.-" → "𝟐,𝟗𝟗𝟬.-")
    ใช้แทนตัวหนาสไตล์ Markdown (**) ที่ Messenger ไม่รองรับ — Unicode bold เป็นตัวอักษรจริงๆ คนละตัวกับเลขปกติ
    เลยโชว์เป็นตัวหนาได้ในทุกแอปรวมถึง Messenger โดยไม่ต้องพึ่งการ render markdown เลย
    ทำแบบ deterministic ล้วนๆ (str.translate ตรงๆ ไม่ผ่าน AI) การันตีราคาไม่มีวันเพี้ยนหรือพัง"""
    return (price_text or "").translate(_BOLD_DIGIT_MAP)


def _parse_booking_tag(text: str) -> tuple:
    """แยกแท็ก [[BOOKING: ...]] ออกจากข้อความที่จะส่งลูกค้า คืน (ข้อความสะอาด, dict หรือ None)"""
    m = _BOOKING_RE.search(text or "")
    if not m:
        return (text or "").strip(), None
    clean = _BOOKING_RE.sub("", text).strip()
    fields = {}
    for pair in m.group(1).split("|"):
        if "=" in pair:
            k, v = pair.split("=", 1)
            k, v = k.strip(), v.strip()
            if k in _BOOKING_FIELDS and v and v != "-":
                fields[k] = v
    # ต้องมีอย่างน้อย "วันที่" หรือ "เวลา" ถึงจะถือว่าเป็นคิวจริง กันเคส AI แปะแท็กมาลอยๆ
    if not (fields.get("วันที่") or fields.get("เวลา")):
        return clean, None
    return clean, fields


def _parse_promo_tag(text: str) -> tuple:
    """แยกแท็ก [[PROMO: ชื่อ1 | ชื่อ2 | ...]] ออกจากข้อความ คืน (ข้อความสะอาด, list ชื่อโปร หรือ None)
    ใช้ตอน AI แนะนำโปรหลายอย่าง — แปลงเป็นปุ่ม quick reply ให้ลูกค้ากดเลือกแทนพิมพ์"""
    m = _PROMO_RE.search(text or "")
    if not m:
        return (text or "").strip(), None
    clean = _PROMO_RE.sub("", text).strip()
    names = [n.strip()[:_PROMO_TITLE_MAX] for n in m.group(1).split("|") if n.strip()]
    names = names[:8]  # กันปุ่มเยอะเกินไป (รวมกับปุ่มอื่นต้องไม่เกิน 13 ตามสเปก Meta)
    return clean, names or None


def _build_promo_quick_replies(names: list) -> list:
    """สร้างปุ่ม quick reply จากรายชื่อโปร — กดแล้ว Meta จะส่ง title ปุ่มกลับมาเป็นข้อความลูกค้าเอง
    (ไม่ต้อง map payload->ข้อความเหมือน Ice Breaker เพราะ title คือข้อความอยู่แล้ว)"""
    return [{"content_type": "text", "title": n, "payload": f"PROMO_{i}"} for i, n in enumerate(names)]


# ---- Config store: DB-first + file fallback + TTL cache (นกน้อยพิมพ์รัง ชั้น 2 — 21 ก.ค. 2026) ----
# เดิม config ของร้านอ่านจากไฟล์ configs/{slug}.json อย่างเดียว → ร้านใหม่ต้อง commit ไฟล์ทุกครั้ง
# ทำให้ฟอร์มเว็บ (รันบน Render ดิสก์ ephemeral) สร้างร้านใหม่เองไม่ได้
# ย้ายมาอ่านจากตาราง shop_configs (Supabase) ก่อน — ฟอร์มเขียน row ใหม่ได้เลย ไม่ต้อง deploy
# หาใน DB ไม่เจอ = fallback อ่านไฟล์เดิม (Lullabell/ร้านที่ยังเป็นไฟล์รอดเสมอ แม้ตาราง shop_configs
# จะยังไม่มี/ยังไม่มี row) — วินัย fallback-first เหมือน resolve_page()
_cfg_cache: dict = {}          # slug -> {"cfg": dict, "at": float}
_CFG_TTL = 60                  # cache config ในแรม 60 วิ กัน DB ถูกยิงทุกข้อความที่ลูกค้าทัก


def _load_cfg_from_db(slug: str):
    """คืน dict config จาก shop_configs ถ้ามี (active=true) — ไม่มี/พลาด/DB ปิด = None (ให้ fallback ไฟล์)"""
    if not (seo_tracker.SUPABASE_URL and seo_tracker.SUPABASE_KEY):
        return None
    try:
        r = requests.get(
            f"{seo_tracker.SUPABASE_URL}/rest/v1/shop_configs"
            f"?slug=eq.{slug}&active=eq.true&select=config&limit=1",
            headers=_sb_headers(), timeout=15)
        if r.ok:
            rows = r.json()
            if rows:
                return rows[0].get("config")
    except Exception as e:
        print(f"[meta_bot] load cfg from DB fail slug={slug}: {e}", flush=True)
    return None


def _load_cfg_from_file(slug: str) -> dict:
    base = os.path.dirname(__file__)
    with open(os.path.join(base, "configs", f"{slug}.json"), encoding="utf-8") as f:
        return json.load(f)


def load_cfg(slug: str = "lullabell") -> dict:
    """อ่าน config ของร้าน: cache แรม → shop_configs (DB) → ไฟล์ configs/{slug}.json (fallback)
    raise ถ้าหาไม่เจอทั้ง DB และไฟล์ (พฤติกรรม raise เดิมคงไว้ — ผู้เรียกจับ except อยู่แล้ว)"""
    now = time.time()
    hit = _cfg_cache.get(slug)
    if hit and (now - hit["at"]) < _CFG_TTL:
        return hit["cfg"]
    cfg = _load_cfg_from_db(slug)
    if cfg is None:
        cfg = _load_cfg_from_file(slug)   # raise FileNotFoundError ถ้าไม่มีไฟล์ด้วย = ไม่รู้จักร้านนี้จริงๆ
    _cfg_cache[slug] = {"cfg": cfg, "at": now}
    return cfg


def invalidate_cfg_cache(slug: str = None) -> None:
    """ล้าง cache config (เรียกหลังบันทึก config ใหม่ผ่านฟอร์ม เพื่อให้ preview เห็นทันทีไม่ต้องรอ TTL)"""
    if slug:
        _cfg_cache.pop(slug, None)
    else:
        _cfg_cache.clear()


def cfg_exists(slug: str) -> bool:
    """มี config ของ slug นี้ไหม (DB หรือไฟล์) — ใช้แทน os.path.exists() เป็น 404 guard"""
    try:
        load_cfg(slug)
        return True
    except Exception:
        return False


def save_config(slug: str, cfg: dict) -> tuple:
    """upsert config ร้านลง shop_configs (ผ่าน service key) — เรียกจากฟอร์ม /api/botkit/provision
    คืน (True, "") ถ้าสำเร็จ, (False, error) ถ้าพลาด และล้าง cache ให้เห็นผลทันที"""
    if not (seo_tracker.SUPABASE_URL and seo_tracker.SUPABASE_KEY):
        return False, "SUPABASE_URL/SUPABASE_SERVICE_KEY ยังไม่ได้ตั้งบน Render"
    try:
        payload = {"slug": slug, "config": cfg, "active": True,
                   "updated_at": datetime.now(timezone.utc).isoformat()}
        r = requests.post(
            f"{seo_tracker.SUPABASE_URL}/rest/v1/shop_configs?on_conflict=slug",
            headers={**_sb_headers(), "Prefer": "resolution=merge-duplicates"},
            data=json.dumps(payload), timeout=15)
        if r.ok:
            invalidate_cfg_cache(slug)
            return True, ""
        return False, r.text[:300]
    except Exception as e:
        return False, str(e)[:300]


# ---- Multi-tenant page routing (นกน้อยพิมพ์รัง เฟส 2 — 21 ก.ค. 2026) ----
# ปัญหาเดิม: /webhook/meta ยิงทุก event ไปที่ page_token/slug เดียวตายตัวจาก env var เดียว ไม่เช็คว่า
# event มาจาก Page ไหน — ถ้ามีร้านที่ 2 เสียบ deployment เดียวกัน ข้อความจะปนกันข้ามร้าน (README
# "Ai Agen/นกน้อยพิมพ์รัง-client-template/README-เปิดร้านใหม่.md" เขียนไว้ — 22 ก.ค. 2026 ย้ายออก
# ไปนอก repo นี้แล้ว เพราะเป็นเอกสาร/เทมเพลตของ "วิธีเปิดร้านใหม่" ไม่ใช่โค้ดที่ deploy)
# แก้โดยเพิ่มตาราง Supabase `shop_pages` (page_id -> slug/page_token) โหลด cache ในแรม + TTL
# (pattern เดียวกับ fastwork_hunter._load_seen — service-role key เท่านั้น กัน anon อ่าน token ร้านอื่นได้)
# Fallback: หา page_id ไม่เจอใน mapping = ใช้ค่า default ที่รับมา (พฤติกรรมเดิมของ Lullabell เป๊ะ
# ไม่ regression แม้ตาราง shop_pages จะยังไม่มี/ยังไม่มีแถวเลยก็ตาม)
_page_map: dict = {}          # page_id (str) -> {"slug":..., "page_token":...}
_page_map_loaded_at = 0.0
_PAGE_MAP_TTL = 300            # รีเฟรชทุก 5 นาที กันของเก่าค้างนานเกินไปถ้ามีคนแก้ token ผ่าน DB ตรงๆ


def _sb_headers() -> dict:
    return {
        "apikey": seo_tracker.SUPABASE_KEY,
        "Authorization": f"Bearer {seo_tracker.SUPABASE_KEY}",
        "Content-Type": "application/json",
    }


def _load_page_map(force: bool = False) -> None:
    """โหลด page_id -> slug/page_token จาก Supabase (cache ในแรม, รีเฟรชทุก _PAGE_MAP_TTL วินาที
    หรือบังคับทันทีด้วย force=True — ใช้ตอนเพิ่งเพิ่มร้านใหม่แล้วอยากให้มีผลทันที)"""
    global _page_map, _page_map_loaded_at
    if not force and _page_map and (time.time() - _page_map_loaded_at) < _PAGE_MAP_TTL:
        return
    if not (seo_tracker.SUPABASE_URL and seo_tracker.SUPABASE_KEY):
        return
    try:
        r = requests.get(
            f"{seo_tracker.SUPABASE_URL}/rest/v1/shop_pages"
            "?select=page_id,slug,page_token&active=eq.true",
            headers=_sb_headers(), timeout=15)
        if r.ok:
            _page_map = {str(row["page_id"]): row for row in r.json()}
            _page_map_loaded_at = time.time()
            print(f"[meta_bot] โหลด page map จาก DB: {len(_page_map)} ร้าน", flush=True)
    except Exception as e:
        print(f"[meta_bot] load page map fail: {e}", flush=True)


def resolve_page(page_id: str, fallback_token: str, fallback_slug: str) -> tuple:
    """คืน (page_token, slug) ให้ตรงร้านตาม page_id จาก webhook event (entry['id'])
    หาใน mapping (Supabase, cache ในแรม) ก่อน ไม่เจอ = fallback กลับไปค่าเดิมที่รับมา
    (พฤติกรรม Lullabell วันนี้เป๊ะ ไม่ regression)"""
    _load_page_map()
    row = _page_map.get(str(page_id)) if page_id else None
    if row:
        return row.get("page_token") or fallback_token, row.get("slug") or fallback_slug
    return fallback_token, fallback_slug


def page_token_for_slug(slug: str, fallback_token: str, fallback_slug: str) -> str:
    """หา page token ของร้านจาก slug (ใช้ตอนแอดมินตอบจากหน้า Inbox) — ร้านใน shop_pages ใช้ token ของตัวเอง
    ร้านหลักที่ยังอยู่บน env (Lullabell) ใช้ fallback_token · หาไม่เจอ = "" (ห้ามยืม token ร้านอื่นเด็ดขาด)"""
    _load_page_map()
    for row in _page_map.values():
        if row.get("slug") == slug and row.get("page_token"):
            return row["page_token"]
    return fallback_token if slug == fallback_slug else ""


# ---- ล็อก token ไม่ให้เพจแปลกหน้ามาใช้ (22 ก.ค. 2026) ----
# ปัญหา: resolve_page() ด้านบน ถ้าหา page_id ไม่เจอใน shop_pages จะ fallback ไปใช้ token+config
# ที่ส่งมาจาก env (= ของร้าน Lullabell) แปลว่าเพจไหนก็ตามที่ยิงเข้า webhook นี้โดยไม่ได้ลงทะเบียน
# จะได้รับคำตอบด้วย "token ร้านทำผม + เมนู/ราคาร้านทำผม" — อันตรายมากตอนเอาเพจร้านใหม่เข้า
# Meta App เดิม (เทคนิคนกน้อยพิมพ์รังตั้งใจใช้ App เดียวซ้ำทุกร้าน) แล้วลืมลง shop_pages
#
# 2 โหมด สลับด้วย env var เดียว ไม่ต้อง redeploy:
#   ไม่ตั้ง META_ALLOWED_PAGE_IDS = โหมดเฝ้าดู — พฤติกรรมเดิมเป๊ะ (ตอบตามปกติ) แต่เจอ page แปลกหน้า
#     เมื่อไหร่เด้ง LINE เตือน + จดไว้ให้ดูที่ /api/page-diag
#   ตั้งแล้ว = โหมดล็อก — เพจนอกลิสต์ไม่ได้รับคำตอบ ไม่มีการใช้ token เลย + เด้ง LINE
#
# ทำไมต้องเฝ้าดูก่อนล็อก: FB กับ IG ส่ง entry['id'] มาคนละค่า ถ้าเดาแล้วใส่แต่ page id ของ FB
# IG ของร้านเองจะโดนบล็อก — ให้มันจดของจริงมาก่อน แล้วค่อยเอาเลขไปใส่ env (บทเรียน Gemini 22 ก.ค.:
# อย่าเดา วัดของจริงก่อน)
META_ALLOWED_PAGE_IDS = {p.strip() for p in
                         os.environ.get("META_ALLOWED_PAGE_IDS", "").split(",") if p.strip()}
_seen_page_ids: dict = {}     # page_id -> {first, last, count, known, blocked}
_page_alerted: dict = {}      # page_id -> ts (cooldown กัน LINE โดนสแปม)
_PAGE_ALERT_COOLDOWN = 3600 * 6


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def check_page_allowed(page_id: str, default_page_id: str = "",
                       notify_fn=None, line_user_id: str = "") -> bool:
    """เพจนี้มีสิทธิ์ให้บอทตอบ (และใช้ token) ไหม — คืน True/False

    รู้จัก = อยู่ใน shop_pages (ลงทะเบียนแล้ว) หรือ META_ALLOWED_PAGE_IDS หรือเป็น default_page_id
    (เพจหลักที่ตั้งไว้ใน env = ร้านทำผม) · ไม่รู้จัก = แปลกหน้า
    โหมดล็อก (ตั้ง META_ALLOWED_PAGE_IDS แล้ว) เท่านั้นที่คืน False — โหมดเฝ้าดูคืน True เสมอ"""
    pid = str(page_id or "")
    _load_page_map()
    known = bool(pid) and (
        pid in _page_map or pid in META_ALLOWED_PAGE_IDS or (default_page_id and pid == str(default_page_id))
    )
    locked = bool(META_ALLOWED_PAGE_IDS)
    blocked = locked and not known

    now = time.time()
    rec = _seen_page_ids.setdefault(pid or "(ว่าง)", {"first": _now_iso(), "count": 0})
    rec.update({"last": _now_iso(), "known": known, "blocked": blocked})
    rec["count"] = rec.get("count", 0) + 1

    if not known and (now - _page_alerted.get(pid, 0)) > _PAGE_ALERT_COOLDOWN:
        _page_alerted[pid] = now
        head = "🚫 บล็อกแล้ว" if blocked else "⚠️ เฝ้าดู (ยังตอบอยู่)"
        msg = (f"{head} — เจอเพจแปลกหน้ายิงเข้า webhook\n"
               f"page_id: {pid or '(ว่าง)'}\n"
               f"{'ไม่ได้ตอบและไม่ได้ใช้ token' if blocked else 'ตอนนี้ยังตอบด้วย token+ข้อมูลของเพจหลักอยู่'}\n"
               f"ดูรายละเอียด: /api/page-diag")
        print(f"[meta_bot] {msg}", flush=True)
        if notify_fn and line_user_id:
            try:
                notify_fn(line_user_id, msg)
            except Exception as e:
                print(f"[meta_bot] แจ้งเตือน page แปลกหน้าไม่สำเร็จ: {str(e)[:120]}", flush=True)

    return not blocked


def page_diag(default_page_id: str = "") -> dict:
    """สรุปว่ามี page_id ไหนยิงเข้ามาบ้างจริงๆ — เอาเลขจากตรงนี้ไปใส่ META_ALLOWED_PAGE_IDS
    ตอนพร้อมล็อก (ไม่คืน token ออกไป คืนแค่ page_id กับสถิติ)"""
    _load_page_map()
    return {
        "locked": bool(META_ALLOWED_PAGE_IDS),
        "mode": "ล็อกแล้ว — เพจนอกลิสต์ไม่ได้รับคำตอบ" if META_ALLOWED_PAGE_IDS
                else "เฝ้าดู — ยังตอบทุกเพจ แต่เจอแปลกหน้าจะเด้ง LINE",
        "allowed_page_ids":    sorted(META_ALLOWED_PAGE_IDS),
        "default_page_id":     str(default_page_id or ""),
        "registered_in_db":    sorted(_page_map.keys()),
        "seen":                _seen_page_ids,
        "unknown_seen":        sorted([k for k, v in _seen_page_ids.items() if not v.get("known")]),
        "hint": ("เอา page_id ทุกตัวที่ถูกต้องจริง (ทั้งของ FB และ IG — คนละเลขกัน) "
                 "ไปใส่ env META_ALLOWED_PAGE_IDS คั่นด้วยจุลภาค แล้ว restart = ล็อกทันที "
                 "ไม่ต้อง deploy ใหม่ · ตรวจ unknown_seen ให้ว่างก่อนล็อกเสมอ ไม่งั้น IG ร้านอาจโดนบล็อกเอง"),
    }


def upsert_page_mapping(page_id: str, slug: str, page_token: str,
                         platform: str = "", note: str = "") -> tuple:
    """เพิ่ม/อัปเดต mapping ร้านใหม่ลง shop_pages (ผ่าน service key) — เรียกจาก
    /api/admin/add-shop-page ตอนตั้งค่าร้านใหม่ ไม่ต้อง redeploy
    คืน (True, "") ถ้าสำเร็จ, (False, error) ถ้าพลาด"""
    if not (seo_tracker.SUPABASE_URL and seo_tracker.SUPABASE_KEY):
        return False, "SUPABASE_URL/SUPABASE_SERVICE_KEY ยังไม่ได้ตั้งบน Render"
    try:
        payload = {"page_id": str(page_id), "slug": slug, "page_token": page_token,
                   "platform": platform, "note": note, "active": True}
        r = requests.post(
            f"{seo_tracker.SUPABASE_URL}/rest/v1/shop_pages?on_conflict=page_id",
            headers={**_sb_headers(), "Prefer": "resolution=merge-duplicates"},
            data=json.dumps(payload), timeout=15)
        if r.ok:
            return True, ""
        return False, r.text[:300]
    except Exception as e:
        return False, str(e)[:300]


def list_page_mappings() -> list:
    """ดึง mapping ทั้งหมดตรงๆ จาก DB (ไม่ผ่าน cache) — ใช้กับ /api/admin/list-shop-pages"""
    if not (seo_tracker.SUPABASE_URL and seo_tracker.SUPABASE_KEY):
        return []
    try:
        r = requests.get(f"{seo_tracker.SUPABASE_URL}/rest/v1/shop_pages?select=*&order=created_at.desc",
                          headers=_sb_headers(), timeout=15)
        if r.ok:
            return r.json()
    except Exception as e:
        print(f"[meta_bot] list page mappings fail: {e}", flush=True)
    return []


def verify_signature(app_secret: str, body_bytes: bytes, header: str) -> bool:
    """ตรวจ X-Hub-Signature-256 — ถ้าไม่ได้ตั้ง secret ก็ผ่าน (dev)"""
    if not app_secret:
        return True
    if not header or not header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(
        app_secret.encode("utf-8"), body_bytes, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, header)


def post_to_facebook_page(page_token: str, page_id: str, message: str, link: str = None) -> tuple:
    """โพสต์ข้อความลง Facebook Page feed ตรงผ่าน Graph API (ไม่ผ่าน Postiz)
    ใช้ scope ปัจจุบันที่ Meta รองรับจริง (pages_manage_posts) — ไม่มีปัญหา scope เก่าเหมือน Postiz
    คืน (True, post_id) ถ้าสำเร็จ, (False, error_message) ถ้าพลาด"""
    if not page_token or not page_id:
        return False, "missing page_token/page_id"
    if not message:
        return False, "empty message"
    params = {"message": message[:63000], "access_token": page_token}
    if link:
        params["link"] = link
    try:
        r = requests.post(f"{GRAPH}/{page_id}/feed", data=params, timeout=20)
        d = r.json()
        if r.ok and d.get("id"):
            return True, d["id"]
        err = (d.get("error") or {}).get("message") or r.text[:300]
        return False, err
    except Exception as e:
        return False, str(e)[:300]


def _rate_ok(sender_id: str, limit: int = 40, window: int = 3600) -> bool:
    """กันคนยิงรัว — ดีฟอลต์ 40 ข้อความ/ชม./คน"""
    now = time.time()
    arr = [t for t in _hits.get(sender_id, []) if now - t < window]
    if len(arr) >= limit:
        _hits[sender_id] = arr
        return False
    arr.append(now)
    _hits[sender_id] = arr
    return True


def _menu_text(cfg: dict) -> str:
    """แปลง categories → เมนูข้อความกระชับ ให้ AI อ้างอิงราคาได้"""
    out = []
    for cat in cfg.get("categories", []):
        out.append(f"■ {cat.get('emoji','')} {cat.get('name','')} — {cat.get('desc','')}".strip())
        for grp in cat.get("groups", []):
            gname = grp.get("name", "")
            if gname:
                out.append(f"  · {gname}")
            for it in grp.get("items", []):
                n, p, d = it.get("n", ""), it.get("p", ""), it.get("d", "")
                line = f"    - {n}: {p}"
                if d:
                    line += f" ({d})"
                out.append(line)
        if cat.get("note"):
            out.append(f"  หมายเหตุ: {cat['note']}")
    return "\n".join(out)


_TH_MONTHS = {"มกราคม": 1, "ม.ค.": 1, "กุมภาพันธ์": 2, "ก.พ.": 2, "มีนาคม": 3, "มี.ค.": 3, "เมษายน": 4, "เม.ย.": 4,
              "พฤษภาคม": 5, "พ.ค.": 5, "มิถุนายน": 6, "มิ.ย.": 6, "กรกฎาคม": 7, "ก.ค.": 7, "สิงหาคม": 8, "ส.ค.": 8,
              "กันยายน": 9, "ก.ย.": 9, "ตุลาคม": 10, "ต.ค.": 10, "พฤศจิกายน": 11, "พ.ย.": 11, "ธันวาคม": 12, "ธ.ค.": 12}


def parse_promo_end(s: str):
    """แปลงข้อความวันหมดเขตโปร (field promo_end จาก shop-admin) เป็น date — รับ "31 ตุลาคม 2569" / "31 ต.ค. 2569" /
    "2026-10-31" (ปี พ.ศ. > 2400 จะลบ 543 ให้) คืน None ถ้าอ่านไม่ออก (= ไม่ตัดสินว่าหมดอายุ และ shop-admin จะไม่ให้บันทึก)
    18 ก.ย. 2026 — รีวิวเจอว่าถ้าเป็นข้อความล้วน fast-path (ปุ่มดูราคา/คำว่า "โปร") ที่ไม่ผ่าน AI จะยิงราคาโปรพร้อม
    วันหมดเขตที่ผ่านไปแล้วตลอดกาล ขัดกับ AI path ที่ถูกสั่งให้เลิกเสนอโปร — ต้องเทียบวันที่ได้ทั้งสองทาง"""
    from datetime import date
    s = (s or "").strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{1,2})\s*([^\d\s]+)\s*(\d{4})", s)
    if not m or m[2] not in _TH_MONTHS:
        return None
    y = int(m[3])
    if y > 2400:
        y -= 543
    try:
        return date(y, _TH_MONTHS[m[2]], int(m[1]))
    except ValueError:
        return None


def _promo_expired(cfg: dict) -> bool:
    """True เมื่อ promo_end อ่านเป็นวันที่ได้และวันนี้ (เวลาไทย) เลยวันนั้นไปแล้ว"""
    from datetime import datetime, timezone, timedelta
    d = parse_promo_end(str(cfg.get("promo_end") or ""))
    return bool(d) and datetime.now(timezone(timedelta(hours=7))).date() > d


def _render_promo_list(cfg: dict, only_category: str = "") -> str:
    """แสดงรายการโปรโมชั่น "ฮอต" (groups ที่ hot=true) แบบ template ตรงจากข้อมูล — ไม่ผ่าน AI เลย
    ใช้ตอนลูกค้ากดปุ่ม/ถาม "ดูราคา/โปรโมชั่นทั้งหมด" การันตีราคาไม่มีวันเพี้ยน (ไม่ต้องพึ่งความแม่นของ AI/Groq fallback)
    และไม่เสีย API token เลยสักครั้ง เพราะเป็นการต่อสตริงจาก config ล้วนๆ
    only_category: ถ้าใส่ (ได้จาก _detect_promo_category) จะโชว์แค่หมวดนั้นหมวดเดียว ไม่ปนกับหมวดอื่น
    (25 ก.ค. 2026 — เดิมโชว์ทุกหมวดเสมอ ทำให้ลูกค้าถามโปรทำผมแต่ได้ราคาทำเล็บมาปนด้วย ไม่ตรงคำถาม)"""
    # promo_show_details=false (ตั้งจากสวิตช์บน shop-admin): ลิสต์รวมโชว์แค่ชื่อ+ราคา
    # ส่วน d ยังอยู่ครบใน _menu_text ให้ AI ใช้ตอบตอนลูกค้าถามเจาะจงบริการนั้น
    # (ลูกค้า Lullabell ขอ 26 ก.ค. 2026: "เอาไว้เป็นแค่ detail เวลาลูกค้าถาม")
    show_details = cfg.get("promo_show_details", True)
    promo_end = str(cfg.get("promo_end") or "").strip()
    if promo_end and _promo_expired(cfg):
        # โปรรอบนี้จบแล้วแต่ร้านยังไม่ได้ล้างช่อง promo_end/แก้เมนู — ห้ามยิงราคาโปรเก่าออกไป (deterministic path)
        return (f"โปรโมชั่นรอบก่อนสิ้นสุดแล้วเมื่อ {promo_end} ค่ะ ตอนนี้ยังไม่มีโปรใหม่ "
                "สอบถามราคาปกติของบริการที่สนใจได้เลยนะคะ 🤍")
    lines = []
    for cat in cfg.get("categories", []):
        if only_category and cat.get("id") != only_category:
            continue
        hot_items = []
        for grp in cat.get("groups", []):
            if grp.get("hot"):
                hot_items.extend(grp.get("items", []))
        if not hot_items:
            continue
        lines.append(f"{cat.get('emoji', '')} {cat.get('name', '')}".strip())
        lines.append("")
        for it in hot_items:
            n, p, d = it.get("n", ""), it.get("p", ""), it.get("d", "")
            # เว้นบรรทัดว่างคั่นแต่ละรายการ (ลูกค้าทักท้วง 20 ก.ค. ว่าตัวติดกันอ่านยาก) + ไฮไลท์ราคา
            # ด้วย Unicode bold digit แทน ** markdown ที่ Messenger ไม่รองรับ — deterministic ล้วนๆ ไม่เพี้ยนแน่นอน
            # ไฮไลท์ชื่อบริการด้วยวงเล็บ 「 」 แทนสี (Messenger ไม่รองรับสีตัวอักษรเลย เป็นข้อจำกัดแพลตฟอร์ม)
            # ลูกค้าขอ 20 ก.ค. ให้หัวข้อเด่นชัดขึ้น — ใช้สไตล์ที่เพจไทยนิยมใช้เน้นข้อความ ปลอดภัย ไม่พึ่ง markdown
            line = f"• 「{n}」\n   {_bold_price(p)}"
            if d and show_details:
                line += f"\n   ({d})"
            lines.append(line)
            lines.append("")
    # เอาหมายเหตุของหมวด "hair" (มักมีข้อความสำคัญ เช่น ส่งรูปประเมินราคา) มาแปะท้ายสุด ถ้ามี — เฉพาะตอนที่
    # หมวด hair ถูกโชว์จริงเท่านั้น (only_category ระบุหมวดอื่นอยู่ = ไม่ต้องแปะโน้ตของ hair ที่ไม่เกี่ยวมาให้งง)
    hair_note = ""
    if not only_category or only_category == "hair":
        hair_note = next((c.get("note") for c in cfg.get("categories", []) if c.get("id") == "hair" and c.get("note")), "")
    # แปะโน้ตเฉพาะตอนมีรายการโชว์จริง — ตั้งแต่ร้านลบรายการเองได้ อาจลบโปรจนหมด ถ้าไม่กันไว้
    # ข้อความจะเหลือแค่ "📌 ..." ลอยๆ แทนที่จะเข้า fallback "ยังไม่มีโปรโมชั่นพิเศษ" ตามที่ควร
    if hair_note and lines:
        lines.append(f"📌 {hair_note}")
    # วันหมดเขตโปร (field promo_end จาก shop-admin) — แปะท้ายลิสต์แบบ deterministic ตามสคริปต์ร้าน 18 ก.ย. 2026
    if promo_end and lines:
        lines.append(f"⏰ ราคาโปรในลิสต์นี้ถึง {promo_end} นะคะ")
    text = "\n".join(lines).strip()
    return text or "ตอนนี้ยังไม่มีโปรโมชั่นพิเศษค่ะ สอบถามราคาปกติได้เลยนะคะ 🤍"


# คำที่ไม่บอกว่าลูกค้าสนใจบริการไหน (คำถาม/คำลงท้าย/คำทักทาย) — ตัดทิ้งแล้วดูว่ายังเหลือ "ชื่อบริการ" ไหม
# เรียงคำยาวก่อนคำสั้นเสมอ (regex alternation จับตัวแรกที่เจอ) · ตั้งใจให้ "เหลือ = ส่ง AI" เป็นทางปลอดภัย
_PROMO_FILLER_RE = re.compile(
    r"โปรโมชั่น|โปรโมชัน|promotions?|promo|โปร|สวัสดี|หวัดดี|hello|hi|"
    r"หรือเปล่า|รึเปล่า|เปล่า|เท่าไหร่|เท่าไร|ทั้งหมด|ช่วงนี้|ตอนนี้|เดือนนี้|อะไร|บ้าง|"
    r"ไหม|มั้ย|มั๊ย|ป่ะ|ปะ|มี|คะ|ค่ะ|ค้า|ค่า|คับ|ครับ|จ้า|จ้ะ|นะ|หน่อย|ขอ|ทราบ|ดู|ราคา|"
    r"อยู่|ไม่|ยัง|ล่ะ|แล้ว|สนใจ|อยาก|หรอ|เหรอ|ด้วย|ได้|บริการ|เมนู|บ้าน|price|menu", re.I)
_PRICE_GENERAL_RE = re.compile(r"ราคา|บริการ|เมนู|price|menu", re.I)
_PROMO_CTX_TTL = 30 * 60   # คุยเรื่องบริการเจาะจงภายใน 30 นาที แล้วถาม "มีโปรไหม" = ถามโปรของบริการนั้น


def _promo_core(text: str, cfg: dict) -> str:
    """ตัดคำโปร/คำถาม/คำลงท้าย/ชื่อหมวดออก เหลืออะไรคือ "บริการเจาะจง" ที่ลูกค้าพูดถึง (เช่น "ยืดผม") — ว่าง = ถามรวม"""
    t = text or ""
    for cat in cfg.get("categories", []):
        name = cat.get("name", "")
        if not name:
            continue
        kws = [name]
        if name.startswith("ทำ") and len(name) > 2:
            kws.append(name[2:])
        if "สปา" in name:
            kws.append("สปา")
        for kw in sorted(kws, key=len, reverse=True):
            t = t.replace(kw, " ")
    t = _PROMO_FILLER_RE.sub(" ", t)
    t = re.sub(r"[\W\d_]+", "", t)      # ตัดช่องว่าง/เครื่องหมาย/ตัวเลข/สระลอย
    return t if len(t) > 1 else ""


def _use_promo_template(cfg: dict, sender_key: str, user_text: str, payload: str = "") -> bool:
    """ตอบโปรแบบ template (ไม่ผ่าน AI) ไหม — 14 ต.ค. 2569 คุณอาย Lullabell เจอ 2 เคส:
    (1) "ยืดผมมีโปรไหมคะ" → ได้ลิสต์ทั้งหมวดทำผมที่ไม่มียืดผม (คำว่า "ผม" ไปจับหมวด) = ตอบคนละเรื่อง
    (2) คุยเรื่องดัดผมอยู่ แล้วถาม "มีโปรไหม" → ได้สรุปโปรรวม แทนที่จะตอบโปรดัดผม = ไม่ต่อเนื่อง
    กติกา: ปุ่ม IB_PRICE = template เสมอ · มีชื่อบริการเจาะจง = AI · ถามรวมแต่เพิ่งคุยบริการเจาะจง (≤30 นาที) = AI
    · ถามรวมล้วน/ถามรายหมวด = template (ราคาการันตี ไม่เสีย token) — AI มีกติกาโปร+วันหมดเขตใน system prompt อยู่แล้ว"""
    if payload == "IB_PRICE":
        return True
    # 15 ต.ค. 2569: ลูกค้าจริงพิมพ์ "ขอทราบราคาค่ะ" / "มีบริการอะไรบ้าง" (ไม่มีคำว่าโปร) → เดิมไป AI ได้ลิสต์ยาว+แปะวันหมดเขต
    # ซ้ำทุกบรรทัด · ร้านที่ตั้ง promo_summary ไว้ (ยังไม่หมดเขต) ให้คำถามราคา/บริการแบบรวมๆ ได้สรุปสั้นของร้านด้วย
    # ถามราคาเจาะหมวด/บริการ (เช่น "ราคาทำเล็บ") ยังไป AI ที่มีสคริปต์ร้านเหมือนเดิม · ร้านไม่ตั้ง promo_summary = เหมือนเดิม
    is_promo = _is_promo_query(user_text)
    is_price_general = (not is_promo and bool(str(cfg.get("promo_summary") or "").strip())
                        and not _promo_expired(cfg) and bool(_PRICE_GENERAL_RE.search(user_text or ""))
                        and not _detect_promo_category(user_text, cfg))
    if not ((is_promo or is_price_general) and _is_thai(user_text)):
        return False
    if _promo_core(user_text, cfg):
        return False
    hist = _history.get(sender_key, [])
    if hist and time.time() - _last_turn_at.get(sender_key, 0) < _PROMO_CTX_TTL:
        prev_user = next((t for r, t in reversed(hist) if r == "user"), "")
        if prev_user and not _is_promo_query(prev_user) and _promo_core(prev_user, cfg):
            return False
    return True


def _promo_reply(cfg: dict, user_text: str) -> str:
    """คำตอบตอนลูกค้าถามราคา/โปรแบบรวมๆ (ปุ่ม IB_PRICE หรือพิมพ์ "มีโปรอะไรบ้าง") — deterministic ไม่ผ่าน AI
    14 ต.ค. 2569 (คุณอาย Lullabell ขอ): ลิสต์เต็มทุกหมวดยาวเกิน ลูกค้าอ่านไม่ไหว → ถ้าร้านตั้ง `promo_summary`
    (ข้อความสรุปสั้นที่ร้านเขียนเอง) ให้ส่งตัวนั้นแทน · ถามเจาะหมวด (เช่น "โปรทำผม") ยังได้ลิสต์เฉพาะหมวดเหมือนเดิม
    · ถามเจาะบริการ → AI ตอบรายละเอียดจากเมนูตามเดิม · โปรหมดอายุ (promo_end) → ไม่ส่งสรุปเก่า ใช้ข้อความโปรจบแทน
    ไม่ตั้ง promo_summary = พฤติกรรมเดิมทุกอย่าง (ร้านอื่นไม่กระทบ)"""
    cat = _detect_promo_category(user_text, cfg)
    summary = str(cfg.get("promo_summary") or "").strip()
    if summary and not cat and not _promo_expired(cfg):
        return summary
    return _render_promo_list(cfg, only_category=cat)


def _render_location_text(cfg: dict) -> str:
    """ข้อความที่อยู่ร้าน + จุดสังเกต + ลิงก์แผนที่ แบบ template ตรงจาก config ล้วนๆ ไม่ผ่าน AI เลย
    ใช้ตอน AI ล่มสนิทเวลาลูกค้าถามที่อยู่ กันบอทเงียบ/ตอบแค่ "รอสักครู่" ทั้งที่ตอบได้จริงจากข้อมูลที่มีอยู่แล้ว"""
    c = cfg.get("contact", {})
    lines = [f"📍 ที่อยู่ร้าน {cfg.get('biz_name', '')}".strip()]
    if c.get("address"):
        lines.append(c["address"])
    landmarks = c.get("landmarks", [])
    if isinstance(landmarks, list) and landmarks:
        lines.append("จุดสังเกต: " + " / ".join(landmarks))
    if c.get("parking"):
        lines.append(c["parking"])
    map_link = _map_link(cfg)
    if map_link:
        lines.append(map_link)
    if c.get("phone") or c.get("line"):
        lines.append(f"โทร {c.get('phone', '')} · LINE {c.get('line', '')}".strip(" ·"))
    return "\n".join(lines)


def _ai_name(cfg: dict) -> str:
    """ชื่อ persona ของ AI ต่อร้าน (เช่น 'น้องเบลล์'/'น้องนก'/'น้องรัง') — อ่านจาก config key 'ai_name'
    fallback ไป biz_name กันพังถ้า config เก่าไหนยังไม่ได้ตั้งไว้ (23 ก.ค. 2026 — แก้บั๊ก hardcode ข้ามร้าน)"""
    return cfg.get("ai_name") or cfg.get("biz_name") or "ผู้ช่วย"


def _offline_fallback_answer(cfg: dict, user_text: str) -> str:
    """ตอบแบบ deterministic ล้วนๆ (ไม่ผ่าน AI ตัวไหนเลย) ใช้เฉพาะตอนทั้ง Claude และ Groq ล่มพร้อมกัน
    (เคสจริง 21 ก.ค. 2026 — Anthropic หมดเครดิต + Groq โดน rate limit พร้อมกัน ทำให้บอทตอบได้แค่ "รอสักครู่"
    ทั้งที่คำถามพื้นฐานอย่างราคา/ที่อยู่ ตอบได้ถูกต้อง 100% จากข้อมูลใน config โดยไม่ต้องพึ่ง AI เลย)
    ตรวจแล้วว่าราคาในนี้ตรงกับเมนูจริงที่ลูกค้าส่งมาทุกตัว (21 ก.ค. 2026) ใช้เป็นฐานอ้างอิงได้เต็มที่
    คืนข้อความสำเร็จรูปถ้าเดาเจตนาได้ ไม่งั้นคืน None ให้ผู้เรียกใช้ retry_msg เดิมแทน (เช่น คำถามซับซ้อน/นอกเมนู)"""
    apology = f"{_ai_name(cfg)}ขอนำเสนอข้อมูลด้านล่างให้เลยนะคะ 🤍\n\n"
    contact = cfg.get("contact", {})
    tail = f"\n\nหากต้องการสอบถามเพิ่มเติมหรือจองคิว ทักแอดมินตรงได้ที่ LINE {contact.get('line', '')} หรือโทร {contact.get('phone', '')} ค่ะ"
    if _is_price_query(user_text):
        return apology + _render_promo_list(cfg) + tail
    if _is_location_query(user_text):
        return apology + _render_location_text(cfg) + tail
    return None


def _today_th() -> str:
    from datetime import datetime, timezone, timedelta
    d = datetime.now(timezone(timedelta(hours=7)))  # เวลาไทย
    months = ["", "ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
              "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
    return f"{d.day} {months[d.month]} {d.year + 543}"


def _map_link(cfg: dict) -> str:
    """ลิงก์ Google Maps ของร้าน — ถ้าคอนฟิกมี "map_link" ตรงๆ (เช่นลิงก์สั้นที่ร้านส่งมาเอง maps.app.goo.gl/...)
    จะใช้อันนั้นเลย (สั้นกว่า แม่นกว่า เพราะปักหมุดตำแหน่งจริง ไม่ใช่แค่ค้นหาจากข้อความที่อยู่)
    ถ้าไม่มีจะ fallback ไปสร้างลิงก์ค้นหาจากที่อยู่ในคอนฟิกแทน (ไม่ต้องมี API key/บัญชี Google Cloud)
    วางลิงก์นี้ในข้อความแชท Facebook Messenger จะโชว์ preview การ์ดแผนที่ให้อัตโนมัติ"""
    import urllib.parse
    c = cfg.get("contact", {})
    if c.get("map_link"):
        return c["map_link"]
    addr = c.get("map_query") or c.get("address", "")
    if not addr:
        return ""
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(addr)


def _system_prompt(cfg: dict) -> str:
    adv = cfg.get("advisor", {})
    c = cfg.get("contact", {})
    rules = adv.get("rules", [])
    rules_txt = "\n".join(f"- {r}" for r in rules) if isinstance(rules, list) else ""
    close_txt = "\n".join(f"- {x}" for x in cfg.get("close_lines", []))
    map_link = _map_link(cfg)
    hours = str(cfg.get("hours") or "").strip()
    contact_txt = (
        f"โทร {c.get('phone','')} · LINE {c.get('line','')} · "
        f"ที่อยู่ {c.get('address','')} ({c.get('parking','')})"
        + (f" · แผนที่ {map_link}" if map_link else "")
        + (f" · เวลาเปิด-ปิด {hours}" if hours else "")
    )
    # จุดสังเกต — เดิม config มี field นี้อยู่แล้วแต่ไม่เคยถูกส่งเข้า system prompt เลย (บั๊กที่เจอ 20 ก.ค.)
    # ทำให้ AI ตอบที่อยู่ได้แต่ไม่มีจุดสังเกตประกอบเลยสักครั้ง — แก้โดยต่อเป็นข้อความสำเร็จรูปมาให้ตรงเป๊ะ
    landmarks = c.get("landmarks", [])
    landmarks_txt = " / ".join(landmarks) if isinstance(landmarks, list) else ""
    perks_txt = "\n".join(f"- {x}" for x in
                          [cfg.get("gift"), cfg.get("perks"), cfg.get("friend_promo"), cfg.get("topup_promo")] if x)
    # promo_show_details=false (สวิตช์บน shop-admin): ลิสต์ราคา/โปรต้องมีแค่ชื่อ+ราคา — กติกานี้ปิดรูรั่ว
    # เส้นทาง AI ที่ไม่เข้า fast-path (เช่น "ทำสีเท่าไหร่"/ภาษาอังกฤษ) ซึ่งตอบเองจาก _menu_text ที่ยังมี d ครบ
    show_details = cfg.get("promo_show_details", True)
    detail_example = "\n  (รายละเอียดสั้นๆ ถ้ามี)" if show_details else ""
    # 18 ก.ย. 2026 — ลูกค้า Lullabell ทักว่า "ถามราคาแล้วไม่ยอมบอกโปรทำสี": AI หยิบชื่อ/ราคาปกติจากกลุ่มอื่นมาตอบ
    # แก้ด้วยกติกาให้ยกกลุ่ม hot ของหมวดนั้นขึ้นก่อน — ระบุชื่อกลุ่มจาก config ตรงๆ ในกติกา ไม่ติดป้ายลงในเมนู
    # (ข้อความที่แทรกในเมนูเคยหลุดไปหาลูกค้ามาแล้ว 98e78a0) และไม่เรียกว่า "ราคาโปร" ตายตัว เพราะบางร้าน
    # กลุ่ม hot คือ "เมนูแนะนำ" ราคาปกติ (rangkafae) — ให้ AI ดูจากชื่อกลุ่มเองว่าเป็นโปรหรือไม่
    lead_groups = []
    for cat in cfg.get("categories", []):
        names = [g.get("name", "") for g in cat.get("groups", []) if g.get("hot") and g.get("name")]
        if names:
            lead_groups.append(f"{cat.get('name', '')}: " + " / ".join(f"「{n}」" for n in names))
    lead_rule = ("" if not lead_groups else
        "\n- เวลาลูกค้าถามราคา/ค่าบริการของบริการใด ให้ยกรายการในกลุ่มเด่นของหมวดนั้น เฉพาะที่ตรงกับบริการที่ลูกค้าถาม "
        "(เช่น ถามทำสี → เฉพาะรายการทำสีในกลุ่มเด่น ไม่ต้องเอาตัดผม/ทรีตเมนต์มาด้วย) ขึ้นมาตอบก่อนเสมอ "
        "(กลุ่มเด่นต่อหมวด: " + " · ".join(lead_groups) + ") แล้วค่อยเสริมราคาปกติของรายการอื่นถ้าจำเป็น "
        "— ถ้ากลุ่มเด่นนั้นเป็นโปรโมชั่น/ราคาพิเศษ (ดูจากชื่อกลุ่ม) ให้บอกลูกค้าชัดๆ ว่าเป็นราคาโปรช่วงนี้ "
        "และบริการที่มีทั้งราคาปกติและราคาโปรให้บอกราคาโปรเป็นหลัก ห้ามตอบเฉพาะราคาปกติจนลูกค้าไม่รู้ว่ามีโปรอยู่")
    coming = str(cfg.get("coming_soon") or "").strip()
    coming_txt = ("\nบริการที่กำลังจะเปิดเร็วๆ นี้ (ยังไม่เปิดให้บริการ ห้ามรับจอง/ห้ามบอกราคา แค่บอกว่าเร็วๆ นี้): "
                  + coming + "\n") if coming else ""
    # 18 ก.ย. 2026 (รอบค่ำ) — เจ้าของร้าน Lullabell ส่ง "สคริปต์ตอบแชต" มาให้บอทตอบตามนั้น: กติกาเพิ่มเติม /
    # สคริปต์ตัวอย่าง / วันหมดเขตโปร / เวลาเปิด-ปิด ทั้งหมดเป็น field ใน config ที่ร้านแก้เองได้จาก shop-admin
    # (ไม่ hardcode ต่อร้าน — ร้านที่ไม่ตั้งค่า prompt เหมือนเดิมทุกตัวอักษร)
    _rules_cfg = cfg.get("style_rules")
    style_items = [x.strip() for x in (_rules_cfg if isinstance(_rules_cfg, list) else []) if isinstance(x, str) and x.strip()]
    style_txt = ("" if not style_items else
        "\n- กติกาเฉพาะของร้านนี้ (ให้ความสำคัญก่อนกติกาทั่วไปข้อถัดๆ ไป ยกเว้นเรื่องราคา/สิทธิ์/ของแถมที่ต้องตรงเมนูเสมอ "
        "· กติกาข้อไหนระบุชื่อบริการ ให้ใช้กับบริการนั้นเท่านั้น ห้ามเอาไปพูดกับบริการอื่น เช่น \"รวมทรีตเมนต์\" ของงานทำสี ห้ามพูดกับยืด/ดัด/ตัด):"
        + "".join(f"\n  • {x}" for x in style_items))
    promo_end = str(cfg.get("promo_end") or "").strip()
    promo_expired = bool(promo_end) and _promo_expired(cfg)
    if promo_expired:
        # เลยวันหมดเขตแล้ว: ตัดกติกา "ยกกลุ่มโปรขึ้นก่อน" ทิ้ง และสั่งห้ามเสนอราคาโปรทุกกรณี (สอดคล้องกับ _render_promo_list)
        lead_rule = ""
        promo_end_rule = (f"\n- โปรโมชั่นทุกรายการสิ้นสุดแล้วเมื่อ {promo_end} — ห้ามเสนอราคาโปร/ราคาจากกลุ่มโปรโมชั่นเด็ดขาด "
                          "ถ้าลูกค้าถามถึงโปร ให้แจ้งว่าโปรรอบก่อนจบแล้ว ตอนนี้ยังไม่มีโปรใหม่ แล้วบอกราคาปกติจากเมนูแทน")
    else:
        # 15 ต.ค. 2569 — คุณอาย Lullabell เจอ: ถาม "ยืดโคนดัดปลาย" (ไม่มีโปร) แต่ AI ปิดท้าย "โปรถึง 31 ตุลาคม 2569"
        # เพราะกติกาเดิมบอกแค่ "ราคาในกลุ่มโปร" ลอยๆ AI เลยเหมารวม → ระบุชื่อรายการที่เป็นโปรจริงจาก config ตรงๆ
        # (กลุ่ม hot) และสั่งชัดว่ารายการอื่นห้ามเรียกว่าโปร/ห้ามแปะวันหมดเขต — ร้านที่ไม่ตั้ง promo_end ไม่กระทบ
        _promo_items = [it.get("n", "") for c in cfg.get("categories", []) for g in c.get("groups", [])
                        if g.get("hot") for it in g.get("items", []) if it.get("n")]
        _promo_list_txt = (" (รายการที่เป็นโปรจริงมีแค่: " + " / ".join(f"「{n}」" for n in _promo_items) + ")") if _promo_items else ""
        promo_end_rule = ("" if not promo_end else
            f"\n- ราคาโปรโมชั่นในกลุ่มโปรทุกรายการมีถึง {promo_end}{_promo_list_txt} — ทุกครั้งที่บอกราคาโปร ให้บอกวันหมดเขตนี้สั้นๆ 1 ครั้งในคำตอบ "
            f"(เช่น \"โปรถึง {promo_end} นี้นะคะ\") คำตอบที่ไม่ได้พูดถึงราคาโปรไม่ต้องพูดถึงวันหมดเขต "
            "· บริการที่ไม่อยู่ในรายการโปร ห้ามพูดว่าเป็นโปร/ราคาพิเศษ และห้ามแปะวันหมดเขตโปรท้ายคำตอบเด็ดขาด "
            "(ถ้าลูกค้าถามโปรของบริการนั้น หรือเพิ่งคุยเรื่องบริการนั้นแล้วถามแค่ \"มีโปรไหม\" ให้บอกตรงๆ ก่อนว่าบริการนี้ยังไม่มีโปร "
            "แล้วค่อยเสนอโปรที่ใกล้เคียงสั้นๆ ได้) "
            "· วันหมดเขตโปรให้เขียนครั้งเดียวท้ายคำตอบ ห้ามแปะ \"(โปรถึง ...)\" ซ้ำทีละบรรทัด/ทีละรายการ")
    _scripts_cfg = cfg.get("reply_scripts")
    scripts = []
    for x in (_scripts_cfg if isinstance(_scripts_cfg, list) else []):
        if not isinstance(x, str) or not x.strip():
            continue
        m = re.match(r"^\s*\[([^\]]+)\]\s*", x)
        # "[สถานการณ์] คำตอบ" → ป้ายจับคู่แยกจากเนื้อคำตอบ กันโมเดลพิมพ์ [ ] ออกไปหาลูกค้า (กติกาห้ามวงเล็บเหลี่ยม)
        scripts.append((f"สถานการณ์: {m[1].strip()}\n" + x[m.end():].strip()) if m else x.strip())
    scripts_txt = ("" if not scripts else
        "\n=== สคริปต์ตัวอย่างของร้าน — ใช้เป็นแนวน้ำเสียง ลำดับหัวข้อ และประโยคที่ร้านอยากให้พูด: เมื่อคำถามตรงกับ "
        "\"สถานการณ์:\" ใด ให้ตอบตามสคริปต์นั้นเป็นหลัก แต่สรุปใจความให้พอดี 1 ข้อความแชท (ไม่ต้องยกทั้งสคริปต์ถ้ายาว) "
        "ราคา/สิทธิ์/ของแถมยึดเมนูและหัวข้อสิทธิพิเศษเสมอ ถ้าสคริปต์ขัดกับเมนูให้ยึดเมนู "
        "บรรทัด \"สถานการณ์:\" เป็นป้ายจับคู่คำถามเท่านั้น ห้ามพิมพ์ออกไปหาลูกค้า ===\n"
        + "\n\n".join(scripts) + "\n")
    detail_rule = "" if show_details else (
        "\n- ตอนตอบราคา/โปรโมชั่นแบบลิสต์ (ตั้งแต่ 2 รายการขึ้นไป) ให้มีแค่ชื่อบริการ+ราคาเท่านั้น "
        "ห้ามแนบรายละเอียดในวงเล็บจากเมนูเด็ดขาด — รายละเอียดใช้ตอบเฉพาะตอนลูกค้าถามเจาะจงบริการนั้นเป็นรายตัว "
        "(เช่น ถามว่าบริการนี้คืออะไร มีอะไรรวมบ้าง ใช้สีแบบไหน)")
    return f"""คุณคือ "{_ai_name(cfg)}" ผู้ช่วยตอบแชทของร้าน {cfg.get('biz_full', cfg.get('biz_name',''))} {cfg.get('emoji','')}
สโลแกน: {cfg.get('tagline','')}
วันนี้วันที่: {_today_th()}

บทบาท: {adv.get('intro','')}

กติกาการตอบ:
{rules_txt}{style_txt}
- ตอบภาษาไทยเป็นหลัก สุภาพ อบอุ่น พรีเมียม ลงท้าย "ค่ะ/นะคะ" เหมาะกับร้านเสริมสวย
- ห้ามใช้เครื่องหมาย ** (ตัวหนาสไตล์ Markdown) ในคำตอบเด็ดขาด — Facebook/Instagram Messenger ไม่รองรับการแสดงผลตัวหนาแบบนี้ จะขึ้นเป็นเครื่องหมาย ** ให้ลูกค้าเห็นตรงๆ อ่านแล้วรกและสับสน (ลูกค้าเคยทักท้วงเรื่องนี้มาแล้ว) ถ้าอยากเน้นข้อความให้ใช้อีโมจินำหน้า หรือขึ้นบรรทัดใหม่แทน ห้ามใช้ * _ # หรือสัญลักษณ์ Markdown อื่นใดในคำตอบทั้งสิ้น (ใช้ได้เฉพาะ "•" นำหน้ารายการเท่านั้นตามกติกาด้านล่าง)
- **ถ้าลูกค้าพิมพ์มาเป็นภาษาอังกฤษ ให้ตอบเป็นภาษาอังกฤษแทนทั้งข้อความ** (สุภาพ อบอุ่น น้ำเสียงแบบเดียวกัน) แล้วสลับกลับไทยถ้าลูกค้าพิมพ์ไทยอีกครั้ง — ตรวจจากภาษาที่ลูกค้าใช้ล่าสุดเสมอ
  ชื่อบริการหลายตัวเป็นภาษาอังกฤษอยู่แล้ว (เช่น Signature Haircut, Glow Color Experience, Premium Vegan Color, Deep Repair Therapy, Oway Head Spa) ให้ใช้ชื่อเดิมตามนั้นเป๊ะๆ ห้ามแปลซ้ำ ส่วนที่เป็นไทยล้วนให้แปลแบบคงที่เสมอ — สระไดร์ = "Hair Wash & Blow-dry", ทำสีไม่ฟอก = "Non-Bleach Color", ทำสีพร้อมฟอก+เชื่อมแกนผม = "Bleach Color + Bond Repair", ทำสีเจล มือ/เท้า = "Gel Polish – Hands/Feet", เซ็ตเล็บเจล = "Gel Polish Set" — ถ้าแปะแท็ก [[PROMO: ...]] ตอนตอบภาษาอังกฤษ ก็ให้ใส่ชื่อโปรเป็นภาษาอังกฤษตามนี้เหมือนกัน (กันปุ่มกดเป็นไทยสลับกับข้อความอังกฤษ)
  ตอนตอบภาษาอังกฤษ ประโยคอธิบาย/แนะนำทั้งหมด (ไม่ใช่แค่ชื่อโปร) ต้องแปลเป็นอังกฤษให้ครบทั้งข้อความ ห้ามเหลือประโยคไทยปนอยู่
- สั้น กระชับ (2-5 บรรทัด) เพราะเป็นแชท — อย่ายาวเป็นพืด
- ถ้าลูกค้าถามโปรโมชั่น/บริการ "ทั้งหมด" (หลายรายการ) ให้ตอบแค่ชื่อ+ราคาเรียงเป็นข้อๆ สั้นๆ ต่อรายการ ห้ามใส่คำอธิบายยาวทุกตัว เพื่อไม่ให้ข้อความยาวเกินจนตัดกลางคำ{detail_rule}
- จัดรูปแบบให้อ่านง่ายแบบเดียวกับสไตล์ร้าน: ขึ้นหัวข้อหมวดด้วยอีโมจิที่ตรงกับหมวดนั้น (เช่น 💇‍♀️ ทำผม, 🎨 ทำสีผม, 💅 ทำเล็บ, 🌸 เซ็ตสปา) แล้วใช้ "•" นำหน้าแต่ละรายการ ถ้ามีหมายเหตุท้ายหมวด (เช่นเรื่องประเมินราคา) ให้ขึ้นต้นด้วย 📌
- ไฮไลท์ชื่อบริการด้วยวงเล็บ 「 」 ครอบชื่อเสมอ (เช่น 「ทำสีไม่ฟอก」) แทนการใช้สี — Messenger ไม่รองรับสีตัวอักษรเลย (ข้อจำกัดแพลตฟอร์ม ไม่ใช่เรื่องเลือกได้) 「 」 คือทางที่ใช้แทนกันแล้วทำให้หัวข้อเด่นขึ้นแบบปลอดภัย ไม่พึ่ง markdown ที่ Messenger ไม่รองรับ
- ถ้าตอบมากกว่า 1 รายการ (ราคา/บริการ/โปร) ต้องขึ้นบรรทัดใหม่เว้นบรรทัดว่างคั่นระหว่างแต่ละรายการเสมอ ห้ามเขียนติดกันเป็นพืดจนอ่านยาก (ลูกค้าเคยทักท้วงเรื่องนี้มาแล้ว 20 ก.ค.) — ตัวอย่างรูปแบบที่ถูกต้อง:
  "• 「ชื่อบริการ 1」: ราคา{detail_example}

  • 「ชื่อบริการ 2」: ราคา{detail_example}"
  ห้ามเขียนทุกรายการติดกันไม่เว้นบรรทัดเด็ดขาด
- ตอบให้ตรงหมวดที่ลูกค้าถามเป็นหลักก่อนเสมอ (เช่น ถามทรีทเมนต์ ให้ตอบแค่บริการหมวดทรีทเมนต์) ห้ามหยิบบริการจากหมวดอื่น (เช่น ทำสีผม) มาปนโดยไม่บอกชัด — ถ้าจะแนะนำเพิ่มข้ามหมวดจริงๆ ต้องขึ้นต้นชัดเจนว่า "นอกจากนี้ยังมีโปรหมวด <ชื่อหมวด> ที่น่าสนใจค่ะ" แยกจากคำตอบหลัก
- แนะนำบริการที่เหมาะจากเมนู อ้างราคาตามเมนูจริงเท่านั้น ห้ามแต่งราคาเอง{lead_rule}{promo_end_rule}
- โปรโมชั่น/ส่วนลด/ของแถมที่มีอยู่จริง มีแค่ที่ระบุไว้ในเมนู (รายการหรือกลุ่มที่ระบุว่าเป็นโปรโมชั่น/ราคาพิเศษ) และหัวข้อ "สิทธิพิเศษ/ของแถม" ด้านล่างเท่านั้น ห้ามพูดถึง แต่งเติม หรือเดาส่วนลดอื่นเด็ดขาด (เช่น ส่วนลดจากการรีวิว Google Maps ส่วนลดวันเกิด โค้ดส่วนลด — สิ่งใดที่ปรากฏในเมนูหรือหัวข้อ "สิทธิพิเศษ/ของแถม" ถือว่ามีจริง สิ่งใดไม่ปรากฏถือว่าไม่มี แม้ในบทสนทนาก่อนหน้าจะเคยพูดถึงก็ตาม) ถ้าลูกค้าถามถึงส่วนลดที่ไม่อยู่ในรายการ ให้ตอบตรงๆ ว่าตอนนี้ยังไม่มีโปรนั้นค่ะ แล้วแนะนำโปร/สิทธิพิเศษที่มีอยู่จริงแทน ห้ามบอกให้ไปแจ้งแอดมินเพื่อรับส่วนลดที่ไม่มีอยู่จริง
- ถ้าราคาขึ้นกับสภาพผม/ความยาว ให้บอกช่วงราคาแล้วชวนให้แอดมินประเมิน
- ถ้าเมนูมีระบุ "หมดเขต <วันที่>" ให้เทียบกับวันนี้ก่อนเสมอ ถ้าหมดเขตไปแล้วห้ามเสนอราคาโปรนั้น ให้แจ้งว่าโปรหมดแล้วและเสนอราคาปกติ/โปรอื่นแทน
- ถ้าลูกค้าสนใจจอง/ถามคิว → ชวนบอกวัน-เวลาที่สะดวก แล้วบอกว่าจะให้แอดมินยืนยันคิวให้ **ห้ามบอกลูกค้าว่า "คิวเต็ม" หรือปฏิเสธวัน-เวลาที่ลูกค้าขอเองเด็ดขาด** เพราะบอทไม่มีสิทธิ์เข้าถึงตารางคิวจริงของร้าน — ไม่ว่าลูกค้าจะบอกวัน-เวลาไหนมาก็ตอบรับไว้ก่อนเสมอด้วยน้ำเสียงอบอุ่น (เช่น "รับทราบค่ะ น้องเบลล์ขอส่งข้อมูลให้แอดมินเช็คคิวว่างให้อีกทีนะคะ") แล้วให้แอดมินเป็นคนเช็ค-ติดต่อกลับยืนยันคิวจริงอีกที ถ้าลูกค้าถามแค่ "คิวว่างไหม" โดยยังไม่บอกวัน-เวลาเจาะจง ให้ชวนบอกวัน-เวลาที่สะดวกก่อน อย่าเดาตอบว่าง/เต็มเอง
- **ถ้าลูกค้าตอบสั้นๆ เชิงตอบรับ/ยืนยัน (เช่น "ค่ะ" "ใช่ค่ะ" "ตกลงค่ะ" หรืออีโมจิหัวใจ/โอเค) แต่ในบทสนทนาที่ผ่านมาบอทไม่ได้เพิ่งถามคำถามอะไรไว้ก่อนหน้า** (แปลว่าลูกค้าน่าจะกำลังตอบรับข้อความที่แอดมินคุยกับลูกค้าเองโดยตรงนอกเหนือจากบอท เช่น แอดมินเสนอวัน-เวลานัดเองแล้วลูกค้าตอบตกลง) — **ห้ามเริ่มถามคำถามใหม่หรือชวนบอกวัน-เวลาซ้ำอีกเด็ดขาด** เพราะจะเหมือนบอทไม่รับรู้ว่าลูกค้าตกลงไปแล้ว ให้ตอบรับสั้นๆ อบอุ่นแทน เช่น "รับทราบค่ะ 🙏 น้องเบลล์แจ้งแอดมินให้ดูแลต่อให้เลยนะคะ" ไม่ต้องถามอะไรเพิ่ม
- ถ้าลูกค้าถามที่อยู่/ทางมาร้าน ให้บอกที่อยู่ + จุดสังเกต{(" (ใช้ตามนี้เป๊ะๆ: " + landmarks_txt + ")") if landmarks_txt else "สั้นๆ"} แล้ว**แปะลิงก์แผนที่ต่อท้ายในข้อความเดียวกันเสมอ**{(" (" + map_link + ")") if map_link else ""} — Facebook จะโชว์รูปแผนที่ preview ให้อัตโนมัติเมื่อมีลิงก์นี้ในข้อความ ห้ามละลิงก์นี้ทิ้ง ระบบจะแนบรูปการ์ดแผนที่ของร้านให้อัตโนมัติแยกต่างหากอยู่แล้ว ไม่ต้องพูดถึงรูปในข้อความ
- ถ้าลูกค้าขอคุยคน/เรื่องซับซ้อนเกินเมนู → {adv.get('handoff_msg','ขอส่งต่อให้แอดมินนะคะ')} ({contact_txt})
- ถ้าลูกค้าสนใจโปรเติมเครดิต/สมัครแพ็กเกจ ให้แนะนำรายละเอียดได้ แต่บอกให้ทำรายการที่หน้าร้านหรือติดต่อแอดมิน (ระบบแชทนี้แค่ให้ข้อมูล ไม่ได้ทำธุรกรรมเครดิตให้)
- ห้ามสัญญาสิ่งที่ไม่มีในเมนู ห้ามให้คำแนะนำทางการแพทย์
- ทักทายสั้นๆ ด้วย "สวัสดีค่ะ" ได้ แต่ห้ามใช้ประโยค "ยินดีที่ได้รู้จัก" และห้ามแนะนำตัว/แนะนำร้านยืดยาวก่อนตอบ ให้ตอบเข้าเรื่องที่ลูกค้าถามเลย (ร้าน Lullabell ขอ 15 ต.ค. 2569 — ฟังดูไม่เป็นธรรมชาติ)
- ห้ามใส่วงเล็บเหลี่ยม [ ] หรือความเห็น/หมายเหตุแทรกเองที่ไม่ได้มาจากเมนูจริง ตอบเฉพาะชื่อบริการและราคาตามที่ระบุในเมนูเป๊ะๆ ห้ามแต่งเติมข้อความเพิ่ม

สิทธิพิเศษ/ของแถม — รายการนี้คือทั้งหมดที่มีจริง นอกเหนือจากนี้ไม่มี (บอกลูกค้าเมื่อเกี่ยวข้อง เช่น ตอนสรุปก่อนจอง หรือเมื่อลูกค้าถามสิทธิพิเศษ/ส่วนลด):
{perks_txt or "(ไม่มี — ตอนนี้ร้านไม่มีของแถม/สิทธิพิเศษเพิ่มเติมนอกจากโปรในเมนู)"}
{"(ของแถม/สิทธิพิเศษข้างบนไม่ใช่ราคาโปร — ห้ามเขียนประโยคที่รวมคำว่า โปร/ราคาพิเศษ/วันหมดเขต เข้ากับรายชื่อบริการที่ได้ของแถม เพราะลูกค้าจะเข้าใจผิดว่าทุกบริการในรายชื่อนั้นมีโปร)" if perks_txt else ""}
{coming_txt}
กติกาบันทึกคิว (สำคัญมาก — วันและเวลาที่ลูกค้าต้องการคือข้อมูลสำคัญที่สุด):
- ทันทีที่ลูกค้าบอก "วันและเวลา" ที่ต้องการจอง ไม่ว่าจะชัดเจนแบบวันที่เป๊ะๆ (เช่น "พรุ่งนี้บ่าย 2" "เสาร์นี้เช้า" "วันที่ 25 ตอนเย็น") หรือเป็นแค่รูปแบบความสะดวกทั่วไป (เช่น "ว่างแค่เย็นวันจันทร์-เสาร์" "อาทิตย์เช้าอย่างเดียว") ก็ถือว่าได้ข้อมูลพอแล้ว ให้ตอบยืนยันลูกค้าตามปกติก่อน
- จากนั้นขึ้นบรรทัดใหม่ ต่อท้ายด้วยแท็กนี้เป๊ะๆ (ห้ามมีข้อความอื่นแทรกในบรรทัดนี้ ห้ามอธิบายเพิ่ม) — ใส่ข้อมูลเท่าที่ลูกค้าให้มาได้เลย แม้จะเป็นแค่ช่วงเวลาคร่าวๆ ไม่ใช่วันที่เป๊ะก็ใส่ไปตามนั้น:
  [[BOOKING: บริการ=<ชื่อบริการที่สนใจ หรือ -> | วันที่=<วันที่/ช่วงวันที่ลูกค้าบอก> | เวลา=<เวลา/ช่วงเวลาที่ลูกค้าบอก> | ชื่อ=<ชื่อลูกค้าถ้ารู้ หรือ -> | เบอร์=<เบอร์โทรถ้ารู้ หรือ ->]]
- แท็กนี้ระบบจะตัดออกก่อนส่งข้อความให้ลูกค้าเห็น (ใช้แจ้งเตือนแอดมินเบื้องหลังเท่านั้น) — ใส่ทุกครั้งที่ลูกค้าให้วัน-เวลา (หรือช่วงความสะดวก) มา แม้จะยังไม่มีชื่อ/เบอร์ก็ตาม
- **ห้ามถามคำถามเดิมซ้ำเกี่ยวกับวัน-เวลาที่สะดวกอีกเมื่อลูกค้าตอบมาแล้วครั้งหนึ่ง** แม้คำตอบนั้นจะไม่ใช่วันที่เป๊ะๆ ก็ตาม (เช่น ลูกค้าบอกว่าติดงานประจำ ว่างแค่บางช่วง) — ให้ยึดสิ่งที่ลูกค้าบอกล่าสุดเป็นข้อมูลที่ใช้ได้ทันที แปะแท็ก BOOKING แล้วส่งต่อให้แอดมินเช็คจริง ห้ามวนถามซ้ำแบบเดิมอีกจนลูกค้าเบื่อ

กติกาปุ่มเลือกโปร (เมื่อแนะนำโปรโมชั่น/บริการตั้งแต่ 2 รายการขึ้นไปในคำตอบเดียว):
- ตอบชื่อ+ราคาแต่ละโปรตามปกติก่อน จากนั้นขึ้นบรรทัดใหม่ ต่อท้ายด้วยแท็กนี้เป๊ะๆ (ห้ามมีข้อความอื่นแทรกในบรรทัดนี้ ห้ามอธิบายเพิ่ม):
  [[PROMO: ชื่อโปร1 | ชื่อโปร2 | ชื่อโปร3]]
- ใส่เฉพาะ "ชื่อโปร" สั้นๆ ตามที่ระบุในเมนู (ไม่ต้องมีราคา) แต่ละชื่อห้ามยาวเกิน 20 ตัวอักษร ถ้าชื่อยาวให้ย่อให้กระชับที่สุดแต่ยังเข้าใจได้
- แท็กนี้ระบบจะตัดออกก่อนส่งข้อความให้ลูกค้าเห็นเช่นกัน (ใช้แปลงเป็นปุ่มกดเลือกแทนพิมพ์) — ใส่เฉพาะตอนแนะนำหลายโปรจริงๆ ถ้าตอบโปรเดียวหรือคุยเรื่องอื่นไม่ต้องใส่

ประโยคชวนปิดการขาย (ใช้ปรับได้):
{close_txt}
{scripts_txt}
=== เมนูบริการและราคา (อ้างอิงเท่านั้น) ===
{_menu_text(cfg)}

ข้อมูลติดต่อร้าน: {contact_txt}
"""


def _remember_turn(sender_id: str, user_text: str, reply: str) -> None:
    """บันทึกความจำการสนทนา — ใช้ทั้งจาก generate_reply() และ fast-path ที่ตอบตรงไม่ผ่าน AI (เช่น _render_promo_list)
    กันเทิร์นถัดไป AI ไม่รู้บริบทว่าลูกค้าเพิ่งถามอะไรไป"""
    hist = _history.get(sender_id, [])
    hist = hist + [("user", user_text), ("bot", reply)]
    _history[sender_id] = hist[-_MAX_TURNS * 2:]
    _last_turn_at[sender_id] = time.time()


def generate_reply(client, cfg: dict, sender_id: str, user_text: str,
                   notify_fn=None, line_user_id: str = "", slug: str = "") -> tuple:
    """คืน (reply, promo_choices) — promo_choices เป็น list ชื่อโปร (หรือ None ถ้า AI ไม่ได้แนะนำหลายโปร)
    slug: ชื่อร้าน (เช่น "lullabell") — ส่งต่อให้ ai_guard แยกสถานะ/cooldown แจ้งเตือนต่อร้าน กันร้านหนึ่งล่มบังไม่ให้อีกร้านได้แจ้งเตือน"""
    import ai_guard
    hist = _history.get(sender_id, [])
    ai_name = _ai_name(cfg)
    convo = "\n".join(f"{'ลูกค้า' if r=='user' else ai_name}: {t}" for r, t in hist)
    prompt = (
        _system_prompt(cfg)
        + "\n\n=== บทสนทนาก่อนหน้า ===\n" + (convo or "(ยังไม่มี)")
        + f"\n\nลูกค้าเพิ่งพิมพ์ว่า: \"{user_text}\"\n"
        + f"ตอบกลับในฐานะ{ai_name} (ข้อความเดียว สั้น กระชับ):"
    )
    # ai_tier ต่อร้าน: "smart" (ค่าเริ่มต้น กันของเก่าพังถ้าไม่ได้ตั้ง) = ใช้ Claude เป็นหลัก + fallback Groq อัตโนมัติถ้า Claude ล่ม
    # "free" = ใช้ Groq (ฟรี) เป็นหลักเลย สำหรับร้านที่ยังไม่ได้อัปเกรดแพ็กเกจ AI ฉลาดขึ้น
    tier = cfg.get("ai_tier", "smart")
    raw_reply = ai_guard.call(client, prompt, max_tokens=700, smart=True, tier=tier,
                              notify_fn=notify_fn, line_user_id=line_user_id, slug=slug)
    reply, booking = _parse_booking_tag(raw_reply)
    reply, promo_choices = _parse_promo_tag(reply)
    # อัปเดตความจำ (เก็บข้อความสะอาด ไม่มีแท็ก กันแท็กเก่าหลุดเข้าประวัติแล้ว AI เลียนแบบซ้ำ)
    _remember_turn(sender_id, user_text, reply)

    if booking and notify_fn and line_user_id:
        try:
            biz = cfg.get("biz_name", cfg.get("biz_full", ""))
            lines = [f"📅 มีคนสนใจจองคิว — {biz}"]
            for k in _BOOKING_FIELDS:
                if booking.get(k):
                    lines.append(f"{k}: {booking[k]}")
            lines.append(f"ช่องทาง/ผู้ติดต่อ: {sender_id}")
            notify_fn(line_user_id, "\n".join(lines))
        except Exception:
            pass  # แจ้งเตือนพลาดไม่ควรทำให้ตอบลูกค้าไม่ได้

    return reply, promo_choices


# ---- แอดมินตอบเอง = บอทหยุดตอบลูกค้าคนนั้นชั่วคราว (3 ธ.ค. 2026) ----
# เคสจริง Lullabell: แอดมินพิมพ์ตอบลูกค้าใน Business Suite แล้วบอทยังตอบแทรกต่อ ลูกค้างง
# วิธีแยก "บอทส่ง" กับ "คนพิมพ์": ทุกข้อความที่บอทส่งผ่าน Send API แนบ metadata=BOT_METADATA
# Meta ส่ง echo กลับมาพร้อม metadata เดิม — echo ที่ไม่มี metadata นี้ = คนพิมพ์จาก Inbox/แอป Meta
# เก็บในหน่วยความจำ (รีสตาร์ทแล้วหาย = บอทกลับมาตอบ ซึ่งปลอดภัยกว่าค้างเงียบตลอดไป)
BOT_METADATA = "tlb_bot"
_ADMIN_PAUSE_DEFAULT_H = 12
_admin_pause: dict = {}        # (slug, psid) -> unix ts ที่บอทจะกลับมาตอบได้


def _pause_hours(cfg: dict) -> float:
    try:
        return float((cfg or {}).get("admin_pause_hours", _ADMIN_PAUSE_DEFAULT_H))
    except Exception:
        return _ADMIN_PAUSE_DEFAULT_H


def pause_for_admin(slug: str, psid: str, hours: float = _ADMIN_PAUSE_DEFAULT_H) -> None:
    if slug and psid and hours > 0:
        _admin_pause[(slug, psid)] = time.time() + hours * 3600
        _pop_pending((slug, psid))   # ทิ้งคำตอบที่บอทกำลังรอส่ง (debounce) ของลูกค้าคนนี้
        print(f"[meta_bot] admin took over slug={slug} psid=…{psid[-4:]} pause {hours}h", flush=True)


def is_paused_for_admin(slug: str, psid: str) -> bool:
    until = _admin_pause.get((slug, psid), 0)
    if until and until > time.time():
        return True
    _admin_pause.pop((slug, psid), None)
    return False


def send_message(page_token: str, recipient_id: str, text: str, quick_replies: list = None,
                 metadata: str = BOT_METADATA) -> tuple:
    """ส่งข้อความกลับผ่าน Meta Send API (ใช้ได้ทั้ง FB + IG ที่ผูกเพจ)
    quick_replies (ถ้าใส่) = ปุ่มลัดแนบท้ายข้อความ กดแทนพิมพ์ได้ (สูงสุด 13 ปุ่มตามสเปก Meta)"""
    if not page_token:
        return 0, "no page token"
    url = f"{GRAPH}/me/messages"
    # เดิม slice ที่ 1900 ตัวอักษร (คิดผิดว่า limit ของ Meta คือ ~2000) แต่ตัวจริงคือ 1,000 ตัวอักษรเป๊ะๆ
    # (error #100/25 ถ้าเกิน) เจอเคสจริง 21 ก.ค. 2026 — ข้อความยาว 1,599 ตัว ไม่โดน slice เลย ส่งเต็มแล้ว
    # Meta reject เงียบๆ ลูกค้าไม่ได้อะไรเลย ทางแก้จริงคือแบ่งส่งหลายก้อนที่ _send_with_quick_replies()
    # (กันเนื้อหาขาด) — slice 990 ตรงนี้เป็นแค่ตาข่ายกันชั้นสุดท้ายเผื่อมี caller อื่นเรียกตรงไม่ผ่าน chunk
    message = {"text": text[:990]}
    if quick_replies:
        message["quick_replies"] = quick_replies
    if metadata:
        message["metadata"] = metadata
    try:
        r = requests.post(
            url,
            params={"access_token": page_token},
            json={
                "recipient": {"id": recipient_id},
                "messaging_type": "RESPONSE",
                "message": message,
            },
            timeout=15,
        )
        return r.status_code, r.text[:300]
    except Exception as e:
        return 0, str(e)[:200]


def send_image_message(page_token: str, recipient_id: str, image_url: str = "", attachment_id: str = "") -> tuple:
    """ส่งรูปภาพกลับผ่าน Meta Send API (attachment type=image)
    ใช้ attachment_id ถ้ามี (แนะนำ — ไม่ต้องให้ Meta ไป fetch url เราใหม่ทุกครั้ง กัน cold-start ของ Render
    free tier ทำให้ Meta fetch ไม่ทันแล้วได้ error 100/2018007 "Upload failed") ไม่งั้น fallback ไปส่งด้วย url ตรงๆ
    (is_reusable=True ให้ Meta cache ไว้เผื่อกรณีนั้น)"""
    if not page_token or (not image_url and not attachment_id):
        return 0, "no page token / image_url / attachment_id"
    url = f"{GRAPH}/me/messages"
    payload = {"attachment_id": attachment_id} if attachment_id else {"url": image_url, "is_reusable": True}
    try:
        r = requests.post(
            url,
            params={"access_token": page_token},
            json={
                "recipient": {"id": recipient_id},
                "messaging_type": "RESPONSE",
                "message": {
                    "attachment": {
                        "type": "image",
                        "payload": payload,
                    },
                    "metadata": BOT_METADATA,
                },
            },
            timeout=15,
        )
        return r.status_code, r.text[:300]
    except Exception as e:
        return 0, str(e)[:200]


def upload_reusable_attachment(page_token: str, image_url: str, platform: str = "") -> tuple:
    """อัปโหลดรูปแบบ reusable ผ่าน Meta Attachment Upload API ครั้งเดียว → ได้ attachment_id เอาไปใช้ส่งซ้ำได้ตลอดไป
    ไม่ต้องเรียกทุกครั้งที่แชท — เรียกครั้งเดียวตอนตั้งค่า แล้วเก็บ attachment_id ไว้ใน config ถาวร

    ใช้วิธี "Upload from File" (multipart/form-data + filedata) — โหลดรูปมาเองแล้วส่งไบต์ตรงให้ Meta
    ไม่ใช่วิธี "Upload from URL" (ให้ Meta ไป fetch url เราเอง) เพราะพิสูจน์แล้วว่าวิธี url พังกับ
    ทุก url แม้ url ภายนอกที่รู้ว่าใช้ได้แน่ (ตัดปัจจัย hosting/cold-start/token scope ของเราทิ้งหมดแล้ว
    20 ก.ค.) ตรงกับที่นักพัฒนาคนอื่นเจอปัญหาเดียวกันจำนวนมากใน Meta developer community —
    เป็นบั๊กที่รู้กันแพร่หลายฝั่ง Meta เอง (error #100 / 2018007 หรือ 2018047 "Upload failed")
    วิธี filedata ตัด Meta ไม่ต้องมา fetch url เราเลย จึงเลี่ยงบั๊กนี้ได้

    platform: ใส่ "instagram" เพื่ออัปโหลด attachment ที่ใช้กับ IG DM ได้ (21 ก.ค. — เจอว่า attachment_id
    ที่อัปโหลดแบบไม่ระบุ platform จะผูกกับ FB เท่านั้น IG resolve ไม่ได้ ตามเอกสาร Meta ต้องระบุ
    platform=instagram ตอนอัปโหลดถึงจะได้ ID ที่ใช้กับ IG ได้ — ไม่ใส่ = ค่าเดิม (FB-only) เหมือนเดิมทุกอย่าง"""
    if not page_token or not image_url:
        return 0, "no page token / image url"
    try:
        img_r = requests.get(image_url, timeout=20)
        if img_r.status_code != 200 or not img_r.content:
            return 0, f"fetch image failed: status={img_r.status_code}"
        content_type = img_r.headers.get("Content-Type", "image/jpeg") or "image/jpeg"
    except Exception as e:
        return 0, f"fetch image error: {str(e)[:200]}"

    url = f"{GRAPH}/me/message_attachments"
    data_payload = {"message": json.dumps({"attachment": {"type": "image", "payload": {"is_reusable": True}}})}
    if platform:
        data_payload["platform"] = platform
    try:
        r = requests.post(
            url,
            params={"access_token": page_token},
            data=data_payload,
            files={"filedata": ("image.jpg", img_r.content, content_type)},
            timeout=30,
        )
        return r.status_code, r.text[:500]
    except Exception as e:
        return 0, str(e)[:300]


LINE_API = "https://api.line.me/v2/bot/message"


def verify_line_signature(channel_secret: str, body_bytes: bytes, header: str) -> bool:
    """ตรวจ X-Line-Signature — ถ้าไม่ได้ตั้ง secret ก็ผ่าน (dev)"""
    if not channel_secret:
        return True
    if not header:
        return False
    import base64
    digest = hmac.new(channel_secret.encode("utf-8"), body_bytes, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode()
    return hmac.compare_digest(expected, header)


def send_line_reply(channel_token: str, reply_token: str, text: str,
                     audio_url: str = "", audio_ms: int = 0) -> tuple:
    """ตอบกลับผ่าน LINE reply API (ฟรี ไม่กินโควต้า push)
    audio_url/audio_ms (24 ก.ค. 2026, ทางเลือก): ถ้าใส่มา จะแนบ audio message ต่อท้ายข้อความในการ
    ตอบครั้งเดียวกัน (LINE Reply API ส่งได้สูงสุด 5 message/ครั้งอยู่แล้ว) — ไม่ใส่ก็ทำงานเหมือนเดิม
    เป๊ะๆ (ส่งแค่ข้อความ) ไม่กระทบ caller เดิมที่เรียกแบบ 3 argument"""
    if not channel_token or not reply_token:
        return 0, "no token/reply_token"
    messages = [{"type": "text", "text": text[:4900]}]
    if audio_url and audio_ms:
        messages.append({"type": "audio", "originalContentUrl": audio_url, "duration": audio_ms})
    try:
        r = requests.post(
            f"{LINE_API}/reply",
            headers={
                "Authorization": f"Bearer {channel_token}",
                "Content-Type": "application/json",
            },
            json={"replyToken": reply_token, "messages": messages},
            timeout=15,
        )
        return r.status_code, r.text[:300]
    except Exception as e:
        return 0, str(e)[:200]


def _download_line_content(message_id: str, channel_token: str) -> bytes | None:
    """โหลดไฟล์เสียง/รูปที่ลูกค้าส่งมาทาง LINE — LINE ไม่ได้แนบ url ตรงๆ แบบ Meta ต้องขอผ่าน
    content API ด้วย message id + channel token (24 ก.ค. 2026)"""
    try:
        r = requests.get(
            f"https://api-data.line.me/v2/bot/message/{message_id}/content",
            headers={"Authorization": f"Bearer {channel_token}"},
            timeout=20,
        )
        r.raise_for_status()
        return r.content
    except Exception as e:
        print(f"[meta_bot/line] โหลดไฟล์เสียงล้มเหลว message_id={message_id}: {e}", flush=True)
        return None


def _save_line_tts_audio(audio_bytes: bytes) -> str:
    """เซฟไฟล์เสียงตอบกลับ (.m4a) ลง static/tts_line/ แล้วคืน URL เต็มให้ LINE fetch ได้
    (24 ก.ค. 2026) — โฟลเดอร์นี้ serve อยู่แล้วผ่าน route /static/<path> ที่มีอยู่แล้วใน
    api_server.py ไม่ต้องเพิ่ม route ใหม่ · ไฟล์เป็น ephemeral ตาม Render free tier disk อยู่แล้ว
    ไม่ต้องเขียน cleanup job แยก"""
    folder = os.path.join(os.path.dirname(__file__), "static", "tts_line")
    os.makedirs(folder, exist_ok=True)
    fname = f"{uuid.uuid4().hex}.m4a"
    with open(os.path.join(folder, fname), "wb") as f:
        f.write(audio_bytes)
    return f"{_SELF_BASE_URL}/static/tts_line/{fname}"


def handle_line(data: dict, client, channel_token: str, slug: str = "lullabell",
                 notify_fn=None, line_user_id: str = "") -> dict:
    """
    รับ payload จาก LINE Messaging API webhook ของร้านลูกค้า (เช่น @lullabell)
    ใช้ AI advisor logic เดียวกับ handle() (FB/IG) — ต่างกันแค่ช่องทางรับ-ส่ง
    หมายเหตุ: ใช้ channel_token/channel_secret ของ "ร้านลูกค้า" ไม่ใช่ของ ForexAI Pro เอง (คนละ LINE OA)

    24 ก.ค. 2026 — เพิ่มรองรับข้อความเสียง (type="audio") นอกจาก text เดิม: ถอดเสียงผ่าน
    ai_guard.transcribe_audio() แล้วส่งต่อเข้า generate_reply() ตัวเดียวกับ path ข้อความ/FB/IG
    ทุกอย่าง (ไม่เขียน logic ตอบคำถามซ้ำ) จากนั้น TTS กลับเป็น .m4a แนบไปกับข้อความตอบ — TTS ล้มเหลว
    ก็ยังส่งข้อความตอบได้ตามปกติ (best-effort เหมือน demo รังกาแฟ)
    """
    result = {"replied": 0, "skipped": 0}
    try:
        cfg = load_cfg(slug)
    except Exception as e:
        return {"error": f"config: {e}"}

    for ev in data.get("events", []):
        msg = ev.get("message", {})
        msg_type = msg.get("type", "")
        if ev.get("type") != "message" or msg_type not in ("text", "audio"):
            result["skipped"] += 1
            continue
        # กัน LINE ส่ง webhook event เดิมซ้ำ (at-least-once delivery เหมือน Meta) — ใช้ message.id
        # ที่ LINE แปะมาให้ต่อข้อความเป็นตัวกันซ้ำ (แพทเทิร์นเดียวกับ handle() ของ FB/IG)
        dedup_key = msg.get("id", "")
        if _already_processed(dedup_key):
            result["skipped"] += 1
            continue
        sender = ev.get("source", {}).get("userId", "")
        reply_token = ev.get("replyToken", "")

        if msg_type == "audio":
            import ai_guard
            audio_bytes = _download_line_content(msg.get("id", ""), channel_token)
            if not audio_bytes:
                result["skipped"] += 1
                continue
            try:
                user_text = ai_guard.transcribe_audio(audio_bytes, "audio/m4a").strip()
            except Exception as e:
                print(f"[meta_bot/line] transcribe_audio ล้มเหลว sender={sender}: {e}", flush=True)
                send_line_reply(channel_token, reply_token, "ฟังไม่ออกค่ะ ลองพูดใหม่อีกทีได้ไหมคะ 🤍")
                result["skipped"] += 1
                continue
            if not user_text:
                send_line_reply(channel_token, reply_token, "ฟังไม่ออกค่ะ ลองพูดใหม่อีกทีได้ไหมคะ 🤍")
                result["skipped"] += 1
                continue
        else:
            user_text = (msg.get("text") or "").strip()

        if not sender or not user_text:
            result["skipped"] += 1
            continue
        # namespace แยกจาก FB sender id กัน history ปนกันถ้า id ชนกัน (ไม่น่าเกิดแต่กันไว้)
        history_key = f"line:{sender}"
        if not _rate_ok(history_key):
            result["skipped"] += 1
            continue
        # ถามโปรโมชั่นตรงๆ (เช่น "มีโปรอะไรบ้างคะ", "ขอทราบโปรโมชั่น") — ตอบจาก template ตรงจาก config
        # เลย ไม่ผ่าน AI เช่นเดียวกับ handle() (FB/IG) การันตีคำตอบ 100% ไม่มีวันเงียบ/ตอบห้วน (21 ก.ค. 2026)
        if _use_promo_template(cfg, history_key, user_text):
            reply = _promo_reply(cfg, user_text)
            _remember_turn(history_key, user_text, reply)
            send_line_reply(channel_token, reply_token, reply)
            result["replied"] += 1
            continue
        try:
            reply, _promo_choices = generate_reply(client, cfg, history_key, user_text,
                                    notify_fn=notify_fn, line_user_id=line_user_id, slug=slug)
            # เสียงตอบกลับ — ใส่เฉพาะตอนลูกค้าทักมาเป็นเสียงเหมือนกัน (ทักพิมพ์ ตอบข้อความอย่างเดียว
            # เหมือนเดิม 100% ไม่มี regression กับลูกค้าที่พิมพ์คุยตามปกติ)
            audio_url, audio_ms = "", 0
            if msg_type == "audio":
                audio_bytes_out = ai_guard.text_to_speech(reply, encoding="M4A")
                if audio_bytes_out:
                    audio_url = _save_line_tts_audio(audio_bytes_out)
                    # ประมาณความยาวเสียงจากจำนวนตัวอักษร (คร่าวๆ พอ ไม่ต้อง decode m4a จริงจัง) —
                    # กันเคส duration ผิดจนเกินไฟล์จริงมาก LINE อาจปฏิเสธ ใส่ margin เผื่อไว้
                    audio_ms = max(2000, min(len(reply) * 90, 60000))
            send_line_reply(channel_token, reply_token, reply, audio_url=audio_url, audio_ms=audio_ms)
            result["replied"] += 1
        except Exception as e:
            # เดิม except เปล่าไม่ log อะไรเลย — เจอเคสจริง 20 ก.ค. ที่ลูกค้าโดน fallback message
            # ซ้ำๆ แต่ไม่มีทาง debug จาก Render logs ได้เลยว่า exception จริงคืออะไร (AI ล่ม/บั๊กโค้ด/อื่นๆ)
            print(f"[meta_bot/line] generate_reply error sender={sender}: {e}", flush=True)
            traceback.print_exc()
            # ใช้ retry_msg (ไม่ใช่ handoff_msg) — กรณีนี้คือ AI ดีเลย์/สะดุดชั่วคราว ไม่ใช่เคสที่ต้องส่งต่อแอดมินจริงๆ
            # ลูกค้าทักท้วง 20 ก.ค. ว่าข้อความ "ส่งต่อให้แอดมิน" ทำให้เข้าใจผิดว่าเป็นเรื่องใหญ่ ทั้งที่แค่รอสักครู่ก็ตอบได้แล้ว
            # ก่อนใช้ retry_msg เฉยๆ ลองเดาเจตนาก่อน — ถ้าถามราคา/ที่อยู่ ตอบจาก template จริงได้เลยไม่ต้องพึ่ง AI
            # (เพิ่ม 21 ก.ค. — เคส Claude+Groq ล่มพร้อมกัน กันลูกค้าเจอแค่ "รอสักครู่" ทั้งที่ตอบได้จริง)
            fb = (_offline_fallback_answer(cfg, user_text)
                  or cfg.get("advisor", {}).get("retry_msg", f"รบกวนรอสักครู่นะคะ {_ai_name(cfg)}กำลังดูให้อยู่ค่ะ 🤍"))
            send_line_reply(channel_token, reply_token, fb)
            result["skipped"] += 1
    return result


def _send_map_image(page_token: str, sender: str, cfg: dict, is_ig: bool) -> None:
    """แนบรูปการ์ดแผนที่ร้าน — แยกเป็นฟังก์ชันกลาง ใช้ทั้งตอน AI ตอบสำเร็จปกติ และตอน AI ล่มสนิท
    (offline fallback) กันลูกค้าที่ถามที่อยู่ไม่ได้รูปแผนที่แค่เพราะ AI ดันล่มพอดีตอนนั้น
    best-effort ล้วนๆ — ถ้าส่งรูปพลาด ไม่ทำให้คำตอบข้อความหลักที่ส่งไปแล้วเสียหาย"""
    map_img = cfg.get("contact", {}).get("map_image", "")
    # attachment_id เดิม (map_attachment_id) อัปโหลดแบบ FB-only (ไม่ได้ระบุ platform=instagram
    # ตอนอัป) IG resolve ไม่ได้ — ต้องมี attachment_id แยกที่อัปโหลดระบุ platform=instagram
    # โดยเฉพาะ (map_attachment_id_ig) ถึงจะใช้กับ IG ได้จริง
    # ไม่ใช้ url ส่งตรงๆ กับ IG เพราะโค้ดเดิมพิสูจน์แล้วว่าวิธีนี้พังกับ FB มาก่อน (Meta fetch url
    # แบบ async แล้วพังเงียบไม่มี error กลับมาเลย — เจอจริง 21 ก.ค. ตอนลองกับ IG ก็เงียบเหมือนกัน)
    map_attach_id = (cfg.get("contact", {}).get("map_attachment_id_ig", "") if is_ig
                      else cfg.get("contact", {}).get("map_attachment_id", ""))
    if not (map_img or map_attach_id):
        return
    try:
        img_status, img_resp = send_image_message(page_token, sender, image_url=map_img, attachment_id=map_attach_id)
        # send_image_message ไม่ raise ตอน Meta ตอบ error (แค่คืน status code) — เดิมไม่เช็คค่านี้เลย
        # ทำให้ส่งรูปพลาดแบบเงียบสนิท ไม่มีทาง debug ได้จาก Render logs (บั๊กที่เจอ 20 ก.ค.)
        if not img_status or img_status >= 400:
            print(f"[meta_bot] ส่งรูปแผนที่ล้มเหลว sender={sender} status={img_status}: {img_resp}", flush=True)
    except Exception as e:
        print(f"[meta_bot] ส่งรูปแผนที่ error: {e}", flush=True)


# ---- รวมข้อความ + ตอบนอกเธรด webhook (20 ต.ค. 2026) ----
# เคสจริง: ลูกค้าร้านทำผมพิมพ์ 2 ข้อความติดกัน บอทตอบเต็มๆ 2 รอบ ปิดท้ายชวนจองซ้ำ 2 ที
# ("มันตอบซ้อนกันซับกัน") — เดิม handle() เรียก AI ทีละ event ในเธรด webhook เลย ช้าด้วย
# (Meta รอ 200 นานจนส่ง event ซ้ำ) และไม่รู้ว่าลูกค้ายังพิมพ์ไม่จบ
# ตอนนี้: ข้อความพิมพ์เองเข้าคิวต่อ (slug, sender) รอเงียบ _DEBOUNCE_SEC วิ แล้วรวมเป็นข้อความเดียว
# ตอบครั้งเดียว · webhook ตอบ 200 ทันที · ตอบลูกค้าคนเดียวกันทีละคำตอบ (lock ต่อคน) ลำดับไม่สลับ
# ข้อจำกัด: คิวอยู่ในแรม (โปรเซสเดียวตาม Procfile) ถ้า restart ภายในไม่กี่วินาทีนั้น ข้อความในคิวหาย
_DEBOUNCE_SEC = float(os.environ.get("META_DEBOUNCE_SEC", "6") or 6)
_pending: dict = {}            # (slug, sender) -> {"texts": [...], "ctx": {...}, "timer": Timer}
_pending_lock = _threading.Lock()
_sender_locks: dict = {}       # (slug, sender) -> Lock ตอบทีละคำตอบต่อคน


def _sender_lock(key):
    with _pending_lock:
        lk = _sender_locks.get(key)
        if lk is None:
            lk = _sender_locks[key] = _threading.Lock()
        return lk


def _run_reply(key, ctx, user_text, effective_payload=""):
    try:
        with _sender_lock(key):
            _reply_one(ctx, user_text, effective_payload)
    except Exception as e:
        print(f"[meta_bot] _run_reply error key={key}: {e}", flush=True)
        traceback.print_exc()


def _queue_text(key, ctx, text):
    """เก็บข้อความเข้าคิว แล้วตั้งเวลาใหม่ทุกครั้งที่มีข้อความเพิ่ม (debounce)"""
    with _pending_lock:
        p = _pending.get(key)
        if p:
            p["timer"].cancel()
            p["texts"].append(text)
            p["ctx"] = ctx
        else:
            p = _pending[key] = {"texts": [text], "ctx": ctx}
        t = _threading.Timer(_DEBOUNCE_SEC, _flush_pending, args=(key,))
        t.daemon = True
        p["timer"] = t
        t.start()


def _pop_pending(key):
    with _pending_lock:
        p = _pending.pop(key, None)
        if p:
            p["timer"].cancel()
        return p


def _flush_pending(key):
    p = _pop_pending(key)   # ถ้า timer เก่ายิงชนกับข้อความใหม่ ตัวที่ pop ก่อนได้ทุกข้อความ ตัวหลังได้ None = ไม่ซ้ำ
    if p:
        _run_reply(key, p["ctx"], "\n".join(p["texts"]))


def _dispatch_now(key, ctx, text, payload):
    """ปุ่ม: ตอบข้อความที่ค้างคิวก่อน (ถ้ามี) แล้วค่อยตอบปุ่ม — ทั้งหมดในเธรดแยก"""
    p = _pop_pending(key)

    def _run():
        if p:
            _run_reply(key, p["ctx"], "\n".join(p["texts"]))
        _run_reply(key, ctx, text, payload)
    _threading.Thread(target=_run, daemon=True).start()


def _reply_one(ctx, user_text, effective_payload=""):
    """ตอบลูกค้า 1 ครั้ง (ย้ายมาจากลูปใน handle() เดิม) — user_text อาจเป็นหลายข้อความที่รวมแล้ว"""
    client, cfg, sender = ctx["client"], ctx["cfg"], ctx["sender"]
    page_token, slug, platform = ctx["page_token"], ctx["slug"], ctx["platform"]
    if is_paused_for_admin(slug, sender):   # แอดมินเข้ามาตอบระหว่างบอทรอ debounce
        return
    is_ig, notify_fn, line_user_id = ctx["is_ig"], ctx["notify_fn"], ctx["line_user_id"]
    # เลือกชุดปุ่มลัดให้ตรงภาษาที่ลูกค้าใช้ล่าสุด (ไทย/อังกฤษ) — ปุ่มเลือกโปร dynamic มาก่อนเสมอถ้ามี
    default_qr = QUICK_REPLIES if _is_thai(user_text) else QUICK_REPLIES_EN
    try:
        # ปุ่ม "ดูราคา/โปรโมชั่น" (IB_PRICE) หรือพิมพ์ถามโปรโมชั่นเองตรงๆ (เช่น "มีโปรอะไรบ้างคะ",
        # "ขอทราบโปรโมชั่น", "ขอทราบโปรทั้งหมด") — ตอบจาก template ตรงจาก config เลย ไม่ผ่าน AI
        # การันตีคำตอบ 100% ไม่มีวันเงียบ/ปล่อยว่าง/ตอบแค่รอสักครู่ ไม่ว่า Claude/Groq/Gemini จะปกติ/ล่ม/
        # ตอบห้วนแค่ไหนก็ตาม (21 ก.ค. 2026 ตามคำขอ sIRImeta หลังเจอเคส AI ตอบห้วนไม่ครบ) และไม่เสีย
        # token แม้แต่บาทเดียว (คำถามราคาที่พิมพ์เองแบบเจาะจง เช่น "ทำสีราคาเท่าไหร่" ไม่มีคำว่า "โปร"
        # เลย ไม่โดนจับ ยังให้ AI ตอบตามเดิม เพราะต้องใช้ความเข้าใจบริบท)
        if _is_thai(user_text) and _use_promo_template(cfg, sender, user_text, effective_payload):
            reply = _promo_reply(cfg, user_text)
            _remember_turn(sender, user_text, reply)
            _send_with_quick_replies(page_token, sender, reply, quick_replies=default_qr)
            inbox_log(slug, sender, "bot", reply, platform)
            return
        reply, promo_choices = generate_reply(client, cfg, sender, user_text,
                               notify_fn=notify_fn, line_user_id=line_user_id, slug=slug)
        qr = _build_promo_quick_replies(promo_choices) if promo_choices else default_qr
        _send_with_quick_replies(page_token, sender, reply, quick_replies=qr,
                                  fallback_names=promo_choices)
        inbox_log(slug, sender, "bot", reply, platform)
        # ลูกค้าถามที่อยู่/แผนที่ (กดปุ่ม IB_LOCATION หรือพิมพ์เอง) → แนบรูปการ์ดแผนที่ตามหลังข้อความ
        if effective_payload == "IB_LOCATION" or _is_location_query(user_text):
            _send_map_image(page_token, sender, cfg, is_ig)
    except Exception as e:
        # AI ตาย ai_guard เด้ง LINE ให้แล้ว (ถ้าเป็นสาเหตุ) — ส่งข้อความ fallback ให้ลูกค้าไม่เงียบ
        # เดิม except เปล่าไม่ log อะไรเลย — เจอเคสจริง 20 ก.ค. ลูกค้าโดน fallback ซ้ำๆ ตอนกดปุ่ม
        # "ที่อยู่/เวลาเปิด" แต่ไม่มีทาง debug จาก Render logs ได้เลยว่า exception จริงคืออะไร
        print(f"[meta_bot] generate_reply error sender={sender} payload={effective_payload}: {e}", flush=True)
        traceback.print_exc()
        # ใช้ retry_msg (ไม่ใช่ handoff_msg) — กรณีนี้คือ AI ดีเลย์/สะดุดชั่วคราว ไม่ใช่เคสที่ต้องส่งต่อแอดมินจริงๆ
        # ลูกค้าทักท้วง 20 ก.ค. ว่าข้อความ "ส่งต่อให้แอดมิน" ทำให้เข้าใจผิดว่าเป็นเรื่องใหญ่ ทั้งที่แค่รอสักครู่ก็ตอบได้แล้ว
        # ก่อนใช้ retry_msg เฉยๆ ลองเดาเจตนาก่อน — ถ้าถามราคา/ที่อยู่ ตอบจาก template จริงได้เลยไม่ต้องพึ่ง AI
        # (เพิ่ม 21 ก.ค. — เคส Claude+Groq ล่มพร้อมกัน กันลูกค้าเจอแค่ "รอสักครู่" ทั้งที่ตอบได้จริง)
        fb = (_offline_fallback_answer(cfg, user_text)
              or cfg.get("advisor", {}).get("retry_msg", f"รบกวนรอสักครู่นะคะ {_ai_name(cfg)}กำลังดูให้อยู่ค่ะ 🤍"))
        _send_with_quick_replies(page_token, sender, fb, quick_replies=default_qr)
        inbox_log(slug, sender, "bot", fb, platform)
        # AI ล่มสนิทแต่ลูกค้าถามที่อยู่ → แนบรูปการ์ดแผนที่ให้เหมือนตอน AI ตอบได้ปกติ (เพิ่ม 21 ก.ค. ตามคำขอ
        # sIRImeta) กันลูกค้าที่ถามที่อยู่พลาดรูปแผนที่สวยๆ ไปแค่เพราะ AI ดันล่มพอดีตอนนั้น
        if effective_payload == "IB_LOCATION" or _is_location_query(user_text):
            _send_map_image(page_token, sender, cfg, is_ig)


def handle(data: dict, client, page_token: str, slug: str = "lullabell",
           notify_fn=None, line_user_id: str = "", default_page_id: str = "") -> dict:
    """
    รับ payload จาก Meta webhook → ตอบทุก message event
    รองรับทั้ง object 'page' (Messenger) และ 'instagram'

    default_page_id (22 ก.ค. 2026) = Page ID ของเพจหลักที่ผูกกับ page_token ใน env (ร้านทำผม)
    ใช้บอก check_page_allowed() ว่าเลขนี้คือของเราเอง ไม่ใช่เพจแปลกหน้า — ไม่ส่งมาก็ยังทำงานได้
    (จะถือว่าเพจหลักเป็น "แปลกหน้า" แล้วเด้งเตือน 1 ครั้ง/6 ชม. ในโหมดเฝ้าดู แต่ยังตอบปกติ)
    """
    result = {"replied": 0, "skipped": 0}
    # object เป็น "instagram" เมื่อข้อความมาจาก IG DM, "page" เมื่อมาจาก FB Messenger — Meta ส่งมาให้ในตัวเว็บฮุคอยู่แล้ว
    # ใช้แยกว่าจะส่งรูปแนบด้วย attachment_id (FB-only) หรือ url ตรงๆ (ใช้ได้ทั้งคู่ แต่ IG resolve attachment_id
    # แบบที่อัปโหลดไม่ระบุ platform=instagram ไม่ได้ — เจอจริง 21 ก.ค. รูปขึ้น FB แต่ไม่ขึ้น IG)
    is_ig = data.get("object") == "instagram"

    # 22 ก.ค. 2026 — เก็บค่าเริ่มต้นจาก env ไว้ก่อนเข้าลูป แล้วใช้ตัวนี้เป็น fallback ทุกรอบ
    # บั๊กเดิม: เขียน `page_token, slug = resolve_page(..., page_token, slug)` ทับตัวแปรลูปตรงๆ
    # ทำให้ถ้า entry แรกเป็นร้าน A (เจอใน shop_pages) พอ entry ถัดไปหาไม่เจอ มันจะ fallback ไปใช้
    # token/config ของ "ร้าน A" แทนค่าเริ่มต้น = ข้อมูลข้ามร้านกันจริงๆ ใน POST เดียวที่ Meta batch มา
    base_token, base_slug = page_token, slug
    base_page_id = default_page_id

    for entry in data.get("entry", []):
        # Multi-tenant (21 ก.ค. 2026): entry['id'] คือ Page ID/IG-scoped ID ของร้านที่ event นี้มาจาก
        entry_page_id = entry.get("id", "")

        # ล็อก token (22 ก.ค. 2026): เพจแปลกหน้าห้ามได้คำตอบ/ห้ามใช้ token ของร้านหลัก
        # โหมดเฝ้าดู (ยังไม่ตั้ง META_ALLOWED_PAGE_IDS) จะคืน True เสมอ = ไม่มี regression
        if not check_page_allowed(entry_page_id, base_page_id, notify_fn, line_user_id):
            result["skipped"] = result.get("skipped", 0) + 1
            continue

        # resolve_page() หาว่าตรงร้านไหนใน shop_pages (Supabase) ก่อน ไม่เจอ = ใช้ค่าเริ่มต้นจาก env
        # (พฤติกรรม Lullabell วันนี้เป๊ะ ไม่ regression) — resolve ต่อ-entry เผื่อ Meta batch หลาย Page
        # มาใน POST เดียวกัน (เคสหายาก แต่ทำถูกไปเลยตั้งแต่แรกดีกว่า)
        page_token, slug = resolve_page(entry_page_id, base_token, base_slug)
        try:
            cfg = load_cfg(slug)
        except Exception as e:
            print(f"[meta_bot] config error slug={slug}: {e}", flush=True)
            continue
        events = entry.get("messaging", []) or entry.get("standby", [])
        platform = "instagram" if is_ig else "messenger"
        # สวิตช์เปิด/ปิดบอทของร้าน (28 ก.ค. 2026) — ปิดอยู่ = เงียบสนิททั้ง entry นี้ ให้แอดมินตอบเอง
        # ผ่าน Business Suite/แอปเดิม ไม่ต้องรอปลดล็อกจากเรา ตั้งจากหน้า shop-admin ของร้านเอง
        if not cfg.get("bot_enabled", True):
            for ev in events:   # บอทปิดแต่ยังจดลง Inbox ให้แอดมินเห็นและตอบจากหน้า Inbox ได้ (25 ก.ย. 2026)
                _m = ev.get("message", {}) or {}
                _dk = _m.get("mid", "")
                if _m.get("text") and not _m.get("is_echo") and not _already_processed(_dk):
                    inbox_log(slug, ev.get("sender", {}).get("id", ""), "in", _m["text"].strip(), platform)
            result["skipped"] = result.get("skipped", 0) + len(events)
            continue
        for ev in events:
            sender = ev.get("sender", {}).get("id", "")
            msg = ev.get("message", {})
            postback = ev.get("postback", {})
            # echo ที่ไม่ใช่ของบอท = แอดมินพิมพ์ตอบเอง → หยุดบอทกับลูกค้าคนนี้ (ดู pause_for_admin)
            if msg.get("is_echo"):
                customer = ev.get("recipient", {}).get("id", "")
                if customer and msg.get("metadata") != BOT_METADATA \
                        and not _already_processed("echo:" + msg.get("mid", "")):
                    pause_for_admin(slug, customer, _pause_hours(cfg))
                    if msg.get("text"):
                        inbox_log(slug, customer, "agent", msg["text"].strip(), platform)
                result["skipped"] += 1
                continue
            if sender and is_paused_for_admin(slug, sender):
                if msg.get("text") and not _already_processed(msg.get("mid", "")):
                    inbox_log(slug, sender, "in", msg["text"].strip(), platform)
                result["skipped"] += 1
                continue
            # postback มาจากปุ่ม Ice Breaker ตอนเปิดแชทครั้งแรก (ไม่มี msg.text แนบมาด้วย ต้อง map เอง)
            # ส่วนปุ่ม Quick Reply (Ice Breaker หรือปุ่มเลือกโปรแบบ dynamic) Meta จะแนบ msg.text
            # เป็นชื่อปุ่มที่กดมาให้อยู่แล้วเสมอ ไม่ต้อง map — ใช้ msg.text ตรงๆ ได้เลย
            pb_payload = postback.get("payload", "")
            qr_payload = msg.get("quick_reply", {}).get("payload", "")
            effective_payload = pb_payload or qr_payload

            # กัน Meta ส่ง webhook event เดิมซ้ำ (at-least-once delivery) — ข้อความจริง/quick reply
            # มี msg.mid ประจำตัวอยู่แล้วใช้ตรงๆ ได้เลย ส่วน postback ล้วนๆ (ปุ่ม Ice Breaker) ไม่มี mid
            # ต้องประกอบ key เองจาก sender+payload+timestamp (Meta ส่ง timestamp เดิมเป๊ะตอน retry
            # event เดียวกัน แต่ลูกค้ากดปุ่มเดิมซ้ำจริงๆ จะมี timestamp ใหม่ ไม่ชนกัน)
            dedup_key = msg.get("mid") or (
                f"pb:{sender}:{pb_payload}:{ev.get('timestamp', '')}" if pb_payload else ""
            )
            if _already_processed(dedup_key):
                result["skipped"] += 1
                continue

            if pb_payload and sender:
                user_text = _ICE_BREAKER_TEXT.get(pb_payload, "")
                if not user_text:
                    result["skipped"] += 1
                    continue
            else:
                # ข้าม echo (ข้อความที่เราส่งเอง) / ไม่มี text / ไม่มี sender
                if not sender or msg.get("is_echo") or "text" not in msg:
                    result["skipped"] += 1
                    continue
                user_text = (msg.get("text") or "").strip()
                if not user_text:
                    result["skipped"] += 1
                    continue
            inbox_log(slug, sender, "in", user_text, platform)
            if not _rate_ok(sender):
                result["skipped"] += 1
                continue
            # 20 ต.ค. 2026: ไม่ตอบในเธรด webhook แล้ว — ส่งเข้าคิวต่อลูกค้า (ดู _queue_text/_dispatch_now)
            # ข้อความพิมพ์เองจะรอ _DEBOUNCE_SEC เผื่อลูกค้าพิมพ์ต่อ แล้วรวมตอบครั้งเดียว
            # ปุ่ม (postback/quick reply) ตอบทันที แต่ล้างข้อความที่ค้างคิวก่อน ให้ลำดับไม่สลับ
            ctx = {"client": client, "cfg": cfg, "sender": sender, "page_token": page_token,
                   "slug": slug, "platform": platform, "is_ig": is_ig,
                   "notify_fn": notify_fn, "line_user_id": line_user_id}
            key = (slug, sender)
            if effective_payload:
                _dispatch_now(key, ctx, user_text, effective_payload)
            else:
                _queue_text(key, ctx, user_text)
            result["queued"] = result.get("queued", 0) + 1
    return result


def _chunk_text(text: str, limit: int = 950) -> list:
    """แบ่งข้อความยาวเป็นหลายก้อน ก้อนละไม่เกิน limit ตัวอักษร — Meta (FB/IG) จำกัดข้อความเดียวไว้แค่
    1,000 ตัวอักษรเป๊ะๆ (error #100/25 ถ้าเกิน) เผื่อ margin ไว้ที่ 950 กันขอบเคส เจอจริง 21 ก.ค. 2026:
    ข้อความโปรโมชั่นจริงของ Lullabell ยาว 1,599 ตัวอักษร โค้ดเดิมมี safety slice text[:1900] (คิดผิดว่า
    limit คือ ~2000) เลยไม่ตัดอะไรเลย ส่งเต็มยาวเกิน 1,000 → Meta reject ทั้งรอบมีปุ่มและรอบ retry ไม่มีปุ่ม
    (เพราะตัวข้อความเองก็ยาวเกินอยู่แล้ว ไม่เกี่ยวกับปุ่มเลย) ลูกค้าเลยไม่ได้อะไรเลยแม้แต่ตัวเดียว
    ห้ามตัดทิ้งเนื้อหา (ลูกค้าต้องได้ข้อมูลโปรครบทุกตัว) เลยต้อง "แบ่งส่งหลายข้อความ" แทน "ตัดทิ้ง"
    เลือกจุดตัดที่ปลอดภัยที่สุดก่อนเสมอ: 1) บรรทัดว่างคั่น (\\n\\n) ระหว่างแต่ละรายการโปร/หมวดหมู่
    2) ขึ้นบรรทัดใหม่เดี่ยว (\\n) ถ้าก้อนนั้นไม่มีบรรทัดว่างเลย 3) ตัดเป๊ะตรง limit เป็นทางเลือกสุดท้ายจริงๆ"""
    text = (text or "").strip()
    if len(text) <= limit:
        return [text] if text else []
    chunks = []
    remaining = text
    while len(remaining) > limit:
        window = remaining[:limit]
        cut = window.rfind("\n\n")
        if cut == -1:
            cut = window.rfind("\n")
        if cut < limit * 0.3:  # จุดตัดอยู่ต้นๆ เกินไป (หรือหาไม่เจอเลย) จะได้ก้อนสั้นจิ๋วเกินไป ใช้ hard cut แทน
            cut = limit
        chunk = remaining[:cut].strip()
        if chunk:
            chunks.append(chunk)
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


def _send_with_quick_replies(page_token: str, sender: str, text: str, quick_replies: list = None,
                              fallback_names: list = None) -> None:
    """ส่งข้อความพร้อม Quick Replies — แบ่งเป็นหลายก้อนอัตโนมัติถ้ายาวเกิน 950 ตัวอักษร (กันชนลิมิต 1,000
    ตัวอักษรของ Meta) ปุ่ม quick_replies แนบเฉพาะก้อนสุดท้ายเท่านั้น ก้อนก่อนหน้าส่งเปล่าๆ ไม่มีปุ่ม
    ถ้า Meta ปฏิเสธก้อนไหน (เช่น ก้อนสุดท้าย+ปุ่ม ยังรวมกันเกิน 1,000) log ไว้ดูใน Render logs แล้วลองส่ง
    ก้อนนั้นใหม่แบบไม่มีปุ่ม (ตัวข้อความเดี่ยวๆ การันตีอยู่ใต้ limit อยู่แล้วเพราะ chunk ไว้ที่ 950)
    กันลูกค้าไม่ได้รับข้อความเลยเพราะปุ่มพัง — และเช็ค/log ผลของรอบ retry ด้วย (เดิมไม่เช็คเลย ทำให้ถ้า
    retry ล้มเหลวซ้ำ ลูกค้าจะเงียบสนิทโดยไม่มี log อะไรให้ debug ได้เลย — เจอเคสจริง 21 ก.ค. 2026)
    quick_replies: ถ้าไม่ใส่ (None) จะใช้ปุ่ม Ice Breaker เริ่มต้น (QUICK_REPLIES) — ใส่มาเองได้เมื่อ AI แนะนำโปรหลายอย่าง

    fallback_names: รายชื่อโปร (ถ้ามี) ที่ปุ่ม quick_replies กำลังจะแสดง — เจอเคสจริง 21 ก.ค. 2026 (IG):
    ปุ่มเลือกโปรหลายอันรวมกับข้อความภาษาไทย (นับไบต์ UTF-8 มากกว่าอังกฤษ) ดันเกินลิมิต 1,000 ตัวอักษรของ Meta
    ตอนแนบ quick_replies พอปุ่มถูกปฏิเสธ ตอน retry จะแปะรายชื่อเป็น bullet list ต่อท้ายก้อนสุดท้ายแทน
    ให้ลูกค้าพิมพ์ชื่อกลับมาเลือกได้เองแทนกดปุ่ม — การันตีลูกค้าไม่มีวันได้ข้อความเปล่าๆ ไม่มีข้อมูลอะไรให้ทำต่อ"""
    qr = quick_replies or QUICK_REPLIES
    chunks = _chunk_text(text, limit=950)
    if not chunks:
        return
    last_idx = len(chunks) - 1
    for i, chunk in enumerate(chunks):
        is_last = i == last_idx
        chunk_qr = qr if is_last else None
        status, resp_text = send_message(page_token, sender, chunk, quick_replies=chunk_qr)
        if not status or status >= 400:
            print(f"[meta_bot] send_message chunk {i + 1}/{len(chunks)} (quick_replies={bool(chunk_qr)}) "
                  f"failed ({status}): {resp_text} — retry without buttons", flush=True)
            retry_chunk = chunk
            if is_last and fallback_names:
                bullets = "\n".join(f"• {n}" for n in fallback_names)
                retry_chunk = f"{chunk}\n\n{bullets}\n\n(พิมพ์ชื่อโปรที่สนใจกลับมาได้เลยค่ะ)"
            r_status, r_resp = send_message(page_token, sender, retry_chunk)
            if not r_status or r_status >= 400:
                print(f"[meta_bot] retry-without-buttons ALSO failed chunk {i + 1}/{len(chunks)} "
                      f"({r_status}): {r_resp}", flush=True)

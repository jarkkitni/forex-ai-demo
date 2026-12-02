"""
learn.py — หมวด "เรียน AI" (/learn) ของ thailinebot.com (เพิ่ม 2 ธ.ค. 2026)

บทเรียนภาษาไทยให้ครูใช้เป็นสื่อการสอน ม.4–6 / มหาวิทยาลัย: ใช้แชทบอท AI อย่างรู้เท่าทัน
หน้าตาใช้ CSS/เฟรมเดียวกับ blog.py (blog._page)

โครงไฟล์:
  learn/lessons.json               รายการบทเรียน เรียงตาม "n"
  learn/lessons/<slug>.html        เนื้อหาสำหรับนักเรียน (body only)
  learn/lessons/<slug>.plan.html   แผนการสอนสำหรับครู (แสดงท้ายหน้าบทเรียน)
  learn/lessons/<slug>.sheet.html  ใบงานพร้อมพิมพ์ (/learn/<slug>/worksheet — noindex)

นโยบาย (จากการค้นคว้า 2 ธ.ค. 2026):
  - กลุ่มเป้าหมาย ม.4–6 (อายุ 15+), มหาวิทยาลัย และครู — ไม่ทำเนื้อหาสำหรับเด็กต่ำกว่า 13 ปี
  - หน้า /learn ทั้งหมด "ไม่แทรกสคริปต์ AdSense" (ads=False) จนกว่าจะตั้งค่า tag อายุผู้ชมให้ถูกต้อง
    เปิดได้ด้วย env LEARN_ADS=1 — ใบงานไม่มีโฆษณาเสมอ
  - ไม่มีฟอร์ม/ล็อกอิน/ช่องคอมเมนต์ ไม่เก็บข้อมูลนักเรียน
  - ไม่ใช้โลโก้ของบริษัท AI ใดๆ และมีข้อความปฏิเสธความเกี่ยวข้องทุกหน้า
"""
from __future__ import annotations

import html as _html
import json
import os

from flask import abort

import blog

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "learn")
LEVELS = {"m46": "ม.4–6", "uni": "มหาวิทยาลัย", "teacher": "ครู"}

DISCLAIMER = ("ChatGPT เป็นเครื่องหมายการค้าของ OpenAI · Gemini เป็นเครื่องหมายการค้าของ Google LLC · "
              "Claude เป็นเครื่องหมายการค้าของ Anthropic · Copilot เป็นเครื่องหมายการค้าของ Microsoft — "
              "เว็บนี้เป็นสื่อการเรียนรู้อิสระ ไม่ได้เป็นส่วนหนึ่งหรือได้รับการรับรองจากบริษัทดังกล่าว")

CSS = """
.lv{display:inline-block;font:500 12.5px var(--f-mono);color:var(--ac);background:var(--chip);border-radius:999px;padding:2px 10px;margin-right:5px}
.lesson-card .n{font:700 13px var(--f-mono);color:var(--muted)}
.facts{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px;margin:0 0 34px}
.facts div{background:var(--card);border:1px solid var(--line);border-radius:13px;padding:13px;font-size:14px;color:var(--soft)}
.facts b{display:block;font:12px var(--f-mono);color:var(--muted);font-weight:500}
.teacher{margin-top:55px;background:var(--card);border:1px solid var(--line);border-radius:13px;padding:21px}
.teacher>summary{cursor:pointer;font-family:var(--f-display);font-size:20px;font-weight:700;color:var(--fg)}
.teacher .prose{margin-top:21px;font-size:16px}
.pager{display:flex;justify-content:space-between;gap:13px;margin-top:34px;flex-wrap:wrap}
.pager a{flex:1 1 240px;border:1px solid var(--line);border-radius:13px;padding:13px 21px;text-decoration:none;color:var(--fg);background:var(--card)}
.pager a span{display:block;font:12px var(--f-mono);color:var(--muted)}
.disc{margin-top:34px;font-size:12.5px;color:var(--muted);line-height:1.7}
.chat{border:1px solid var(--line);border-radius:13px;overflow:hidden;font-size:15.5px}
.chat .q{background:var(--chip);padding:13px 21px;color:var(--fg)}
.chat .a{background:var(--card);padding:13px 21px;color:var(--soft)}
.chat .q::before{content:"พิมพ์: ";font:600 12.5px var(--f-mono);color:var(--ac)}
.chat .a::before{content:"AI ตอบ (ตัวอย่าง): ";font:600 12.5px var(--f-mono);color:var(--muted)}
.btn.ghost{background:transparent;border:1px solid var(--fg);color:var(--fg)}
"""

SHEET_CSS = """
body{font-family:'IBM Plex Sans Thai Looped','Noto Sans Thai',system-ui,sans-serif;color:#111;background:#fff;line-height:1.7;font-size:15px}
.sheet{max-width:760px;margin:0 auto;padding:24px}
.sheet h1{font-size:22px;margin-bottom:4px}.sheet h2{font-size:17px;margin:20px 0 6px}
.hdr{display:grid;grid-template-columns:2fr 1fr 1fr;gap:8px;border:1px solid #999;padding:8px 12px;margin:12px 0 16px;font-size:14px}
.line{border-bottom:1px dotted #777;height:30px}
.box{border:1px solid #999;border-radius:6px;min-height:90px;margin:6px 0 12px}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{border:1px solid #999;padding:6px 8px;text-align:left;vertical-align:top}
td.blank{height:42px}
.noprint{margin:12px 0}.noprint button{font:inherit;padding:8px 18px;border-radius:999px;border:1px solid #111;background:#F0A00F;cursor:pointer}
.small{font-size:12px;color:#555}
@media print{.noprint{display:none}.sheet{padding:0}}
"""


# ---------------------------------------------------------------- data
def load_lessons() -> list[dict]:
    try:
        with open(os.path.join(_DIR, "lessons.json"), encoding="utf-8") as f:
            items = json.load(f)
    except (OSError, ValueError) as e:
        print(f"[learn] อ่าน lessons.json ไม่ได้: {e}", flush=True)
        return []
    return sorted([x for x in items if not x.get("draft")], key=lambda x: x.get("n", 0))


def _part(slug: str, kind: str = "") -> str | None:
    if not slug.replace("-", "").isalnum():
        return None
    path = os.path.join(_DIR, "lessons", f"{slug}{kind}.html")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def sitemap_urls() -> list[tuple[str, str]]:
    ls = load_lessons()
    if not ls:
        return []
    newest = max(x.get("updated", x["date"]) for x in ls)
    return [("/learn", newest)] + [(f"/learn/{x['slug']}", x.get("updated", x["date"])) for x in ls]


def _ads_on() -> bool:
    return os.environ.get("LEARN_ADS", "") == "1"


def _levels(x: dict) -> str:
    return "".join(f'<span class="lv">{LEVELS.get(k, k)}</span>' for k in x.get("levels", []))


# ---------------------------------------------------------------- pages
def hub_page() -> str:
    ls = load_lessons()
    cards = "".join(
        f'<a class="post lesson-card" href="/learn/{x["slug"]}"><span class="n">บทที่ {x["n"]}</span>'
        f'<h3>{_html.escape(x["title"])}</h3><p>{_html.escape(x["desc"])}</p>'
        f'<span class="meta">{_levels(x)} {x.get("periods", 1)} คาบ (50 นาที)</span></a>' for x in ls)
    body = f"""<main class="wrap">
<section class="hero"><h1>เรียนใช้ AI <em>อย่างรู้เท่าทัน</em></h1>
<p>บทเรียนภาษาไทยฟรี สำหรับนักเรียน ม.4–6 นักศึกษา และครูที่อยากใช้เป็นสื่อการสอน
สอนใช้แชทบอท AI อย่าง ChatGPT, Gemini, Claude และ Copilot ให้ได้ประโยชน์ ตรวจคำตอบเป็น ปลอดภัย และซื่อสัตย์
แต่ละบทใช้สอนได้ใน 1 คาบ 50 นาที มีแผนการสอนสำหรับครูและใบงานพร้อมพิมพ์</p></section>
<div class="prose" style="margin-top:34px">
<div class="note"><strong>สำหรับครู:</strong> ส่งลิงก์หน้านี้ให้นักเรียนได้เลย ไม่ต้องสมัครสมาชิก ไม่มีการเก็บข้อมูลนักเรียน
แผนการสอนอยู่ท้ายแต่ละบท (กด "แผนการสอนสำหรับครู") และมีปุ่มเปิดใบงานเพื่อพิมพ์
ตัวชี้วัดที่อ้างอิงเป็นของสาระวิทยาการคำนวณ (ว 4.2) — โปรดตรวจถ้อยคำกับหลักสูตรสถานศึกษาของท่านอีกครั้ง</div>
<div class="note warn"><strong>เรื่องอายุ:</strong> แต่ละบริการกำหนดอายุผู้ใช้ไม่เท่ากัน
ChatGPT, Gemini และ Copilot เริ่มที่ 13 ปี (ChatGPT กำหนดให้ผู้ใช้อายุต่ำกว่า 18 ปีได้รับความยินยอมจากผู้ปกครอง)
ส่วน Claude ใช้ได้เฉพาะอายุ 18 ปีขึ้นไป รายละเอียดอยู่ใน <a href="/learn/meet-ai-chatbots">บทที่ 1</a></div>
</div>
<h2 class="sec">บทเรียนทั้งหมด</h2>
<div class="grid">{cards}</div>
<p class="disc">{DISCLAIMER}</p>
</main>"""
    base = blog._ctx["base_url"]
    ld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": "เรียนใช้ AI อย่างรู้เท่าทัน",
          "inLanguage": "th", "url": f"{base}/learn",
          "hasPart": [{"@type": "LearningResource", "name": x["title"], "url": f"{base}/learn/{x['slug']}"} for x in ls]}
    return blog._page(title=f"เรียนใช้ AI อย่างรู้เท่าทัน — บทเรียนฟรีสำหรับนักเรียนและครู | {blog.SITE_NAME}",
                      desc="บทเรียนภาษาไทยฟรี สอนใช้ ChatGPT, Gemini, Claude, Copilot อย่างปลอดภัยและซื่อสัตย์ "
                           "สำหรับ ม.4–6 มหาวิทยาลัย และครู พร้อมแผนการสอน 50 นาทีและใบงานพร้อมพิมพ์",
                      path="/learn", body=body, active="learn", ads=_ads_on(),
                      extra_head=f'<style>{CSS}</style><script type="application/ld+json">'
                                 f'{json.dumps(ld, ensure_ascii=False)}</script>\n')


def lesson_page(slug: str) -> str:
    ls = load_lessons()
    i = next((k for k, x in enumerate(ls) if x["slug"] == slug), None)
    if i is None:
        abort(404)
    x = ls[i]
    body_html, plan = _part(slug), _part(slug, ".plan")
    if body_html is None:
        abort(404)
    base = blog._ctx["base_url"]
    prev_a = (f'<a href="/learn/{ls[i-1]["slug"]}"><span>← บทที่ {ls[i-1]["n"]}</span>{_html.escape(ls[i-1]["title"])}</a>'
              if i > 0 else '<a href="/learn"><span>←</span>บทเรียนทั้งหมด</a>')
    next_a = (f'<a href="/learn/{ls[i+1]["slug"]}" style="text-align:right"><span>บทที่ {ls[i+1]["n"]} →</span>'
              f'{_html.escape(ls[i+1]["title"])}</a>' if i + 1 < len(ls) else
              '<a href="/learn" style="text-align:right"><span>→</span>บทเรียนทั้งหมด</a>')
    upd = x.get("updated")
    by = f'เรียบเรียงโดย {blog.AUTHOR} · {blog._thai_date(x["date"])}'
    if upd and upd != x["date"]:
        by += f' · อัปเดต {blog._thai_date(upd)}'
    plan_html = (f'<details class="teacher" id="teacher"><summary>📋 แผนการสอนสำหรับครู ({x.get("periods",1)} คาบ)</summary>'
                 f'<div class="prose">{blog._wrap_tables(plan)}</div></details>') if plan else ""
    sheet_btn = (f'<p style="margin-top:21px"><a class="btn" href="/learn/{slug}/worksheet" target="_blank" rel="noopener">'
                 f'🖨️ เปิดใบงานเพื่อพิมพ์</a> <a class="btn ghost" href="#teacher">ดูแผนการสอน</a></p>'
                 if _part(slug, ".sheet") else "")
    ld = [{"@context": "https://schema.org", "@type": "Article", "headline": x["title"], "description": x["desc"],
           "inLanguage": "th", "datePublished": x["date"], "dateModified": upd or x["date"],
           "author": {"@type": "Person", "name": blog.AUTHOR, "url": f"{base}/about"},
           "publisher": {"@type": "Organization", "name": "บอทคิท (BOTKIT)", "url": base + "/"},
           "mainEntityOfPage": f"{base}/learn/{slug}", "isAccessibleForFree": True,
           "educationalLevel": ", ".join(LEVELS.get(k, k) for k in x.get("levels", []))},
          {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
              {"@type": "ListItem", "position": 1, "name": "เรียน AI", "item": f"{base}/learn"},
              {"@type": "ListItem", "position": 2, "name": x["title"], "item": f"{base}/learn/{slug}"}]}]
    extra = f"<style>{CSS}</style>" + "".join(
        f'<script type="application/ld+json">{json.dumps(o, ensure_ascii=False)}</script>\n' for o in ld)
    objectives = "".join(f"<li>{_html.escape(o)}</li>" for o in x.get("objectives", []))
    body = f"""<main class="wrap narrow">
<div class="crumb"><a href="/learn">เรียน AI</a> › <a href="/learn/{slug}">บทที่ {x['n']}</a></div>
<article><h1>{_html.escape(x['title'])}</h1>
<div class="byline">{by} · {_levels(x)} · {x.get('periods',1)} คาบ (50 นาที)</div>
<div class="prose"><div class="note"><strong>เรียนจบบทนี้แล้วคุณจะ</strong><ul>{objectives}</ul></div></div>
{sheet_btn}
<div class="prose" style="margin-top:34px">{blog._wrap_tables(body_html)}</div></article>
{plan_html}
<nav class="pager" aria-label="บทเรียนก่อนหน้าและถัดไป">{prev_a}{next_a}</nav>
<div class="about-box"><span class="av" aria-hidden="true">{blog.AUTHOR[:1]}</span><div><b>{blog.AUTHOR} · นักพัฒนาแชทบอทและระบบ AI</b>
ทำระบบ AI ให้ร้านค้าจริงที่เชียงใหม่ บทเรียนนี้เรียบเรียงจากประสบการณ์ใช้งานจริง โดยใช้ AI ช่วยร่างและตรวจทานข้อเท็จจริงกับแหล่งที่มาก่อนเผยแพร่
<a href="/about">อ่านเพิ่มเกี่ยวกับผู้เขียน →</a></div></div>
<p class="disc">{DISCLAIMER}</p>
</main>"""
    return blog._page(title=f"บทที่ {x['n']}: {x['title']} | เรียน AI — {blog.SITE_NAME}", desc=x["desc"],
                      path=f"/learn/{slug}", body=body, active="learn", og_type="article",
                      extra_head=extra, ads=_ads_on())


def worksheet_page(slug: str) -> str:
    x = next((l for l in load_lessons() if l["slug"] == slug), None)
    sheet = _part(slug, ".sheet") if x else None
    if not x or sheet is None:
        abort(404)
    base = blog._ctx["base_url"]
    return f"""<!DOCTYPE html><html lang="th"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ใบงาน บทที่ {x['n']}: {_html.escape(x['title'])}</title>
<meta name="robots" content="noindex, follow"><link rel="canonical" href="{base}/learn/{slug}">
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Thai+Looped:wght@400;600&display=swap" rel="stylesheet">
<style>{SHEET_CSS}</style></head><body><div class="sheet">
<div class="noprint"><button onclick="window.print()">🖨️ พิมพ์ใบงาน</button> <a href="/learn/{slug}">← กลับไปบทเรียน</a></div>
<h1>ใบงาน บทที่ {x['n']}: {_html.escape(x['title'])}</h1>
<div class="hdr"><div>ชื่อ-สกุล ..............................................</div><div>ชั้น ..........</div><div>เลขที่ ......</div></div>
{sheet}
<p class="small">ที่มา: thailinebot.com/learn/{slug} — ใช้และทำสำเนาเพื่อการเรียนการสอนได้ฟรี</p>
</div></body></html>"""


def init(app, *, track=None) -> None:
    hdr = {"Content-Type": "text/html; charset=utf-8"}

    def _t():
        try:
            if track:
                track()
        except Exception as e:
            print(f"[learn] track fail: {e}", flush=True)

    @app.route("/learn")
    @app.route("/learn/")
    def learn_hub():
        _t()
        return hub_page(), 200, hdr

    @app.route("/learn/<slug>")
    def learn_lesson(slug):
        _t()
        return lesson_page(slug), 200, hdr

    @app.route("/learn/<slug>/worksheet")
    def learn_sheet(slug):
        return worksheet_page(slug), 200, {**hdr, "X-Robots-Tag": "noindex, follow"}

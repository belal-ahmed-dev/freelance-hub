#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
collect.py — يجمع المشاريع الجديدة من مستقل وخمسات، ويجهّز لكل مشروع
خطة تنفيذ وأسئلة ومسودة عرض تلقائيًا، ويكتبها في jobs.json.

بيشتغل من غير أي مكتبات خارجية (Python 3.8+ فقط) عشان يشتغل مجانًا
على GitHub Actions.

الاستخدام:
    python3 collect.py            # يحدّث jobs.json
    python3 collect.py --dry-run  # يعرض النتيجة من غير ما يكتب
    python3 collect.py --limit 3  # عدد المشاريع الجديدة اللي يجهّزها في المرة
"""

import json, os, re, sys, time, datetime, urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "jobs.json")

# السريع الأول: لو مستقل أو كاف بيعطلوا، الباقي يكون خلص
SOURCES = [
    ("freelancer", "https://www.freelancer.com/jobs/python/"),
    ("freelancer", "https://www.freelancer.com/jobs/graphic-design/"),
    ("freelancer", "https://www.freelancer.com/jobs/website-design/"),
    ("pph", "https://www.peopleperhour.com/freelance-jobs/technology-programming"),
    ("pph", "https://www.peopleperhour.com/freelance-jobs/design"),
    ("mostaql", "https://mostaql.com/projects/development"),
    ("mostaql", "https://mostaql.com/projects/design"),
    ("mostaql", "https://mostaql.com/projects/ai-machine-learning"),
    ("kafiil", "https://kafiil.com/projects"),
    ("kafiil", "https://kafiil.com/projects?page=2"),
    ("kafiil", "https://kafiil.com/projects?page=3"),
    ("khamsat", "https://khamsat.com/requests"),
]

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/122.0 Safari/537.36")

DESIGN_WORDS = ["تصميم", "شعار", "لوجو", "بوست", "انستقرام", "إنستقرام", "مونتاج", "فيديو",
                "موشن", "صور", "بروفايل", "عرض تقديمي", "canva", "فوتوشوب", "ثيم", "غلاف"]
PROG_WORDS = ["موقع", "متجر", "تطبيق", "برمجة", "برنامج", "بوت", "api", "ووردبريس", "سلة",
              "زد", "لوحة", "منصة", "سكربت", "أتمتة", "اتمتة", "بايثون", "فلاتر", "html", "landing"]
HARD_WORDS = ["erp", "saas", "ذكاء اصطناعي", "تعلم الآلة", "cfd", "بلوكشين", "سيرفر", "شبكات",
              "أمن", "امن", "اختراق", "لعبة 3d", "ماكينة", "صناعي"]
EASY_WORDS = ["بسيط", "صفحة", "landing", "تعديل", "إصلاح", "اصلاح", "تحويل", "pdf", "excel", "قالب"]
# تخصصات مش بتاعت بلال (برمجة + تصميم/صور) — بتتجاهل
SKIP_WORDS = [
    "تعليق صوتي", "معلق صوتي", "مؤدي صوتي", "مؤدٍّ صوتي", "ترجمة", "مترجم",
    "تسويق", "مسوق", "مسوّق", "ميديا باير", "كاتب محتوى", "صانع محتوى",
    "معلمة", "معلم ", "مدرس", "تدريب", "أخصائي", "أخصائية", "نفسي",
    "هندسة", "معماري", "محاسبة", "إدخال بيانات", "ادخال بيانات", "مختبر",
    "seo", "إدارة حساب", "ادارة حساب", "لعبة", "طباعة", "رواية",
    "واجبات", "شحن", "وسيط دفع", "لايكات", "قناة واتس", "media buyer", "homework",
]


# سقف عدد المشاريع اللي تفضل معروضة لكل منصة، وعمر أقصى للمشروع
PLATFORM_CAP = {"مستقل": 40, "خمسات": 40, "كاف": 30, "Freelancer": 30, "PeoplePerHour": 20}
MAX_AGE_DAYS = 14


class WAFChallenge(Exception):
    pass


def fetch(url, timeout=20, retries=1):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "ar,en;q=0.8",
        "Accept": "text/html,application/xhtml+xml",
    })
    last = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                # تحدي WAF: 202 وbody فاضي — مفيش فايدة من إعادة المحاولة
                if getattr(r, "status", 200) == 202 and not raw:
                    raise WAFChallenge("WAF challenge (202, empty body)")
            break
        except WAFChallenge:
            raise
        except Exception as e:
            last = e
            if attempt < retries:
                time.sleep(3)
    else:
        raise last
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1256", "ignore")


def text_of(html):
    html = re.sub(r"<script[\s\S]*?</script>", " ", html, flags=re.I)
    html = re.sub(r"<style[\s\S]*?</style>", " ", html, flags=re.I)
    html = re.sub(r"<[^>]+>", " ", html)
    html = html.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
    html = html.replace("&lt;", "<").replace("&gt;", ">").replace("&#39;", "'")
    return re.sub(r"\s+", " ", html).strip()


# ---------- مستقل ----------

def parse_mostaql(html):
    out = []
    for m in re.finditer(r'<tr class="project-row">([\s\S]*?)</tr>', html):
        row = m.group(1)
        a = re.search(r'<h2[^>]*>\s*<a href="(https://mostaql\.com/project/(\d+)-[^"]+)"[^>]*>([\s\S]*?)</a>', row)
        if not a:
            continue
        url, pid, title = a.group(1), a.group(2), text_of(a.group(3))
        client = re.search(r"<bdi>([\s\S]*?)</bdi>", row)
        tm = re.search(r'<time[^>]*datetime="([^"]+)"[^>]*>([\s\S]*?)</time>', row)
        bids_m = re.search(r"(\d+)\s*عرض", row) or re.search(r"عرض واحد", row)
        brief = re.search(r'class="details-url"\s*>([\s\S]*?)</a>', row)
        bids = int(bids_m.group(1)) if bids_m and bids_m.groups() else (1 if "عرض واحد" in row else 0)
        out.append({
            "platform": "مستقل",
            "id": "mostaql-" + pid,
            "url": url,
            "title": title,
            "client_name": text_of(client.group(1)) if client else "",
            "published_iso": tm.group(1) if tm else "",
            "age": text_of(tm.group(2)) if tm else "",
            "bids": bids,
            "snippet": text_of(brief.group(1)) if brief else "",
        })
    return out


def parse_mostaql_detail(html):
    t = text_of(html)
    d = {}
    m = re.search(r"الميزانية\s*\$?([\d,\.]+)", t)
    if m:
        try:
            d["budget"] = float(m.group(1).replace(",", ""))
        except ValueError:
            pass
    m = re.search(r"مدة التنفيذ\s*([^ ]+[\s\S]{0,12}?(?:يوم|أيام|ساعة|شهر|أشهر))", t)
    if m:
        d["duration"] = re.sub(r"\s+", " ", m.group(1)).strip()
    if "عقد متجدد" in t:
        d["type"] = "عقد متجدد"
    elif "مبلغ ثابت" in t:
        d["type"] = "مبلغ ثابت"
    else:
        d["type"] = "غير محدد"
    m = re.search(r"تفاصيل المشروع([\s\S]{40,1800}?)(?:بطاقة المشروع|المهارات|صاحب المشروع)", t)
    if m:
        d["description"] = m.group(1).strip()[:1200]
    m = re.search(r"معدل التوظيف\s*([\d\.]+%|لم يحسب بعد)", t)
    if m:
        d["hire"] = m.group(1)
    m = re.search(r"تاريخ التسجيل\s*([0-9]{1,2} [^\d]{3,12} [0-9]{4})", t)
    if m:
        d["since"] = m.group(1)
    return d


# ---------- خمسات ----------

def parse_khamsat(html):
    out, seen = [], set()
    # التصميم الجديد (ديسمبر ٢٠٢٦): li.row-item#request-N > h3.row-name > a
    new_pat = r'<li class="row-item" id="(?:request|topic)-(\d+)">([\s\S]{0,2500}?)</li>'
    for m in re.finditer(new_pat, html):
        rid, block = m.group(1), m.group(2)
        if rid in seen:
            continue
        a = re.search(r'<h3 class="row-name[^"]*">\s*<a href="(/(?:community/)?requests/[^"]+)"[^>]*>([\s\S]*?)</a>', block)
        if not a:
            continue
        seen.add(rid)
        title = text_of(a.group(2))[:120]
        if not title:
            continue
        client = re.search(r'class="user-link"><bdi>([\s\S]*?)</bdi>', block)
        tm = re.search(r'<time datetime="([^"]+)"', block)
        age = re.search(r"منذ\s*([^<]{2,30})", block)
        bids = re.search(r'<b class="num">(\d+)</b>\s*عروض', block)
        out.append({
            "platform": "خمسات",
            "id": "khamsat-" + rid,
            "url": "https://khamsat.com" + a.group(1),
            "title": title,
            "client_name": text_of(client.group(1)).strip(". \u00a0") if client else "",
            "published_iso": tm.group(1)[:10] if tm else "",
            "age": ("منذ " + text_of(age.group(1)).strip()) if age else "",
            "bids": int(bids.group(1)) if bids else None,
            "snippet": "",
        })
    if out:
        return out
    pat = r'<h3 class="details-head"><a[^>]*href="(/community/requests/(\d+)-[^"]+)"[^>]*>([\s\S]*?)</a>'
    for m in re.finditer(pat, html):
        path, rid, raw_title = m.group(1), m.group(2), m.group(3)
        if rid in seen:
            continue
        seen.add(rid)
        title = text_of(raw_title)[:120]
        if not title:
            continue
        block = html[m.end():m.end() + 900]
        client = re.search(r'<a class="user"[^>]*>([\s\S]*?)</a>', block)
        age = re.search(r"منذ\s*([^<]{2,30})", block)
        out.append({
            "platform": "خمسات",
            "id": "khamsat-" + rid,
            "url": "https://khamsat.com" + path,
            "title": title,
            "client_name": text_of(re.sub(r"<i[^>]*></i>", " ", client.group(1))).strip(". ") if client else "",
            "published_iso": "",
            "age": ("منذ " + text_of(age.group(1)).strip()) if age else "",
            "bids": None,
            "snippet": "",
        })
    return out



AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def age_to_iso(age_text):
    """حوّل عمر المشروع النسبي (منذ ٥ أيام) لتاريخ تقريبي."""
    t = (age_text or "").translate(AR_DIGITS)
    if "أسبوعين" in t or "اسبوعين" in t:
        return (datetime.date.today() - datetime.timedelta(days=14)).isoformat()
    if "شهرين" in t:
        return (datetime.date.today() - datetime.timedelta(days=60)).isoformat()
    if "يومين" in t:
        return (datetime.date.today() - datetime.timedelta(days=2)).isoformat()
    m = re.search(r"(\d+)", t)
    n = int(m.group(1)) if m else 1
    if any(w in t for w in ("شهر", "أشهر", "اشهر")):
        days = n * 30
    elif any(w in t for w in ("أسبوع", "اسبوع", "أسابيع", "اسابيع")):
        days = n * 7
    elif any(w in t for w in ("يوم", "أيام", "ايام")):
        days = n
    else:
        days = 0
    return (datetime.date.today() - datetime.timedelta(days=days)).isoformat()


# ---------- كاف (Kafiil) ----------

def parse_kafiil(html):
    out, seen = [], set()
    parts = html.split('class="project-box')[1:]
    for block in parts:
        block = block[:8000]
        a = re.search(r'href="(https://kafiil\.com/project/(\d+)-[^"]*)"[^>]*class="name bold-text[^"]*"[^>]*>([\s\S]*?)</a>', block)
        if not a:
            continue
        url, pid, raw = a.group(1), a.group(2), a.group(3)
        if pid in seen:
            continue
        seen.add(pid)
        status = re.search(r'<span class="tag">([^<]*)</span>', raw)
        title = text_of(re.sub(r'<span class="tag">[^<]*</span>', ' ', raw))[:160]
        if not title:
            continue
        # المشاريع المقفولة أو المكتملة مش بتتحسب — بس المفتوح
        if status and status.group(1).strip() not in ("مفتوح", ""):
            continue
        if not status and re.match(r"^(مكتمل|قيد التنفيذ|مغلق|ملغي|منتهي)", title):
            continue
        title = re.sub(r"^(مكتمل|قيد التنفيذ|مغلق|ملغي|منتهي)\s*", "", title).strip()
        client = re.search(r'class="text user">([\s\S]*?)</a>', block)
        age = re.search(r'fa-clock"></i>([\s\S]*?)</span>', block)
        bids = re.search(r'fa-hand-holding-usd"></i>([\s\S]*?)</span>', block)
        price = re.search(r'class="price"[^>]*>([\s\S]*?)</p>', block)
        desc = re.search(r'class="info-content">([\s\S]*?)</p>', block)
        age_text = text_of(age.group(1)) if age else ""
        price_text = text_of(price.group(1)) if price else ""
        budget = None
        nums = [float(x.replace(",", "")) for x in re.findall(r"[\d,]+\.?\d*", price_text) if x.strip(",")]
        if nums:
            budget = round(sum(nums) / len(nums), 2)
        bids_m = re.search(r"(\d+)", (bids.group(1) if bids else "").translate(AR_DIGITS))
        out.append({
            "platform": "كاف",
            "id": "kafiil-" + pid,
            "url": url,
            "title": title,
            "client_name": text_of(re.sub(r'<i[^>]*></i>', ' ', client.group(1))).strip(". \u00a0") if client else "",
            "published_iso": age_to_iso(age_text),
            "age": age_text,
            "bids": int(bids_m.group(1)) if bids_m else None,
            "budget": budget,
            "budgetText": price_text or "غير معلن",
            "snippet": text_of(desc.group(1))[:400] if desc else "",
            "open": (status.group(1).strip() if status else ""),
        })
    return out


def parse_days(text):
    """أول مدة في نص (10 أيام / 6 days left / أسبوع) → عدد أيام تقريبي، أو None"""
    t = (text or "").translate(AR_DIGITS).lower()
    if not t or "غير محدد" in t:
        return None
    m = re.search(r"(\d+)", t)
    n = int(m.group(1)) if m else None
    if any(w in t for w in ("ساعة", "ساعات", "ساعتين", "hour")):
        return 0
    if any(w in t for w in ("يوم", "أيام", "ايام", "يومين", "day")):
        return n if n is not None else 1
    if any(w in t for w in ("أسبوع", "اسبوع", "أسابيع", "اسبوعين", "week")):
        return (n or 1) * 7
    if any(w in t for w in ("شهر", "أشهر", "اشهر", "شهرين", "month")):
        return (n or 1) * 30
    return None


def compute_deadline(job):
    """آخر موعد طلبه صاحب المشروع = تاريخ النشر + المدة المطلوبة (أو X days left)."""
    if job.get("deadline"):
        return job["deadline"]
    days = parse_days(job.get("duration"))
    if days is None and "left" in (job.get("age") or "").lower():
        days = parse_days(job.get("age"))
    if days is None:
        return None
    try:
        base = datetime.date.fromisoformat(str(job.get("published") or "")[:10])
    except ValueError:
        base = datetime.date.today()
    return (base + datetime.timedelta(days=days)).isoformat()


def parse_kafiil_detail(html):
    t = text_of(html)
    d = {}
    m = re.search(r"تاريخ النشر\s*(\d{4}-\d{2}-\d{2})", t)
    if m:
        d["published"] = m.group(1)
    m = re.search(r"مدة المشروع\s*(.{1,25}?)\s*(?:عدد العروض|متوسط العروض|$)", t)
    if m:
        d["duration"] = re.sub(r"\s+", " ", m.group(1)).strip()
    return d


PRICE_RE = re.compile(r"\$\s?[\d,]+(?:\.\d+)?(?:\s?-\s?\$?\s?[\d,]+)?")

def first_price(block):
    m = PRICE_RE.search(text_of(block))
    return m.group(0).replace(" ", "") if m else ""


# ---------- Freelancer.com ----------

def parse_freelancer(html):
    out, seen = [], set()
    parts = html.split('class="JobSearchCard-item-inner"')[1:]
    for block in parts:
        block = block[:6000]
        a = re.search(r'href="(/projects/[^"]+)"[^>]*class="JobSearchCard-primary-heading-link"[^>]*>([\s\S]*?)</a>', block)
        if not a:
            a = re.search(r'class="JobSearchCard-primary-heading-link"[^>]*href="(/projects/[^"]+)"[^>]*>([\s\S]*?)</a>', block)
        if not a:
            continue
        path, title = a.group(1), text_of(a.group(2))
        if not title or path in seen:
            continue
        seen.add(path)
        desc = re.search(r'class="JobSearchCard-primary-description"[^>]*>([\s\S]*?)</p>', block)
        price = re.search(r'class="JobSearchCard-(?:primary|secondary)-price[^"]*"[^>]*>([\s\S]{0,200}?)</div>', block)
        days = re.search(r'class="JobSearchCard-primary-heading-days"[^>]*>([\s\S]*?)</span>', block)
        bids = re.search(r'(\d+)\s*(?:bids|Bids)', block)
        out.append({
            "platform": "Freelancer",
            "id": "freelancer-" + path.strip("/").split("/")[-1],
            "url": "https://www.freelancer.com" + path,
            "title": title[:140],
            "client_name": "",
            "published_iso": "",
            "age": text_of(days.group(1)) if days else "",
            "bids": int(bids.group(1)) if bids else None,
            "budgetText": text_of(price.group(1))[:60] if price and "$" in text_of(price.group(1)) else first_price(block),
            "snippet": text_of(desc.group(1))[:400] if desc else "",
        })
    return out


# ---------- PeoplePerHour ----------

def parse_pph(html):
    out, seen = [], set()
    parts = html.split('class="list__item')[1:]
    for block in parts:
        block = block[:7000]
        a = re.search(r'class="item__url[^"]*"[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>', block)
        if not a:
            continue
        url, title = a.group(1), text_of(a.group(2))
        jid = re.search(r'-(\d{5,})$', url.rstrip("/"))
        if not jid or jid.group(1) in seen:
            continue
        seen.add(jid.group(1))
        desc = re.search(r'class="item__desc[^"]*"[^>]*>([\s\S]*?)</p>', block)
        price = re.search(r'class="[^"]*card__price[^"]*"[^>]*>([\s\S]{0,120}?)</div>\s*</div>', block)
        age = re.search(r'<span>([^<]{3,25}ago)</span>', block)
        props = re.search(r'(\d+)\s*<!-- -->\s*<!-- -->proposals', block)
        user = re.search(r'class="card__username[^"]*"[^>]*>([\s\S]*?)</span>', block)
        out.append({
            "platform": "PeoplePerHour",
            "id": "pph-" + jid.group(1),
            "url": url,
            "title": title[:140],
            "client_name": text_of(user.group(1)).strip(". ").strip("\u00a0 ") if user else "",
            "published_iso": "",
            "age": text_of(age.group(1)) if age else "",
            "bids": int(props.group(1)) if props else None,
            "budgetText": text_of(price.group(1))[:40] if price and "$" in text_of(price.group(1)) else first_price(block),
            "snippet": text_of(desc.group(1))[:400] if desc else "",
        })
    return out

# ---------- تجهيز الخطة ----------

def classify(job):
    blob = (job.get("title", "") + " " + job.get("snippet", "") + " " + job.get("description", "")).lower()
    d = sum(1 for w in DESIGN_WORDS if w in blob)
    p = sum(1 for w in PROG_WORDS if w in blob)
    return "تصميم وصور" if d > p else "برمجة"


def score(job):
    s = 50
    b = job.get("budget")
    if b:
        s += min(15, int(b / 25))
    bids = job.get("bids")
    if bids is not None:
        s += 8 if bids <= 25 else (-12 if bids >= 60 else 0)
    blob = (job.get("title", "") + " " + job.get("snippet", "")).lower()
    if any(w in blob for w in EASY_WORDS):
        s += 5
    if any(w in blob for w in HARD_WORDS):
        s -= 12
    return max(25, min(85, s))


def prep(job):
    cat = classify(job)
    snippet = (job.get("snippet") or job.get("description") or job.get("title") or "").strip()
    if len(snippet) > 400:
        snippet = snippet[:400].rsplit(" ", 1)[0] + "…"
    job["cat"] = cat
    job["fit"] = score(job)
    job["summary"] = snippet or "طلب جديد — افتح الصفحة الأصلية لقراءة التفاصيل."

    # سطر المنافسة بيتكلم بأرقام المشروع نفسه
    bids = job.get("bids")
    if bids is None:
        comp = "المنصة مش بتوري عدد العروض، فاعتبر المنافسة مجهولة وسعّر بتحفظ."
    elif bids <= 10:
        comp = "عدد العروض %d — منافسة قليلة، دي فرصة تبعتها بسرعة." % bids
    elif bids <= 30:
        comp = "عدد العروض %d — منافسة متوسطة، العرض المميز بيفرق." % bids
    else:
        comp = ("عدد العروض %d — منافسة عالية، ابعت بس لو معاك حاجة تفرق "
                "(نموذج شغل قريب من المطلوب أو خطة واضحة)." % bids)

    if cat == "تصميم وصور":
        job["fitWhy"] = [
            "شغل تصميم/صور، وده مجال مهارتك الأساسي.",
            "قارن عدد العروض قبل ما تبعت — كل ما قل، فرصتك أكبر.",
            "لو معاك نموذج قريب من المطلوب، ارفقه في العرض؛ الصورة بتفرق أكتر من الكلام.",
        ]
        job["questions"] = [
            "المطلوب بالظبط إيه، وكام قطعة/تصميم؟",
            "عندك هوية بصرية (ألوان، خطوط، لوجو) ولا أصمم من الصفر؟",
            "المحتوى النصي والصور جاهزين ولا محتاج تجهيز؟",
            "الملفات النهائية بأي صيغة، وهل محتاج ملف قابل للتعديل؟",
        ]
        job["plan"] = [
            {"t": "قبل العرض", "d": "اسأل عن العدد والهوية، وجهّز نموذج واحد سريع ترفقه في العرض."},
            {"t": "اليوم ١", "d": "تثبيت الاتجاه: ألوان، خطوط، وقالب موحد."},
            {"t": "اليوم ٢-٣", "d": "تنفيذ التصاميم على القالب، ونسخة عربي/إنجليزي لو مطلوب."},
            {"t": "التسليم", "d": "تصدير الملفات بالصيغ المطلوبة + دليل صغير للاستخدام."},
        ]
        job["starter"] = [
            "جهّز قالب تصميم موحد قبل ما تبدأ (مقاس 1080×1080 أو حسب الطلب).",
            "استخدم خطين بس، ولوحة ٣ ألوان — ده اللي بيخلي الشغل يبان احترافي.",
            "احفظ نسخة من كل تصميم باسمو ورقمه عشان التسليم يبقى منظم.",
        ]
    else:
        job["fitWhy"] = [
            "مشروع برمجة، وممكن تبدأ بنسخة صغيرة سريعة توريها للعميل بدري.",
            "شوف عدد العروض: لو أقل من ٢٥، فرصتك معقولة.",
            "العرض اللي فيه سؤال ذكي واحد أفضل من عرض طويل كلامه عام.",
        ]
        job["questions"] = [
            "المطلوب بالظبط إيه، وإيه أهم حاجة لازم تشتغل أول؟",
            "التقنيات المستخدمة إيه، وفيه كود موجود أقدر أراجعه؟",
            "مين هيستضيف المشروع، ومين هيدفع اشتراكات أي خدمات مطلوبة؟",
            "الموعد النهائي إمتى، وإيه اللي يعتبر «تم التسليم»؟",
        ]
        job["plan"] = [
            {"t": "قبل العرض", "d": "اسأل الأسئلة الأربعة، ولو فيه كود موجود اطلبه قبل ما تسعّر."},
            {"t": "اليوم ١", "d": "هيكل المشروع وأول شاشة شغالة (Prototype) توريها للعميل."},
            {"t": "اليوم ٢-٣", "d": "تنفيذ المطلوب الأساسي، واختبار على موبايل."},
            {"t": "اليوم ٤", "d": "تلميع + ملف README يشرح التشغيل والتعديل."},
            {"t": "التسليم", "d": "تسليم الكود + جولة تعديلات واحدة."},
        ]
        job["starter"] = [
            "ابدأ بأصغر نسخة شغالة (MVP) بدل ما تبني كل حاجة مرة واحدة.",
            "خد نسخة احتياطية من أي كود موجود قبل التعديل.",
            "أي مفاتيح API في متغيرات بيئة، مش في الكود.",
        ]

    if not job.get("deadline"):
        dl = compute_deadline(job)
        if dl:
            job["deadline"] = dl

    budget_txt = job.get("budgetText") or "غير معلن"
    job["fitWhy"][1] = comp
    job["proposal"] = (
        "السلام عليكم،\n\n"
        "قرأت طلبك: " + (job.get("title") or "") + ".\n\n"
        "خطتي:\n"
        "1) أبدأ بتوضيح سريع للنطاق عشان نتفق على اللي هيتسلم بالظبط.\n"
        "2) أنفّذ نسخة أولى سريعة تشوفها وتقول رأيك قبل ما أكمل.\n"
        "3) تسليم نهائي مع شرح، وجولة تعديلات واحدة.\n\n"
        "محتاج أعرف: " + (job["questions"][0] if job.get("questions") else "") + "\n\n"
        "الميزانية المعلنة " + budget_txt + "، وأقدر ألتزم بخطة واضحة من يوم الاتفاق.\n\n"
        "تحياتي"
    )
    job["price"] = {
        "suggest": budget_txt,
        "why": "السعر المعلن في الطلب. لو النطاق طلع أكبر، قسّمه لمراحل بسعر لكل مرحلة.",
        "floor": "احسب ساعاتك قبل ما تنزل عن السعر — الشغل الرخيص بيستهلك وقتك.",
    }
    job["terms"] = [
        "الدفع كله جوه المنصة.",
        "اتفق كتابةً على جولة تعديلات واحدة بعد التسليم.",
        "حدد في العرض اللي مش داخل في النطاق، مش اللي داخل بس.",
    ]
    job["next"] = [
        "افتح صفحة المشروع واقرأ التفاصيل والعروض.",
        "ابعت أسئلة التوضيح في أول رسالة.",
        "راجع مسودة العرض، عدّلها بأسلوبك، وابعت من حسابك.",
    ]
    job["auto"] = True
    return job


# ---------- التشغيل ----------

def main():
    dry = "--dry-run" in sys.argv
    limit = 4
    for i, a in enumerate(sys.argv):
        if a == "--limit" and i + 1 < len(sys.argv):
            limit = int(sys.argv[i + 1])

    db = {"updated": "", "sources": ["مستقل", "خمسات", "كاف", "Freelancer", "PeoplePerHour"], "jobs": []}
    if os.path.exists(DATA):
        with open(DATA, encoding="utf-8") as f:
            db = json.load(f)
    jobs = db.get("jobs", [])
    db["sources"] = ["مستقل", "خمسات", "كاف", "Freelancer", "PeoplePerHour"]
    # المشاريع التلقائية بتتجدد خطتها كل مرة بكود النهاردة (المكتوبة بإيد مش بتتلمس)
    for j in jobs:
        if j.get("auto"):
            prep(j)
    known = {j["id"] for j in jobs}

    found, errors, counts, blocked = [], [], {}, []
    crawl_start = time.time()
    for name, url in SOURCES:
        if time.time() - crawl_start > 80:
            errors.append("تخطي %s: انتهت ميزانية وقت القراءة" % url)
            continue
        try:
            html = fetch(url, timeout=10 if name == "kafiil" else 20)
            if name == "mostaql":
                items = parse_mostaql(html)
            elif name == "khamsat":
                items = parse_khamsat(html)
            elif name == "kafiil":
                items = parse_kafiil(html)
            elif name == "freelancer":
                items = parse_freelancer(html)
            else:
                items = parse_pph(html)
            tm_title = re.search(r"<title>([^<]*)</title>", html)
            page_title = tm_title.group(1) if tm_title else ""
            if not items and ("تسجيل الدخول" in page_title or "Sign in" in page_title):
                blocked.append(name)
                print("  %-8s محجوب بتسجيل دخول" % name, file=sys.stderr)
            found.extend(items)
            counts[name] = counts.get(name, 0) + len(items)
            print("  %-8s %-55s %d عنصر" % (name, url.split("//")[1], len(items)))
        except Exception as e:
            errors.append("%s: %s" % (url, e))
            print("  خطأ في %s: %s" % (url, e), file=sys.stderr)
        time.sleep(1)

    new = []
    skipped = 0
    for item in found:
        if item["id"] in known:
            continue
        known.add(item["id"])
        blob = (item.get("title", "") + " " + item.get("snippet", "")).lower()
        if any(w.lower() in blob for w in SKIP_WORDS):
            skipped += 1
            continue
        new.append(item)

    # الأحدث الأول، مع توزيع بين المنصات عشان كل مصدر ياخد فرصته
    new.sort(key=lambda x: x.get("published_iso") or "", reverse=True)
    by_plat, mixed = {}, []
    for it in new:
        by_plat.setdefault(it["platform"], []).append(it)
    while any(by_plat.values()):
        for p in list(by_plat):
            if by_plat[p]:
                mixed.append(by_plat[p].pop(0))
            if not by_plat[p]:
                del by_plat[p]
    new = mixed
    added = 0
    for item in new:
        if added >= limit:
            break
        job = {
            "id": item["id"],
            "platform": item["platform"],
            "url": item["url"],
            "title": item["title"],
            "cat": "برمجة",
            "budget": item.get("budget"),
            "budgetText": item.get("budgetText") or "غير معلن",
            "duration": "غير محدد",
            "bids": item.get("bids"),
            "age": item.get("age") or "",
            "published": (item.get("published_iso") or "")[:10] or datetime.date.today().isoformat(),
            "type": "غير محدد",
            "client": {"name": item.get("client_name") or "غير معروف", "role": "", "since": "", "hire": "", "open": ""},
            "snippet": item.get("snippet", ""),
        }
        if item["platform"] in ("Freelancer", "PeoplePerHour") and item.get("budgetText"):
            bm = re.search(r"\$\s?([\d,]+(?:\.\d+)?)", item["budgetText"])
            if bm:
                try:
                    job["budget"] = float(bm.group(1).replace(",", ""))
                except ValueError:
                    pass
        if item["platform"] == "كاف" and item.get("url"):
            try:
                kd = parse_kafiil_detail(fetch(item["url"]))
                if kd.get("duration"):
                    job["duration"] = kd["duration"]
                if kd.get("published"):
                    job["published"] = kd["published"]
                time.sleep(1)
            except Exception as e:
                print("  تفاصيل %s: %s" % (item["id"], e), file=sys.stderr)
        if item["platform"] == "مستقل" and item.get("url"):
            try:
                d = parse_mostaql_detail(fetch(item["url"]))
                if d.get("budget"):
                    job["budget"] = d["budget"]
                    job["budgetText"] = "$%s مبلغ %s" % (
                        ("%g" % d["budget"]), "متجدد" if d.get("type") == "عقد متجدد" else "ثابت")
                job["duration"] = d.get("duration", job["duration"])
                job["type"] = d.get("type", job["type"])
                job["description"] = d.get("description", "")
                job["client"]["hire"] = d.get("hire", "")
                job["client"]["since"] = d.get("since", "")
                time.sleep(1)
            except Exception as e:
                print("  تفاصيل %s: %s" % (item["id"], e), file=sys.stderr)
        jobs.append(prep(job))
        added += 1

    jobs.sort(key=lambda j: (j.get("published") or "", j.get("fit") or 0), reverse=True)

    # تقليم: مشروع قديم أكتر من MAX_AGE_DAYS يوم بيتشال، وكمان سقف لكل منصة
    # عشان مستقل/خمسات/كاف ميتزحموش من كتر مشاريع Freelancer
    today = datetime.date.today()
    fresh = []
    for j in jobs:
        dl = j.get("deadline")
        if dl:
            # المشروع بيقعد لحد آخر موعد طلبه صاحبه، وبعدها بيتشال
            try:
                if datetime.date.fromisoformat(str(dl)[:10]) < today:
                    continue
            except ValueError:
                pass
            fresh.append(j)
            continue
        # مفيش موعد معلن → قاعدة الـ14 يوم
        try:
            d = datetime.date.fromisoformat(str(j.get("published") or "")[:10])
        except ValueError:
            fresh.append(j)
            continue
        if (today - d).days <= MAX_AGE_DAYS:
            fresh.append(j)
    fresh.sort(key=lambda j: (j.get("published") or "", j.get("fit") or 0), reverse=True)
    per, kept = {}, []
    for j in fresh:
        p = j.get("platform")
        cap = PLATFORM_CAP.get(p, 30)
        if per.get(p, 0) >= cap:
            continue
        per[p] = per.get(p, 0) + 1
        kept.append(j)
    db["jobs"] = kept
    db["updated"] = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()
    db["last_run"] = {"found": len(found), "added": added, "skipped": skipped,
                      "counts": counts, "kept": per, "errors": errors, "blocked": blocked,
                      "zero": [k for k in ("mostaql", "khamsat", "kafiil", "freelancer", "pph")
                               if counts.get(k, 0) == 0]}

    print("اتلقى %d، اتضاف %d، اتجاهل %d، إجمالي %d" % (len(found), added, skipped, len(db["jobs"])))
    if dry:
        print(json.dumps(db["jobs"][:2], ensure_ascii=False, indent=2)[:1500])
        return
    if added == 0:
        print("مفيش مشاريع جديدة — مفيش كتابة")
        return
    with open(DATA, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    print("كتب", DATA)


if __name__ == "__main__":
    main()

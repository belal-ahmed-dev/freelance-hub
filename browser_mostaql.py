#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""دمج مشاريع مستقل المقروءة من المتصفح في jobs.json.

بيتستخدم لما مستقل يرد على الطلبات العادية بتحدي WAF (202 و body فاضي).
الوكيل بيقرأ الصفحات من المتصفح ويحفظ:
  rows.json    — مصفوفة [{"url","title","client","published","age","bids","snippet"}]
  details.json — {"rows":[{"url","budget","duration","type"}]}
وبعدين: python3 browser_mostaql.py rows.json details.json
"""
import json, re, sys, datetime, os
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import collect

def main():
    rows = json.load(open(sys.argv[1], encoding="utf-8"))
    det_rows = json.load(open(sys.argv[2], encoding="utf-8")).get("rows", [])
    det = {r["url"]: r for r in det_rows}
    data_path = os.path.join(HERE, "jobs.json")
    d = json.load(open(data_path, encoding="utf-8"))
    jobs = d["jobs"]
    known = {j["id"] for j in jobs}
    added = 0
    for r in rows:
        m = re.search(r"/project/(\d+)-", r.get("url", ""))
        if not m:
            continue
        pid = "mostaql-" + m.group(1)
        if pid in known:
            continue
        known.add(pid)
        dt = det.get(r["url"], {})
        pub = (r.get("published") or "")[:10] or datetime.date.today().isoformat()
        budget = dt.get("budget")
        job = {
            "id": pid, "platform": "مستقل", "url": r["url"], "title": r.get("title", ""),
            "cat": "برمجة", "budget": budget,
            "budgetText": ("$%g مبلغ %s" % (budget, "متجدد" if dt.get("type") == "عقد متجدد" else "ثابت")) if budget else "غير معلن",
            "duration": dt.get("duration") or "غير محدد", "bids": r.get("bids"),
            "age": r.get("age") or "", "published": pub, "type": dt.get("type") or "غير محدد",
            "client": {"name": r.get("client") or "غير معروف", "role": "", "since": "", "hire": "", "open": ""},
            "snippet": r.get("snippet", ""),
        }
        jobs.append(collect.prep(job))
        added += 1

    today = datetime.date.today()
    fresh = []
    for j in jobs:
        dl = j.get("deadline")
        if dl:
            try:
                if datetime.date.fromisoformat(str(dl)[:10]) < today:
                    continue
            except ValueError:
                pass
            fresh.append(j)
            continue
        try:
            dd = datetime.date.fromisoformat(str(j.get("published") or "")[:10])
        except ValueError:
            fresh.append(j)
            continue
        if (today - dd).days <= collect.MAX_AGE_DAYS:
            fresh.append(j)
    fresh.sort(key=lambda j: (j.get("published") or "", j.get("fit") or 0), reverse=True)
    per, kept = {}, []
    for j in fresh:
        p = j.get("platform")
        if per.get(p, 0) >= collect.PLATFORM_CAP.get(p, 30):
            continue
        per[p] = per.get(p, 0) + 1
        kept.append(j)
    d["jobs"] = kept
    d["updated"] = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()
    d.setdefault("last_run", {})["browser_mostaql"] = {"added": added, "rows": len(rows)}
    json.dump(d, open(data_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("اتضاف %d من مستقل، الإجمالي %d" % (added, len(kept)))

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Finds real AliExpress products from public search pages (no login, no account).
Prints JSON: id, title (Hebrew), price ₪, sold, rating, image, url.
Usage: python3 find_products.py "magnetic car holder" "kitchen gadget" ...
"""
import json, re, sys, time, urllib.request, urllib.parse

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"


def search(q):
    url = "https://www.aliexpress.com/w/wholesale-" + urllib.parse.quote(q.replace(" ", "-")) + ".html?sortType=total_tranpro_desc"
    req = urllib.request.Request(url, headers={"user-agent": UA, "accept-language": "he-IL,he;q=0.9"})
    html = urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "ignore")
    out = []
    for m in re.finditer(r'"productId":"(\d+)"', html):
        nxt = html.find('"productId":"', m.end())
        chunk = html[m.start(): nxt if nxt > 0 else m.start() + 6000]
        def g(p):
            x = re.search(p, chunk)
            return x.group(1) if x else None
        title = g(r'"displayTitle":"(.*?)"')
        price = g(r'"minPrice":([\d.]+)')
        sold = g(r'"realTradeCount":"(\d+)"')
        rating = g(r'"starRating":"?([\d.]+)')
        img = g(r'"imgUrl":"(//[^"]+)"')
        if not (title and price and img):
            continue
        out.append({"id": m.group(1), "title": title.encode().decode("unicode_escape").encode("latin1").decode("utf-8", "ignore") if "\\u" in title else title,
                    "price": float(price), "sold": int(sold or 0), "rating": float(rating) if rating else None,
                    "image": "https:" + img, "url": f"https://he.aliexpress.com/item/{m.group(1)}.html", "query": q})
    seen, res = set(), []
    for p in out:
        if p["id"] not in seen:
            seen.add(p["id"]); res.append(p)
    return res


if __name__ == "__main__":
    allp = []
    for q in sys.argv[1:]:
        try:
            allp += search(q)
        except Exception as e:
            print("failed", q, e, file=sys.stderr)
        time.sleep(3)  # slow and polite
    print(json.dumps(allp, ensure_ascii=False, indent=1))

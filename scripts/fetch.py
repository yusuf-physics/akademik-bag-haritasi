"""OpenAlex'ten fizik bölümlerinin makalelerini toplar.

İş, (üniversite, yıl) birimlerine bölünür. Her birim tek dosyaya yazılır; günlük kota
dolarsa betik durur ve sonraki çalışma kaldığı yerden sürer.
"""
import argparse
import datetime as dt
import gzip
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.openalex.org"
MAX_AUTHORS = 30  # daha kalabalık makaleler "tanışıklık" göstermez (büyük deney işbirlikleri)
# Fizik ve astronomi; Türkiye için bölüm fizikçilerinin sık yayın yaptığı komşu alanlar da taranır.
FIELDS = {"tr": "fields/31|fields/25|fields/22|fields/16", "w": "fields/31"}
FIRST_YEAR = {"tr": 2015, "w": 2020}
DEPT = re.compile(
    r"\b(physics|physik|fizik|physique|fisica|physiques|phys\.|astronomy|astrophysics|cavendish|clarendon|blackett|iphys)\b", re.I)
NOT_DEPT = re.compile(r"medical physics|physics education|physics teacher|radiation physics clinic", re.I)


class Quota(Exception):
    pass


class Client:
    def __init__(self, budget):
        self.key = os.environ.get("OPENALEX_API_KEY", "").strip()
        self.left = budget if budget else (9000 if self.key else 900)
        self.calls = 0

    def get(self, path, **params):
        if self.left <= 0:
            raise Quota("çağrı bütçesi doldu")
        if self.key:
            params["api_key"] = self.key
        url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
        for attempt in range(6):
            self.left -= 1
            self.calls += 1
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "akademik-bag-haritasi/1.0"})
                with urllib.request.urlopen(req, timeout=90) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                body = e.read()[:300].decode("utf-8", "replace")
                if e.code == 429:
                    if attempt >= 2:
                        raise Quota("OpenAlex 429: " + body)
                    time.sleep(3 * (attempt + 1))
                elif e.code >= 500:
                    time.sleep(2 ** attempt)
                else:
                    raise RuntimeError(f"OpenAlex {e.code}: {body}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(2 ** attempt)
        raise RuntimeError("OpenAlex yanıt vermedi")


def short(oid):
    return (oid or "").rsplit("/", 1)[-1]


def resolve(client, uni):
    res = client.get("institutions", search=uni["query"], filter=f"country_code:{uni['country'].lower()}",
                     per_page=10, select="id,display_name,works_count,ror")["results"]
    if not res:
        raise RuntimeError("kurum bulunamadı: " + uni["query"])
    exact = [r for r in res if r["display_name"].lower() == uni["query"].lower()]
    best = (exact or sorted(res, key=lambda r: -r["works_count"]))[0]
    return {"id": short(best["id"]), "name": best["display_name"], "ror": best.get("ror"), "exact": bool(exact)}


def compact(work, inst_id, inst_names):
    """Makaleyi sadeleştirir; kurumun fizik bölümünden yazarı yoksa None döner."""
    auths = work.get("authorships") or []
    if not 1 <= len(auths) <= MAX_AUTHORS:
        return None
    out, hit = [], False
    for a in auths:
        au = a.get("author") or {}
        insts = []
        for i in a.get("institutions") or []:
            iid = short(i.get("id"))
            if iid:
                insts.append(iid)
                inst_names[iid] = [i.get("display_name"), i.get("country_code")]
        phys = []
        for aff in a.get("affiliations") or []:
            raw = aff.get("raw_affiliation_string") or ""
            if DEPT.search(raw) and not NOT_DEPT.search(raw):
                phys += [short(x) for x in aff.get("institution_ids") or []]
        hit = hit or inst_id in phys
        name = au.get("display_name") or a.get("raw_author_name")
        if name:
            out.append([short(au.get("id")), name, (au.get("orcid") or "").rsplit("/", 1)[-1], insts, sorted(set(phys) & set(insts))])
    if not hit:
        return None
    return [short(work["id"]), (work.get("doi") or "").replace("https://doi.org/", ""), work.get("title") or "", work.get("publication_year"), work.get("cited_by_count") or 0, out]


def fetch_unit(client, uni, inst_id, year):
    cursor, works, names, seen = "*", [], {}, 0
    flt = f"authorships.institutions.id:{inst_id},primary_topic.field.id:{FIELDS[uni['kind']]},publication_year:{year},type:article|preprint|review"
    while cursor:
        d = client.get("works", filter=flt, per_page=100, cursor=cursor,
                       select="id,doi,title,publication_year,cited_by_count,authorships")
        seen += len(d["results"])
        for w in d["results"]:
            c = compact(w, inst_id, names)
            if c:
                works.append(c)
        cursor = d["meta"].get("next_cursor") if d["results"] else None
    used = {i for w in works for a in w[5] for i in a[3]}
    return {"inst": inst_id, "year": year, "seen": seen, "works": works, "names": {k: v for k, v in names.items() if k in used}}


def plan(unis, this_year):
    """Önce Türkiye, yeni yıllardan eskiye; sonra dünya, sıralamaya göre."""
    todo = []
    for kind in ("tr", "w"):
        group = [u for u in unis if u["kind"] == kind]
        for back in range(0, this_year - FIRST_YEAR[kind] + 1, 3):
            for u in group:
                for y in range(this_year - back, max(this_year - back - 3, FIRST_YEAR[kind] - 1), -1):
                    todo.append((u, y))
    return todo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--config", default="config/universities.json")
    ap.add_argument("--budget", type=int, default=0, help="en çok kaç API çağrısı (0: otomatik)")
    args = ap.parse_args()
    data = Path(args.data)
    (data / "works").mkdir(parents=True, exist_ok=True)
    unis = json.loads(Path(args.config).read_text("utf-8"))["universities"]
    ids_path = data / "institutions.json"
    ids = json.loads(ids_path.read_text("utf-8")) if ids_path.exists() else {}
    client = Client(args.budget)
    now = dt.date.today()
    units = plan(unis, now.year)
    status, failed = "tamamlandı", []
    try:
        for u in unis:
            if u["id"] not in ids:
                ids[u["id"]] = resolve(client, u)
                print("kurum", u["id"], ids[u["id"]], flush=True)
                ids_path.write_text(json.dumps(ids, ensure_ascii=False, indent=1), "utf-8")
        # Eksik birimler önce, sonra bu ve geçen yılın bayatlamış dosyaları.
        def age(u, y):
            p = data / "works" / f"{u['id']}-{y}.json.gz"
            if not p.exists():
                return None
            with gzip.open(p, "rt", encoding="utf-8") as f:
                return (now - dt.date.fromisoformat(json.load(f)["fetched"])).days
        ages = {(u["id"], y): age(u, y) for u, y in units}
        queue = [x for x in units if ages[(x[0]["id"], x[1])] is None]
        queue += [x for x in units if (ages[(x[0]["id"], x[1])] or 0) >= (14 if x[1] >= now.year - 1 else 180)]
        for u, y in queue:
            try:
                d = fetch_unit(client, u, ids[u["id"]]["id"], y)
            except RuntimeError as e:
                failed.append(f"{u['id']}-{y}: {e}")
                print("HATA", failed[-1], flush=True)
                if len(failed) >= 5:
                    raise
                continue
            d["fetched"] = now.isoformat()
            tmp = data / "works" / "tmp.gz"
            with gzip.open(tmp, "wt", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
            tmp.replace(data / "works" / f"{u['id']}-{y}.json.gz")
            print(f"{u['id']} {y}: {d['seen']} makale tarandı, {len(d['works'])} fizik bölümü makalesi", flush=True)
    except Quota as e:
        status = f"kota doldu, sonraki çalışmada sürecek ({e})"
    done = sum((data / "works" / f"{u['id']}-{y}.json.gz").exists() for u, y in units)
    prog = {"updated": now.isoformat(), "done": done, "total": len(units), "status": status, "calls": client.calls, "failed": failed}
    (data / "progress.json").write_text(json.dumps(prog, ensure_ascii=False, indent=1), "utf-8")
    print(prog)


if __name__ == "__main__":
    main()

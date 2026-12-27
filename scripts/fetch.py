"""OpenAlex'ten fizik bölümlerinin makalelerini toplar.

İş, (üniversite, yıl) birimlerine bölünür. Her birim tek dosyaya yazılır; günlük kota
dolarsa betik durur ve sonraki çalışma kaldığı yerden sürer.
"""
import argparse
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from names import tokens  # noqa: E402

API = "https://api.openalex.org"
WORKERS = 6
MAX_MINUTES = 60  # Actions süresi dolmadan dur; kalan birimler ertesi çalışmaya
MAX_AUTHORS = 30  # daha kalabalık makaleler "tanışıklık" göstermez (büyük deney işbirlikleri)
# Fizik ve astronomi; Türkiye için bölüm fizikçilerinin sık yayın yaptığı komşu alanlar da taranır.
FIELDS = {"tr": "fields/31|fields/25|fields/22|fields/16", "w": "fields/31"}
FIRST_YEAR = {"tr": 2015, "w": 2020}
DEPT = re.compile(
    r"\b(physics|physik|fizik|physiques?|phys\.|f[ií]sica|fysik|fysica|natuurkunde|физик\w*|astronomy|astrophysics|cavendish|clarendon|blackett|iphys)\b", re.I)
NOT_DEPT = re.compile(r"medical physics|physics education|physics teacher|radiation physics clinic", re.I)


class Quota(Exception):
    pass


class Client:
    def __init__(self, budget):
        self.key = os.environ.get("OPENALEX_API_KEY", "").strip()
        self.left = budget if budget else (9000 if self.key else 900)
        self.calls = 0
        self.lock = threading.Lock()
        self.deadline = time.monotonic() + MAX_MINUTES * 60
        self.stop = None

    def get(self, path, **params):
        if self.key:
            params["api_key"] = self.key
        url = f"{API}/{path}?{urllib.parse.urlencode(params)}"
        tries = 12
        for attempt in range(tries):
            with self.lock:
                if self.left <= 0:
                    self.stop = self.stop or "çağrı bütçesi doldu"
                if time.monotonic() > self.deadline:
                    self.stop = self.stop or "süre doldu"
                if self.stop:
                    raise Quota(self.stop)
                self.left -= 1
                self.calls += 1
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "akademik-bag-haritasi/1.0"})
                with urllib.request.urlopen(req, timeout=90) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                body = e.read()[:300].decode("utf-8", "replace")
                if e.code == 429:
                    # Yeni hesaplarda kısa süreli hız sınırı var; sunucunun söylediği kadar bekle.
                    m = re.search(r"retry in (\d+) second", body)
                    wait = int(m.group(1)) if m else 3 * (attempt + 1)
                    if wait > 600 or (attempt >= 2 and not m) or attempt >= tries - 1:
                        self.stop = "OpenAlex 429: " + body
                        raise Quota(self.stop)
                    time.sleep(max(wait, 5 * (attempt + 1)))
                elif e.code >= 500:
                    time.sleep(min(2 ** attempt, 30))
                else:
                    raise RuntimeError(f"OpenAlex {e.code}: {body}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                time.sleep(min(2 ** attempt, 30))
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


def same_person(name, staff):
    """Tam ad ve soyadı kadrodaki biriyle aynı mı? Baş harfle yazılanlar sayılmaz."""
    t = tokens(name)
    if len(t) < 2 or len(t[0]) < 2:
        return False
    return any(t[0] == s[0] and t[-1] == s[-1] and (set(t) <= set(s) or set(s) <= set(t)) for s in staff)


def signature(uni):
    """Üniversitenin seçim ölçütleri değişince birimleri yeniden toplamak için."""
    crit = [uni.get("dept"), uni.get("also"), sorted(s["name"] for s in uni["staff"])]
    return hashlib.sha1(json.dumps(crit, ensure_ascii=False).encode()).hexdigest()[:10] if any(crit) else ""


def compact(work, inst_ids, inst_names, dept=None, staff=()):
    """Makaleyi sadeleştirir; kurumun fizik bölümünden yazarı yoksa None döner.

    Bölüm, adresteki "fizik" ifadesinden, üniversiteye özgü enstitü adından (dept) ya da
    yazarın bölüm kadrosunda bulunmasından anlaşılır."""
    inst_ids = {inst_ids} if isinstance(inst_ids, str) else set(inst_ids)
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
            here = [short(x) for x in aff.get("institution_ids") or []]
            if DEPT.search(raw) and not NOT_DEPT.search(raw):
                phys += here
            elif dept and dept.search(raw):
                phys += [x for x in here if x in inst_ids]
        name = au.get("display_name") or a.get("raw_author_name")
        if name and staff and same_person(name, staff):
            phys += [x for x in insts if x in inst_ids]
        hit = hit or bool(inst_ids & set(phys))
        if name:
            out.append([short(au.get("id")), name, (au.get("orcid") or "").rsplit("/", 1)[-1], insts, sorted(set(phys) & set(insts))])
    if not hit:
        return None
    return [short(work["id"]), (work.get("doi") or "").replace("https://doi.org/", ""), work.get("title") or "", work.get("publication_year"), work.get("cited_by_count") or 0, out]


def fetch_unit(client, uni, inst_ids, year):
    """Anahtar varsa bütün sayfaları alır. Anahtarsız kullanımda OpenAlex yalnızca ilk sayfayı
    verir; o zaman her alanın ilk 100 makalesi alınır ve birim 'eksik' işaretlenir."""
    works, names, seen, complete = {}, {}, 0, True
    dept = re.compile(uni["dept"], re.I) if uni.get("dept") else None
    staff = [tokens(s["name"]) for s in uni["staff"]]
    fields = [FIELDS[uni["kind"]]] if client.key else FIELDS[uni["kind"]].split("|")
    for field in fields:
        flt = f"authorships.institutions.id:{'|'.join(inst_ids)},primary_topic.field.id:{field},publication_year:{year},type:article|preprint|review"
        extra = {"cursor": "*"} if client.key else {}
        while True:
            d = client.get("works", filter=flt, per_page=100, sort="publication_date:desc",
                           select="id,doi,title,publication_year,cited_by_count,authorships", **extra)
            seen += len(d["results"])
            for w in d["results"]:
                c = compact(w, inst_ids, names, dept, staff)
                if c:
                    works[c[0]] = c
            if not client.key:
                complete = complete and d["meta"]["count"] <= len(d["results"])
                break
            extra["cursor"] = d["meta"].get("next_cursor")
            if not d["results"] or not extra["cursor"]:
                break
    works = list(works.values())
    used = {i for w in works for a in w[5] for i in a[3]}
    return {"inst": inst_ids[0], "sig": signature(uni), "year": year, "seen": seen, "complete": complete, "works": works, "names": {k: v for k, v in names.items() if k in used}}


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
                try:
                    ids[u["id"]] = resolve(client, u)
                except RuntimeError as e:
                    failed.append(f"{u['id']}: {e}")
                    print("HATA", failed[-1], flush=True)
                    continue
                print("kurum", u["id"], ids[u["id"]], flush=True)
            if u.get("also") and "also" not in ids[u["id"]]:
                try:
                    found = [resolve(client, {**u, "query": q})["id"] for q in u["also"]]
                except RuntimeError as e:
                    failed.append(f"{u['id']}: {e}")
                    print("HATA", failed[-1], flush=True)
                    continue
                ids[u["id"]]["also"] = [i for i in found if i != ids[u["id"]]["id"]]
                print("ek kurum", u["id"], ids[u["id"]]["also"], flush=True)
            ids_path.write_text(json.dumps(ids, ensure_ascii=False, indent=1), "utf-8")
        # Sıra: hiç alınmamışlar, (anahtar varsa) eksik kalanlar, ölçütü değişenler, sonra bayatlayanlar.
        def state(u, y):
            p = data / "works" / f"{u['id']}-{y}.json.gz"
            if not p.exists():
                return 0
            with gzip.open(p, "rt", encoding="utf-8") as f:
                d = json.load(f)
            if client.key and not d.get("complete"):
                return 1
            if d.get("sig", "") != signature(u):
                return 2
            age = (now - dt.date.fromisoformat(d["fetched"])).days
            return 3 if age >= (14 if y >= now.year - 1 else 180) else 4
        units = [x for x in units if x[0]["id"] in ids]
        states = [(state(u, y), n, (u, y)) for n, (u, y) in enumerate(units)]
        queue = [x[2] for x in sorted(states, key=lambda x: x[:2]) if x[0] < 4]
        def run(u, y):
            d = fetch_unit(client, u, [ids[u["id"]]["id"], *ids[u["id"]].get("also", [])], y)
            d["fetched"] = now.isoformat()
            path = data / "works" / f"{u['id']}-{y}.json.gz"
            tmp = path.with_suffix(".tmp")
            with gzip.open(tmp, "wt", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
            tmp.replace(path)
            part = "" if d["complete"] else " (ilk sayfa)"
            print(f"{u['id']} {y}: {d['seen']} makale tarandı{part}, {len(d['works'])} fizik bölümü makalesi", flush=True)

        with ThreadPoolExecutor(WORKERS) as pool:
            jobs = {pool.submit(run, u, y): f"{u['id']}-{y}" for u, y in queue}
            for j in as_completed(jobs):
                try:
                    j.result()
                except Quota:
                    pass
                except RuntimeError as e:
                    failed.append(f"{jobs[j]}: {e}")
                    print("HATA", failed[-1], flush=True)
                    if len(failed) >= 15:
                        client.stop = "art arda hata"
        if client.stop:
            raise Quota(client.stop)
    except Quota as e:
        status = f"sonraki çalışmada sürecek: {e}"
    done = complete = 0
    for u, y in units:
        p = data / "works" / f"{u['id']}-{y}.json.gz"
        if p.exists():
            done += 1
            with gzip.open(p, "rt", encoding="utf-8") as f:
                complete += bool(json.load(f).get("complete"))
    prog = {"updated": now.isoformat(), "done": done, "complete": complete, "total": len(units), "status": status, "calls": client.calls, "failed": failed}
    (data / "progress.json").write_text(json.dumps(prog, ensure_ascii=False, indent=1), "utf-8")
    print(prog)
    if done == 0:
        raise SystemExit("hiç veri alınamadı")


if __name__ == "__main__":
    main()

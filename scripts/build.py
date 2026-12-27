"""Toplanan makalelerden site verisini üretir (site/data altına)."""
import argparse
import datetime as dt
import gzip
import json
import shutil
import sys
import zlib
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from names import compatible, fold, has_full_given, key, tokens  # noqa: E402

SHARDS = 2048
RECENT = 3        # "şu anki kurum" için son kaç yıl
MIN_PAPERS = 2    # kadro listesinde olmayanlar için en az makale
MAX_PAPERS = 100  # kişi sayfasında listelenen makale
MAX_COLLEAGUES = 60
# Birçok üniversiteyi kapsayan çatı kurumlar "aynı kurum" sayılmaz.
UMBRELLA = {fold(x) for x in (
    "Centre National de la Recherche Scientifique", "University of California System", "Max Planck Society",
    "Chinese Academy of Sciences", "Russian Academy of Sciences", "Consejo Nacional de Investigaciones Científicas y Técnicas",
    "Council of Higher Education", "Türkiye Bilimsel ve Teknolojik Araştırma Kurumu", "Scientific and Technological Research Council of Turkey",
    "Helmholtz Association of German Research Centres", "Istituto Nazionale di Fisica Nucleare", "European Organization for Nuclear Research",
    "United States Department of Energy", "Office of Science", "University of London", "Institute of Physics",
    "Agency for Science, Technology and Research", "Japan Science and Technology Agency", "Swiss Federal Institutes of Technology Domain",
    "Consejo Superior de Investigaciones Científicas", "National Research Council", "Commissariat à l'Énergie Atomique et aux Énergies Alternatives")}


class Union:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def join(self, a, b):
        a, b = self.find(a), self.find(b)
        if a != b:
            self.p[max(a, b)] = min(a, b)


def load(data, canon):
    """canon: aynı üniversitenin ikinci OpenAlex kaydı -> asıl kaydı."""
    works, names = {}, {}
    for f in sorted((data / "works").glob("*.json.gz")):
        with gzip.open(f, "rt", encoding="utf-8") as h:
            d = json.load(h)
        names.update(d["names"])
        for w in d["works"]:
            for a in w[5]:
                a[3], a[4] = (list(dict.fromkeys(canon.get(i, i) for i in x)) for x in (a[3], a[4]))
            old = works.get(w[0])
            if old and len(old[5]) == len(w[5]):
                # Bölüm bilgisi her üniversitenin kendi taramasından gelir; birleştir.
                for a, b in zip(w[5], old[5]):
                    a[4] = list(dict.fromkeys(a[4] + b[4]))
            works[w[0]] = w
    # Ön baskı ile dergi sürümü aynı makaledir: başlık + yazar soyadlarıyla teke indir.
    uniq = {}
    for w in sorted(works.values(), key=lambda w: (-w[4], w[0])):
        t = "".join(tokens(w[2]))
        last = tuple(sorted({tokens(a[1])[-1] for a in w[5] if tokens(a[1])}))
        k = (t, last) if len(t) > 15 else w[0]
        uniq.setdefault(k, w)
    return list(uniq.values()), names


def identify(works):
    """Yazar kayıtlarını kişilere bağlar: aynı isim + aynı kurum (veya ortak çevre)."""
    rec = {}
    for w in works:
        ids = []
        for a in w[5]:
            aid = a[0] or "N:" + key(a[1])
            a[0] = aid
            r = rec.setdefault(aid, {"names": Counter(), "orcid": Counter(), "insts": Counter(), "co": set()})
            r["names"][a[1]] += 1
            if a[2]:
                r["orcid"][a[2]] += 1
            r["insts"].update(a[3])
            ids.append(aid)
        for x in ids:
            rec[x]["co"].update(y for y in ids if y != x)
    u = Union()
    group_orcid = {}

    def orc(x):
        o = rec[x]["orcid"]
        return o.most_common(1)[0][0] if o else None

    for x in rec:
        u.find(x)
        group_orcid[x] = {orc(x)} - {None}

    # Aynı makalede ayrı yazar olarak geçen iki kayıt aynı kişi olamaz.
    apart = defaultdict(set)
    for w in works:
        by_last = defaultdict(set)
        for a in w[5]:
            t = tokens(a[1])
            if t:
                by_last[t[-1]].add(a[0])
        for g in by_last.values():
            if len(g) > 1:
                for x in g:
                    apart[x] |= g - {x}
    members = {x: {x} for x in rec}

    def join(a, b):
        ra, rb = u.find(a), u.find(b)
        if ra == rb:
            return True
        o = group_orcid[ra] | group_orcid[rb]
        if len(o) > 1 or any(apart[m] & members[rb] for m in members[ra]):
            return False
        u.join(ra, rb)
        r = u.find(ra)
        other = rb if r == ra else ra
        members[r] = members[ra] | members[rb]
        group_orcid[r] = o
        members.pop(other, None)
        return True

    by_orcid = defaultdict(list)
    for x in rec:
        if orc(x):
            by_orcid[orc(x)].append(x)
    for g in by_orcid.values():
        for y in g[1:]:
            join(g[0], y)
    by_name = defaultdict(list)
    for x, r in rec.items():
        n = r["names"].most_common(1)[0][0]
        r["name"] = n
        r["tok"] = tokens(n)
        if has_full_given(n):
            by_name[key(n)].append(x)
    for g in by_name.values():
        g.sort(key=lambda x: -sum(rec[x]["names"].values()))
        for i, x in enumerate(g[:60]):
            for y in g[i + 1:60]:
                if set(rec[x]["insts"]) & set(rec[y]["insts"]) or len(rec[x]["co"] & rec[y]["co"]) >= 2:
                    join(x, y)
    # "A. D. Güçlü" -> aynı kurumdaki tek uyumlu tam isim.
    by_last_inst = defaultdict(set)
    for x, r in rec.items():
        for i in r["insts"]:
            if len(r["tok"]) >= 2:
                by_last_inst[(r["tok"][-1], i)].add(x)
    for x, r in sorted(rec.items()):
        if len(r["tok"]) < 2:
            continue
        full = has_full_given(r["tok"])
        cands = set()
        for i in r["insts"]:
            for y in by_last_inst[(r["tok"][-1], i)]:
                if y != x and has_full_given(rec[y]["tok"]) and compatible(r["tok"], rec[y]["tok"]):
                    cands.add(u.find(y))
        cands.discard(u.find(x))
        if len(cands) == 1 and (not full or len(r["tok"]) > 2 or any(len(rec[m]["tok"]) > 2 for m in members[next(iter(cands))])):
            join(x, next(iter(cands)))
    return u, rec


def staff_match(name, pool):
    """pool: [(pid, token listesi)] içinden kadrodaki isme uyan tek kişi."""
    st = tokens(name)
    forms = [st]
    if len(st) >= 3:
        forms.append(st[:-1])          # evlilik öncesi soyadıyla yayın
        forms.append(st[:-2] + st[-1:])
    exact = {p for p, ts in pool if any(t == st for t in ts)}
    if exact:
        return exact
    for f in forms:
        if len(f) < 2:
            continue
        hit = {p for p, ts in pool if any(compatible(f, t) for t in ts)}
        if hit:
            return hit if len(hit) == 1 else set()
    return set()


def build(data, config, out):
    conf = json.loads(config.read_text("utf-8"))
    unis = conf["universities"]
    ids = json.loads((data / "institutions.json").read_text("utf-8"))
    prog = json.loads((data / "progress.json").read_text("utf-8")) if (data / "progress.json").exists() else {}
    by_oa = {ids[u["id"]]["id"]: u for u in unis if u["id"] in ids}
    works, inst_names = load(data, {x: v["id"] for v in ids.values() for x in v.get("also", [])})
    u, rec = identify(works)
    this_year = dt.date.today().year

    P = {}
    for wi, w in enumerate(works):
        seen = {}
        for a in w[5]:
            pid = u.find(a[0])
            p = P.setdefault(pid, {"names": Counter(), "orcid": Counter(), "works": [], "iy": defaultdict(Counter), "phys": Counter(), "co": Counter(), "oa": set()})
            p["names"][a[1]] += 1
            if a[0].startswith("A"):
                p["oa"].add(a[0])
            if a[2]:
                p["orcid"][a[2]] += 1
            if pid not in seen:
                p["works"].append(wi)
            for i in a[3]:
                p["iy"][w[3] or 0][i] += 1
            for i in a[4]:
                p["phys"][i] = max(p["phys"][i], w[3] or 0)
            seen[pid] = 1
        for x in seen:
            P[x]["co"].update(y for y in seen if y != x)

    def best_name(p):
        # En sık yazım; eşitlikte daha uzun (tam) olan.
        full = {n: c for n, c in p["names"].items() if has_full_given(n)} or p["names"]
        return max(full.items(), key=lambda kv: (kv[1], len(kv[0]), kv[0]))[0]

    umb = {i for i, (n, _) in inst_names.items() if fold(n) in UMBRELLA}
    for pid, p in P.items():
        p["name"] = best_name(p)
        yrs = [y for y in p["iy"] if p["iy"][y]]
        p["last"] = max((works[i][3] or 0) for i in p["works"])
        p["first"] = min((works[i][3] or 0) for i in p["works"])
        c = Counter()
        if yrs:
            top = max(yrs)
            for y in yrs:
                if y > top - RECENT:
                    for i, n in p["iy"][y].items():
                        c[i] += n * (3 if y == top else 1)
        p["insts"] = [i for i, n in c.most_common() if i not in umb][:3]
        p["staff"] = {}

    # Kadro listelerini makale yazarlarıyla eşleştir.
    last_index = defaultdict(set)
    for pid, p in P.items():
        for n in p["names"]:
            t = tokens(n)
            if t:
                last_index[t[-1]].add(pid)
    rosters, forced = {}, {}
    for uni in unis:
        oa = ids.get(uni["id"], {}).get("id")
        rows = []
        for s in uni["staff"]:
            t = tokens(s["name"])
            cand = set().union(*(last_index[x] for x in t[1:]))
            cand = {c for c in cand if any(oa in P[c]["iy"][y] for y in P[c]["iy"])}
            hit = staff_match(s["name"], [(c, [tokens(n) for n in P[c]["names"]]) for c in cand])
            pid = max(hit, key=lambda c: (len(P[c]["works"]), c)) if hit else None
            rows.append((s, pid))
            if pid:
                P[pid]["staff"][uni["id"]] = s
                forced[pid] = s["name"]
                P[pid]["insts"] = [oa] + [i for i in P[pid]["insts"] if i != oa][:2]
        rosters[uni["id"]] = rows
    for pid, n in forced.items():
        P[pid]["name"] = n

    members = defaultdict(set)  # izlenen kurumun şu anki fizikçileri
    core = set()
    for pid, p in P.items():
        for i in p["insts"]:
            if i in by_oa:
                recent = p["phys"].get(i, 0) >= this_year - RECENT
                if by_oa[i]["id"] in p["staff"] or (recent and len(p["works"]) >= MIN_PAPERS):
                    members[i].add(pid)
        if p["staff"] or (p["phys"] and any(i in by_oa for i in p["phys"]) and len(p["works"]) >= MIN_PAPERS):
            core.add(pid)
    core |= set().union(*members.values()) if members else set()

    # Dış kimlik: OpenAlex numarası (kalıcı bağlantı için); canlı sayfayla aynı biçim.
    def ext(pid):
        return min(P[pid]["oa"], key=lambda a: (int(a[1:]) if a[1:].isdigit() else 0)) if P[pid]["oa"] else "N" + format(zlib.crc32(pid.encode()), "08x")

    E = {pid: ext(pid) for pid in P}
    inst_list, inst_no = [], {}

    def ino(i):
        if i not in inst_no:
            n = inst_names.get(i, [i, None])
            t = by_oa.get(i)
            inst_no[i] = len(inst_list)
            inst_list.append([i, t["name"] if t else n[0], n[1], t["id"] if t else None])
        return inst_no[i]

    for i in by_oa:
        ino(i)

    if out.exists():
        shutil.rmtree(out)
    (out / "p").mkdir(parents=True)
    (out / "i").mkdir()
    shards = defaultdict(dict)
    index, alias = [], {}

    for pid in sorted(core, key=lambda x: (-len(P[x]["works"]), x)):
        p = P[pid]
        mine = set(p["insts"])
        order = sorted(p["co"], key=lambda c: (-p["co"][c], -P[c]["last"], P[c]["name"]))
        pos = {c: n for n, c in enumerate(order)}
        last_shared = Counter()
        for wi in p["works"]:
            for a in works[wi][5]:
                c = u.find(a[0])
                last_shared[c] = max(last_shared[c], works[wi][3] or 0)
        contacts, inst_c, inst_w = [], Counter(), defaultdict(set)
        for c in order:
            q = P[c]
            contacts.append([E[c], q["name"], [ino(i) for i in q["insts"]], p["co"][c], last_shared[c], 1 if mine & set(q["insts"]) else 0])
        for wi in p["works"]:
            on = {i for a in works[wi][5] if u.find(a[0]) != pid for i in a[3] if i not in umb}
            for i in on:
                inst_w[i].add(wi)
        for c in order:
            for i in P[c]["insts"]:
                inst_c[i] += 1
        insts = sorted(inst_w, key=lambda i: (-len(inst_w[i]), -inst_c[i], i))[:200]
        ps = sorted(p["works"], key=lambda wi: (-(works[wi][3] or 0), -works[wi][4]))
        papers = []
        for wi in ps[:MAX_PAPERS]:
            w = works[wi]
            papers.append([w[2], w[3], w[1], w[4], sorted({pos[c] for c in (u.find(a[0]) for a in w[5]) if c != pid}), w[0]])
        # Aynı bölümde olup ortak makalesi olmayanlardan ortak tanıdığı en çok olanlar.
        # Kalan meslektaşları sayfa, kurum dosyasındaki listeden tamamlar.
        near = Counter()
        homes = [i for i in p["insts"] if i in by_oa]
        for c in p["co"]:
            for i in homes:
                near.update(P[c]["co"].keys() & members[i])
        colleagues = [[E[d], n] for d, n in near.most_common() if d != pid and d not in p["co"]][:MAX_COLLEAGUES]
        prof = [{"uni": k, **v} for k, v in p["staff"].items()]
        for k, v in p["staff"].items():
            h = next(x for x in unis if x["id"] == k)["head"]
            if h and key(h["name"]) == key(v["name"]):
                prof[[q["uni"] for q in prof].index(k)]["head"] = h["role"]
        e = E[pid]
        shards[zlib.crc32(e.encode()) % SHARDS][e] = {
            "name": p["name"], "variants": sorted(n for n in p["names"] if n != p["name"])[:8],
            "orcid": p["orcid"].most_common(1)[0][0] if p["orcid"] else None,
            "oa": sorted(p["oa"]), "insts": [ino(i) for i in p["insts"]], "years": [p["first"], p["last"]],
            "n": len(p["works"]), "profiles": prof, "contacts": contacts,
            "near": colleagues,
            "inst_links": [[ino(i), len(inst_w[i]), inst_c[i]] for i in insts], "papers": papers}
        index.append([e, p["name"], [ino(i) for i in p["insts"]][:2], len(p["works"]), 1 if p["staff"] else 0])
        for o in p["oa"]:
            if o != e:
                alias[o] = e

    summary = []
    for uni in unis:
        oa = ids.get(uni["id"], {}).get("id")
        rows, matched = [], set()
        for s, pid in rosters[uni["id"]]:
            matched.add(pid)
            rows.append([E[pid] if pid else None, s["name"], s.get("title"), s.get("url"), len(P[pid]["works"]) if pid else 0])
        auto = [[E[x], P[x]["name"], len(P[x]["works"]), P[x]["last"]] for x in sorted(members.get(oa, ()), key=lambda x: (-len(P[x]["works"]), P[x]["name"])) if x not in matched]
        links = Counter()
        for x in members.get(oa, ()):
            for c, n in P[x]["co"].items():
                for i in P[c]["insts"]:
                    if i != oa:
                        links[i] += 1
        hp = None
        if uni["head"]:
            k = key(uni["head"]["name"])
            hp = next((r[0] for r in rows if key(r[1]) == k), None)
        d = {k: uni[k] for k in ("id", "name", "short", "country", "rank", "urap", "head", "head_page", "staff_source", "staff_note")}
        d.update(oa=oa, ror=ids.get(uni["id"], {}).get("ror"), head_pid=hp, staff=rows, others=auto, links=[[ino(i), n] for i, n in links.most_common(40)])
        (out / "i" / f"{uni['id']}.json").write_text(json.dumps(d, ensure_ascii=False, separators=(",", ":")), "utf-8")
        summary.append({"id": uni["id"], "oa": oa, "name": uni["name"], "short": uni["short"], "country": uni["country"], "rank": uni["rank"], "urap": uni["urap"], "aliases": uni["aliases"], "n": len(rows) + len(auto)})
    for s in range(SHARDS):
        (out / "p" / f"{s}.json").write_text(json.dumps(shards.get(s, {}), ensure_ascii=False, separators=(",", ":")), "utf-8")

    def dump(name, obj):
        (out / name).write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), "utf-8")

    dump("insts.json", inst_list)
    dump("index.json", {"people": index, "alias": alias})
    dump("meta.json", {"universities": summary, "shards": SHARDS, "works": len(works), "people": len(index), "progress": prog,
                       "checked": conf["checked"], "ranking_source": conf["ranking_source"], "turkey_source": conf["turkey_source"], "built": dt.date.today().isoformat()})
    print(f"{len(works)} makale, {len(P)} yazar, {len(index)} kişi sayfası; kadro eşleşmesi "
          f"{sum(1 for r in rosters.values() for x in r if x[1])}/{sum(len(r) for r in rosters.values())}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data")
    ap.add_argument("--config", default="config/universities.json")
    ap.add_argument("--out", default="site/data")
    a = ap.parse_args()
    build(Path(a.data), Path(a.config), Path(a.out))

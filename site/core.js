// Saf işlevler: hem sayfa hem testler kullanır.
const MAP = { ı: 'i', İ: 'i', ł: 'l', Ł: 'l', ø: 'o', Ø: 'o', đ: 'd', Đ: 'd', ß: 'ss', æ: 'ae', Æ: 'ae' };
export const fold = s => (s || '').replace(/[ıİłŁøØđĐßæÆ]/g, c => MAP[c]).normalize('NFKD').replace(/\p{M}/gu, '').toLowerCase();
export const tokens = s => fold(s).replace(/['’`]/g, '').split(/[^a-z0-9]+/).filter(Boolean);
export const key = s => tokens(s).join(' ');

const CRC = Array.from({ length: 256 }, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1; return n >>> 0; });
export const crc32 = s => { let c = 0xffffffff; for (const b of new TextEncoder().encode(s)) c = CRC[(c ^ b) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };

// Bağ türü: aynı kurum + makale, farklı kurum + makale, aynı kurum + makale yok.
export const TYPES = {
  both: { label: 'Aynı kurum, ortak makale var', color: '--c-both' },
  far: { label: 'Farklı kurum, ortak makale var', color: '--c-far' },
  near: { label: 'Aynı kurum, ortak makale yok', color: '--c-near' },
};
export const typeOf = (papers, same) => papers > 0 ? (same ? 'both' : 'far') : 'near';

export function searchPeople(people, q, limit = 40) {
  const t = tokens(q);
  if (!t.length) return [];
  const full = t.join(' '), hits = [];
  for (const p of people) {
    const n = p.tok || (p.tok = tokens(p.name));
    let ok = true, score = 0;
    for (const x of t) {
      if (n.includes(x)) score += 2;
      else if (n.some(y => y.startsWith(x))) score += 1;
      else if (x.length > 1 && x !== t[t.length - 1] && n.some(y => y.length === 1 && x.startsWith(y))) score += 0.2; // baş harf; soyadı için geçmez
      else { ok = false; break; }
    }
    if (!ok || !t.some(x => x.length > 1 && n.some(y => y.startsWith(x)))) continue;
    if (n.join(' ') === full) score += 5;
    if (p.staff) score += 1;
    hits.push([score + Math.min(p.n, 300) / 400, p]);
  }
  return hits.sort((a, b) => b[0] - a[0]).slice(0, limit).map(h => h[1]);
}
const STOP = new Set(['universitesi', 'university', 'uni', 'fizik', 'physics', 'bolumu', 'department', 'of', 'the', 'muhendisligi', 'enstitusu', 'institute']);
export function searchUnis(unis, q) {
  let t = tokens(q);
  if (!t.length) return [];
  const useful = t.filter(x => !STOP.has(x));
  if (useful.length) t = useful;
  return unis.map(u => {
    const names = [u.name, u.short, ...u.aliases].map(tokens);
    let s = 0;
    for (const n of names) {
      if (t.every(x => n.includes(x))) s = Math.max(s, n.length === t.length ? 3 : 2);
      else if (t.every(x => x.length > 1 && n.some(y => y.startsWith(x)))) s = Math.max(s, 1);
    }
    return [s, u];
  }).filter(x => x[0]).sort((a, b) => b[0] - a[0]).map(x => x[1]);
}

// Aynı kurumda olup ortak makalesi olmayanlar: kurum listesinden, ortak tanıdığı çok olan önce.
export function colleaguesFrom(rosters, me, contactIds, near) {
  const mutual = new Map(near), skip = new Set([me, ...contactIds]), out = new Map();
  for (const { inst, staff, others } of rosters) {
    const rows = [...staff.map(([id, name, , url]) => ({ id, name, url, staff: 1 })), ...others.map(([id, name]) => ({ id, name, staff: 0 }))];
    for (const r of rows) {
      const k = r.id || 'x' + r.name;
      if (r.id && skip.has(r.id)) continue;
      if (out.has(k)) out.get(k).insts.push(inst);
      else out.set(k, { ...r, insts: [inst], papers: 0, mutual: mutual.get(r.id) || 0, type: 'near' });
    }
  }
  return [...out.values()].sort((a, b) => b.mutual - a.mutual || b.staff - a.staff || a.name.localeCompare(b.name, 'tr'));
}

const short = x => (x || '').split('/').pop();
export const MAX_AUTHORS = 30;
// OpenAlex'in canlı yanıtını, hazır kişi dosyalarıyla aynı yapıya çevirir.
export function fromWorks(author, works, resolve = x => x) {
  const me = short(author.id), myName = key(author.display_name);
  const mine = (author.last_known_institutions || []).map(i => ({ oa: short(i.id), name: i.display_name }));
  const insts = new Map(), people = new Map(), papers = [], links = new Map(), seen = new Set();
  let skipped = 0;
  for (const w of works) {
    const au = w.authorships || [];
    if (au.length > MAX_AUTHORS) { skipped++; continue; }
    const tk = tokens(w.title).join('');
    if (tk.length > 15 && seen.has(tk)) continue;
    seen.add(tk);
    const paper = { title: w.title, year: w.publication_year, doi: (w.doi || '').replace('https://doi.org/', ''), cites: w.cited_by_count || 0, id: short(w.id), who: [] };
    const on = new Set();
    for (const a of au) {
      const id = short(a.author?.id), name = a.author?.display_name || a.raw_author_name;
      if (!name || id === me || key(name) === myName) continue;
      // Aynı isim tek kişi sayılır; site bağları makaledeki isme göre kurar.
      const k = key(name);
      const c = people.get(k) || { id: resolve(id), name, papers: 0, last: 0, iy: 0, insts: [] };
      if (!paper.who.includes(c)) { c.papers++; paper.who.push(c); }
      c.last = Math.max(c.last, w.publication_year || 0);
      const list = (a.institutions || []).map(i => ({ oa: short(i.id), name: i.display_name }));
      if (list.length && (w.publication_year || 0) > c.iy) { c.iy = w.publication_year; c.insts = list; }
      for (const i of list) { insts.set(i.oa, i); on.add(i.oa); }
      people.set(k, c);
    }
    for (const i of on) links.set(i, (links.get(i) || 0) + 1);
    papers.push(paper);
  }
  const own = new Set(mine.map(i => i.oa));
  const contacts = [...people.values()].map(c => ({ ...c, ref: c, same: c.insts.some(i => own.has(i.oa)) }))
    .sort((a, b) => b.papers - a.papers || b.last - a.last || a.name.localeCompare(b.name, 'tr'));
  const at = new Map(contacts.map((c, i) => [c.ref, i]));
  for (const p of papers) p.who = p.who.map(c => at.get(c));
  for (const c of contacts) { c.type = typeOf(c.papers, c.same); delete c.ref; delete c.iy; }
  return {
    id: me, name: author.display_name, live: true, orcid: short(author.orcid) || null, oa: [me], insts: mine, profiles: [], variants: [],
    n: papers.length, skipped, contacts, colleagues: [],
    links: [...links].map(([oa, n]) => ({ ...insts.get(oa), n })).sort((a, b) => b.n - a.n), papers,
  };
}

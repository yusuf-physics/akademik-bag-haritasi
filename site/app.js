import { colleaguesFrom, fold, tokens, crc32, TYPES, typeOf, searchPeople, searchUnis, fromWorks } from './core.js';

const $ = (s, r = document) => r.querySelector(s);
const app = $('#app');
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const safe = u => /^https?:\/\//i.test(u || '') ? esc(u) : '#';
const nf = new Intl.NumberFormat('tr-TR');
const cache = new Map();
const load = p => { if (!cache.has(p)) cache.set(p, fetch('data/' + p).then(r => { if (!r.ok) throw Error(r.status); return r.json(); }).catch(e => { cache.delete(p); throw e; })); return cache.get(p); };

let DB, turn = 0;
async function boot() {
  const [meta, insts, idx] = await Promise.all([load('meta.json'), load('insts.json'), load('index.json')]);
  const I = insts.map(([oa, name, cc, uni]) => ({ oa, name, cc, uni }));
  DB = { meta, I, byUni: new Map(meta.universities.map(u => [u.id, u])), byOa: new Map(meta.universities.map(u => [u.oa, u])), alias: idx.alias,
    people: idx.people.map(([id, name, i, n, staff]) => ({ id, name, insts: i.map(x => I[x]), n, staff })) };
  DB.ids = new Set(DB.people.map(p => p.id));
  const pr = meta.progress || {};
  const part = pr.total && pr.complete < pr.total ? ` Veri henüz eksik: üniversite ve yıl dilimlerinin %${Math.floor(100 * pr.complete / pr.total)} kadarı tam tarandı, bağ sayıları gerçekte daha yüksek olabilir.` : '';
  $('#foot').innerHTML = `${nf.format(meta.works)} makale, ${nf.format(meta.people)} kişi.${part} Son güncelleme: ${esc(meta.built)}. Kaynak: <a href="https://openalex.org">OpenAlex</a> ve bölüm web sayfaları.`;
}
const resolve = id => DB.alias[id] || id;

/* ---- OpenAlex canlı sorgu ---- */
async function oa(path) {
  const r = await fetch('https://api.openalex.org/' + path);
  if (r.status === 429) throw Error('Canlı arama için bugünkü ücretsiz sorgu hakkı doldu. Yarın yeniden deneyin.');
  if (!r.ok) throw Error('OpenAlex şu anda yanıt vermiyor.');
  return r.json();
}
async function livePerson(id) {
  const a = await oa(`authors/${encodeURIComponent(id)}`);
  // Anahtarsız kullanımda yalnızca ilk sayfa açık: en yeni 100 yayın.
  const d = await oa(`works?filter=author.id:${encodeURIComponent(id)}&sort=publication_date:desc&per_page=100&select=id,doi,title,publication_year,cited_by_count,authorships`);
  return fromWorks(a, d.results, resolve);
}

/* ---- Ortak parçalar ---- */
const instHref = i => '#/kurum/' + encodeURIComponent(i.uni || DB.byOa.get(i.oa)?.id || i.oa);
const instName = i => DB.byOa.get(i.oa)?.name || i.name;
const instLinks = l => l.length ? l.map(i => `<a href="${instHref(i)}">${esc(instName(i))}</a>`).join(', ') : 'Kurum bilgisi yok';
const personHref = id => '#/kisi/' + encodeURIComponent(id);

function searchBox(host, value = '', focus = false) {
  host.innerHTML = `<form class="search" role="search"><input type="search" role="combobox" aria-expanded="false" aria-controls="sug" aria-autocomplete="list" autocomplete="off" spellcheck="false" placeholder="İsim veya üniversite arayın" aria-label="İsim veya üniversite arayın"><ul class="sug" id="sug" role="listbox" hidden></ul></form>`;
  const f = $('form', host), inp = $('input', host), ul = $('ul', host);
  let items = [], sel = -1;
  inp.value = value;
  const close = () => { ul.hidden = true; inp.setAttribute('aria-expanded', 'false'); inp.removeAttribute('aria-activedescendant'); sel = -1; };
  const mark = () => { [...ul.children].forEach((li, i) => li.setAttribute('aria-selected', i === sel)); if (sel >= 0) { inp.setAttribute('aria-activedescendant', 's' + sel); ul.children[sel].scrollIntoView({ block: 'nearest' }); } };
  const draw = () => {
    const q = inp.value.trim();
    if (q.length < 2) return close();
    items = [...searchUnis(DB.meta.universities, q).slice(0, 4).map(u => ({ h: '#/kurum/' + u.id, a: u.name, b: 'Fizik bölümü' })),
      ...searchPeople(DB.people, q, 8).map(p => ({ h: personHref(p.id), a: p.name, b: p.insts.map(instName).join(', ') || 'Kurum bilgisi yok' }))];
    if (!items.length) return close();
    ul.innerHTML = items.map((x, i) => `<li role="option" id="s${i}" aria-selected="false" data-i="${i}">${esc(x.a)}<small>${esc(x.b)}</small></li>`).join('');
    ul.hidden = false; sel = -1; inp.setAttribute('aria-expanded', 'true');
  };
  const go = h => { close(); inp.blur(); location.hash = h; };
  inp.oninput = draw;
  inp.onkeydown = e => {
    if (e.key === 'Escape') close();
    if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && !ul.hidden) { e.preventDefault(); sel = (sel + (e.key === 'ArrowDown' ? 1 : items.length)) % items.length; if (sel < 0) sel = 0; mark(); }
  };
  inp.onblur = () => setTimeout(close, 150);
  ul.onmousedown = e => { const li = e.target.closest('li'); if (li) { e.preventDefault(); go(items[li.dataset.i].h); } };
  f.onsubmit = e => { e.preventDefault(); if (sel >= 0) go(items[sel].h); else if (inp.value.trim()) go('#/ara/' + encodeURIComponent(inp.value.trim())); };
  if (focus && matchMedia('(hover:hover)').matches) inp.focus();
}

/* ---- Sayfalar ---- */
function home() {
  app.innerHTML = `<section class="home"><h1>Fizikte kim kimi tanıyor?</h1><div id="hs" style="display:contents"></div><p class="muted">Bir fizikçinin ya da üniversitenin adını yazın.</p></section>
  <h2>Türkiye <span class="muted small">${esc(DB.meta.turkey_source)} sırasıyla</span></h2><ul class="unis" id="tr"></ul><h2>Dünya <span class="muted small">${esc(DB.meta.ranking_source)} sırasıyla</span></h2><ul class="unis" id="w"></ul>`;
  searchBox($('#hs'), '', true);
  const li = u => `<li><a href="#/kurum/${u.id}">${esc(u.name)}</a></li>`;
  $('#tr').innerHTML = DB.meta.universities.filter(u => !u.rank).map(li).join('');
  $('#w').innerHTML = DB.meta.universities.filter(u => u.rank).map(li).join('');
}

const personRow = (p, right) => `<li class="row"><a href="${personHref(p.id)}">${esc(p.name)}</a><span class="r muted">${right}</span><span class="sub">${instLinks(p.insts)}</span></li>`;
async function results(q, my) {
  const us = searchUnis(DB.meta.universities, q), ps = searchPeople(DB.people, q, 60);
  if (us.length === 1 && !ps.length) return location.replace('#/kurum/' + us[0].id);
  app.innerHTML = `<div class="head"><h1>“${esc(q)}” için sonuçlar</h1></div>
  ${us.length ? `<h2>Kurumlar</h2><ul class="unis">${us.map(u => `<li><a href="#/kurum/${u.id}">${esc(u.name)}</a></li>`).join('')}</ul>` : ''}
  ${ps.length ? `<h2>Kişiler</h2><ul class="list plain">${ps.map(p => personRow(p, nf.format(p.n) + ' makale')).join('')}</ul>` : ''}
  <section id="live"></section>`;
  const live = $('#live');
  const run = async () => {
    live.innerHTML = '<p class="muted">Diğer akademisyenler aranıyor…</p>';
    try {
      const d = await oa(`authors?search=${encodeURIComponent(q)}&per_page=20&select=id,display_name,works_count,last_known_institutions`);
      if (my !== turn) return;
      const seen = new Set(ps.map(p => p.id));
      const l = d.results.map(a => ({ id: resolve(a.id.split('/').pop()), name: a.display_name, n: a.works_count, insts: (a.last_known_institutions || []).map(i => ({ oa: i.id.split('/').pop(), name: i.display_name })) })).filter(p => !seen.has(p.id));
      live.innerHTML = l.length ? `<h2>Bu bölümlerin dışındakiler</h2><ul class="list plain">${l.map(p => personRow(p, nf.format(p.n) + ' yayın')).join('')}</ul>` : `<p class="muted">${ps.length || us.length ? 'Başka kimse bulunamadı.' : 'Bu adla kimse bulunamadı. Yazımı kontrol edin ya da yalnızca soyadını deneyin.'}</p>`;
    } catch (e) { if (my === turn) live.innerHTML = `<p class="note">${esc(e.message)}</p>`; }
  };
  const found = us.length || ps.some(p => tokens(q).every(x => p.tok.includes(x)));
  if (found) { live.innerHTML = '<p class="more"><button>Tüm akademisyenlerde ara</button></p>'; $('button', live).onclick = run; } else run();
}

function unpack(id, d) {
  const inst = l => l.map(i => DB.I[i]);
  const contacts = d.contacts.map(([cid, name, i, papers, last, same]) => ({ id: cid, name, insts: inst(i), papers, last, type: typeOf(papers, same) }));
  return { id, ...d, insts: inst(d.insts), contacts,
    links: d.inst_links.map(([i, n]) => ({ ...DB.I[i], n })),
    papers: d.papers.map(([title, year, doi, cites, who, wid]) => ({ title, year, doi, cites, who, id: wid })) };
}

function graph(p) {
  const small = innerWidth < 820, top = p.contacts.slice(0, small ? 22 : 34), near = p.colleagues.filter(c => c.id).slice(0, small ? 6 : 10);
  const nodes = [...['both', 'far'].flatMap(t => top.filter(c => c.type === t)), ...near];
  if (!nodes.length) return '';
  const max = Math.max(...top.map(c => c.papers), 1), S = 640, C = S / 2;
  const cut = (s, n) => s.length > n ? s.slice(0, n - 1) + '…' : s;
  const dots = [];
  nodes.forEach((c, i) => {
    const a = (i / nodes.length) * 2 * Math.PI - Math.PI / 2, near = c.type === 'near';
    const r = near ? 190 : 95 + 95 * (1 - Math.sqrt(c.papers / max)), x = C + r * Math.cos(a), y = C + r * Math.sin(a);
    const left = Math.cos(a) < -1e-9, deg = a * 180 / Math.PI + (left ? 180 : 0), lx = C + (r + 13) * Math.cos(a), ly = C + (r + 13) * Math.sin(a);
    const size = near ? 5 : 4.5 + 5 * Math.sqrt(c.papers / max);
    const tip = near ? `${c.name}: ${TYPES.near.label.toLocaleLowerCase('tr')}` : `${c.name}: ${c.papers} ortak makale`;
    dots.push(`<a href="${personHref(c.id)}" class="t-${c.type}"><title>${esc(tip)}</title><line class="ln" x1="${C}" y1="${C}" x2="${x}" y2="${y}" stroke="var(--c)" stroke-width="${near ? 1.5 : 1.5 + 2.5 * c.papers / max}" ${near ? 'stroke-dasharray="4 4"' : ''}/><circle cx="${x}" cy="${y}" r="${size}" fill="${near ? 'var(--bg)' : 'var(--c)'}" stroke="${near ? 'var(--c)' : 'var(--bg)'}" stroke-width="2"/><text x="${lx}" y="${ly}" dy=".35em" text-anchor="${left ? 'end' : 'start'}" transform="rotate(${deg} ${lx} ${ly})">${esc(cut(c.name, 19))}</text></a>`);
  });
  return `<div class="graph"><svg viewBox="0 0 ${S} ${S}" role="group" aria-label="${esc(p.name)} için bağ haritası">${dots.join('')}<circle cx="${C}" cy="${C}" r="9" fill="var(--ink)" stroke="var(--bg)" stroke-width="3"/><text class="me" x="${C}" y="${C + 28}" text-anchor="middle" stroke="var(--bg)" stroke-width="5" paint-order="stroke">${esc(p.name)}</text></svg><p class="muted small">Merkeze yakın olanlarla daha çok ortak makale var. ${p.contacts.length > top.length ? `En güçlü ${top.length} makale bağı gösteriliyor.` : ''}</p></div>`;
}

const paperLink = w => `<a href="${w.doi ? 'https://doi.org/' + encodeURI(w.doi) : 'https://openalex.org/' + esc(w.id)}" target="_blank" rel="noopener">${esc(w.title || 'Başlıksız')}</a>`;

async function person(id, my) {
  const real = resolve(id);
  let p;
  if (DB.ids.has(real)) {
    const d = (await load(`p/${crc32(real) % DB.meta.shards}.json`))[real];
    p = unpack(real, d);
    const homes = p.insts.map(i => ({ i, u: DB.byOa.get(i.oa) })).filter(x => x.u);
    const rosters = await Promise.all(homes.map(async x => ({ inst: x.i, ...(await load(`i/${x.u.id}.json`)) })));
    p.colleagues = colleaguesFrom(rosters, real, p.contacts.map(c => c.id), d.near);
  } else if (/^A\d+$/.test(real)) {
    app.innerHTML = '<p class="muted pad">Makaleleri OpenAlex’ten getiriliyor…</p>';
    p = await livePerson(real);
  } else throw Error('Bu kişi için kayıt bulunamadı.');
  if (my !== turn) return;
  document.title = p.name + ' · Akademik Bağ Haritası';
  const cv = p.profiles.filter(x => x.url).map(x => [x.url, /avesis|akademik\.gtu|unisis/.test(x.url) ? 'Özgeçmiş ve kurum sayfası' : 'Kişisel sayfa']);
  if (p.orcid) cv.push(['https://orcid.org/' + p.orcid, 'ORCID özgeçmişi']);
  if (p.oa[0]) cv.push(['https://openalex.org/' + p.oa[0], 'Tüm yayınları']);
  cv.push(['https://scholar.google.com/citations?view_op=search_authors&mauthors=' + encodeURIComponent(p.name), 'Google Akademik’te ara']);
  const role = p.profiles.map(x => [x.title, x.head].filter(Boolean).join(', ')).filter(Boolean).join('; ');
  const all = [...p.contacts, ...p.colleagues], count = t => all.filter(c => c.type === t).length;
  app.innerHTML = `<div class="head"><h1>${esc(p.name)}</h1><p>${role ? esc(role) + ' · ' : ''}${instLinks(p.insts)}</p>
    <p class="muted small">${nf.format(p.n)} makale${p.years ? `, ${p.years[0]}–${p.years[1]}` : ''}; ${nf.format(p.contacts.length)} ortak yazar${p.variants?.length ? `. Makalelerde şu yazımlarla da geçiyor: ${esc(p.variants.join('; '))}` : ''}</p>
    <ul class="links">${cv.map(([u, t]) => `<li><a href="${safe(u)}" target="_blank" rel="noopener">${esc(t)}</a></li>`).join('')}</ul>
    ${p.live ? '<p class="note">Bu kişi izlenen bölümlerin dışında. Sayfa en yeni 100 yayınından anlık hazırlandı; aynı kurumdaki makalesiz bağlar gösterilmez.</p>' : ''}</div>
    <h2>Tanıdığı kişiler</h2><div class="two"><div><div class="filters">${Object.entries(TYPES).filter(([t]) => count(t)).map(([t, x]) => `<button class="t-${t}" data-t="${t}" aria-pressed="false"><span class="dot"></span>${x.label} (${nf.format(count(t))})</button>`).join('')}</div>
    ${all.length > 15 ? '<input class="f" type="search" placeholder="Bu listede isim veya kurum süz" aria-label="Bu listede isim veya kurum süz">' : ''}<ul class="list" id="cl"></ul><p class="more" id="cm"></p></div>${graph(p)}</div>
    <h2>Bağlı olduğu kurumlar</h2><ul class="list plain" id="il"></ul><p class="more" id="im"></p>
    <h2>Makaleleri</h2><ul class="list plain" id="pl"></ul><p class="more" id="pm"></p>`;
  let type = null, needle = [], shown = 30;
  const cl = $('#cl');
  const draw = () => {
    const l = all.filter(c => (!type || c.type === type) && needle.every(x => fold(c.name + ' ' + c.insts.map(instName).join(' ')).includes(x)));
    cl.innerHTML = l.slice(0, shown).map(c => `<li class="row t-${c.type}"><span class="dot" role="img" aria-label="${TYPES[c.type].label}"></span>${c.id ? `<a href="${personHref(c.id)}">${esc(c.name)}</a>` : `<a href="#/ara/${encodeURIComponent(c.name)}">${esc(c.name)}</a>`}<span class="r">${c.papers ? `<button data-k="${p.contacts.indexOf(c)}" aria-expanded="false">${c.papers} ortak makale</button>` : `<span class="muted">${c.mutual ? c.mutual + ' ortak tanıdık' : 'aynı bölüm'}</span>`}</span><span class="sub">${instLinks(c.insts)}${c.last ? ` · son ${c.last}` : ''}</span></li>`).join('') || '<li class="muted">Eşleşen kimse yok.</li>';
    $('#cm').innerHTML = l.length > shown ? `<button>${nf.format(l.length - shown)} kişi daha</button>` : '';
    const b = $('#cm button'); if (b) b.onclick = () => { shown += 100; draw(); };
  };
  document.querySelectorAll('.filters button').forEach(b => b.onclick = () => { type = type === b.dataset.t ? null : b.dataset.t; shown = 30; document.querySelectorAll('.filters button').forEach(x => x.setAttribute('aria-pressed', x.dataset.t === type)); draw(); });
  const f = $('input.f'); if (f) f.oninput = () => { needle = tokens(f.value); shown = 30; draw(); };
  cl.onclick = e => {
    const b = e.target.closest('button[data-k]'); if (!b) return;
    const row = b.closest('li'), old = $('.shared', row);
    b.setAttribute('aria-expanded', !old);
    if (old) return old.remove();
    const w = p.papers.filter(x => x.who.includes(+b.dataset.k)), c = p.contacts[+b.dataset.k];
    row.insertAdjacentHTML('beforeend', `<ul class="shared">${w.map(x => `<li>${paperLink(x)} (${x.year})</li>`).join('')}${w.length < c.papers ? `<li class="muted">${c.papers - w.length} eski makale daha</li>` : ''}</ul>`);
  };
  draw();
  pager($('#il'), $('#im'), p.links, 10, i => `<li class="row"><a href="${instHref(i)}">${esc(instName(i))}</a><span class="r">${i.n} makale</span></li>`);
  pager($('#pl'), $('#pm'), p.papers, 15, w => `<li class="row"><span>${paperLink(w)}</span><span class="r">${w.year || ''}</span><span class="sub">${w.who.length ? `${w.who.slice(0, 6).map(i => esc(p.contacts[i].name)).join(', ')}${w.who.length > 6 ? ` ve ${w.who.length - 6} kişi` : ''}` : 'Tek yazarlı'}${w.cites ? ` · ${nf.format(w.cites)} atıf` : ''}</span></li>`);
}
function pager(ul, more, list, n, row) {
  const draw = () => { ul.innerHTML = list.slice(0, n).map(row).join('') || '<li class="muted">Kayıt yok.</li>'; more.innerHTML = list.length > n ? `<button>${nf.format(list.length - n)} tane daha</button>` : ''; const b = $('button', more); if (b) b.onclick = () => { n += 100; draw(); }; };
  draw();
}

async function institution(id, my) {
  const u = DB.byUni.get(id) || DB.byOa.get(id);
  if (!u) return outside(id, my);
  const d = await load(`i/${u.id}.json`);
  if (my !== turn) return;
  document.title = d.name + ' · Akademik Bağ Haritası';
  const h = d.head;
  app.innerHTML = `<div class="head"><h1>${esc(d.name)}</h1><p class="muted">Fizik bölümü${d.rank ? ` · ${esc(DB.meta.ranking_source)} sırası ${d.rank}` : d.urap ? ` · ${esc(DB.meta.turkey_source)} sırası ${d.urap}` : ''}</p></div>
  <div class="boss">${h ? `<span class="muted small">${esc(h.role)}</span><br><b><a href="${d.head_pid ? personHref(d.head_pid) : '#/ara/' + encodeURIComponent(h.name)}">${esc(h.name)}</a></b><br><a class="small" href="${safe(h.source)}" target="_blank" rel="noopener">Kaynak</a> <span class="muted small">(${esc(DB.meta.checked)} tarihinde bakıldı)</span>` : `<span class="muted">Bölüm yöneticisi resmi bir sayfadan doğrulanamadı.</span>${d.head_page ? ` <a href="${safe(d.head_page)}" target="_blank" rel="noopener">Bölüm sayfası</a>` : ''}`}</div>
  ${d.staff.length ? `<h2>Bölüm sayfasındaki çalışanlar (${d.staff.length})</h2>${d.staff_note ? `<p class="note">${esc(d.staff_note)}</p>` : ''}<ul class="list plain" id="st"></ul><p class="more" id="sm"></p>${d.staff_source ? `<p class="small"><a href="${safe(d.staff_source)}" target="_blank" rel="noopener">Listenin kaynağı</a></p>` : ''}` : ''}
  <h2>${d.staff.length ? 'Makalelerinde bu bölümü adres gösteren diğer kişiler' : 'Makalelerinde bu bölümü adres gösterenler'} (${nf.format(d.others.length)})</h2><p class="muted small">Son üç yılın makalelerinden çıkarıldı. Öğrenciler, doktora sonrası araştırmacılar ve ayrılmış olanlar da bulunabilir.</p><ul class="list plain" id="ot"></ul><p class="more" id="om"></p>
  <h2>En çok bağlı olduğu kurumlar</h2><ul class="list plain" id="il"></ul><p class="more" id="im"></p>`;
  if (d.staff.length) pager($('#st'), $('#sm'), d.staff, 60, ([pid, name, title, url, n]) => `<li class="row"><a href="${pid ? personHref(pid) : '#/ara/' + encodeURIComponent(name)}">${esc(name)}</a><span class="r muted">${n ? nf.format(n) + ' makale' : 'eşleşen makale yok'}</span><span class="sub">${[title && esc(title), url && `<a href="${safe(url)}" target="_blank" rel="noopener">Özgeçmiş / sayfa</a>`].filter(Boolean).join(' · ')}</span></li>`);
  pager($('#ot'), $('#om'), d.others, 40, ([pid, name, n, last]) => `<li class="row"><a href="${personHref(pid)}">${esc(name)}</a><span class="r muted">${nf.format(n)} makale</span><span class="sub">son ${last}</span></li>`);
  pager($('#il'), $('#im'), d.links, 15, ([i, n]) => `<li class="row"><a href="${instHref(DB.I[i])}">${esc(instName(DB.I[i]))}</a><span class="r">${nf.format(n)} kişi bağı</span></li>`);
}

async function outside(id, my) {
  if (!/^I\d+$/.test(id)) throw Error('Bu kurum bulunamadı.');
  app.innerHTML = '<p class="muted pad">Kurum bilgisi OpenAlex’ten getiriliyor…</p>';
  const [i, a] = await Promise.all([oa(`institutions/${id}?select=id,display_name,homepage_url`), oa(`authors?filter=last_known_institutions.id:${id},topics.field.id:31&sort=works_count:desc&per_page=100&select=id,display_name,works_count,last_known_institutions`)]);
  if (my !== turn) return;
  document.title = i.display_name + ' · Akademik Bağ Haritası';
  app.innerHTML = `<div class="head"><h1>${esc(i.display_name)}</h1>${i.homepage_url ? `<ul class="links"><li><a href="${safe(i.homepage_url)}" target="_blank" rel="noopener">Web sitesi</a></li></ul>` : ''}<p class="note">Bu kurum henüz ayrıntılı izlenmiyor. Yönetici bilgisi yok; aşağıda fizik alanında yayını olan ve en çok yayın yapan 100 kişi var.</p></div><h2>Fizik alanında yayın yapanlar</h2><ul class="list plain" id="ot"></ul><p class="more" id="om"></p>`;
  pager($('#ot'), $('#om'), a.results, 40, x => `<li class="row"><a href="${personHref(resolve(x.id.split('/').pop()))}">${esc(x.display_name)}</a><span class="r muted">${nf.format(x.works_count)} yayın</span></li>`);
}

async function route() {
  const my = ++turn, [, page, ...rest] = location.hash.split('/');
  let arg = rest.join('/');
  try { arg = decodeURIComponent(arg); } catch { /* bozuk adres olduğu gibi kullanılır */ }
  document.title = 'Akademik Bağ Haritası';
  $('#top').hidden = !page;
  if (page) searchBox($('#topsearch'), page === 'ara' ? arg : '');
  scrollTo(0, 0);
  try {
    if (page === 'kisi') await person(arg, my);
    else if (page === 'kurum') await institution(arg, my);
    else if (page === 'ara') await results(arg, my);
    else home();
    if (page && my === turn) app.focus({ preventScroll: true });
  } catch (e) { if (my === turn) app.innerHTML = `<p class="note" style="margin-top:32px">${esc(e instanceof TypeError ? 'Bağlantı kurulamadı. İnternet bağlantınızı kontrol edip sayfayı yenileyin.' : e.message)}</p>`; console.error(e); }
}
boot().then(() => { addEventListener('hashchange', route); route(); }).catch(e => { console.error(e); app.innerHTML = '<p class="note" style="margin-top:32px">Veri dosyaları yüklenemedi. Sayfayı yenileyin.</p>'; });

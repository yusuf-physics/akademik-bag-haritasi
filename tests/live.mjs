// Gerçek tarayıcı ve gerçek OpenAlex ile duman testi: node tests/live.mjs http://localhost:8000/
import { chromium } from 'playwright-core';
const base = process.argv[2];
const b = await chromium.launch({ channel: 'chrome' });
const p = await b.newPage();
let bad = 0;
p.on('pageerror', e => { bad++; console.log('SAYFA HATASI', e.message); });
p.on('response', async r => { if (r.url().includes('openalex') && !r.ok()) { bad++; console.log(r.status(), r.url(), (await r.text()).slice(0, 300)); } });
async function open(hash, selector) {
  await p.goto(base + hash);
  await p.reload();
  const ok = await p.waitForSelector(selector, { timeout: 45000 }).then(() => true, () => false);
  if (!ok) bad++;
  console.log(ok ? 'TAMAM' : 'BAŞARISIZ', hash, '\n', (await p.locator('#app').innerText()).slice(0, 700), '\n');
}
await open('#/kisi/A5038303597', '#cl .row a');            // hazır kişi: Özgür Akarsu
const other = await p.evaluate(async () => {
  const [ids, links] = [new Set((await (await fetch('data/index.json')).json()).people.map(x => x[0])), [...document.querySelectorAll('#cl .row > a')].map(a => a.hash.split('/').pop())];
  return links.find(x => !ids.has(x));
});
await open('#/kisi/' + other, '#cl .row a');                // kapsam dışı kişi
await open('#/ara/Edward Witten', '#live .row a');          // kapsam dışı arama
await open('#/kurum/I8961855', '#ot .row a');               // kapsam dışı kurum
await b.close();
process.exit(bad ? 1 : 0);

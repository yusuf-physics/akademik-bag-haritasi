import test from 'node:test';
import assert from 'node:assert/strict';
import { colleaguesFrom, crc32, fromWorks, key, searchPeople, searchUnis } from '../site/core.js';

test('Türkçe isimler ve parça numarası Python ile aynı', () => {
  assert.equal(key('İLHAN Işkın'), 'ilhan iskin');
  assert.equal(crc32('A5023888391'), 3076089122);
});
test('arama', () => {
  const people = [{ name: 'Alev Devrim Güçlü', n: 5 }, { name: 'Ali Yılmaz', n: 9 }];
  assert.equal(searchPeople(people, 'guclu dev')[0].name, 'Alev Devrim Güçlü');
  assert.equal(searchPeople(people, 'zzz').length, 0);
  assert.equal(searchPeople([{ name: 'Edward W. Kolb', n: 5 }], 'Edward Witten').length, 0);
  assert.equal(searchPeople([{ name: 'A. D. Güçlü', n: 5 }], 'Alev Güçlü').length, 1);
  const u = [{ id: 'itu', name: 'İstanbul Teknik Üniversitesi', short: 'İTÜ', aliases: [] }, { id: 'iu', name: 'İstanbul Üniversitesi', short: 'İÜ', aliases: [] }];
  assert.deepEqual(searchUnis(u, 'itü').map(x => x.id), ['itu']);
  assert.equal(searchUnis(u, 'istanbul üniversitesi fizik').length, 2);
});
test('canlı kişi: sıralama ve bağ türü', () => {
  const au = (id, n, i) => ({ author: { id: 'https://openalex.org/' + id, display_name: n }, institutions: [{ id: 'https://openalex.org/' + i, display_name: i }] });
  const w = (id, l) => ({ id, title: id, publication_year: 2024, authorships: l });
  const p = fromWorks({ id: 'https://openalex.org/A1', display_name: 'Me Myself', last_known_institutions: [{ id: 'https://openalex.org/I1', display_name: 'I1' }] },
    [w('W1', [au('A1', 'Me Myself', 'I1'), au('A2', 'B Two', 'I1'), au('A3', 'C Three', 'I2')]), w('W2', [au('A1', 'Me Myself', 'I1'), au('A3', 'C Three', 'I2')])]);
  assert.deepEqual(p.contacts.map(c => [c.name, c.papers, c.type]), [['C Three', 2, 'far'], ['B Two', 1, 'both']]);
  assert.deepEqual(p.papers[0].who, [1, 0]);
});
test('meslektaşlar: ortak yazarlar ve kişinin kendisi listelenmez', () => {
  const r = [{ inst: 'I', staff: [['A1', 'Ben', '', ''], [null, 'Yayını Yok', '', '']], others: [['A2', 'Ortak'], ['A3', 'Uzak'], ['A4', 'Yakın']] }];
  assert.deepEqual(colleaguesFrom(r, 'A1', ['A2'], [['A4', 3]]).map(c => [c.name, c.mutual]), [['Yakın', 3], ['Yayını Yok', 0], ['Uzak', 0]]);
});

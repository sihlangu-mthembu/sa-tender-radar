import assert from 'node:assert/strict';
import test from 'node:test';
import { code } from '../src/core/tender-radar-core.mjs';
import { shortlist, site } from '../src/app.mjs';
import { measure, toItems } from '../src/collector.mjs';
import { history } from '../src/history.mjs';
import { cached, clamp, dates, readDays } from '../src/store.mjs';

const soon = (d) => new Date(Date.now() + d * 864e5).toISOString();
const T = (o) => ({ ocid: 'x', day: dates(1)[0], title: 'ERP software', buyer: 'City of Johannesburg', province: 'Gauteng',
  industry_primary: 'ICT & Software', industries_all: 'ICT & Software', closing_date: soon(20), briefing_compulsory: 'No', ...o });

test('saved tenders are scored for the profile; closed ones and ones beyond the CIDB grade are left out', async () => {
  const rows = [T({ ocid: 'good' }), T({ ocid: 'closed', closing_date: soon(-1) }), T({ ocid: 'cidb', cidb_grade: '7GB' }),
    T({ ocid: 'other', industry_primary: 'Catering & Events', industries_all: 'Catering & Events' })];
  const r = await shortlist({}, async () => rows);
  assert.deepEqual(r.shortlist.map((t) => t.ocid), ['good']);
  assert.equal(r.fetched, 4); assert.equal(r.open_count, 3); assert.equal(r.shortlist[0].fit_score, 75);
});
test('days left is worked out today, not when the tender was saved', async () => {
  const r = await shortlist({}, async () => [T({ days_left: 99, closing_date: soon(4.5) })]);
  assert.equal(r.shortlist[0].days_left, 5);
});
test('the number of days is capped', async () => {
  let asked; await shortlist({ days: '9999' }, async (d) => { asked = d.length; return []; }); assert.equal(asked, 15);
  assert.equal(clamp('', 1, 9, 4), 4); assert.equal(clamp('abc', 1, 9, 4), 4);
});
test('a republished tender counts once, as its latest version', async () => {
  const rows = await readDays(['new', 'old'], async (d) => [{ ocid: 'a', from: d }]);
  assert.deepEqual(rows, [{ ocid: 'a', from: 'new' }]);
});
test('history filters and counts', async () => {
  const r = await history({ province: 'gauteng', days: 2 }, async () => [T({}), T({ ocid: 'y', province: 'Limpopo' })]);
  assert.equal(r.matched, 1); assert.equal(r.stored_in_window, 2); assert.equal(r.by_day.at(-1).count, 1);
});
test('only site files are served', async () => {
  for (const p of ['/../store.mjs', '/..%2f..%2fetc/passwd', '/store.mjs', '/assets/nope.js']) assert.equal((await site(p)).statusCode, 404, p);
});
test('collector keeps one row per tender and day, and measures gaps', () => {
  const rows = toItems([T({ published: '2026-12-21T08:00' }), T({ published: '2026-12-21T09:00' }), { title: 'no id' }], '2026-12-22');
  assert.equal(rows.length, 1); assert.equal(rows[0].day, '2026-12-21');
  assert.deepEqual(measure([T({ province: 'National / Unspecified' }), T({ closing_date: '' })], 2),
    { Saved: 2, NotTenders: 0, MunicipalityUnplacedPct: 0, SkippedPages: 2, ProvinceUnknownPct: 50, IndustryOtherPct: 0, NoClosingDatePct: 50 });
});
test('repeat calls do not reach the database again for ten minutes; a failed read is retried', async () => {
  let n = 0; const load = async () => { n++; return []; };
  await cached('d1', load, 1000); await cached('d1', load, 2000); assert.equal(n, 1);
  await cached('d1', load, 700000); assert.equal(n, 2);
  await assert.rejects(cached('d2', async () => { throw new Error('x'); }, 1000)); await cached('d2', load, 1001); assert.equal(n, 3);
});

const classify = async (list) => {
  const real = globalThis.fetch;
  globalThis.fetch = async () => ({ ok: true, json: async () => ({ releases: list.map(([buyer, description], i) => ({ ocid: `o${i}`, date: soon(0),
    buyer: { name: buyer }, tender: { id: `${i}`, title: `RFQ${i}`, description, status: '', tenderPeriod: { endDate: soon(20) } } })) }) });
  try { return (await code({ days_back: 0, include_all: true })).all.sort((a, b) => a.ocid.localeCompare(b.ocid, 'en', { numeric: true })); } finally { globalThis.fetch = real; }
};
test('municipalities are placed by name, without guessing for other buyers', async () => {
  const r = await classify([['Nama Khoi Local Municipality', 'Welding'], ['Lekwa-Teemane Local Municipality', 'Roads'], ['Lekwa Local Municipality', 'Roads'],
    ['Emalahleni Local Municipality (Eastern Cape)', 'Pumps'], ['Emalahleni Local Municipality', 'Pumps'], ['ESKOM', 'Richmond ubuntu paint'],
    ['ESKOM', 'Asbestos removal within Gauteng'], ['Thembelihle Local Municipality', 'Pipes']]);
  assert.deepEqual(r.map((t) => t.province), ['Northern Cape', 'North West', 'Mpumalanga', 'Eastern Cape', 'Mpumalanga', 'National / Unspecified', 'Gauteng', 'Northern Cape']);
});
test('letters about finished tenders are recognised, and real tenders with similar words are kept', async () => {
  const r = await classify([['ESKOM', 'Regret letter for hot dip galvanizing services'], ['ESKOM', 'Tender validity extension letter for cleaning'],
    ['ESKOM', 'Cancellation of elevated drains installation'], ['ESKOM', 'Publication of bidders names for security services'],
    ['WRC', 'Re-advert of cancelled bid: generator diesel'], ['CoCT', 'Extension of the library building'], ['DBSA', 'Upgrade of classrooms, valid for 90 days'],
    ['SAPS', 'Supply of awards and trophies'], ['DWS', 'Panel of service providers for bid evaluation']]);
  assert.deepEqual(r.map((t) => t.notice_type), ['Award or regret', 'Validity extension', 'Cancelled', 'Bids received', ...Array(5).fill('Tender')]);
  const s = await shortlist({ industries: 'Security Services', provinces: '' }, async () => r);
  assert.equal(s.not_tenders, 4); assert.equal(s.shortlist.length, 0);
});

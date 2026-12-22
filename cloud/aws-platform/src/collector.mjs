// Every morning: saves each tender eTenders published in the last few days, classified by the shared core.
// Going back over several days picks up late notices and any page that failed yesterday. {"days_back": 60, "days_until": 51} backfills a stretch.
import { code } from './core/tender-radar-core.mjs';
import { clamp, save, saveRun } from './store.mjs';

const KEEP = ['tender_id', 'reference', 'ocid', 'title', 'buyer', 'buyer_type', 'province', 'procurement_category',
  'industry_primary', 'industries_all', 'cidb_grade', 'value_zar', 'value_band', 'published', 'closing_date',
  'briefing_compulsory', 'briefing_date', 'briefing_venue', 'requirement_flags', 'document_count', 'documents',
  'first_document_url', 'source_url', 'description', 'notice_type', 'buyer_category'];

export function toItems(rows, runDate, now = new Date().toISOString()) {
  const items = new Map();
  for (const t of rows) {
    const id = t.ocid || t.tender_id;
    if (!id) continue;
    const item = { day: String(t.published || runDate).slice(0, 10), ocid: id, saved_at: now };
    for (const k of KEEP) if (t[k] !== '' && t[k] !== null && t[k] !== undefined) item[k] = t[k];
    items.set(`${item.day}|${id}`, item);
  }
  return [...items.values()];
}

/** Numbers CloudWatch turns into metrics. The alarms and the quality trend read these. */
export function measure(rows, skipped) {
  const pct = (f) => (rows.length ? Math.round((1000 * rows.filter(f).length) / rows.length) / 10 : 0);
  const muni = rows.filter((t) => t.buyer_type === 'Municipality / Metro');
  return { Saved: rows.length, SkippedPages: skipped, NotTenders: rows.filter((t) => (t.notice_type || 'Tender') !== 'Tender').length,
    MunicipalityUnplacedPct: muni.length ? Math.round((1000 * muni.filter((t) => t.province === 'National / Unspecified').length) / muni.length) / 10 : 0,
    ProvinceUnknownPct: pct((t) => t.province === 'National / Unspecified'),
    IndustryOtherPct: pct((t) => t.industry_primary === 'Other'), NoClosingDatePct: pct((t) => !t.closing_date) };
}

export const handler = async (event = {}) => {
  const days_back = clamp(event.days_back, 0, 90, 3);
  const days_until = clamp(event.days_until, Math.max(0, days_back - 14), days_back, Math.max(0, days_back - 14));   // 15 days at most fit in one run
  const r = await code({ days_back, days_until, include_all: true, client_industries: '', client_provinces: '',
    client_cidb_grade: 0, shortlist_size: 1, page_size: 50, max_pages: 40, rescue_until: Date.now() + 12 * 60e3 });
  const items = toItems(r.all || [], r.run_date);
  await save(items);
  const m = measure(items, r.skipped_pages);
  if (days_until === 0) console.log(JSON.stringify({ _aws: { Timestamp: Date.now(), CloudWatchMetrics: [{ Namespace: 'TenderRadar', Dimensions: [[]],
    Metrics: Object.keys(m).map((Name) => ({ Name })) }] }, ...m, days_back, errors: r.fetch_errors }));
  const top = {};
  for (const t of items) if (t.province === 'National / Unspecified') top[t.buyer] = (top[t.buyer] || 0) + 1;
  console.log(JSON.stringify({ unplaced_buyers: Object.entries(top).sort((a, b) => b[1] - a[1]).slice(0, 40) }));
  const run = { ...m, days_back, finished_at: new Date().toISOString() };
  if (!items.length) throw new Error(`No tenders in ${days_back - days_until + 1} days: eTenders is down or has changed. ${r.fetch_errors?.[0] || ''}`);
  if (days_until === 0) await saveRun(run);
  return { ...run, unplaced: Object.entries(top).sort((a, b) => b[1] - a[1]).slice(0, 25),
    letters: items.filter((t) => (t.notice_type || 'Tender') !== 'Tender').slice(0, 12).map((t) => [t.notice_type, t.title.slice(0, 90)]) };
};

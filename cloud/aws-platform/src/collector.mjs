// Every morning: saves each tender eTenders published in the last few days, classified by the shared core.
// Going back over several days picks up late notices and any page that failed yesterday. {"days_back": 14} backfills.
import { code } from './core/tender-radar-core.mjs';
import { clamp, save, saveRun } from './store.mjs';

const KEEP = ['tender_id', 'reference', 'ocid', 'title', 'buyer', 'buyer_type', 'province', 'procurement_category',
  'industry_primary', 'industries_all', 'cidb_grade', 'value_zar', 'value_band', 'published', 'closing_date',
  'briefing_compulsory', 'briefing_date', 'briefing_venue', 'requirement_flags', 'document_count', 'documents',
  'first_document_url', 'source_url', 'description'];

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
  return { Saved: rows.length, SkippedPages: skipped, ProvinceUnknownPct: pct((t) => t.province === 'National / Unspecified'),
    IndustryOtherPct: pct((t) => t.industry_primary === 'Other'), NoClosingDatePct: pct((t) => !t.closing_date) };
}

export const handler = async (event = {}) => {
  const days_back = clamp(event.days_back, 0, 14, 3);
  const r = await code({ days_back, include_all: true, client_industries: '', client_provinces: '',
    client_cidb_grade: 0, shortlist_size: 1, page_size: 50, max_pages: 40 });
  const items = toItems(r.all || [], r.run_date);
  await save(items);
  const m = measure(items, r.skipped_pages);
  console.log(JSON.stringify({ _aws: { Timestamp: Date.now(), CloudWatchMetrics: [{ Namespace: 'TenderRadar', Dimensions: [[]],
    Metrics: Object.keys(m).map((Name) => ({ Name })) }] }, ...m, days_back, errors: r.fetch_errors }));
  const run = { ...m, days_back, finished_at: new Date().toISOString() };
  if (!items.length) throw new Error(`No tenders in ${days_back + 1} days: eTenders is down or has changed. ${r.fetch_errors?.[0] || ''}`);
  await saveRun(run);
  return run;
};

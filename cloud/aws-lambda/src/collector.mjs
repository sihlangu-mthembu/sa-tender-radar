// Daily collector: saves every tender published on eTenders (classified by the shared core) to DynamoDB,
// so Tender Radar can answer questions about history, not just today's shortlist.
// Scheduled daily; invoke by hand with {"days_back": 7} to backfill.
import { DynamoDBClient } from '@aws-sdk/client-dynamodb';
import { BatchWriteCommand, DynamoDBDocumentClient } from '@aws-sdk/lib-dynamodb';
import { code } from './core/tender-radar-core.mjs';

const db = DynamoDBDocumentClient.from(new DynamoDBClient({}), { marshallOptions: { removeUndefinedValues: true } });
const TABLE = process.env.TABLE_NAME;
const KEEP = ['tender_id', 'reference', 'ocid', 'title', 'buyer', 'buyer_type', 'province', 'procurement_category',
  'industry_primary', 'industries_all', 'cidb_grade', 'value_zar', 'value_band', 'published', 'closing_date',
  'briefing_compulsory', 'briefing_date', 'briefing_venue', 'requirement_flags', 'document_count', 'documents',
  'first_document_url', 'source_url', 'description'];

export const handler = async (event = {}) => {
  const daysBack = Math.min(Number(event.days_back ?? 1), 14);
  const r = await code({ days_back: daysBack, include_all: true, client_industries: '', client_provinces: '',
    client_cidb_grade: 0, shortlist_size: 1, page_size: 50, max_pages: 40 });
  const seen = new Set();
  const items = [];
  for (const t of r.all || []) {
    const id = t.ocid || t.tender_id;
    if (!id || seen.has(id)) continue;
    seen.add(id);
    const item = { day: String(t.published || r.run_date).slice(0, 10), ocid: id, saved_at: new Date().toISOString() };
    for (const k of KEEP) if (t[k] !== '' && t[k] !== null && t[k] !== undefined) item[k] = t[k];
    items.push(item);
  }
  for (let i = 0; i < items.length; i += 25) {
    let req = { RequestItems: { [TABLE]: items.slice(i, i + 25).map((Item) => ({ PutRequest: { Item } })) } };
    for (let attempt = 0; attempt < 5 && req.RequestItems[TABLE]?.length; attempt++) {
      const out = await db.send(new BatchWriteCommand(req));
      req = { RequestItems: out.UnprocessedItems || {} };
      if (req.RequestItems[TABLE]?.length) await new Promise((s) => setTimeout(s, 200 * 2 ** attempt));
    }
  }
  const summary = { saved: items.length, fetched: r.fetched, days_back: daysBack, skipped_pages: r.skipped_pages };
  console.log(JSON.stringify(summary));
  return summary;
};

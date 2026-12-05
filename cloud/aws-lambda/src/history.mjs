// History API: GET ?days=30&province=Gauteng&industry=Construction&buyer=Johannesburg&q=road&limit=50
// Reads the tenders the collector saved in DynamoDB (one partition per publication day).
import { DynamoDBClient } from '@aws-sdk/client-dynamodb';
import { DynamoDBDocumentClient, QueryCommand } from '@aws-sdk/lib-dynamodb';

const db = DynamoDBDocumentClient.from(new DynamoDBClient({}));
const TABLE = process.env.TABLE_NAME;
const clamp = (v, lo, hi, d) => (Number.isFinite(Number(v)) ? Math.min(hi, Math.max(lo, Math.round(Number(v)))) : d);
const has = (field, want) => !want || String(field || '').toLowerCase().includes(String(want).toLowerCase());

async function day(d) {
  const out = [];
  let ExclusiveStartKey;
  do {
    const r = await db.send(new QueryCommand({ TableName: TABLE, KeyConditionExpression: '#d = :d',
      ExpressionAttributeNames: { '#d': 'day' }, ExpressionAttributeValues: { ':d': d }, ExclusiveStartKey }));
    out.push(...(r.Items || []));
    ExclusiveStartKey = r.LastEvaluatedKey;
  } while (ExclusiveStartKey);
  return out;
}

export const handler = async (event = {}) => {
  const q = event.queryStringParameters || {};
  const days = clamp(q.days, 1, 90, 30);
  const limit = clamp(q.limit, 1, 200, 50);
  const dates = [...Array(days)].map((_, i) => new Date(Date.now() - i * 864e5).toISOString().slice(0, 10));
  const all = (await Promise.all(dates.map(day))).flat();
  const hits = all.filter((t) => has(t.province, q.province) && has(t.industries_all || t.industry_primary, q.industry)
    && has(t.buyer, q.buyer) && has(`${t.title} ${t.description} ${t.reference}`, q.q));
  const count = (k) => Object.entries(hits.reduce((a, t) => ((a[t[k] || 'Unknown'] = (a[t[k] || 'Unknown'] || 0) + 1), a), {}))
    .sort((a, b) => b[1] - a[1]).slice(0, 12).map(([name, n]) => ({ name, count: n }));
  const byDay = dates.slice().reverse().map((d) => ({ day: d, count: hits.filter((t) => t.day === d).length }));
  hits.sort((a, b) => String(b.published).localeCompare(String(a.published)));
  const body = { days, matched: hits.length, stored_in_window: all.length, filters: q, by_day: byDay,
    by_industry: count('industry_primary'), by_province: count('province'), by_buyer: count('buyer'),
    tenders: hits.slice(0, limit).map(({ description, documents, ...t }) => ({ ...t, documents: (documents || []).length })) };
  return { statusCode: 200, headers: { 'content-type': 'application/json', 'access-control-allow-origin': '*' }, body: JSON.stringify(body) };
};

// Reads and writes the saved tenders. One DynamoDB partition per publication day, plus one record of the last run.
import { DynamoDBClient } from '@aws-sdk/client-dynamodb';
import { BatchWriteCommand, DynamoDBDocumentClient, GetCommand, PutCommand, QueryCommand } from '@aws-sdk/lib-dynamodb';

const db = DynamoDBDocumentClient.from(new DynamoDBClient({}), { marshallOptions: { removeUndefinedValues: true } });
const TABLE = process.env.TABLE_NAME;
const RUN = { day: 'run', ocid: 'latest' };

export const clamp = (v, lo, hi, d) => (v !== undefined && v !== '' && Number.isFinite(Number(v))
  ? Math.min(hi, Math.max(lo, Math.round(Number(v)))) : d);
export const dates = (n, now = Date.now()) => [...Array(n)].map((_, i) => new Date(now - i * 864e5).toISOString().slice(0, 10));

async function readDay(day) {
  const out = [];
  let ExclusiveStartKey;
  do {
    const r = await db.send(new QueryCommand({ TableName: TABLE, KeyConditionExpression: '#d = :d',
      ExpressionAttributeNames: { '#d': 'day' }, ExpressionAttributeValues: { ':d': day }, ExclusiveStartKey }));
    out.push(...(r.Items || []));
    ExclusiveStartKey = r.LastEvaluatedKey;
  } while (ExclusiveStartKey);
  return out;
}

// Each warm instance keeps a day for ten minutes. Besides being quick, this bounds the bill: however often the public
// API is called, a day is read from DynamoDB at most once per instance every ten minutes.
const CACHE = new Map();
export function cached(day, load = readDay, now = Date.now()) {
  const hit = CACHE.get(day);
  if (hit && now - hit.at < 6e5) return hit.rows;
  const rows = load(day);
  CACHE.set(day, { at: now, rows });
  rows.catch(() => CACHE.delete(day));             // a failed read must not stick
  for (const [k, v] of CACHE) if (now - v.at > 6e5) CACHE.delete(k);
  return rows;
}

/** Newest first. A tender republished on a later day counts once, as its latest version. */
export async function readDays(days, one = cached) {
  const seen = new Set();
  return (await Promise.all(days.map((d) => one(d)))).flat().filter((t) => !seen.has(t.ocid) && seen.add(t.ocid));
}

export async function save(items) {
  for (let i = 0; i < items.length; i += 25) {
    let left = items.slice(i, i + 25).map((Item) => ({ PutRequest: { Item } }));
    for (let attempt = 0; left.length; attempt++) {
      if (attempt === 6) throw new Error(`DynamoDB did not accept ${left.length} tenders`);     // never report them as saved
      if (attempt) await new Promise((s) => setTimeout(s, 200 * 2 ** attempt));
      left = (await db.send(new BatchWriteCommand({ RequestItems: { [TABLE]: left } }))).UnprocessedItems?.[TABLE] || [];
    }
  }
}

export const lastRun = async () => {
  const { Item } = await db.send(new GetCommand({ TableName: TABLE, Key: RUN }));
  if (!Item) return null;
  const { day, ocid, ...run } = Item;
  return run;
};
export const saveRun = (run) => db.send(new PutCommand({ TableName: TABLE, Item: { ...run, ...RUN } }));

/**
 * kyrinMedia 装机统计 Worker（Cloudflare Workers + KV，免费版可用）。
 *
 * 为什么不用站点已有的存储：生产站 NEXT_PUBLIC_STORAGE_TYPE 是 localstorage，
 * 没有配 D1 / Upstash / Redis，src/app/api/ 下写库无处可写，所以统计单独
 * 走一个 Worker + KV，不碰站点代码和数据库。
 *
 * KV（绑定名 STATS_KV，namespace 名 kyrinmedia-stats）里存三类 key：
 * - install:<install_id>  -> {"first_seen":"...","version_code":21,"version_name":"1.0.21"}
 *   只在首次上报时写入，total_installs = 这类 key 的个数。
 * - hb:<yyyy-mm-dd>:<install_id> -> "1"，TTL 3 天。
 *   dau = 当天这类 key 的个数（新装机当天也写一条心跳，计入日活）。
 * - ver:<version_code>:<install_id> -> "1"，只在首次上报时写入，
 *   by_version = 按 version_code 分组的这类 key 个数。
 *
 * 统计口径：
 * - total_installs = 不同 install_id 的首次上报数。
 * - dau = 当天不同 install_id 的心跳数（UTC+8 的日期）。
 * - 局限：同一台设备卸载重装会产生新的 install_id，会被计为一次新装机；
 *   清除 App 数据同理。这是匿名 id 去重的固有边界。
 *
 * 免费版 KV 限额（写 1000 次/天、读 10 万次/天、list 1000 次/天）：
 * 每个日活用户每天消耗 1 次读 + 1 次写，新装机另加 2 次写。当前量级
 * （v21 下载 14 次）离上限很远；日活接近 1000 时再考虑升级或聚合上报。
 *
 * 端点：
 * - POST /report  body: {install_id, kind: "install"|"heartbeat",
 *   platform: "android", version_code: 21, version_name: "1.0.21"}
 * - GET  /stats   -> {total_installs, dau_today, dau_yesterday,
 *   by_version: {"1.0.21": n}, generated_at, truncated}
 *   只返回聚合数字，不含任何 install_id，可公开读。
 * - GET  /        -> {ok: true} 健康检查。
 */

const CORS_ORIGINS = [
  'https://moontv.hookjune.qzz.io',
  'https://hookjune.qzz.io',
  'https://localhost', // Capacitor 原生壳默认源
  'http://localhost',
];

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

function corsHeaders(origin) {
  const allow = CORS_ORIGINS.includes(origin) ? origin : CORS_ORIGINS[0];
  return {
    'Access-Control-Allow-Origin': allow,
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type',
  };
}

function json(data, status, origin) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { 'Content-Type': 'application/json', ...corsHeaders(origin) },
  });
}

/** 当天日期（UTC+8，与用户所在时区一致）。 */
function todayCN(offsetDays = 0) {
  const d = new Date(Date.now() + (8 * 3600 + offsetDays * 86400) * 1000);
  return d.toISOString().slice(0, 10);
}

/** 数指定前缀的 key 个数（分页 list，最多 20 页即 20000 个，超了标记 truncated）。 */
async function countKeys(kv, prefix) {
  let count = 0;
  let cursor;
  let pages = 0;
  do {
    const res = await kv.list({ prefix, cursor, limit: 1000 });
    count += res.keys.length;
    cursor = res.list_complete ? undefined : res.cursor;
    pages += 1;
  } while (cursor && pages < 20);
  return { count, truncated: Boolean(cursor) };
}

async function handleReport(request, env, origin) {
  let body;
  try {
    body = await request.json();
  } catch {
    return json({ ok: false, error: 'invalid json' }, 400, origin);
  }
  const installId = body.install_id;
  const kind = body.kind;
  if (!UUID_RE.test(String(installId || ''))) {
    return json({ ok: false, error: 'invalid install_id' }, 400, origin);
  }
  if (kind !== 'install' && kind !== 'heartbeat') {
    return json({ ok: false, error: 'invalid kind' }, 400, origin);
  }
  if (body.platform && body.platform !== 'android') {
    return json({ ok: false, error: 'invalid platform' }, 400, origin);
  }
  const versionCode =
    Number.isInteger(body.version_code) && body.version_code > 0
      ? body.version_code
      : null;
  const versionName =
    typeof body.version_name === 'string' && body.version_name
      ? body.version_name
      : versionCode
        ? `1.0.${versionCode}`
        : 'unknown';

  const installKey = `install:${installId}`;
  const existing = await env.STATS_KV.get(installKey);
  const isNewInstall = existing === null;
  if (isNewInstall) {
    await env.STATS_KV.put(
      installKey,
      JSON.stringify({
        first_seen: new Date().toISOString(),
        version_code: versionCode,
        version_name: versionName,
      })
    );
    await env.STATS_KV.put(`ver:${versionName}:${installId}`, '1');
  }
  // 新装机当天也算一次活跃；心跳每天只写一条（客户端每天最多发一次）。
  await env.STATS_KV.put(`hb:${todayCN()}:${installId}`, '1', {
    expirationTtl: 3 * 86400,
  });

  return json({ ok: true, is_new_install: isNewInstall }, 200, origin);
}

async function handleStats(env, origin) {
  const [total, dauToday, dauYesterday, ver] = await Promise.all([
    countKeys(env.STATS_KV, 'install:'),
    countKeys(env.STATS_KV, `hb:${todayCN()}:`),
    countKeys(env.STATS_KV, `hb:${todayCN(-1)}:`),
    countKeys(env.STATS_KV, 'ver:'),
  ]);

  // 按版本分组：ver:<version_name>:<install_id>，再按版本名汇总。
  const byVersion = {};
  let cursor;
  let pages = 0;
  let truncated = ver.truncated || total.truncated;
  do {
    const res = await env.STATS_KV.list({
      prefix: 'ver:',
      cursor,
      limit: 1000,
    });
    for (const k of res.keys) {
      const parts = k.name.split(':');
      const v = parts.length >= 2 ? parts[1] : 'unknown';
      byVersion[v] = (byVersion[v] || 0) + 1;
    }
    cursor = res.list_complete ? undefined : res.cursor;
    pages += 1;
  } while (cursor && pages < 20);
  if (cursor) truncated = true;

  return json(
    {
      total_installs: total.count,
      dau_today: dauToday.count,
      dau_yesterday: dauYesterday.count,
      by_version: byVersion,
      generated_at: new Date().toISOString(),
      truncated,
    },
    200,
    origin
  );
}

export default {
  async fetch(request, env) {
    const origin = request.headers.get('Origin') || '';
    const url = new URL(request.url);

    if (request.method === 'OPTIONS') {
      return new Response(null, { status: 204, headers: corsHeaders(origin) });
    }
    if (url.pathname === '/report' && request.method === 'POST') {
      return handleReport(request, env, origin);
    }
    if (url.pathname === '/stats' && request.method === 'GET') {
      return handleStats(env, origin);
    }
    if (url.pathname === '/' && request.method === 'GET') {
      return json({ ok: true, service: 'kyrinmedia-stats' }, 200, origin);
    }
    return json({ ok: false, error: 'not found' }, 404, origin);
  },
};

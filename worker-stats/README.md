# kyrinMedia 装机统计（Worker + KV）

精确统计 APK 装机数（按匿名 install_id 去重）与日活。客户端见
`src/lib/install-report.ts`（只在原生 App 内上报，网页端不上报）。

## 架构

```
APK 内 WebView（启动时） ──POST /report──▶ Worker kyrinmedia-stats ──▶ KV kyrinmedia-stats
                                              GET /stats ◀── 浏览器 / curl（只返回聚合数字）
```

为什么不用站点已有的存储：生产站 `NEXT_PUBLIC_STORAGE_TYPE` 是
`localstorage`（2026-12-07 实测 `https://moontv.hookjune.qzz.io/api/server-config`
返回 `StorageType: localstorage`），没有配 D1 / Upstash / Redis，`src/app/api/`
下写库无处可写，所以统计单独走一个 Worker + KV，不碰站点代码和数据库。

## 部署步骤（在用户电脑的 Chrome 里操作，不要用云浏览器，会被 Turnstile 拦）

1. **建 KV namespace**：Cloudflare 后台 → 左侧 Workers & Pages → KV →
   Create namespace，名字填 `kyrinmedia-stats` → Create。
   记下它的 ID（点进 namespace，右上角有 ID）。
2. **建 Worker**：Workers & Pages → Create → Worker → 名字填
   `kyrinmedia-stats` → Deploy → 右上角 **Edit code** → 把
   `worker-stats/src/index.js` 的全部内容粘贴进去 → **Save and deploy**。
   （部署后地址是 `https://kyrinmedia-stats.hookjune.workers.dev`，
   与客户端 `src/lib/install-report.ts` 里的 `REPORT_URL` 一致；如果你的
   workers.dev 子域名不是 `hookjune`，改客户端那一行再推一次。）
3. **绑定 KV**：进这个 Worker → Settings → Variables → KV Namespace
   Bindings → Add binding，Variable name 填 `STATS_KV`，KV namespace 选
   刚建的 `kyrinmedia-stats` → Save → 重新 Deploy 一次。
4. （可选，命令行方式）装 wrangler 后把 KV id 填进
   `worker-stats/wrangler.toml`，在 `worker-stats/` 下跑
   `npx wrangler deploy`。与上面 Dashboard 方式二选一即可。

部署完之前客户端的上报会失败——失败是静默的，用户无感知；部署完后
新启动的 App 自动开始上报，不用再改客户端。

## 验证（curl）

```bash
# 健康检查
curl -s https://kyrinmedia-stats.hookjune.workers.dev/
# {"ok":true,"service":"kyrinmedia-stats"}

# 模拟一次新装机上报（install_id 换成随机 UUID）
curl -s -X POST https://kyrinmedia-stats.hookjune.workers.dev/report \
  -H 'Content-Type: application/json' \
  -d '{"install_id":"11111111-2222-4333-8444-555555555555","kind":"install","platform":"android","version_code":21,"version_name":"1.0.21"}'
# {"ok":true,"is_new_install":true}

# 同一个 id 再报一次心跳（不应重复计装机）
curl -s -X POST https://kyrinmedia-stats.hookjune.workers.dev/report \
  -H 'Content-Type: application/json' \
  -d '{"install_id":"11111111-2222-4333-8444-555555555555","kind":"heartbeat","platform":"android","version_code":21,"version_name":"1.0.21"}'
# {"ok":true,"is_new_install":false}

# 看统计
curl -s https://kyrinmedia-stats.hookjune.workers.dev/stats
# {"total_installs":1,"dau_today":1,"dau_yesterday":0,"by_version":{"1.0.21":1},"generated_at":"...","truncated":false}
```

## 统计口径

- `total_installs`：不同 install_id 的首次上报数。
- `dau_today` / `dau_yesterday`：当天 / 昨天不同 install_id 的心跳数
  （UTC+8 日期；新装机当天也写一条心跳，计入日活）。
- `by_version`：按 `version_name` 分的装机数。
- 局限：同一台设备卸载重装会产生新的 install_id，会被计为一次新装机；
  清除 App 数据同理。这是匿名 id 去重的固有边界。

## 免费版限额

KV 免费版：写 1000 次/天、读 10 万次/天、list 1000 次/天。
每个日活用户每天消耗 1 次读 + 1 次写，新装机另加 2 次写。
当前量级（v21 下载 14 次）离上限很远；日活接近 1000 时再考虑升级或
聚合上报。`truncated: true` 表示 key 数超过单次统计上限（20000），
数字可能偏小。

## 生效条件

- Worker + KV 部署好之后才生效（部署前上报静默失败）。
- 客户端代码随站点部署生效：App 壳加载线上站，`src/` 改动走 Pages
  部署即生效，**不用重打 APK**。但只有已安装的用户下次启动 App 时
  才会首次上报——老用户不更新 App 也能计入（因为上报在网页代码里），
  只要他们联网打开 App。

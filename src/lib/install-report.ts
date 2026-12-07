/* eslint-disable no-console */
'use client';

import { isAppEnvironment } from '@/lib/appUpdater';

/**
 * kyrinMedia 装机数上报（APK 专用）。
 *
 * 设计：
 * - 只在原生 App 内上报：用现成的 isAppEnvironment() 判断（Capacitor 的
 *   AppUpdater 插件存在才算 App 环境），网页端绝不上报。
 * - 首次启动生成一个匿名 install_id（crypto.randomUUID，存 localStorage，
 *   键 kyrinmedia_install_id），之后一直沿用，服务端按 install_id 去重
 *   得到精确装机数。
 * - 之后每天最多上报一次心跳（记最后上报日期
 *   kyrinmedia_install_last_report），服务端按当天的心跳去重得到日活。
 * - 只发 install_id、App 版本、平台 android、首次/心跳标记，不发任何
 *   个人信息、位置、设备标识。
 * - 上报失败静默重试一次，不弹任何提示、不阻塞启动、不影响播放与广告；
 *   任何异常都内部吞掉。
 *
 * 局限（已告知用户）：同一台设备卸载重装会产生新的 install_id，会被
 * 计为一次新装机；清除 App 数据同理。WebView 的 localStorage 随卸载
 * 清除，这是去重口径的固有边界。
 *
 * 服务端：独立 Cloudflare Worker + KV（见仓库 worker-stats/），与站点
 * 的 localstorage 存储无关——生产站没有服务端数据库，所以不走
 * src/app/api/，避免把统计写进不存在的库。
 */

const REPORT_URL = 'https://kyrinmedia-stats.hookjune.workers.dev/report';
const INSTALL_ID_KEY = 'kyrinmedia_install_id';
const LAST_REPORT_KEY = 'kyrinmedia_install_last_report';
const REPORT_TIMEOUT_MS = 5000;

type ReportKind = 'install' | 'heartbeat';

function getToday(): string {
  const d = new Date();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${d.getFullYear()}-${m}-${day}`;
}

function newInstallId(): string {
  if (
    typeof crypto !== 'undefined' &&
    typeof crypto.randomUUID === 'function'
  ) {
    return crypto.randomUUID();
  }
  // 兜底：老 WebView 没有 randomUUID 时用 getRandomValues 手工拼 UUID v4
  const b = new Uint8Array(16);
  crypto.getRandomValues(b);
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const hex = Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

/** 从原生插件取已安装的 versionCode；取不到返回 null（照常上报）。 */
async function getInstalledVersionCode(): Promise<number | null> {
  try {
    const updater = (window as any).Capacitor?.Plugins?.AppUpdater;
    if (!updater || typeof updater.getVersionCode !== 'function') return null;
    const { versionCode } = await updater.getVersionCode();
    return typeof versionCode === 'number' ? versionCode : null;
  } catch {
    return null;
  }
}

async function postOnce(payload: Record<string, unknown>): Promise<boolean> {
  const controller = new AbortController();
  const timer = window.setTimeout(
    () => controller.abort(),
    REPORT_TIMEOUT_MS
  );
  try {
    const res = await fetch(REPORT_URL, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
    return res.ok;
  } catch {
    return false;
  } finally {
    window.clearTimeout(timer);
  }
}

/** 启动时调用一次（CapacitorInit）：首次上报 install，之后每天一次心跳。 */
export async function reportInstall(): Promise<void> {
  try {
    if (typeof window === 'undefined') return;
    if (!isAppEnvironment()) return;

    const today = getToday();
    let installId = window.localStorage.getItem(INSTALL_ID_KEY);
    let kind: ReportKind;
    if (!installId) {
      installId = newInstallId();
      window.localStorage.setItem(INSTALL_ID_KEY, installId);
      kind = 'install';
    } else {
      if (window.localStorage.getItem(LAST_REPORT_KEY) === today) return;
      kind = 'heartbeat';
    }

    const versionCode = await getInstalledVersionCode();
    const payload: Record<string, unknown> = {
      install_id: installId,
      kind,
      platform: 'android',
      version_code: versionCode,
      // 构建流程保证 versionName = 1.0.<versionCode>，见 build-apk.yml
      version_name: versionCode ? `1.0.${versionCode}` : null,
    };

    let ok = await postOnce(payload);
    if (!ok) {
      await new Promise((resolve) => window.setTimeout(resolve, 1000));
      ok = await postOnce(payload);
    }
    if (ok) window.localStorage.setItem(LAST_REPORT_KEY, today);
  } catch {
    // 静默：上报绝不能影响启动、播放与广告
  }
}

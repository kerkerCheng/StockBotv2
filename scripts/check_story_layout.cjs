/* 本機 APP 實頁驗收。只讀物化檔，在瀏覽器開啟同版頁面。量法沿用 APP 的 selfcheck。 */
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const origin = 'http://127.0.0.1:8790';
const folder = path.resolve(__dirname, '../library/private/app/analyst_view');
const widths = [320, 360, 390, 1366];

function stories() {
  const result = [];
  for (const name of fs.readdirSync(folder).filter(n => n.endsWith('.json'))) {
    const view = JSON.parse(fs.readFileSync(path.join(folder, name), 'utf8').replace(/^\uFEFF/, ''));
    const story = view.story_page;
    if (!story?.html) continue;
    const ticker = name.slice(0, -5);
    if (!story.page_id || view.ticker !== ticker) throw Error(`${ticker} 無法核對公司或版本`);
    result.push({ticker, story});
  }
  if (!result.length) throw Error('沒有已物化的故事可驗');
  return result;
}

async function check(browser, batch, width) {
  const page = await browser.newPage({viewport: {width, height: 844}, serviceWorkers: 'block'});
  page.setDefaultTimeout(12000);
  await page.route('**/*', route => {
    const request = route.request();
    return request.method() === 'GET' && new URL(request.url()).origin === origin
      ? route.continue() : route.abort();
  });
  const problems = [];
  let errors = 0;
  page.on('pageerror', () => errors++);
  try {
    for (const [index, {ticker, story}] of batch.entries()) {
      const key = encodeURIComponent(ticker);
      // 只切 hash 可能在新頁畫出前讀到上一頁的量測。每檔重載整份文件。
      const [response] = await Promise.all([
        page.waitForResponse(r => r.url() === origin + '/api/v1/stocks/' + key),
        page.goto(`${origin}/?selfcheck=1&w=${width}&open=1&case=${index}#/${key}`),
      ]);
      const body = await response.json();
      const served = (body.data || body).story_page;
      if (!response.ok() || served?.page_id !== story.page_id || served.html !== story.html) {
        throw Error(`${ticker} 的 APP 回應與物化版不同，請先核對交付版本`);
      }
      await page.locator('#selfcheck').waitFor({state: 'attached'});
      const result = await page.evaluate(() => {
        const story = document.querySelector('.long-story .story-page');
        const metrics = JSON.parse(document.getElementById('selfcheck').textContent);
        return {visible: !!story?.getClientRects().length && !story.querySelector('details:not([open])'),
          width: window.innerWidth,
          viewport: metrics.viewport, overflow: metrics.page_overflow_px,
          overlap: metrics.text_overlaps, scroll: metrics.side_scroll};
      });
      const counts = [result.overflow, result.overlap, result.scroll];
      if (!result.visible || result.width !== width || result.viewport !== width ||
          !counts.every(n => Number.isInteger(n) && n >= 0) || errors) {
        throw Error(`${ticker} 在 ${width}px 未取得完整畫面與量測`);
      }
      if (counts.some(Boolean)) problems.push({ticker, width, ...result});
    }
  } finally {
    await page.close();
  }
  return problems;
}

async function main() {
  const batch = stories();
  const browser = await chromium.launch({channel: 'msedge', headless: true});
  try {
    const issues = (await Promise.all(widths.map(w => check(browser, batch, w)))).flat();
    console.log(`${batch.length} 份故事，${widths.join('、')}px，共 ${batch.length * widths.length} 個畫面，${issues.length} 個異常`);
    if (issues.length) {
      for (const {ticker, width, overflow, overlap, scroll} of issues) {
        console.log(`${ticker} ${width}px　頁面超出 ${overflow}px，文字框相交 ${overlap} 對，橫向捲動 ${scroll} 表`);
      }
      process.exitCode = 1;
    }
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error.message);
  process.exitCode = 2;
});

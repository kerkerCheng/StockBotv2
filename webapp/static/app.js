/* StockBot Web App — read-only reader for materialized Analyst Views.
 *
 * 這一層**只改資訊階層**：分組、排序、換標籤。它不產生任何新的 summary judgment、
 * 不做任何算術、不合併任何數字。畫面上每一個數與每一句理由都是 API 回來的那一格原文。
 *
 * 缺席一律以「值 + 為什麼沒有」呈現，永遠不留白、永遠不寫 0（missing != zero）。
 * 缺席語意的中文說明來自 /api/v1/meta 的字彙表——前端**不維護第二份對照表**。
 */
'use strict';

const API = '/api/v1';
const app = document.getElementById('app');
const footerWarning = document.getElementById('footer-warning');

let VOCAB = null;

/* ---------- 取數 ---------- */

async function getJSON(path) {
  const response = await fetch(path, { headers: { Accept: 'application/json' } });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const err = new Error('request failed');
    err.status = response.status;
    err.body = body;
    throw err;
  }
  return body;
}

/* ---------- 未收盤 K 棒（Phase 6 Step 6.7c） ---------- */

/* 取價端拿掉的盤中 K 棒、說不出收盤了沒的——有才印（daily 05:30 各市場都已收盤，平常是空的）。
   判定住 alpha.providers.close_series（追蹤表與計分表同一支）；字彙跟著 artifact 的 closing_bars.labels，前端不另存一份。 */
function closingBarsNote(budget) {
  const bars = (budget || {}).closing_bars || {};
  const dropped = bars.dropped_unfinished || [];
  const unknown = bars.close_unknown || [];
  if (!dropped.length && !unknown.length) return null;
  const note = el('p', 'warn', `未收盤 K 棒：拿掉 ${dropped.length} 檔${dropped.length ? '（' + dropped.join('、') + '）' : ''}`
    + `——那幾檔的現價是前一個收盤；收盤狀態未知 ${unknown.length} 檔${unknown.length ? '（' + unknown.join('、') + '，照用最後一根）' : ''}`);
  const labels = bars.labels || {};
  note.title = [labels.dropped_unfinished, labels.close_unknown].filter(Boolean).join('\n');
  return note;
}

/* ---------- APP 自己的程式新不新（Phase 6 Step 6.7b） ---------- */

/* 長駐的 APP 會一直跑啟動時載入的程式（Phase 5 實測：09-10 起跑的 APP 一路用 09-10 的程式，新頁面全回 404，
   畫面上沒有任何東西說「我是舊的」）。每次換頁問一次 /health：伺服器比對啟動時與現在的程式指紋（只比後端 Python 內容）。
   ⚠ health 沒有 `code` 這一格＝伺服器比這份 app.js 舊（static 每次從磁碟讀，新畫面會先跑在舊伺服器上）——也要印。 */
async function checkCodeFreshness() {
  let banner = document.getElementById('code-banner');
  if (!banner) {
    banner = el('div', 'code-banner');
    banner.id = 'code-banner';
    banner.hidden = true;
    app.parentNode.insertBefore(banner, app);
  }
  let health;
  try {
    health = await getJSON(`${API}/health`);
  } catch (err) {
    return;  // 健康檢查讀不到：頁面本身的載入錯誤會說話，這裡不另印
  }
  const code = health && health.code;
  let text = null;
  if (!code) text = 'APP 跑的程式比這個畫面舊（健康檢查沒有程式指紋）——請重啟';
  else if (code.stale) text = `目前後端啟動於 ${code.started_at}，有新版等待部署。部署完成後會自動更新。`;
  banner.textContent = text || '';
  banner.title = (text && code)
    ? `啟動時 ${code.loaded.files} 個檔、最新改動 ${code.loaded.newest_at}｜現在 ${code.current.files} 個檔、最新改動 ${code.current.newest_at}（${code.scope}）`
    : '';
  banner.hidden = !text;
}

/* ---------- 格式化（只排版，不換算） ---------- */

/* 顯示精度：**只截尾，不換算**。minimumFractionDigits=0 讓 223.6035 印成「223.6」而不是
   補一個看起來更精確的「223.60」；GBp 這種便士級數字則保留到小數第三位。 */
function fmtNumber(value, digits) {
  if (typeof value !== 'number' || !isFinite(value)) return null;
  return value.toLocaleString('zh-Hant', {
    minimumFractionDigits: 0, maximumFractionDigits: digits,
  });
}

/** 價格／目標值：**不做任何幣別或單位換算**——GBp 就印 GBp（它與 GBP 差 100 倍）。 */
function fmtQuantity(value, unit) {
  const text = fmtNumber(value, decimalsFor(value));
  if (text === null) return null;
  return unit ? `${text} ${unit}` : text;
}

function decimalsFor(value) {
  const abs = Math.abs(value);
  if (abs >= 1000) return 0;
  if (abs >= 100) return 2;
  if (abs >= 1) return 3;
  return 4;
}

function fmtPercent(value) {
  if (typeof value !== 'number' || !isFinite(value)) return null;
  const text = (value * 100).toLocaleString('zh-Hant', {
    minimumFractionDigits: 1, maximumFractionDigits: 1,
  });
  return `${value > 0 ? '+' : ''}${text}%`;
}

function signClass(value) {
  if (typeof value !== 'number' || !isFinite(value)) return '';
  return value >= 0 ? 'pos' : 'neg';
}

/* 大數字的可讀寫法：10227652000 → 「102.3 億」。**只是排版**，與百分比的 ×100 同性質——
   不換幣別、不改語意，原值仍放在 title 屬性裡隨時查得到。 */
function fmtBig(n, unit) {
  if (typeof n !== 'number' || !isFinite(n)) return null;
  const abs = Math.abs(n);
  let text;
  if (abs >= 1e8) text = fmtNumber(n / 1e8, 1) + ' 億';
  else if (abs >= 1e4) text = fmtNumber(n / 1e4, 1) + ' 萬';
  else text = fmtNumber(n, decimalsFor(n));
  return unit ? `${text} ${unit}` : text;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

/* ---------- 字彙（全部來自 API） ---------- */

function absenceLabel(kind) {
  if (!kind) return null;
  const table = (VOCAB && VOCAB.absence_kinds) || {};
  return table[kind] || kind;
}

function isSettled(kind) {
  const list = (VOCAB && VOCAB.settled_absence_kinds) || [];
  return list.indexOf(kind) >= 0;
}

function absenceBadge(kind) {
  if (!kind) return null;
  // 短標籤來自 /api/v1/meta（`plain_absence_short`）——前端**不維護第二份對照表**：
  // 先前這裡是硬編碼的 ABSENCE_SHORT，那正是 L16 說的重造品，字彙一改它就開始偏離。
  const short = (VOCAB && VOCAB.plain_absence_short) || {};
  const badge = el('span', 'badge ' + (isSettled(kind) ? 'badge-settled' : 'badge-absence'),
                   short[kind] || kind);
  badge.title = absenceLabel(kind);
  return badge;
}

/* ⚠ 2026-09-23（Phase 0 Step 0b.1b，C／H 組）：opinion stance 那一組（stanceInfo／isOpinionless／viewStance／
   stanceBadge／stanceBanner）與 appendReturnBlock（隱含報酬那一格）退役。stance 是 FY+1 模型對估值假設
   derivation 的聚合，隱含報酬是估值鏈的終點——兩者都不在 read model 裡了。 */

/* ⚠ 2026-10-28：卡片上的 readiness 徽章（readinessBadge／readinessLabel）隨首頁 compact 拿掉——那是給機器看的狀態，
   個股頁的稽核區照樣印得出來（使用者：「首頁根本不用講這麼多」）。
   同日 truncate 隨「在等什麼」頁拿掉（唯一的使用者是那一頁的反證摘要）。 */

/* ---------- 清單 ---------- */

function numberBlock(label, valueText, subText, klass) {
  const box = el('div', 'num');
  box.appendChild(el('div', 'num-label', label));
  box.appendChild(el('div', 'num-value ' + (klass || ''), valueText));
  if (subText) box.appendChild(el('div', 'num-sub', subText));
  return box;
}

/* 大盤同期（2026-11-08 使用者：「這一頁最上面簡單列一下 指標性大盤 qqq Soxx 之類的 同區間的變化」）：照抄 API 的
   `benchmarks`（materialize 端抓、算——各自市場最近 30 個交易日，與卡片上的漲跌同一個算法）。只是脈絡：不上色、不比、不排。
   區間照市場各印一次（假日不同、起點就不同）；讀不到就說讀不到（INV-3）。 */
/* 大買家健康度條（Phase 9C Step 9C.4；plan §0.2）：首頁最上面一條——需求錨序列各自最新一季的值、年增、可知日，與下一季還缺哪一家。
   **只印數：不亮燈、不上色、不合成一個數、不給動作**（後端照抄 `buyer_health` state，這裡只排版）。讀不到就說讀不到。 */
function renderBuyerHealth(b) {
  if (!b) return null;
  const box = el('section', 'health-bar');
  box.appendChild(el('div', 'health-head', '大買家健康度（需求那一頭）'));
  if (b.absence) box.appendChild(el('p', 'note', `讀不到：${b.absence}` + (b.remedy ? `（補法：${b.remedy}）` : '')));
  (b.rows || []).forEach((r) => {
    const row = el('div', 'health-row');
    row.appendChild(el('span', 'health-label', r.label || r.key));
    const latest = r.latest;
    if (latest) {
      const nums = el('span', 'health-nums');
      nums.appendChild(el('span', 'health-val', latest.value_text || '—'));   // 億美元的字物化端組好，前端不算
      nums.appendChild(el('span', 'health-yoy', typeof latest.yoy === 'number' ? '年增 ' + signedPct(latest.yoy) : '年增 —'));
      row.appendChild(nums);
      const when = [`${latest.period}${latest.known_on ? `（${String(latest.known_on).slice(5)} 可知）` : ''}`];
      if (r.pending && (r.pending.missing || []).length) when.push(`${r.pending.period} 還缺 ${r.pending.missing.join('、')}`);
      row.appendChild(el('span', 'health-when', when.join('｜')));
    } else {
      row.appendChild(el('span', 'health-when', `讀不到：${(r.absence || {}).reason || '沒有任何一季'}`));
    }
    box.appendChild(row);
  });
  return box;
}

function renderBenchmarks(b) {
  if (!b) return null;
  const box = el('div', 'bench-line');
  const rows = b.rows || [];
  if (!rows.length) {
    box.appendChild(el('span', 'bench-head', `大盤同期：${b.absence || '沒有資料'}`));
    return box;
  }
  box.appendChild(el('span', 'bench-head', `大盤同期（各 ${b.window_sessions || 30} 個交易日）`));
  rows.forEach((r) => {
    const item = el('span', 'bench-item');
    item.appendChild(el('span', 'bench-sym', r.short || r.symbol));
    item.appendChild(el('span', 'bench-val', typeof r.return === 'number' ? signedPct(r.return) : '—'));
    item.title = typeof r.return === 'number'
      ? `${r.label}：${r.start} 收盤 → ${r.end} 收盤（${r.market} ${r.sessions} 個交易日）`
      : `${r.label}：${r.absence || '沒有值'}`;
    box.appendChild(item);
  });
  const spans = [];
  rows.forEach((r) => {
    if (!r.start || !r.end) return;
    const span = `${r.market} ${r.start.slice(5)}→${r.end.slice(5)}`;
    if (spans.indexOf(span) < 0) spans.push(span);
  });
  if (spans.length) box.appendChild(el('span', 'bench-span', spans.join('｜')));
  // 沒抓到的那幾檔把原因印出來——手機沒有滑過提示，只印「—」等於沒說為什麼
  const missing = rows.filter((r) => typeof r.return !== 'number');
  if (missing.length) {
    box.appendChild(el('span', 'bench-span', missing.map((r) => `${r.short || r.symbol}：${r.absence || '沒有值'}`).join('｜')));
  }
  return box;
}

/* 「接下來會揭曉」（2026-11-22 A0 起併進對帳日曆）：重看日＋可開與已持有的對帳日。日期序、同一天的列序、每一列是哪一種
   （種類的字）都由後端給（時間序不是名次），前端照印。預設攤開近的那幾天（`near`）；到 `max_days` 的每一列收在一個展開裡，
   連那一句原文或條件一起印——日子是程式讀出來的，原句讓人看得出它在講什麼。舊 API（沒有 near／items）照舊全部攤開。 */
function renderCalendar(cal) {
  if (!cal || !(cal.dates || []).length) return null;
  const box = el('section', 'calendar');
  box.appendChild(el('h2', 'group-head', `接下來 ${cal.days} 天會揭曉`));
  const near = cal.dates.filter((d) => d.near !== false);
  if (near.length) {
    const strip = el('div', 'cal-strip');
    near.forEach((d) => {
      const day = el('div', 'cal-day' + (d.past ? ' past' : ''));
      day.appendChild(el('div', 'cal-date', d.past ? `${d.date.slice(5)} 已過` : d.date.slice(5)));
      const names = el('div', 'cal-names');
      (d.stocks || []).forEach((s, i) => {
        if (i) names.appendChild(document.createTextNode('、'));
        const a = el('a', null, s.name || s.ticker);
        a.href = '#/' + encodeURIComponent(s.ticker);
        a.title = `${s.ticker}${s.state ? '｜' + s.state : ''}`;
        names.appendChild(a);
        const kinds = calendarKinds(s);
        if (kinds) names.appendChild(el('span', 'cal-kinds', `（${kinds}）`));
      });
      day.appendChild(names);
      strip.appendChild(day);
    });
    box.appendChild(strip);
  } else {
    box.appendChild(el('p', 'note', `這 ${cal.days} 天沒有。`));
  }
  const rows = [];
  cal.dates.forEach((d) => (d.stocks || []).forEach((s) => (s.items || []).forEach((item) => rows.push([d, s, item]))));
  if (cal.max_days && rows.length) {
    const more = el('details', 'cal-more');
    more.appendChild(el('summary', null, `逐列看到 ${cal.max_days} 天（${rows.length} 列，含原句）`));
    rows.forEach((entry) => more.appendChild(calendarRow(entry[0], entry[1], entry[2])));
    box.appendChild(more);
  }
  if (cal.note) box.appendChild(el('p', 'note', cal.note));
  return box;
}

/** 這一檔在這一天是哪幾種（種類的字由後端給；同一種只印一次，照後端的列序）。 */
function calendarKinds(stock) {
  const seen = [];
  (stock.items || []).forEach((item) => {
    if (item.kind_label && seen.indexOf(item.kind_label) < 0) seen.push(item.kind_label);
  });
  return seen.join('、');
}

/** 展開裡的一列：哪天｜哪一檔｜哪一種｜那一句原文或條件（重看日沒有句子）。 */
function calendarRow(d, stock, item) {
  const row = el('div', 'cal-row' + (d.past ? ' past' : ''));
  row.appendChild(el('span', 'cal-date', d.past ? `${dayLabel(d.date)} 已過` : dayLabel(d.date)));
  const body = el('span', 'cal-row-body');
  const a = el('a', null, stock.name || stock.ticker);
  a.href = '#/' + encodeURIComponent(stock.ticker);
  body.appendChild(a);
  body.appendChild(el('span', 'cal-kinds', `｜${item.kind_label || item.kind || ''}`));
  if (item.text) body.appendChild(el('span', 'cal-text', `｜${item.text}`));
  row.appendChild(body);
  return row;
}

function viewToggle(mode, hasAttention) {
  const bar = el('div', 'view-toggle');
  const modes = [['state', '依狀態', '#/'], ['layer', '依層', '#/by-layer']];
  if (hasAttention) modes.push(['attention', '依關注', '#/attention']);
  modes.push(['decisions', '我的決定', '#/decisions']);
  bar.classList.add('stock-tabs');
  modes.forEach((item) => {
    const a = el('a', 'toggle-btn' + (item[0] === mode ? ' on' : ''), item[1]);
    a.href = item[2];
    bar.appendChild(a);
  });
  return bar;
}

// 我的決定保留當時的原話。研究狀態與是否需要再看，都不能補成個人的選擇。
function personalDecision(d, detail = false) {
  const box = el(detail ? 'section' : 'span', detail ? 'my-decision detail-decision' : 'my-decision');
  const title = el(detail ? 'h2' : 'span', 'decision-title', detail ? '我的上次決定' : '我的決定');
  box.appendChild(title);
  if (!d?.choice) {
    title.appendChild(el('span', 'decision-date', d?.absence || (d ? '尚無決定紀錄' : '決策紀錄未載入')));
    return box;
  }
  title.append(el('strong', 'decision-choice', d.choice), el('span', 'decision-date', d.date));
  if (d.until) title.appendChild(el('span', 'decision-date', (d.expired ? '等待已到期 ' : '重看日 ') + d.until));
  box.appendChild(el('span', 'decision-reason', d.why || '當時未留理由'));
  return box;
}

/* 首頁名單（Phase 9C 修訂 A11，2026-12-09 使用者：「我打開然後只看到一堆沒做過 然後我根本不知道我看到的是不是garbage
   我想完全改善這件事」「這一堆日期 你覺得可以嗎？ 要不要用燈號」）：一檔一行一個燈。組序、組內順序、燈與字、差什麼都由
   後端給（`/api/v1/stocks` 的 `list`；物化寫在候選板），前端不排、不命名、不比數值。有顏色的燈只給做完的檔，只有它們
   點得進去。另列本人上次決定，研究換版仍保留當時日期與原文。 */
function researchUpdate(update, decision, detail = false) {
  const change = update?.revision;
  const check = update?.check;
  const total = update?.cumulative;
  const show = check && (detail || !check.quiet || total);
  if (!decision?.new_research && !show && !total) return null;
  const box = el('span', 'auto-research' + (detail ? ' auto-detail' : ''));
  if (show) {
    box.appendChild(el('span', 'change-impact', update.day.slice(5).replace('-', '/') + ' ' + check.direction
      + '｜' + check.summary));
  }
  if (total) {
    box.appendChild(el('span', total.revisit ? 'change-summary' : 'change-impact',
      total.label + '｜' + total.summary));
  }
  if (show) box.appendChild(el('span', 'change-stake', check.next_step));
  if (decision?.new_research && (detail || !total)) {
    const labels = change?.sections || [];
    const when = change?.date ? change.date.slice(5).replace('-', '/') + ' ' : '';
    const delta = labels.length ? '更新了' + labels.join('、') : change ? '敘事換版' : '敘事換版，差異待核';
    box.appendChild(el('span', 'change-stake', when + '與上次選擇相比，' + delta
      + (!total ? '。對原理由的影響待核' : '')));
  }
  if (update?.stake && (detail || decision?.new_research)) box.appendChild(el('span', 'change-stake', '在追什麼　' + update.stake));
  if (detail && update?.disproof && !show) box.appendChild(el('span', 'change-stake', '什麼會推翻　' + update.disproof));
  return box;
}

// 只把同頁已算好的文字排在一起。相關等待可能同時涉及多家，不能加到這家敘事的筆數。
function researchWork(rewrite, labels, hasStory, kinds) {
  const words = [];
  if (rewrite) {
    if (Array.isArray(labels)) {
      for (const s of labels) {
        if (typeof s === 'string' && s.trim()) words.push(s.replace('條件醒了', '條件待核'));
      }
    }
    if (!words.length) words.push('敘事待核對');
  }
  if (hasStory) {
    const events = new Set(Array.isArray(kinds) ? kinds : []);
    if (events.has('wait_touched')) words.push('相關條件已觸及');
    if (events.has('new_primary')) words.push('新原件入庫');
    if (events.has('brief_changed')) words.push('故事待對版');
    if (events.has('wait_woken') && !words.some(w => w.startsWith('條件待核'))) words.push('相關問題待核');
    if (!words.length) words.push('故事有後續');
  }
  return words.join('、');
}

function pageResearchWork(payload) {
  const card = payload.overview?.card;
  const items = payload.story_page?.since?.items;
  return researchWork(card?.rewrite > 0, card?.rewrite_words, payload.overview?.story?.lines?.length,
    Array.isArray(items) ? items.map(i => i?.kind) : []);
}

// 這一項還驗等待的處置與來源是否仍在盯。換成項目名，通過與否照抄原門。
function gateLabel(label) {
  return (label || '').replace('反證寫了', '反證查核');
}

function listRow(r) {
  const row = el(r.has_page ? 'a' : 'div', 'list-row' + (r.has_page ? '' : ' no-page'));
  if (r.has_page) row.href = '#/' + encodeURIComponent(r.ticker);
  const head = el('span', 'list-head');
  head.appendChild(el('span', 'list-name', r.name || r.ticker));
  head.appendChild(el('span', 'list-ticker', r.ticker));
  if (r.attention && r.attention !== '背景研究') head.appendChild(el('span', 'list-ticker', r.attention));
  row.appendChild(head);
  const tail = el('span', 'list-tail');
  // 沒做深的那一組，組名就是燈的字——列上只印差什麼；其餘照印燈的字（可開・軌別、缺什麼、卡在哪、已持有）
  if (r.light !== 'not_done') tail.appendChild(el('span', 'list-label', r.light === 'blocked' ? gateLabel(r.label) : r.label || ''));
  // 同一份補查可能同時點亮敘事和故事。合併顯示，保留獨立的個人提示和已核變化。
  const lamps = r.lamps || [];
  const work = researchWork(lamps.includes('該重寫'), r.rewrite_words, lamps.includes('有新事'), r.story_kinds);
  if (work) tail.appendChild(el('span', 'list-work', '研究｜' + work));
  lamps.forEach((t) => {
    if (t === '該重寫' || t === '有新事') return;
    const text = t === '本版待確認' ? (r.personal_decision?.expired ? '等待到期，可重看' : '未核對個人選擇')
      : t === '還沒選' ? '尚無選擇' : t;
    tail.appendChild(el('span', 'list-lamp', text));
  });
  if ((r.gaps || []).length) tail.appendChild(el('span', 'list-gaps', '差：' + r.gaps.join('、')));
  const m = r.move;
  if (m && typeof m.own === 'number') {
    const mv = el('span', 'list-move', signedPct(m.own));
    mv.title = `${m.label || '30 個交易日'}：本檔 ${signedPct(m.own)}、主題等權組 ${signedPct(m.cohort)}`;
    tail.appendChild(mv);
  }
  if (r.has_page && r.personal_decision?.choice === null && !(r.lamps || []).includes('還沒選')) {
    tail.appendChild(el('span', 'decision-date', '尚無決定紀錄'));
  }
  row.appendChild(tail);
  const change = researchUpdate(r.research_update, r.personal_decision);
  if (change) row.appendChild(change);
  const thin = companyEarly(r.early_cards, !!r.has_page, r.early_pending);
  if (thin) row.appendChild(thin);
  if (r.personal_decision?.choice) row.appendChild(personalDecision(r.personal_decision));
  return row;
}

function listRows(rows) {
  const box = el('div', 'list-rows');
  rows.forEach((r) => { if (r) box.appendChild(listRow(r)); });
  return box;
}

/* 一組：標題是燈＋組名＋檔數（0 也印——AGENTS：可開為零就零，不得為了非空放寬條件）；「沒做深」那一組收著，點開才畫。 */
function listGroup(g, warning) {
  const title = `${g.light || ''} ${g.label}（${g.count}）`;
  if (!g.expanded) {
    const box = el('details', 'group-collapsed');
    box.appendChild(el('summary', null, title));
    let drawn = false;
    box.addEventListener('toggle', () => {
      if (box.open && !drawn) { box.appendChild(listRows(g.rows || [])); drawn = true; }
    });
    return box;
  }
  const box = el('section', 'list-group');
  box.appendChild(el('h2', 'group-head', title));
  if (warning) box.appendChild(el('p', 'warn', '▲ ' + warning));
  box.appendChild((g.rows || []).length ? listRows(g.rows) : el('p', 'note', '現在 0 檔。'));
  return box;
}

async function renderList(mode) {
  markNav('stocks', mode === 'decisions' ? '我對哪些公司做過決定，當時的理由是什麼？' : '');
  const data = await getJSON(`${API}/stocks`);
  app.textContent = '';
  footerWarning.textContent = data.correlation_warning || '';
  // 決定頁直接讀個人紀錄，其餘保留健康度條和大盤同期。
  const byDecision = mode === 'decisions';
  app.dataset.fromDecisions = byDecision ? 'yes' : 'no';
  if (!byDecision) {
    const health = renderBuyerHealth(data.buyer_health);
    if (health) app.appendChild(health);
    const bench = renderBenchmarks(data.benchmarks);
    if (bench) app.appendChild(bench);
  }
  const list = data.list || {};
  if (list.absence) {
    // 候選板讀不到就說讀不到——不拿個股頁目錄冒充名單（那只剩做完的幾檔，INV-3）
    const box = el('div', 'error');
    box.appendChild(el('h2', null, '名單讀不到'));
    box.appendChild(el('p', null, list.absence));
    if (list.remedy) box.appendChild(el('p', 'note', '補法：' + list.remedy));
    app.appendChild(box);
  }
  const groups = list.groups || [];
  (list.attention_errors || []).forEach((reason) => app.appendChild(el('p', 'warn', reason)));
  const byLayer = mode === 'layer' && data.by_layer;
  const levels = list.attention_levels || [];
  const byAttention = mode === 'attention' && levels.length;
  app.appendChild(viewToggle(byDecision ? 'decisions' : byLayer ? 'layer' : byAttention ? 'attention' : 'state', levels.length));
  app.appendChild(el('p', 'note', '核心逐檔主動查，觀察逐檔比對新線索，背景保留事件與到期回看。閱讀與補查不改關注。'));
  if (list.research_incomplete) {
    const gaps = list.research_gaps || [];
    app.appendChild(el('p', 'warn', '本輪逐檔查核未齊。' + (gaps.length ? '未核或名單變動　' + gaps.join('、') : '沒有提示的公司仍可能有新消息。')));
  }
  const rows = groups.flatMap((g) => g.rows || []);
  const incomplete = rows.some((r) => !r.personal_decision || r.personal_decision.absence);
  if (incomplete) app.appendChild(el('p', 'warn', '決策紀錄未完整載入，無法確認所有歷史決定。'));
  if (byDecision) {
    if (list.held_unverified) app.appendChild(el('p', 'warn', list.held_unverified));
    const decided = rows.filter((r) => r.personal_decision?.choice);
    if (decided.length) {
      app.appendChild(el('h2', 'group-head', '我的上次決定（' + decided.length + '）'));
      app.appendChild(listRows(decided));
    } else if (!incomplete && !list.absence) {
      app.appendChild(el('p', 'note', '名單中的公司尚無決定紀錄。'));
    }
  } else if (byAttention) {
    if (list.held_unverified) app.appendChild(el('p', 'warn', list.held_unverified));
    if ((list.choice || {}).absence) app.appendChild(el('p', 'warn', list.choice.absence));
    const main = groups.filter((g) => g.key !== 'mainland').flatMap((g) => g.rows || []);
    levels.forEach((label) => {
      const rows = main.filter((r) => r.attention === label).map((r) => ({...r, attention: null}));
      app.appendChild(listGroup({label, rows, count: rows.length, expanded: label !== '背景研究'}));
    });
    groups.filter((g) => g.key === 'mainland').forEach((g) => app.appendChild(listGroup(g)));
  } else if (byLayer) {
    /* 依層：只有做完的那幾頁宣告了押哪一層（後端 by_layer 只讀頁）——每一列照名單同一種；層序由後端給（索引不是名次）。 */
    const rowOf = {};
    groups.forEach((g) => (g.rows || []).forEach((r) => { rowOf[r.ticker] = r; }));
    (byLayer.layers || []).forEach((layer) => {
      const head = el('h2', 'group-head', `${layer.label}（${layer.tickers.length}）`);
      if (layer.unit_label) head.appendChild(el('span', 'group-sub', layer.unit_label));
      app.appendChild(head);
      app.appendChild(listRows(layer.tickers.map((t) => rowOf[t])));
    });
    if ((byLayer.unridden || []).length) {
      app.appendChild(el('h2', 'group-head', `還沒宣告押哪一層（${byLayer.unridden.length}）`));
      app.appendChild(listRows(byLayer.unridden.map((t) => rowOf[t])));
    }
    if (!(byLayer.layers || []).length && !(byLayer.unridden || []).length) {
      app.appendChild(el('p', 'note', '做完的檔還沒有一檔宣告押哪一層。'));
    }
    if (byLayer.note) app.appendChild(el('p', 'note', byLayer.note));
  } else {
    // 可開組的警告（9C.4）：「還沒選」讀不到（看了沒買的帳讀不到或舊板沒算）——不是「都選過了」（INV-3）
    const choiceAbsence = (list.choice || {}).absence;
    groups.forEach((g) => app.appendChild(listGroup(g, g.key === 'held' ? list.held_unverified
      : (g.key === 'open' && choiceAbsence ? `還沒選讀不到：${choiceAbsence}` : null))));
  }
  const cal = !byDecision && renderCalendar(data.calendar);
  if (cal) app.appendChild(cal);
  /* 常駐計數器（L14：真正的防呆是會自己出現的計數器，不是要人讀的段落）：各組檔數（0 也印；持股讀不到印「未驗」）＋有頁幾檔。 */
  if (!byDecision && groups.length) {
    app.appendChild(el('p', 'note group-counts', `名單 ${list.count} 檔：` + groups.map((g) =>
      `${g.light || ''}${g.label} ${g.key === 'held' && list.held_unverified ? '未驗' : g.count}`).join('｜')
      + `｜有頁 ${list.pages}`
      // 「還沒選」與等到條件的檔數（9C.4；與短版 ③「可開待你選」同一個判法）；讀不到印「未驗」
      + `｜尚無選擇或到期 ${typeof (list.choice || {}).pending === 'number' ? list.choice.pending : '未驗'}`
      + ((list.choice || {}).waiting ? `｜等到條件 ${list.choice.waiting}` : '')));
  }
  if (!byDecision && list.note) app.appendChild(mdParagraph(list.note));

  if ((data.unavailable || []).length) {
    const box = el('div', 'error');
    box.appendChild(el('h2', null, '讀不到的 artifact'));
    box.appendChild(el('p', 'note',
      '「讀不到」與「這檔沒有研究結論」是兩件事——後者會正常顯示成 blocked。'));
    const ul = el('ul', 'notes');
    data.unavailable.forEach((row) => ul.appendChild(el('li', null, `${row.ticker}：${row.reason}`)));
    box.appendChild(ul);
    app.appendChild(box);
  }
}

/* ---------- 明細 ---------- */

function lineMap(panel) {
  const map = {};
  (panel.lines || []).forEach((line) => { map[line.key] = line; });
  return map;
}

function valueText(datum) {
  const value = datum.value;
  if (value === null || value === undefined) return null;
  if (typeof value === 'number') {
    if (datum.unit === 'ratio') return fmtPercent(value);
    if (datum.unit === 'multiple') return (fmtNumber(value, 1) || '') + 'x';
    return fmtNumber(value, decimalsFor(value));
  }
  if (typeof value === 'boolean') return value ? 'true' : 'false';
  if (typeof value === 'string') return value;
  return null;   // 結構化的值交給各自的 renderer，不在這裡壓成一行 JSON
}

/* 展開裡不再套展開：`group` 是「有標題、但直接看得到內容」的區塊。
   判準一句話——**使用者已經點開「完整細節」了，他要的就是內容**。 */
function group(title, buildBody) {
  const box = el('div', 'group');
  box.appendChild(el('div', 'group-title', title));
  box.appendChild(buildBody());
  return box;
}

function drill(title, buildBody) {
  const node = document.createElement('details');
  node.appendChild(el('summary', null, title));
  node.appendChild(buildBody());
  return node;
}

/* ⚠ 2026-10-28：kv（標籤＋說明一列）隨結構表頁拿掉——唯一的使用者是那一頁的「這份表的視角」。 */

/* ⚠ 2026-10-08：「完整細節」的五個面板（`renderHeadline`／`renderBet`／`renderFundamental`／`renderResearch`／
   `renderReadiness`／`renderFreshness`）隨那個大展開拿掉（使用者：「給機器看的不用顯示出來」）——現價在頁首、賭注是首屏「押什麼」、
   催化劑在「接下來看什麼」；共識原始數字、五軸分數、readiness 判準原文、digest 與新鮮度身分留在 artifact 與 API。 */

/* ---------- 白話別名：全部來自 /api/v1/meta，前端不維護第二份（L16） ---------- */

function plainLine(key, fallback) {
  const table = (VOCAB && VOCAB.plain_line_labels) || {};
  return table[key] || fallback || key;
}

/** 圖節點的中文名（`config/node_labels_zh.json` 經 `.meta.json`）；沒有中文名印圖上的名字，再沒有印代號（不猜，INV-1）。 */
function nodeLabel(node, fallback) {
  const table = (VOCAB && VOCAB.node_labels_zh) || {};
  return table[node] || fallback || node;
}

/* ---------- 單檔判讀 ----------
   2026-09-08 使用者回饋：「太多展開、太多字、全部是內部術語，基本上看不懂」；2026-10-08：「舊有的資訊非必要的就拿掉，
   除非是給我看的；給機器看的不用顯示出來」。2026-10-08 起一頁＝頁首＋十三塊（`briefCard`）；2026-11-26 起換成故事頁框架
   （`stockPage`），十三塊留在 `#/old/` 過渡，2026-11-28 使用者「刪」——十三塊的函式拿掉，需求錨與「吃到多少」兩張圖搬進
   新版（同日起放在講市場多大的那一節：`systemPieces` 的 demand），其餘舊頁才有的（各格依據的原文、塊標題當目錄）使用者
   11-27 說不看。
   ⚠ 刪的是版面不是內容：給查核用的每一格都還在 artifact 與 `/api/v1/stocks/<T>`。
   ⚠ 2026-10-08 拿掉的：「稽核」（結論卡、卡在哪、市場預測原始數字、填得滿表）與「完整細節」（現價每一格、賭注、
   市場預測、研究現況與五軸、判讀狀態、新鮮度、不是什麼）兩個大展開，以及頁尾「基本數字／憑什麼這樣想／讀圖／錯了怎麼知道」
   四張卡——人讀的部分搬進對應的塊（現價→頁首、這條鏈怎麼走→需求傳導、讀圖→技術鏈、反證與風險→錯了怎麼知道、
   時間表與催化劑→接下來看什麼、三題的數字→各自那一塊的「數字與出處」）。 */

/* 歸零旗標（D2，2026-09-18）：四盞燈只畫顏色與一句話——算出顏色的數字留在 artifact 與 API（「數字與出處」9C.6 拆掉）。
   ⚠ 顏色**照抄** `alpha.wipeout` 的判定；本畫面不從 inputs 重判一次色，也不把四盞合成一個分數。
   ⚠ 灰燈與綠燈在畫面上必須一眼分得出來：灰＝這一項沒量到，不是「查過都沒事」。 */
const WIPEOUT_COLOURS = { red: { mark: '🔴', word: '紅' }, amber: { mark: '🟡', word: '黃' },
                          green: { mark: '🟢', word: '綠' } };

/* ⚠ 2026-10-08：「市場預測什麼」卡（`versusMarketCard`：會計年度別共識、賣方目標價的原始數字）隨稽核區拿掉；
   兩個本益比那一段（`marketMultiples`）2026-12-10（9C.6）也拆掉——「已定價嗎」由三條線卡回答；共識原始數字留在 artifact 與 API。
   2026-09-23 退役的「我們估／市場共識／我們比市場」四欄表與反推表（COMPARE_ROWS／reverseBridgeBlock）不得復活。 */

/* ⚠ 2026-11-28：舊版個股頁（`briefCard`：頁首＋十三塊，`#/old/<代號>`）使用者「刪」——連同只有它用的十三塊排版
   （`schemaFirstScreen`、`schemaBlock`、`blockVisuals`、`blockDetail`、`numbersDrill`、`questionPart`、`basisRow`、`plainPanel`）
   一起拿掉。個股頁只剩 `stockPage`（故事頁或短故事，系統現值拆進各節）；十三塊的合約（page_schema）照舊——塊名、燈名從那裡讀。
   ⚠ 同日「系統裡的它」那一節（`systemBlock`／`storySystemBlock`／`systemNumbers`）也拿掉：使用者「系統裡的它就是報告內容啊…
   變成一段不知道為什麼突然出現的一坨文字」——拆進各節（`SYSTEM_PLACES`），不得再長回一整塊。 */

/** 非邊緣頁（規定不寫敘事）只留的那一句：它坐在圖上哪幾層、每層現在讀成什麼——讀圖那一格的讀法（「｜」前那一半；
 *  「與圖一致、未到期」這類狀態字不上畫面）。層名可點，連到圖頁那一層；沒讀過的層只寫名字。最多列 6 個，其餘只數。 */
const SEATS_SHOWN = 6;

function seatsSentence(payload, view) {
  const panel = view.readings;
  const ctx = (panel && panel.context) || {};
  const names = payload.node_names || {};
  const seats = ctx.seats || Object.keys(names);
  const box = el('div', 'row-reason seats-line');
  if (!seats.length) {
    box.textContent = '它在圖上還沒有坐任何一層';
    return box;
  }
  const read = {};
  ((panel && panel.lines) || []).filter((line) => line.role === 'reading').forEach((line) => {
    const m = /^reading:(.+):(layer|socket)$/.exec(line.key) || [];
    const d = line.datum || {};
    if (m[1] && typeof d.value === 'string' && d.value) read[m[1]] = d.value.split('｜')[0];
  });
  box.appendChild(document.createTextNode('它坐的層：'));
  seats.slice(0, SEATS_SHOWN).forEach((node, i) => {
    if (i) box.appendChild(document.createTextNode('、'));
    const link = el('a', null, nodeLabel(node, names[node]));
    link.href = '#/graph/' + encodeURIComponent(node);
    link.title = node;
    box.appendChild(link);
    if (read[node]) box.appendChild(document.createTextNode(`（${read[node]}）`));
  });
  if (seats.length > SEATS_SHOWN) box.appendChild(document.createTextNode(` 等共 ${seats.length} 層`));
  return box;
}

/** 「錯了怎麼知道」的展開：每條反證——誰在盯、多久看一次、觸發後 48 小時做什麼（照抄 downside 面板，與心跳段 2 同一套；
 *  watch 編號放 title，查得到但不擋在句子裡）。研究時寫的風險原文附在後面。 */
function downsideDetail(view) {
  const panel = view.downside;
  const rows = panel ? (panel.lines || []).filter((line) => line.role === 'downside') : [];
  const risks = view.argument ? lineMap(view.argument)['argument:risks'] : null;
  const riskText = risks && risks.datum && typeof risks.datum.value === 'string' && risks.datum.value;
  if (!panel && !riskText) return null;
  return drill('每條反證：多久看一次、觸發後做什麼', () => {
    const box = el('div', 'block-detail');
    if (panel && !rows.length) {
      // 「名下還沒有反證」與「這次沒讀到反證的來源」下一步不同（3.7 R1）：標題跟著產生端宣告的分型走（首屏同一個函式）。
      const head = el('div', 'attention-head', downsideAbsenceHead(panel) + '　');
      const badge = absenceBadge(panel.absence_kind);
      if (badge) head.appendChild(badge);
      box.appendChild(head);
      if (panel.reason) box.appendChild(el('div', 'attention-body', panel.reason));
    } else if (rows.length) {
      const counts = (panel.context || {}).counts || {};
      box.appendChild(el('div', 'rule', `在盯 ${counts.active || 0}｜醒來待判 ${counts.fired || 0}｜`
        + `觸及待處置 ${counts.touched || 0}｜到期待複查 ${counts.expired || 0}｜未盯 ${counts.unwatched || 0}`));
      const list = el('ul', 'weak');
      rows.forEach((line) => {
        const r = line.datum.value || {};
        const li = el('li', null, r.condition || '');
        if (r.watch_id) li.title = 'watch ' + r.watch_id;
        const bits = [r.source_label || line.display_label, (r.state_label || '—') + (r.until ? `（到期 ${r.until}）` : '')];
        if (r.check_frequency) bits.push('多久看一次：' + r.check_frequency);
        if (r.action_48h) bits.push('觸發後要做什麼：' + r.action_48h);
        li.appendChild(el('span', 'rule', bits.join('｜')));
        // 同一筆 watch 只印一列；敘事也以來源鍵連到它時，把另一個來源寫在這裡（不另起一列、不多算一次）。
        if ((r.also || []).length) li.appendChild(el('span', 'rule', '也連到這一條：' + r.also.map((a) => a.source_label).join('、')));
        list.appendChild(li);
      });
      box.appendChild(list);
    }
    ((panel && panel.notes) || []).forEach((text) => box.appendChild(el('p', 'note', text)));
    if (riskText) box.appendChild(argumentSection(risks));
    return box;
  });
}

/* 候選狀態（Phase 3 Step 3.7）。**全部照抄** candidate 面板——字由 materialize 端給（與候選板同一個推導），本畫面不判、不算。
   財務三題「三個字可點、跳到同一頁那一題的數字」（`CANDIDATE_WORDS`／`wordsBlock`／`jumpToNumbers`）9C.6 拆掉：
   數字與出處那一塊 9C.3 起不上頁，三個字點了沒有地方可去。 */

/** 候選狀態在等的那一筆 watch：只印哪天重看（2026-10-29 使用者：「太多日期很沒必要」）——今年的寫月-日。
 *  最晚到期日、等待狀態與 watch id 放 title（查得到，但不擋在句子裡）。 */
function candidateWatchLine(watch) {
  const day = watch.until || watch.expires;
  // 等待已經不在盯（醒了、收了、不存在）＝該重看了；日子到了但 daily 還沒標的，由「敘事該重寫」那一行講
  const woke = watch.status && watch.status !== 'active';
  const line = el('div', woke ? 'warn' : 'row-reason',
    day ? `${dayLabel(day)} ${woke ? '該重看了' : '重看'}` : '在等（沒寫醒來與到期日）');
  const bits = [];
  if (watch.until) bits.push(`${watch.until} 那天醒來重看`);
  if (watch.expires) bits.push(`最晚 ${watch.expires} 到期重問（到期是重問，不是丟掉）`);
  if (watch.status && watch.status !== 'active') bits.push(`這筆等待目前是「${watch.status}」`);
  line.title = bits.concat(['watch ' + watch.watch_id]).join('；');
  return line;
}

/** 日期的短印法：今年的寫「月-日」，別年的印全日期（卡片的重看日同一個規則）。 */
function dayLabel(iso) {
  const text = String(iso || '').slice(0, 10);
  return text.slice(0, 4) === String(new Date().getFullYear()) ? text.slice(5) : text;
}

/** 「錯了怎麼知道」首屏的確認條件：觸及／醒來／到期／未盯的逐條印（整句照 `confirm_line`），還在等的只印
 *  materialize 組好的一句（`confirm_summary`；這一類字只住 `engine_b/disproof.py`，前端不組——見 `confirmLines`）。 */
function confirmBrief(row) {
  const all = (row && row.confirm) || [];
  const moving = all.filter((c) => c.state && c.state !== 'active' && c.state !== 'closed');
  const out = confirmLines({ confirm: moving });
  if (row && row.confirm_summary) out.push(el('div', 'row-reason', row.confirm_summary));
  else if (!('confirm_summary' in (row || {}))) return confirmLines(row);     // 舊 artifact：照舊逐條
  return out;
}

/** 敘事的 confirm 條件（Phase 7 Step 7.0d）：每條一句，**整句由 materialize 端組好**（`engine_b/disproof.py::confirm_line`），
 * 這裡照印不組字。觸及＝「結構確認了」的提醒，不是買進訊號，也不改候選狀態；沒有 confirm 條件就不印。候選板與個股頁共用這一個。 */
function confirmLines(row, tag) {
  return ((row && row.confirm) || []).map((c) => {
    const line = el(tag || 'div', c.state === 'touched' ? 'warn' : 'row-reason', c.line || c.condition);
    if (c.watch_id) line.title = 'watch ' + c.watch_id;
    return line;
  });
}

/** 會不會死（B9）：頂端一排（2026-12-09 使用者讀①：「一堆財務紅燈 這邊這麼多字在幹嘛？ 對我來說只需要一兩句話或是圖表紅燈吧」
 *  「是不是一樣東西 為何我又看到一次？」）——**燈只在這裡出現一次**：四盞照面板的固定順序，各一個色點＋兩三個字
 *  （`.meta.json` 的 `wipeout_short_names`，字只住 `alpha.wipeout.LANE_SHORT_NAMES`）；不是綠的接成一句（每盞的 `short`，
 *  `alpha.wipeout` 給的——前端不判色、不組理由），紅的在前；灰＝沒查到、不是沒事，名字列在句尾。全句、數字與判法不上頁
 *  （給查核的留在 artifact 與 `python -m alpha lights`）。 */
function lampLine(view) {
  const panel = view.wipeout;
  if (!panel) return null;
  const names = (VOCAB && VOCAB.wipeout_short_names) || {};
  const fallback = lampNames();
  const strip = el('div', 'lamp-strip');
  const title = blockTitle('B9');      // 塊名照 page_schema（L16）；讀不到合約不印塊名
  if (title) strip.appendChild(el('span', 'lamp-strip-title', title));
  const said = { red: [], amber: [] };
  const grey = [];
  (panel.lines || []).filter((line) => line.role === 'wipeout').forEach((line) => {
    const value = (line.datum || {}).value || {};
    const name = names[line.key] || fallback[line.key] || plainLine(line.key, line.display_label).replace(/^歸零旗標：/, '');
    const colour = WIPEOUT_COLOURS[value.colour];
    strip.appendChild(el('span', 'lamp-dot', `${colour ? colour.mark : '⬜'}${name}`));
    if (said[value.colour] && value.short) said[value.colour].push(value.short);
    if (!colour) grey.push(name);
  });
  const bits = said.red.concat(said.amber);
  if (grey.length) bits.push(`沒查到：${grey.join('、')}（不是沒事）`);
  const box = el('div', 'lamp-line');
  box.appendChild(strip);
  if (bits.length) box.appendChild(el('div', 'row-reason lamp-say', bits.join('；')));
  return box;
}

/** 塊名：page_schema 的 `blocks[].title`（合約只有一份，前端不另寫，L16；同 `lampNames`）。讀不到合約（舊 server）回空字串，
 *  呼叫的一方就不印那個標題——不在前端留第二份。 */
function blockTitle(key) {
  const blocks = (VOCAB && VOCAB.page_schema && VOCAB.page_schema.blocks) || [];
  const block = blocks.find((b) => b.key === key);
  return (block && block.title) || '';
}

/** 燈名：page_schema 的 B9 元素名（`wipeout/<key>` 那一條 line 對到的元素；合約只有一份，前端不另寫）。 */
function lampNames() {
  const out = {};
  ((VOCAB && VOCAB.page_schema && VOCAB.page_schema.elements) || []).forEach((element) => {
    (element.lines || []).forEach((spec) => {
      if (String(spec).indexOf('wipeout/') === 0) out[String(spec).slice('wipeout/'.length)] = element.label;
    });
  });
  return out;
}

/** ③ 反證（照抄 downside 面板）：首屏只逐條印要你看的（觸及待處置／醒來待判／到期待複查／未盯），在盯的只數條數
 *  （2026-10-29：「1815.TWO 真的太長了」）。每一條的條件、多久看一次、觸發後做什麼在這一塊的展開裡。 */
function disproofBrief(view) {
  const panel = view.downside;
  if (!panel) return [];
  const lines = (panel.lines || []).filter((line) => line.role === 'downside');
  if (!lines.length) return [el('div', 'row-reason', downsideAbsenceHead(panel))];
  const rows = lines.map((line) => line.datum.value || {});
  const moving = rows.filter((r) => r.state && r.state !== 'active');
  const out = moving.map((r) => {
    const line = el('div', 'warn', `反證${r.state_label ? `（${r.state_label}）` : ''}：${r.condition || ''}`);
    if (r.watch_id) line.title = 'watch ' + r.watch_id;
    return line;
  });
  const calm = rows.length - moving.length;
  if (!moving.length) out.push(el('div', 'row-reason', `反證 ${rows.length} 條都在盯，還沒有一條觸及`));
  else if (calm) out.push(el('div', 'row-reason', `其餘反證 ${calm} 條在盯`));
  return out;
}

/** downside 沒有任何一列時的標題：「名下還沒有反證」與「這次沒讀到反證的來源」下一步不同（3.7 R1），跟著產生端宣告的分型走。 */
function downsideAbsenceHead(panel) {
  if (panel.absence_kind === 'not_yet_recorded') return '名下還沒有反證';
  return panel.absence_kind === 'point_in_time_unavailable' ? '回看的那天不推反證與 watch' : '這次沒讀到反證的來源';
}

/** ⑤ 那一題的元件：和持有的 alpha 檔共用的需求錨與層（Phase 7 Step 7.0e）。**整句由 materialize 端組好**
 * （`alpha/providers/candidates.py::shared_bet`），這裡照印——不打分、不排序（依 ticker 字母）、不加權。 */
function sharedBetLines(row, tag) {
  const bet = row && row.shared_bet;
  if (!bet) return [];
  return (bet.lines || []).map((text) => el(tag || 'div', 'row-reason', text));
}

/** 一句四格（A0，2026-11-22）：押什麼、翻倍要哪個營業數字、下一個對帳日、認錯看哪一條。**每一句都由 materialize 端組好**
 * （`alpha/bet_line.py`：寫的人只寫故事紀錄的 bet，押哪一層、對帳日、那一條的 watch 照抄與重算），這裡照印、不組字。
 * 沒寫而且不欠的檔沒有句子——整塊不印。`holder`＝帶著 `bet_line` 的那一份：個股頁是候選列、首頁「依層」是卡片。 */
function betLines(holder) {
  const bet = holder && holder.bet_line;
  return ((bet && bet.lines) || []).map((text) => el('div', 'row-reason bet-row', text));
}

/** 首頁分組的中文（`alpha.candidates.LIST_GROUP_LABELS` 經 `.meta.json` 的那一份；讀不到回 null，不另寫一份）。 */
function listGroupLabel(key) {
  const hit = ((VOCAB && VOCAB.list_groups) || []).find((g) => g.key === key);
  return hit ? hit.label : null;
}

function candidateHeading(view) {
  const panel = view.candidate;
  if (!panel) return null;      // 3.7 之前 materialize 的 artifact 沒有這個面板
  const head = el('div', 'candidate-state');
  head.appendChild(document.createTextNode('候選狀態：'));
  const row = candidateStateRow(view);
  // 起始門沒過（修訂 A10，2026-12-09 使用者「好 go A」）：敘事說可開或不要、門沒過的，狀態直接寫「不可開：卡在 X」——
  // 不用人寫的理由；缺 X 與已持有照印原狀態，四項照印在下一行。舊 artifact 沒有 start_gate 就照舊印標籤。
  const gateBlocked = row && row.start_gate && row.start_gate.ok === false
    && (row.derived === 'precondition_failed' || row.derived === 'gate_blocked');
  if (row) {
    // 軌別接在狀態後（修訂 A11：「可開・B 軌」）；門沒過的不接——軌別沒驗過，印了像是背書
    const trackSuffix = !gateBlocked && row.track_label ? `・${row.track_label}` : '';
    head.appendChild(el('strong', null, gateBlocked ? `不可開：卡在 ${gateLabel(row.gate_blocked_at) || '起始門'}`
      : (row.derived_label || row.derived || '—') + trackSuffix));
    if (row.declared_retired) {
      // 當時寫的是退役的宣告值（11-03 前的等回落）：印當時的字，不印讀法（2026-11-04 R2；INV-6）
      head.appendChild(el('span', 'dim', `（敘事宣告：${row.declared_retired_label || row.declared_retired}）`));
    } else if (row.declared && row.declared !== row.derived) {
      head.appendChild(el('span', 'dim', `（敘事宣告：${row.declared_label || row.declared}）`));
    }
    if (row.edge_note) head.appendChild(el('span', 'dim', '　' + row.edge_note));   // 標記，不是狀態（2026-10-30）
    if (typeof row.stall_days === 'number') head.appendChild(el('span', 'dim', `　滯留 ${row.stall_days} 天`));
    if (row.sheet_verified === false) head.appendChild(el('span', 'dim', '　持股未驗'));
  } else {
    // 非邊緣＝規定不寫敘事，不是「還沒做」（2026-10-28 使用者）：產生端在 context 宣告 edge_state，字取首頁分組字彙那一份。
    // 邊緣但買不到（2026-11-19）同樣規定不寫；buyable 是 null（不知道）照舊印缺席。
    const ctx = panel.context || {};
    const excludedByEdge = Boolean(ctx.is_mega_anchor)
      || (ctx.hard_gate_enabled !== false && ctx.edge_state === 'not_edge');
    const notWritten = (excludedByEdge && listGroupLabel('not_edge_no_narrative'))
      || (ctx.buyable === false && listGroupLabel('not_buyable_no_narrative'));
    const badge = notWritten ? el('span', 'badge', notWritten) : absenceBadge(panel.absence_kind);
    if (badge) head.appendChild(badge);
    if (panel.reason) head.appendChild(el('span', 'dim', '　' + panel.reason));
  }
  return head;
}

function candidateLine(view) {
  const row = candidateStateRow(view);
  if (!row) return candidateHeading(view);
  const node = el('div', 'candidate-line');
  if (row.start_gate) gateBlock(row.start_gate).forEach((n) => node.appendChild(n));
  // 同一版的理由、依據與等待放在頁首研究結論，這裡保留狀態、起始門與系統提示。
  // 「不要」的理由指到哪裡（修訂 A10）：敘事某一格的逐字或三條線卡的某一格；空＝舊紀錄沒指（換版時補）
  if (row && row.derived === 'pass' && Array.isArray(row.pass_basis)) {
    node.appendChild(row.pass_basis.length
      ? el('div', 'row-reason', '理由指到：' + row.pass_basis.map((b) => (b.quote ? `${b.label}「${b.quote}」` : b.label)).join('；'))
      : el('div', 'row-reason dim', '舊紀錄：理由沒指到敘事的某一句或三條線卡的某一格（換版時補）'));
  }

  // 這一行只留候選狀態本身：confirm 條件在短版、燈在頂端那一排（三個字可點跳到「數字與出處」那一支 9C.6 拆掉）。
  if (row) {
    // 起始門的失效理由已在四項那一行底下（`gateBlock`）；舊 artifact 沒有 start_gate 才照舊逐條印
    if (!row.start_gate) (row.preconditions || []).forEach((text) => node.appendChild(el('div', 'row-reason', '前提失效：' + text)));
    // ⚠ 2026-11-03（第 18＋16 條）：只差已定價、重開條件兩行隨等回落併回可開退役（候選列不再帶 open_gaps／reopen）
    // 敘事該重寫：一行、每個原因兩到四個字（`alpha.candidates.rewrite_words`；2026-10-29 使用者：「該重寫為啥沒寫…一目了然」）；
    // 原句放 title。舊 artifact 沒帶 `rewrite_words` 就照舊逐句印。
    if ((row.rewrite_words || []).length) {
      const why = el('div', 'note', '敘事維護原因　' + row.rewrite_words.join('、'));
      why.title = (row.rewrite || []).join('\n');
      node.appendChild(why);
    } else {
      (row.rewrite || []).forEach((text) => node.appendChild(el('div', 'row-reason', text)));
    }
    if (row.note) node.appendChild(el('div', 'row-reason', row.note));
  }
  // 「和其他檔一起看」的連結 2026-11-28 起故事頁裡不印（頁首已有「← 回清單」）；9C.6 連同參數一起拆。
  return node;
}

/* ⚠ **2026-09-23（Phase 0 Step 0b.1）：`priceScale`（那把尺）整個函式退役。**
   它畫的是現價／沒賭對的目標價／賭對的目標價／判斷錯了的目標價／分析師平均，而
   ROADMAP「個股頁」對照表把整把尺列進「拿掉」。走勢圖（`priceCard`）留著——它是脈絡不是訊號。
   接手首屏的是句子、燈、候選狀態與財務三題（Phase 3）。 */

/** 論證的一段（argument 面板的 paragraph：這條鏈怎麼走／風險與認錯條件／時間表）：文字、研究長文、圖裡 claim 的引文，照抄。
 *  2026-10-08 起三段分別住「需求傳導」「錯了怎麼知道」「接下來看什麼」三塊的展開裡（原本是頁尾一張「憑什麼這樣想」卡）。 */
function argumentSection(line) {
  const d = line.datum || {};
  const sec = el('div', 'arg-section');
  if (typeof d.value === 'string' && d.value) {
    sec.appendChild(el('p', 'arg-text', d.value));
  } else {
    sec.appendChild(el('p', 'arg-text muted', '（' + (d.reason || '缺料') + '）'));
  }
  const deps = d.dependencies || {};
  (deps.long_form || []).forEach((item) => {
    const box = el('div', 'arg-long');
    box.appendChild(el('div', 'arg-long-title', item.title || ''));
    box.appendChild(el('div', 'arg-long-text', item.text || ''));
    sec.appendChild(box);
  });
  if ((deps.citations || []).length) {
    const list = el('ul', 'arg-cites');
    deps.citations.forEach((c) => {
      const li = el('li');
      const who = el('span', 'cite-who', `${c.who || '？'}　${c.date || ''}`);
      li.appendChild(who);
      li.appendChild(document.createTextNode('　' + (c.statement || '')));
      if (c.url) {
        const a = el('a', 'cite-link', '原文 ↗');
        a.href = c.url; a.target = '_blank'; a.rel = 'noopener noreferrer';
        if (c.title) a.title = c.title;
        li.appendChild(document.createTextNode(' '));
        li.appendChild(a);
      } else if (c.title) {
        li.title = c.title;
      }
      list.appendChild(li);
    });
    sec.appendChild(el('div', 'arg-long-title', '引文（圖裡的 claim，照抄）'));
    sec.appendChild(list);
  }
  return sec;
}

async function renderDetail(ticker) {
  markNav('stocks', '這一家我們押什麼、憑什麼、什麼會推翻它？');
  let payload;
  try {
    payload = await getJSON(`${API}/stocks/${encodeURIComponent(ticker)}`);
  } catch (err) {
    app.textContent = '';
    const backLink = el('a', 'back', '← 回清單');
    backLink.href = '#/';
    app.appendChild(backLink);
    const box = el('div', 'error');
    const detail = (err.body && err.body.error) || {};
    // 「沒有產頁」（大買家沒有敘事，物化刻意不產）不是讀不到（Phase 9C 第 6 題；L12）——標題不同、不印修法
    if (detail.kind === 'no_page') {
      box.className = 'note-box';
      box.appendChild(el('h2', null, `${ticker} 沒有個股頁`));
      box.appendChild(el('p', null, detail.reason || ''));
      if (detail.note) box.appendChild(el('p', 'note', detail.note));
      app.appendChild(box);
      return;
    }
    // 沒做完的檔不產頁（Phase 9C 修訂 A11）：一句話＋名單上那一個燈＋差什麼——不是讀不到，不印修法
    if (detail.kind === 'not_done') {
      box.className = 'note-box';
      box.appendChild(el('h2', null, `${detail.name || ticker}（${detail.ticker || ticker}）`));
      box.appendChild(el('p', null, detail.note || ''));
      const facts = [detail.label, (detail.gaps || []).length ? '差：' + detail.gaps.join('、') : null].filter(Boolean);
      if (facts.length) box.appendChild(el('p', 'note', facts.join('｜')));
      app.appendChild(box);
      return;
    }
    box.appendChild(el('h2', null, `讀不到 ${ticker} 的判讀`));
    box.appendChild(el('p', null, detail.reason || detail.message || 'request failed'));
    if (detail.remedy) {
      const p = el('p', 'note');
      p.appendChild(document.createTextNode('修法：'));
      p.appendChild(el('code', null, detail.remedy));
      box.appendChild(p);
    }
    if (detail.note) box.appendChild(el('p', 'note', detail.note));
    app.appendChild(box);
    return;
  }

  const view = payload.view;
  app.textContent = '';
  footerWarning.textContent = payload.correlation_warning || '';

  const fromDecisions = app.dataset.fromDecisions === 'yes';
  const back = el('a', 'back', fromDecisions ? '← 回我的決定' : '← 回清單');
  back.href = fromDecisions ? '#/decisions' : '#/';
  app.appendChild(back);

  const head = el('div', 'detail-head');
  head.appendChild(el('h1', null, payload.ticker));
  head.appendChild(el('div', 'company', payload.company_label || ''));
  const what = whatLine(payload);
  if (what) head.appendChild(what);
  const sub = headerLine(payload);
  if (sub) head.appendChild(sub);
  head.appendChild(el('div', 'detail-sub', readingDates(payload)));
  head.appendChild(el('div', 'detail-sub', checkCoverage(payload)));
  head.appendChild(reviewButton(payload));
  app.appendChild(head);
  const status = statusLine(view);
  const { body, checks } = stockPage(payload, view);
  app.appendChild(personalDecision(payload.personal_decision, true));
  const change = researchUpdate(payload.research_update, payload.personal_decision, true);
  if (change) {
    change.id = 'today-research';
    change.tabIndex = -1;
    app.appendChild(change);
  }
  const thin = companyEarly(payload.early_cards, false, payload.early_pending);
  if (thin) app.appendChild(thin);
  const recap = researchRecap(view, checks, pageResearchWork(payload));
  if (recap) app.appendChild(recap);
  app.append(priceTopBlock(payload), status, body);
  window.scrollTo(0, 0);
}

/** 研究者的最新結論。只有正式登記的條件才印追蹤狀態，不能把研究建議當成使用者的選擇。 */
function researchRecap(view, checks, work) {
  const row = candidateStateRow(view);
  if (!row) return null;
  const panel = el('section', 'research-recap');
  const title = el('h2', null, '上次研究結論');
  if (row.research_on) title.appendChild(el('span', null, row.research_on));
  panel.append(title, candidateHeading(view));
  const blocked = row.derived === 'gate_blocked' || (row.derived === 'precondition_failed' && row.start_gate?.ok === false);
  if (!blocked) {
    const reason = row.reason_story || (row.reason ? '理由：' + row.reason : '');
    if (reason) panel.appendChild(el('p', 'recap-reason', reason));
    else panel.appendChild(el('p', 'note', '這版沒有可顯示的研究理由'));
    if (row.reason_story && row.reason && row.reason !== row.reason_story) {
      panel.appendChild(drill('依據', () => el('div', 'row-reason basis-text', row.reason)));
    }
    if (row.research_note) {
      const note = el('p', 'recap-note', row.research_note);
      if (row.research_note.length > 160) panel.appendChild(drill('研究備註', () => note));
      else {
        note.prepend(el('b', null, '研究備註　'));
        panel.appendChild(note);
      }
    } else {
      panel.appendChild(el('p', 'note', row.research_note === '' ? '這一版未另留研究備註' : '本頁尚未載入這一版的研究備註'));
    }
  }
  if (work || row.rewrite?.length || row.rewrite_words?.length) {
    panel.appendChild(el('p', 'note', '研究｜' + (work || '敘事待核對') + '。由研究端跟進，個人決定另列。'));
  }
  panel.appendChild(checks);
  return panel;
}

/* ---------- 個股頁頂端：走勢圖＋現價（Phase 9C Step 9C.3；資料是 9C.1 物化好的 `price_top`） ----------
   2026-12-08 使用者定走勢圖進 9C。前端只切陣列畫線、照印算好的數（現價、當日漲跌、各區間高低點），不另算；
   價格是脈絡不是訊號——不畫均線與技術指標、不標便宜或貴。三個區間用按鈕切，預設照物化給的那一個（一年）。
   區間的高低點取自畫的那條線（還原收盤），標籤寫明「還原」，不和現價（原始收盤）當同一種數並排（9C.2 R2 F3）。 */

function priceTopBlock(payload) {
  const top = payload.price_top;
  const box = el('section', 'price-top');
  if (!top) {
    box.appendChild(el('p', 'note', '股價：這一份判讀還沒有頂端價格（舊的物化結果——重跑 python -m webapp materialize）'));
    return box;
  }
  if (top.absence) {
    box.appendChild(el('p', 'note', `股價：沒有——${top.absence.reason || absenceLabel(top.absence.kind) || '沒說為什麼'}`));
    return box;
  }
  const notes = ((VOCAB && VOCAB.price_top) || {}).notes || {};
  box.appendChild(priceTopHead(top, notes));
  const windows = (top.windows || []).filter((w) => w && w.key);
  const chartHost = el('div', 'price-top-chart');
  const rangeLine = el('div', 'price-top-range');
  const toggle = el('div', 'view-toggle price-top-toggle');
  const show = (key) => {
    const w = windows.find((x) => x.key === key);
    toggle.querySelectorAll('button').forEach((b) => b.classList.toggle('on', b.getAttribute('data-window') === key));
    chartHost.textContent = '';
    rangeLine.textContent = '';
    if (!w || w.absence || typeof w.start_index !== 'number') {
      chartHost.appendChild(el('p', 'note', `${(w && w.label) || key}：畫不出來——${(w && w.absence && w.absence.reason) || '這個區間沒有資料'}`));
      return;
    }
    const series = top.dates.slice(w.start_index).map((d, i) => ({ session_date: d, close: top.closes[w.start_index + i] }));
    chartHost.appendChild(lineChart(series, { ariaLabel: `${payload.ticker} ${w.label}收盤（還原）`,
      emptyNote: '這個區間少於兩根日線，畫不出線。' }));
    const bits = [];
    if (w.high) bits.push(`區間高 ${fmtNumber(w.high.value, decimalsFor(w.high.value))}（${dayLabel(w.high.date)}）`);
    if (w.low) bits.push(`低 ${fmtNumber(w.low.value, decimalsFor(w.low.value))}（${dayLabel(w.low.date)}）`);
    rangeLine.textContent = bits.length ? `${bits.join('・')}——還原收盤` : '';
    rangeLine.title = notes.line_basis || '';
  };
  windows.forEach((w) => {
    const b = el('button', 'toggle-btn', w.label || w.key);
    b.type = 'button';
    b.setAttribute('data-window', w.key);
    if (w.absence) b.title = w.absence.reason || '';
    b.addEventListener('click', () => show(w.key));
    toggle.appendChild(b);
  });
  if (windows.length) box.appendChild(toggle);
  box.appendChild(chartHost);
  box.appendChild(rangeLine);
  show((windows.find((w) => w.key === top.default_window) || windows[0] || {}).key);
  return box;
}

/** 頂端那一行：現價（最後一根的原始收盤，照報價單位印——GBp 不改成英鎊）、收盤日、當日漲跌（最後兩根還原收盤的比）。 */
function priceTopHead(top, notes) {
  const head = el('div', 'price-top-head');
  const cur = top.current || {};
  if (typeof cur.value === 'number') {
    head.appendChild(el('span', 'price-top-now', fmtQuantity(cur.value, cur.quote_unit) || '—'));
    head.appendChild(el('span', 'dim', `${dayLabel(cur.date)} 收盤`));
  } else {
    head.appendChild(el('span', 'dim', `現價：沒有——${(cur.absence && cur.absence.reason) || '沒說為什麼'}`));
  }
  const day = top.day_change || {};
  if (typeof day.ratio === 'number') {
    head.appendChild(el('span', 'price-top-day ' + signClass(day.ratio), `當日 ${signedPct(day.ratio, 2)}`));
  } else if (day.absence) {
    head.appendChild(el('span', 'dim', `當日漲跌：—（${day.absence.reason || '沒說為什麼'}）`));
  }
  head.title = [notes.current_basis, notes.context].filter(Boolean).join('\n')
    + (cur.basis === 'provider_close' ? '\n這一檔本機沒有日線，現價是連外抓到的最後一根' : '');
  return head;
}

/** 頂端緊接的一塊狀態（9C.3）：候選狀態（理由、在等的那一筆）＋會不會死那一排（四個色點，不是綠的接一句；
 *  2026-12-09 讀① 起燈只在這裡出現一次）。原本放在故事頁「回頭看」那一節的 verdict 搬到這裡。
 *  敘事的舊狀態燈（舊 refresh 判法「有假設改過，判斷還沒重看」）2026-12-09 修訂 A9 不上頁——30 頁亮、說不出是哪一條；
 *  artifact 的 `brief_status_light` 那一格 9C.6 才拆。 */
/** 起始門四項（修訂 A10；A11 改名）：一行「起始門 分軌 ✓ 層讀過 ✗ …」，沒過的每一項底下一句卡在哪（字是候選板的 `start_gate`
 *  每一項的失效理由，畫面不另寫）。每一檔有 v2 敘事的都印——可開、缺 X、不要、已持有一樣。 */
function gateBlock(gate) {
  const out = [];
  const line = el('div', 'gate-row');
  line.appendChild(el('span', 'gate-title', '起始門'));
  (gate.items || []).forEach((item) => {
    line.appendChild(el('span', item.ok ? 'gate-ok' : 'gate-no', `${gateLabel(item.label)} ${item.ok ? '✓' : '✗'}`));
  });
  out.push(line);
  (gate.items || []).filter((item) => !item.ok).forEach((item) => {
    // 失效理由多半自己就以那一項開頭（「會死嗎是紅…」）：開頭已是項名就不再前綴，同一個詞不印兩次
    (item.failed || []).forEach((text) => out.push(el('p', 'gate-why',
      String(text).startsWith(item.label) ? text : `${gateLabel(item.label)}：${text}`)));
  });
  return out;
}

function statusLine(view) {
  const box = el('div', 'status-line');
  const candidate = candidateLine(view);
  if (candidate) box.appendChild(candidate);
  const lamp = lampLine(view);
  if (lamp) box.appendChild(lamp);
  return box;
}

/* ---------- 個股頁新框架（Phase 8 Step 8.2；plan `docs/plans/2026-11-26-001-feat-phase8-story-page-app-plan.md` §2.7） ----------
   2026-11-26 使用者：「樣板取代APP個股頁」「2 全部換」。一頁＝頁首 → 有故事頁：版本一行（過期一條橫幅）→ 故事片段、每條等待
   後面加徽章；沒有故事頁：一行「還沒做深」→ 淺寫頁首 → 短故事。
   2026-11-28 使用者：「系統裡的它就融合進整個報告裡面啊…系統裡的它就是報告內容啊 你為何一直要把他們綁在一起 變成一段不知道
   為什麼突然出現的一坨文字？根本無法消化」——**沒有「系統裡的它」那一節**：系統的每一項拆開（`systemPieces`），各自放進講同一件事
   的那一節、接在那一節的字後面（一節一個灰框「系統現值・每天更新」，`liveBox`）；放哪一節只有一張表（`SYSTEM_PLACES`）。
   故事頁照節（`placeInStory`），沒做深的檔照短故事的格（`shortStory`）；表裡那一節不存在就放進「回頭看」那一節／最後一個灰框，不丟。
   舊版個股頁（`#/old/<代號>`，過渡期）2026-11-28 使用者「刪」：頁尾的連結拿掉，存著的舊連結轉到這一頁（`route`）。
   片段是研究 session 寫的 HTML：寫入時檢查一次、物化時再檢查一次、這裡第三次——照 `.meta.json` 的白名單**重建節點**
   （白名單與網址規則只有 `alpha.narrative.story_page` 那一份，L16）；白名單外的丟掉並在主控台記一筆。不用 innerHTML。
   SVG 的命名空間用畫圖那一段的 `SVG_NS`（同一個值，不另宣告——2026-10-08 撞名整頁空白、測試全綠）。 */

function stockPage(payload, view) {
  const box = el('div', 'stock-page');
  const sp = payload.story_page;
  const article = sp && sp.html ? storyFragment(sp.html) : null;
  // 每一檔同一個骨架（2026-12-09 使用者讀①：「點進去每一檔都長得太不一樣了…要不要全部都先換成短版？」）：頂端（走勢圖＋狀態＋燈，
  // `renderDetail`）→ 短版（`shortPage`）→ 下面才是長版故事（做深的檔）或淺寫（沒做深、有淺寫的檔）。
  const pieces = article ? systemPieces(payload, view) : {};
  const firstCard = Object.keys(pieces).filter((key) => key.indexOf('card:') === 0).map((key) => pieces[key][0]).find(Boolean);
  const { blocks, checks } = shortPage(payload, view, firstCard || null);
  blocks.forEach((node) => box.appendChild(node));
  const long = el('section', 'long-story');
  long.appendChild(el('h2', 'long-story-title', article ? '長版故事' : '長版故事：還沒做深'));
  if (article) {
    long.appendChild(storyPageHead(sp));
    placeInStory(article, pieces);
    markEarlierPassages(payload, article, pieces, long);
    // 「和系統對不上的」那一節不上頁（2026-12-09 讀①：「這一段想表達什麼」）——那是研究要補的洞，留在故事頁的帳與待做清單
    const gap = article.querySelector('#sp-system-gap');
    if (gap) gap.remove();
    article.querySelectorAll('[data-wait]').forEach((node) => {
      // 表格的一列：徽章放進最後一格（直接掛在 tr 底下，瀏覽器會把它擠到表格外）
      const host = node.localName === 'tr' ? (node.lastElementChild || node) : node;
      host.appendChild(waitBadge(sp, node.getAttribute('data-wait')));
    });
    foldChapters(article, long);
    long.appendChild(article);
  } else {
    const hero = heroBlock(view);
    if (sp && sp.absence) {
      long.appendChild(el('div', 'warn', `故事頁讀不到：${sp.absence.reason || absenceLabel(sp.absence.kind) || '沒說為什麼'}`));
    } else if (sp && sp.html) {
      long.appendChild(el('div', 'warn', '故事頁的白名單讀不到（.meta.json 是舊的：重跑 python -m webapp materialize）——不印片段'));
    } else if (!hero) {
      // 有故事頁只是印不出來時不說「還沒做深」（做了、只是這一輪讀不到——上面那一行講原因）
      long.appendChild(el('p', 'note not-deep', '上面的短版就是這一檔目前寫到的全部。'));
    }
    if (hero) long.appendChild(hero);
  }
  box.appendChild(long);
  return { body: box, checks };
}

// 晨查只指出當天仍須重核的位置。保留當時原文，不從內文猜改動，也不把舊註記貼到新版。
function markEarlierPassages(payload, article, pieces, long) {
  const check = payload.research_update?.check;
  if (!check?.passages?.length) return;
  const story = payload.story_page;
  const card = payload.three_lines?.card;
  let unmatched = false;
  for (const {edition, section} of check.passages) {
    const isStory = edition === story.page_id && !story.stale;
    const isCard = edition === card?.card_id;
    const host = article.querySelector('#sp-' + section);
    const target = isStory ? host : isCard && pieces['card:' + section]?.[0];
    if (!target) {
      unmatched = true;
      continue;
    }
    const title = host?.querySelector(':scope > h2');
    if (title && !title.querySelector('.review-marker')) {
      title.appendChild(el('span', 'review-marker', '今日有更新'));
    }
    const warning = el('div', 'review-passage');
    warning.appendChild(el('span', '', isStory ? '本段仍是原判斷，部分內容待核。' : '這張卡仍是原估計，部分依據待核。'));
    const link = el('button', 'ask-btn', '對照今日查核 ↑');
    link.type = 'button';
    link.addEventListener('click', () => {
      const current = document.getElementById('today-research');
      current?.focus({preventScroll: true});
      current?.scrollIntoView({block: 'center'});
    });
    warning.appendChild(link);
    if (isStory && title) title.after(warning);
    else target.before(warning);
  }
  if (unmatched) long.appendChild(el('div', 'note', '晨查指出的舊段落與目前頁面未對上，請先看頁首查核。'));
}

// 沿用原來的標題與節點，保留表格、等待與來源。舊片段若沒有標題就原樣顯示。
function foldChapters(article, long) {
  // 寫作時標記可獨立閱讀的重點。搬動同一節，保留原來的圖、連結、卡片與等待。
  const hero = article.querySelector(':scope > header');
  if (hero) hero.after(...article.querySelectorAll(':scope > section.read-first'));
  const chapters = [];
  article.querySelectorAll(':scope > section').forEach((section) => {
    const title = section.querySelector(':scope > h2');
    if (!title) return;
    const chapter = el('details', 'story-chapter');
    const summary = el('summary');
    section.before(chapter);
    summary.appendChild(title);
    chapter.append(summary, section);
    chapters.push(chapter);
  });
  if (!chapters.length) return;
  article.classList.add('chapter-list');
  const button = el('button', 'ask-btn chapter-switch');
  button.type = 'button';
  const allOpen = () => chapters.every((item) => item.open);
  const update = () => { button.textContent = allOpen() ? '收合各章' : '展開各章'; };
  chapters.forEach((item) => item.addEventListener('toggle', update));
  button.addEventListener('click', () => {
    const open = !allOpen();
    chapters.forEach((item) => { item.open = open; });
    update();
  });
  update();
  long.querySelector('.long-story-title').appendChild(button);
}

/* ---------- 短版（2026-12-09 使用者讀① 修訂：每一檔同一個骨架）：短故事三句 → 三條線一列（有卡才有）→ 快篩 → 在等什麼。
   燈只在頂端那一排（`lampLine`），全句與數字不上頁；確認條件與反證只在這裡（長版故事裡的等待只掛徽章）。 ---------- */

function shortPage(payload, view, firstCard) {
  const row = candidateStateRow(view);
  const out = [];
  const story = el('div', 'shallow-block');
  const bets = betLines(row);
  // 同版故事可以沒有賭注句。是否欠寫由原判讀提供，空白不代表故事不存在。
  const rule = bets.length ? null : noNarrativeRule(view);
  const bet = row?.bet_line;
  const seatsOnly = !rule && row?.story_id && bet?.owed === false && Array.isArray(bet.lines)
    && !bet.lines.length && (bet.state === 'stale' || bet.state === 'not_written');
  story.appendChild(el('div', 'group-title', seatsOnly ? '供應鏈位置' : '短故事'));
  if (bets.length) bets.forEach((n) => story.appendChild(n));
  else {
    if (!seatsOnly) story.appendChild(el('p', 'note', rule || '這版的賭注摘要未核對'));
    story.appendChild(seatsSentence(payload, view));
  }
  out.push(story);
  const price = priceRow(payload, firstCard);
  const screen = screenBlock(payload);
  const lines = payload.three_lines || {};
  // 缺席與過期照原樣攤開，避免讀者在摺疊下錯過警語。
  if (lines.card?.status === 'ok' && lines.card.summary && !lines.card.possibly_stale
      && lines.screen && !lines.screen.absence && !price.querySelector('.warn')) {
    const numbers = el('details', 'reading-numbers');
    numbers.append(el('summary', null, '看三條線與試算條件'), price);
    out.push(screen, numbers);
  } else {
    out.push(price, screen);
  }
  const checks = el('div', 'recap-checks');
  const calendar = row?.check_calendar || [];
  const when = calendar.find((item) => item.kind === 'when_slot' && !item.yearless);
  const heading = el('h3', null, '重看條件');
  if (when) heading.appendChild(el('span', null, '核對日 ' + when.date));
  checks.appendChild(heading);
  if (row?.watch) checks.appendChild(candidateWatchLine(row.watch));
  confirmBrief(row).forEach((n) => checks.appendChild(n));
  // 已觸及、到期和未追蹤仍逐條顯示。舊版沒有摘要時，confirmBrief 已列出全部。
  const active = row?.confirm_summary ? (row.confirm || []).filter((item) => item.state === 'active') : [];
  // 沿用同一個對帳日曆的順序。期限是到期重問日，不能當作消息必然公布的日期。
  const nearest = calendar.find((item) => item.kind === 'confirm_expiry' && item.watch_id
    && active.some((c) => c.watch_id === item.watch_id && c.until === item.date));
  const index = nearest ? active.findIndex((c) => c.watch_id === nearest.watch_id) : -1;
  if (index >= 0) {
    const [first] = active.splice(index, 1);
    checks.appendChild(el('p', 'recap-next', first.line || first.condition));
  }
  if (active.length) {
    checks.appendChild(drill((nearest ? '其餘重看條件' : '查看重看條件') + ' · ' + active.length, () => {
      const list = el('ul', 'review-waits');
      confirmLines({ confirm: active }, 'li').forEach((item) => list.appendChild(item));
      return list;
    }));
  }
  if (checks.children.length === 1) checks.appendChild(el('div', 'note', '本頁未列出確認條件'));
  const risks = el('div', 'shallow-block');
  risks.appendChild(el('div', 'group-title', '什麼會推翻判斷'));
  [...disproofBrief(view), downsideDetail(view)].filter(Boolean).forEach((n) => risks.appendChild(n));
  if (risks.children.length === 1) risks.appendChild(el('p', 'note', '本頁未列出反證'));
  out.push(risks);
  return { blocks: out, checks };
}

/** 三條線一列（2026-12-09 使用者讀①：「已定價跟三條線需不需要合成一張…都是在論目前價格跟未來價格？」——合成這一列）：
 *  卡算好的摘要（`card.summary`，字由 `alpha.three_lines_page.card_summary` 排好）照印：① 低谷約現價幾倍、② 現價要的營收是
 *  哪一年的共識的幾倍（＝現價買到哪一年）、③ 每個做滿情境的倍數與它要的營收、淨利率和共識並排。不組字、不算數。
 *  怎麼算的：做深頁跳到長版故事裡卡的第一塊（`firstCard`）；沒做深的頁把卡的幾塊照順序收在一個展開。
 *  卡不是「有」：照四種狀態印一句（理由自己講到「三條線卡」就只印理由）。 */
function priceRow(payload, firstCard) {
  const card = (payload.three_lines || {}).card;
  const words = ((VOCAB && VOCAB.three_lines) || {}).card_status || {};
  if (!card) return el('div', 'note', '三條線卡：這一份判讀還沒有（舊的物化結果——重跑 python -m webapp materialize）');
  if (card.status !== 'ok' || !card.summary) {
    const reason = card.status === 'ok' ? '這一份判讀的卡沒有頂端摘要（舊的物化結果——重跑 python -m webapp materialize）'
      : (card.reason || '');
    const text = reason.indexOf('三條線卡') >= 0 ? reason
      : `三條線卡：${words[card.status] || card.status}${reason ? `——${reason}` : ''}`;
    return el('div', card.status === 'no_card' ? 'note' : 'warn', text);
  }
  const s = card.summary;
  const box = el('div', 'shallow-block tl-summary');
  box.appendChild(el('div', 'group-title', '現價買了什麼、還沒買的要什麼（三條線）'));
  box.appendChild(el('div', 'tl-sum-row', `① ${s.floor || '—'}`));
  box.appendChild(el('div', 'tl-sum-row', `② ${s.paid || '—'}`));
  if (s.paid) {
    box.appendChild(el('div', 'row-reason margin-guide',
      '共識淨利率由同年度預估每股盈餘、稀釋股數和營收反推。常態淨利率是研究時設定的測試區間。給同樣的本益比，每百元賺得越少，撐住股價所需的營收就越高。'));
  }
  (s.ceilings || []).forEach((c) => {
    box.appendChild(el('div', 'tl-sum-row', `③ ${c.name}：${c.ratio ? `約現價的 ${c.ratio}` : `算不出來——${c.reason || '沒說為什麼'}`}`));
    (c.needs || []).forEach((text) => box.appendChild(el('div', 'row-reason tl-sum-need', text)));
  });
  if (card.possibly_stale) box.appendChild(el('div', 'warn', '這張卡可能過期（財報期或現價舊了）：缺口寫在卡的第一塊'));
  if (firstCard) {
    const link = el('button', 'word word-link card-jump', '怎麼算的、每個情境要什麼條件 ↓');
    link.type = 'button';
    link.addEventListener('click', () => {
      const chapter = firstCard.closest('details.story-chapter');
      if (chapter) chapter.open = true;
      firstCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    const words2 = el('div', 'candidate-words');
    words2.appendChild(link);
    box.appendChild(words2);
  } else {
    const blocks = cardPieces(payload);
    const nodes = Object.keys(blocks).map((key) => blocks[key][0]).filter(Boolean);
    if (nodes.length) {
      box.appendChild(drill('怎麼算的、陷阱與供給時鐘', () => {
        const body = el('div', 'block-detail');
        nodes.forEach((n) => body.appendChild(n));
        return body;
      }));
    }
  }
  return box;
}

/** 沒寫敘事時的那一句：非邊緣（或邊緣但買不到）是規定不寫敘事、不是還沒寫，字取首頁分組字彙那一份；其他情況回 null。 */
function noNarrativeRule(view) {
  const ctx = (view.candidate || {}).context || {};
  const excludedByEdge = Boolean(ctx.is_mega_anchor)
    || (ctx.hard_gate_enabled !== false && ctx.edge_state === 'not_edge');
  return (excludedByEdge && listGroupLabel('not_edge_no_narrative'))
    || (ctx.buyable === false && listGroupLabel('not_buyable_no_narrative')) || null;
}

/** 只讀來源已經算好的年增與估值歷史。分部占比、不明頻率、欠缺的樣本都不當成營收。 */
function screenHistory(view, box) {
  const rows = view?.three_questions?.lines || [];
  const get = (key) => rows.find((r) => r.datum?.dependencies?.row_key === key)?.datum;
  const series = get('in_numbers_series');
  const basis = series?.dependencies?.basis || '';
  const period = /月營收/.test(basis) ? '月' : /季營收/.test(basis) ? '季' :
    /半年營收/.test(basis) ? '半年' : /年度營收/.test(basis) ? '年' : '';
  if (period && Array.isArray(series.value) && series.status === 'available' && !series.absence_kind) {
    const points = series.value.slice(-4);
    const date = (p) => period === '月' ? p.data_month : p.period_end;
    if (points.length >= 2 && points.every((p) => p && typeof date(p) === 'string') && points.some((p) => Number.isFinite(p.yoy))) {
      box.appendChild(el('div', 'row-reason', period + '營收年增率 · 與上年同期比'));
      const strip = el('div', 'tl-trend');
      for (const p of points) {
        const cell = el('div');
        cell.append(el('small', null, date(p).slice(0, 7)), el('strong', null, signedPct(p.yoy)));
        strip.appendChild(cell);
      }
      box.appendChild(strip);
    }
  }
  const hist = get('own_history_pctile');
  const h = hist?.dependencies?.detail;
  const kind = hist?.dependencies?.basis;
  if (hist?.status === 'available' && !hist.absence_kind && ['P/S', 'EV/S'].includes(kind)
      && Number.isFinite(h?.multiple_today) && Number.isFinite(h.median) && h.window_start && h.window_end) {
    const name = kind === 'P/S' ? '市值' : '企業價值';
    box.appendChild(el('div', 'tl-trend-line', name + ' ÷ 過去一年營收　' +
      fmtNumber(h.multiple_today, 1) + ' 倍　歷史中位數 ' + fmtNumber(h.median, 1) + ' 倍'));
    box.appendChild(el('div', 'row-reason', h.window_start + ' 至 ' + h.window_end + ' · 各日用當時已公布的營收'));
  }
}

// 快篩比較營收與自身歷史。估值門檻只在個股三條線呈現，原始格與算法留在物化資料。
function screenBlock(payload) {
  const lines = payload.three_lines;
  const box = el('div', 'shallow-block tl-screen');
  box.appendChild(el('div', 'group-title', '快篩'));
  const screen = lines && lines.screen;
  if (!screen) {
    box.appendChild(el('p', 'note', '快篩：這一份判讀還沒有（舊的物化結果——重跑 python -m webapp materialize）'));
    return box;
  }
  if (screen.absence) {
    box.appendChild(el('p', 'note', `快篩：沒有——${screen.absence.reason || absenceLabel(screen.absence.kind) || '沒說為什麼'}`));
    return box;
  }
  const cells = screen.cells || {};
  screenHistory(payload.view, box);
  const pe = cells.pe_next;
  const high = cells.drawdown_52w;
  const facts = [];
  if (pe && !pe.absence_kind && pe.detail?.fiscal_label && Number.isFinite(pe.value)) {
    facts.push(pe.detail.fiscal_label + ' 共識本益比 ' + screenCellText(pe));
  }
  if (high && !high.absence_kind && Number.isFinite(high.value)) {
    facts.push('距 52 週高點 ' + screenCellText(high));
  }
  if (facts.length) box.appendChild(el('div', 'tl-trend-line', facts.join('　')));
  const notes = [];
  const cap = cells.market_cap;
  if (cap && !cap.absence_kind && Number.isFinite(cap.value)) notes.push('市值 ' + screenCellText(cap));
  if (pe && !pe.absence_kind && Number.isFinite(pe.value) && Number.isFinite(pe.detail?.analyst_count)) {
    notes.push('每股盈餘預估 ' + pe.detail.analyst_count + ' 家');
  }
  if (notes.length) box.appendChild(el('div', 'row-reason', notes.join(' · ')));
  for (const [cell, label] of [[pe, '共識本益比'], [high, '距 52 週高點'], [cap, '市值']]) {
    if (cell?.absence_kind) box.appendChild(el('div', 'row-reason', label + ' ' +
      (cell.reason || absenceLabel(cell.absence_kind) || cell.absence_kind)));
  }
  if (!facts.length && !notes.length && ![pe, high, cap].some((cell) => cell?.absence_kind)) {
    box.appendChild(el('div', 'row-reason', '尚無可比較的行情與預估'));
  }
  return box;
}

// 快篩的三個純量只排版，日期和幣別由物化結果提供。
function screenCellText(cell) {
  if (cell.unit === 'fraction') return fmtRatioPct(cell.value, 1);
  if (cell.unit === 'ratio') return fmtNumber(cell.value, 1) + ' 倍';
  return fmtBig(cell.value) + (cell.currency ? ' ' + cell.currency : '');
}

/** 淺寫頁首（2026-11-27 使用者「走2」：沒做深的檔「我看不懂」、不知道要不要做深）：標題一句＋三四段，句尾〔來源〕畫成
 *  故事頁同一種標籤與圖例。只用帳上已有的敘事與證據寫（沒有對外蒐證），頁上寫明「淺寫」。沒寫＝null，下面照舊印短故事。 */
function heroBlock(view) {
  const row = ((view.brief && view.brief.lines) || []).find((r) => r.key === 'story:hero');
  const value = row && row.datum && row.datum.value;
  if (!value || typeof value !== 'object' || !value.title) return null;
  const box = el('div', 'story-hero');
  box.appendChild(el('div', 'story-hero-note', '淺寫：只用已有的敘事與證據寫，還沒對外蒐證'));
  box.appendChild(el('h3', 'story-hero-title', value.title));
  (Array.isArray(value.paragraphs) ? value.paragraphs : []).forEach((text) => box.appendChild(heroParagraph(text)));
  const legend = storyLegend();
  if (legend) box.appendChild(legend);
  return box;
}

/** 一段頁首：句尾〔等級〕換成標籤（等級只認 `.meta.json` 的 `source_levels`；認不得的照字印，不吞）。 */
function heroParagraph(text) {
  const p = el('p', 'story-hero-p');
  const levels = new Set((((VOCAB && VOCAB.story_page) || {}).source_levels) || []);
  String(text || '').split(/(〔[^〔〕]{1,8}〕)/).forEach((part) => {
    const mark = /^〔([^〔〕]{1,8})〕$/.exec(part);
    if (mark && levels.has(mark[1])) {
      const chip = el('span', 'src', mark[1]);
      chip.setAttribute('data-src', mark[1]);
      p.appendChild(chip);
    } else if (part) {
      p.appendChild(document.createTextNode(part));
    }
  });
  return p;
}

/** 故事頁的白名單與網址規則（`.meta.json` 的 `story_page`）。讀不到、或缺任何一條規則就回 null——寧可不印片段，也不放寬
 *  （缺的規則若拿空字串建 RegExp，會變成什麼都收）。 */
function storyRules() {
  const v = VOCAB && VOCAB.story_page;
  const p = (v && v.patterns) || {};
  const patterns = [p.id, p.href, p.url_ref, p.bad_scheme];
  if (!v || !Array.isArray(v.html_tags) || !Array.isArray(v.svg_text_only)
      || !patterns.every((s) => typeof s === 'string' && s)) return null;
  try {
    return {
      html: new Set(v.html_tags), svg: new Set(v.svg_tags || []), global: new Set(v.global_attrs || []),
      svgAttrs: new Set(v.svg_attrs || []), tagAttrs: v.tag_attrs || {}, text: new Set(v.text_attrs || []),
      levels: new Set(v.source_levels || []), textOnly: new Set(v.svg_text_only),
      id: new RegExp(p.id), href: new RegExp(p.href), urlRef: new RegExp(p.url_ref), bad: new RegExp(p.bad_scheme),
    };
  } catch (err) {
    return null;
  }
}

/** 故事片段 → 重建好的 `<article class="story-page">`；白名單讀不到或根元素不對＝null。
 *  DOMParser 的文件不執行程式、不載資源；它會把片段包進 `<html><body>`，所以從 body 的子節點走。 */
function storyFragment(html) {
  return fragmentRoot(html, 'story-page');
}

/** 片段 → 重建好的 `<article class="<rootClass>">`（故事頁 `story-page`、三條線卡 `tl-card`——9C.3 起兩種片段走同一份白名單、
 *  同一條重建路，白名單只住 `alpha.narrative.story_page`，L16）；白名單讀不到或根元素不對＝null。 */
function fragmentRoot(html, rootClass) {
  const rules = storyRules();
  if (!rules) return null;
  const doc = new DOMParser().parseFromString(String(html || ''), 'text/html');
  const dropped = [];
  const nodes = Array.from(doc.body.childNodes).map((child) => storyNode(child, rules, false, dropped)).filter(Boolean);
  if (dropped.length) console.warn(`片段（${rootClass}）：白名單外的丟掉了`, dropped);
  return nodes.find((n) => n.nodeType === Node.ELEMENT_NODE && n.localName === 'article'
    && n.classList.contains(rootClass)) || null;
}

/** 重建一個節點（遞迴）：白名單內的標籤照建（SVG 一律 createElementNS，否則畫不出來而且不報錯），白名單內的屬性照規則
 *  過一次（`storyAttrValue`）；其餘丟掉、記進 `dropped`。文字一律 createTextNode。 */
function storyNode(node, rules, inSvg, dropped) {
  if (node.nodeType === Node.TEXT_NODE) return document.createTextNode(node.nodeValue);
  if (node.nodeType !== Node.ELEMENT_NODE) return null;      // 註解、處理指令：寫入時就拒收了，這裡照丟
  const local = String(node.localName || '');
  const name = local.toLowerCase();
  const svg = inSvg || name === 'svg';
  if (!(svg ? rules.svg.has(name) : rules.html.has(name))) {
    dropped.push(`<${local}>`);
    return null;
  }
  const out = svg ? document.createElementNS(SVG_NS, local) : document.createElement(name);
  const own = svg ? rules.svgAttrs : new Set(rules.tagAttrs[name] || []);
  Array.from(node.attributes).forEach((attr) => {
    const lower = attr.name.toLowerCase();
    if (lower === 'xmlns') return;                              // createElementNS 已經給了命名空間
    const allowed = (rules.global.has(lower) || own.has(lower)) && lower.indexOf('on') !== 0 && lower !== 'style';
    const value = allowed ? storyAttrValue(rules, lower, attr.value) : null;
    if (value === null) {
      dropped.push(`${local}[${lower}]`);
      return;
    }
    out.setAttribute(svg ? attr.name : lower, value);           // SVG 屬性分大小寫（viewBox）：用 DOM 給的原名
  });
  if (!svg && name === 'a') storyLink(out);
  // svg 的 title／desc 只放字：瀏覽器把它們裡面的標記當 HTML 讀（`SVG_TEXT_ONLY`；寫入與物化同一條）
  const textOnly = svg && rules.textOnly.has(name);
  Array.from(node.childNodes).forEach((child) => {
    if (textOnly && child.nodeType !== Node.TEXT_NODE) {
      dropped.push(`<${local}> 裡的標記`);
      return;
    }
    const rebuilt = storyNode(child, rules, svg, dropped);
    if (rebuilt) out.appendChild(rebuilt);
  });
  return out;
}

/** 屬性值照規則過一次（同 `alpha.narrative.story_page._attr_problems` 的那幾條；規則原文來自 `.meta.json`）。null＝丟掉。
 *  id 一律加前綴 `sp-`：片段的 id 進到 APP 就是頁面上真的 id，不能撞到 APP 自己的（`app`、`selfcheck`…）；
 *  頁內連結與 `url(#…)` 跟著改。 */
function storyAttrValue(rules, name, raw) {
  const value = String(raw);
  if (name === 'id') return rules.id.test(value) ? 'sp-' + value : null;
  if (name === 'data-src') return rules.levels.has(value) ? value : null;
  if (rules.text.has(name)) return value;
  const squashed = value.replace(/[\s\p{Cc}\p{Cf}]+/gu, '').toLowerCase();   // 「java&#9;script:」照樣是 javascript:
  if (rules.bad.test(squashed)) return null;
  const trimmed = value.trim();
  if (name === 'href') {
    if (!rules.href.test(trimmed)) return null;
    return trimmed.charAt(0) === '#' ? '#sp-' + trimmed.slice(1) : trimmed;
  }
  if (squashed.indexOf('url(') >= 0 || squashed.indexOf('src(') >= 0 || squashed.indexOf('expression(') >= 0) {
    return rules.urlRef.test(trimmed) ? trimmed.replace('#', '#sp-') : null;
  }
  return value;
}

/** 片段裡的連結：外部的開新分頁、不帶來源；頁內錨點不能真的改網址（這個 APP 用 hash 換頁，改了就跳到別頁）——攔下來、捲到那一節。 */
function storyLink(a) {
  const href = a.getAttribute('href') || '';
  if (href.charAt(0) === '#') {
    a.addEventListener('click', (event) => {
      event.preventDefault();
      const target = document.getElementById(href.slice(1));
      if (target) {
        const chapter = target.closest('details.story-chapter');
        if (chapter) chapter.open = true;
        target.scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    });
  } else if (href) {
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
  }
}

/** 故事頁頁首：來源圖例；出事才一句（敘事換版了、長版還沒對版）。
 *  ⚠ 2026-12-09（Phase 9C 修訂 A11，使用者「這一堆日期 你覺得可以嗎？ 要不要用燈號」）：「寫於／照問題清單／看過股價、看到哪天」
 *  日期已由頁首顯示，版號留在複製的指令裡，給研究時比對。 */
function storyPageHead(sp) {
  const box = el('div', 'story-head');
  const legend = storyLegend();
  if (legend) box.appendChild(legend);
  if (sp.stale) box.appendChild(el('div', 'warn story-stale', '▲ 長版還沒對到現行敘事'));
  if (sp.brief_note) box.appendChild(el('div', 'note', `對版沒核：${sp.brief_note}`));
  return box;
}

/** 句尾來源標記的圖例（三份冷讀都說標籤沒有說明；發布版頁首有這一排）。等級與白話都來自 `.meta.json`
 *  （`source_levels`、`source_level_notes`，字只住 `alpha.narrative.story_page`）；讀不到就不印，不另寫一份。 */
function storyLegend() {
  const v = (VOCAB && VOCAB.story_page) || {};
  const notes = v.source_level_notes || {};
  const levels = (Array.isArray(v.source_levels) ? v.source_levels : []).filter((level) => notes[level]);
  if (!levels.length) return null;
  const box = el('div', 'story-legend');
  box.appendChild(el('span', '', '句尾的標記：'));
  levels.forEach((level) => {
    const item = el('span', 'story-legend-item');
    const chip = el('span', 'src', level);
    chip.setAttribute('data-src', level);
    item.appendChild(chip);
    item.appendChild(document.createTextNode(notes[level]));
    box.appendChild(item);
  });
  return box;
}

/** 頁上一條等待的徽章：等待 registry 的狀態（字取 `.meta.json`，前端不另寫）＋哪天醒來重看；watch id 放 title。 */
function waitBadge(sp, key) {
  const wait = (sp.waits || []).find((w) => w.key === key);
  const labels = ((VOCAB && VOCAB.story_page) || {}).wait_status_labels || {};
  if (!wait) return el('span', 'wait-badge wait-warn', '宣告裡沒有這一條');
  const tone = wait.status === 'active' ? 'wait-on' : (wait.status === 'consumed' ? 'wait-done' : 'wait-warn');
  const badge = el('span', 'wait-badge ' + tone, labels[wait.status] || wait.status || '—');
  // 窄欄可換行，日期本身保持完整。
  if (wait.wake_on) badge.append('・', el('span', 'nb', dayLabel(wait.wake_on)), ' 醒來重看');
  else if (wait.expires) badge.append('・最晚 ', el('span', 'nb', dayLabel(wait.expires)), ' 到期');
  if (wait.watch_id) badge.title = `watch ${wait.watch_id}${wait.expires ? `；最晚 ${wait.expires} 到期重問` : ''}`;
  return badge;
}

/** 系統的每一項放在報告的哪裡——只有這一張表（2026-11-28 使用者：「系統裡的它就是報告內容啊」）。
 *  每列＝[項目, 長版故事的哪一節（片段的 id）]。2026-12-09 讀① 修訂後只剩：和持有的檔押同一個需求在第 3 題（它在賭哪一種）、
 *  三條線卡四塊接夢多大（第 6 題）、對手（第 7 題）、買方（第 8 題）、夢醒（第 12 題），押的那一層讀成什麼在第 7 題、卡那一塊前面。
 *  候選狀態、燈、確認條件與反證在每一檔共用的短版（頂端那一排與 `shortPage`），不在故事裡重印。
 *  表的順序＝同一節裡的先後；那一節不存在（舊片段）就照 `placeInStory` 的規則放進「回頭看」那一節或片段最後——不丟。 */
const SYSTEM_PLACES = [
  ['shared', 'q3'],
  ['card:q6', 'q6'],
  ['reading', 'q7'],
  ['card:q7', 'q7'],
  ['card:q8', 'q8'],
  ['card:q12', 'q12'],
];

/** 系統的每一項（只給長版故事——每一檔共用的短版走 `shortPage`）：項目 → 節點清單。全部沿用現有元件、不新算任何數。
 *  Phase 9C Step 9C.3 只留：同一個賭注還有誰（第 3 題）、三條線卡四塊（第 6、7、8、12 題，鍵＝`card:<節>`，照物化給的
 *  `blocks[].section`）、押的那一層讀成什麼（第 7 題，一行、排在卡那一塊前面）。
 *  2026-12-09 讀① 修訂再拿掉三項：確認條件與反證（搬到短版「在等什麼」）、四盞燈的全句與數字（燈只在頂端那一排）、
 *  和系統對不上的（研究要補的洞，不上頁）——同一件事全頁一次。 */
function systemPieces(payload, view) {
  const row = candidateStateRow(view);
  const pieces = {
    shared: sharedBetLines(row),
    reading: [rideReadingLine(payload, view)],
    ...cardPieces(payload),
  };
  Object.keys(pieces).forEach((key) => { pieces[key] = pieces[key].filter(Boolean); });
  return pieces;
}

/** 三條線卡的四塊 → `{'card:<節>': [灰框裡的那一塊]}`。片段是物化時 Python 產的 HTML、物化時已過一次白名單；這裡照同一份白名單
 *  **重建節點**（`fragmentRoot`，根元素必須是 `article.tl-card`），不用 innerHTML。重建不出來的那一塊印一句、不留空。 */
function cardPieces(payload) {
  const card = (payload.three_lines || {}).card;
  if (!card || card.status !== 'ok') return {};
  const out = {};
  (card.blocks || []).forEach((block) => {
    const node = fragmentRoot(block.html, 'tl-card');
    // 留下同一份旗標。對手時程已在故事中，具體比較日期按需展開。
    const head = block.section === 'q7' && node?.querySelector('.tl-flag-head');
    if (head && node.querySelector('.tl-kv')) {
      const dates = el('details', 'tl-clock tl-card');
      const summary = el('summary');
      summary.append(...head.childNodes, ' · 比較日期');
      head.remove();
      dates.append(summary, node);
      out['card:' + block.section] = [dates];
      return;
    }
    const wrap = el('div', 'tl-block');
    wrap.appendChild(el('div', 'group-title', block.title || '三條線賠率卡'));
    wrap.appendChild(node || el('div', 'warn', '這一塊卡的片段重建不出來（.meta.json 的白名單是舊的？重跑 python -m webapp materialize）'));
    out['card:' + block.section] = [wrap];
  });
  return out;
}

/** 照表的順序走一遍：[項目, 節點, 那一列]；表外的項目（不該有）接在最後——不丟（INV-3）。 */
function placeOrder(pieces) {
  const known = new Set(SYSTEM_PLACES.map((place) => place[0]));
  return SYSTEM_PLACES.map((place) => [place[0], pieces[place[0]] || [], place])
    .concat(Object.keys(pieces).filter((key) => !known.has(key)).map((key) => [key, pieces[key], [key, null, null]]))
    .filter((entry) => entry[1].length);
}

/** 一節後面的灰框：系統現值（每天物化時更新）；上面那一節的字是研究時寫的。 */
function liveBox(nodes) {
  const box = el('div', 'sys-live');
  box.appendChild(el('div', 'sys-live-tag', '系統資料 · 依各欄日期'));
  nodes.forEach((n) => box.appendChild(n));
  return box;
}

/** 故事頁：每一項放進表上那一節、接在那一節的字後面（一節一個灰框）。那一節不存在（選填的 `#system-gap`、舊片段）就放進
 *  「回頭看，這是哪一種賭」，再沒有放進片段的空位、片段最後——不丟。片段的空位（`#system`，合約規定留空）用不到就拿掉。 */
function placeInStory(article, pieces) {
  const slot = article.querySelector('[data-slot="system"]');
  const fallback = article.querySelector('#sp-bet-kind') || slot || article;
  const hosts = new Map();
  placeOrder(pieces).forEach(([, nodes, place]) => {
    const host = (place[1] && article.querySelector('#sp-' + place[1])) || fallback;
    if (!hosts.has(host)) hosts.set(host, []);
    hosts.get(host).push(...nodes);
  });
  hosts.forEach((nodes, host) => host.appendChild(liveBox(nodes)));
  if (slot && !slot.children.length && !slot.textContent.trim()) slot.remove();
}

/** 押的那一層（或插槽）讀成什麼：敘事的 rides 每一個一句——名字連到圖頁那一層、讀圖照抄第一段（同 `seatsSentence` 的讀法），
 *  沒讀過圖照說。只給故事頁（放在第 7 題「缺不缺」那一節）：坐的其他層與每一層的讀圖在圖頁。 */
function rideReadingLine(payload, view) {
  const rides = view.bet && lineMap(view.bet).rides;
  const list = rides && rides.datum && Array.isArray(rides.datum.value) ? rides.datum.value : [];
  if (!list.length) return null;
  const read = {};
  ((view.readings && view.readings.lines) || []).filter((line) => line.role === 'reading').forEach((line) => {
    const m = /^reading:(.+):(layer|socket)$/.exec(line.key) || [];
    const d = line.datum || {};
    if (m[1] && typeof d.value === 'string' && d.value) read[m[1]] = d.value.split('｜')[0];
  });
  const names = payload.node_names || {};
  const box = el('div', 'row-reason ride-reading');
  box.appendChild(document.createTextNode('讀圖：'));
  list.forEach((ride, i) => {
    if (i) box.appendChild(document.createTextNode('；'));
    box.appendChild(document.createTextNode('押的'));
    const link = el('a', null, nodeLabel(ride.node, names[ride.node] || ride.node_name));
    link.href = '#/graph/' + encodeURIComponent(ride.node);
    link.title = ride.node;
    box.appendChild(link);
    const unit = ride.unit_label || ride.unit || '';
    box.appendChild(document.createTextNode(`${unit ? `（${unit}）` : ''}${read[ride.node] ? `讀成「${read[ride.node]}」` : '還沒有讀圖'}`));
  });
  return box;
}

/** 候選列（candidate 面板 `candidate:state` 那一格的值；沒有＝null）。 */
function candidateStateRow(view) {
  const lines = view.candidate ? lineMap(view.candidate) : {};
  const state = lines['candidate:state'] && lines['candidate:state'].datum;
  return (state && state.value) || null;
}

/** 頁首「做什麼」（schema B0；2026-10-08 使用者：「像 COHR 就寫個 CW DFB 雷射，一目了然」）：materialize 組好的句子照印
 *  （`what_it_does`：押的層或插槽，敘事沒宣告時是圖上它供貨或開發的節點）。前端不挑、不組。 */
function whatLine(payload) {
  const what = payload.what_it_does;
  if (!what) return null;
  const box = el('div', 'detail-what');
  if (what.line) {
    box.appendChild(el('div', 'detail-what-line', what.line));
  } else {
    box.appendChild(el('div', 'detail-what-where', `做什麼：還不知道——${(what.absence || {}).reason || '沒說為什麼'}`));
  }
  return box;
}

/** 頁首一行：只有出事才印（2026-12-09 修訂 A11：日期是記帳用語，不印給人看）——判讀超過兩天沒重算時一個短燈；
 *  平常（每天早上物化＋寫完自動重算）不印。現價 9C.3 起只在頂端那一塊（`priceTopBlock`）——一頁只有一個現價。 */
function headerLine(payload) {
  const generated = Date.parse((payload.freshness && payload.freshness.generated_at) || '');
  if (!Number.isFinite(generated)) return null;
  const days = Math.floor((Date.now() - generated) / 86400000);
  return days > 2 ? el('div', 'detail-sub', `▲ 判讀 ${days} 天沒重算`) : null;
}

/* 個股頁只複製指令。以使用者貼回對話為起點，研究深度由 stock-story 判斷。 */
function readingDates(payload) {
  const sp = payload.story_page;
  const price = payload.price_top;
  const story = !sp ? '尚無長版' : sp.absence ? '長版讀不到'
    : `長版 ${sp.written_on || '日期不明'}${sp.stale ? '（待核對）' : ''}`;
  const close = price && !price.absence && price.current?.date;
  return `${story} · 收盤 ${close || '日期不明'}`;
}

function checkCoverage(payload) {
  const u = payload.research_update;
  if (!u?.check || !u.day) return '本版沒有已核的當日逐檔回報，長版日期不代表查核截止。';
  const scope = payload.attention === '核心追蹤' ? '核心主動查核' : '觀察線索比對';
  return u.day + ' · ' + scope + ' · ' + u.check.direction + '。涵蓋範圍見本次回報。';
}

function reviewPrompt(payload) {
  const page = payload.story_page;
  const version = page && !page.absence && page.page_id;
  return [`我要看這檔 ${payload.ticker}。`,
    '這次只要求查核與必要的研究更新，不改關注設定，不列入核心。請交代查到哪一天、未核來源、補到的舊原件及新事件如何影響原判斷。',
    `我看到的頁面為 ${readingDates(payload)}${version ? ' · ' + version : ''}。請先核對本機最新版本。`,
    '照 skills/stock-story/SKILL.md 的「我要看這檔」查核新資料，自行判斷是否要補查或重新做深。需要就做到更新並驗收頁面，最後給我簡報和連結。',
    '討論收尾時，按現有授權把有變化的研究結論與理由記到正式研究備註與短故事，逐條確認重看條件和期限已登記。回讀個股頁，列出已記的結論與條件、未寫入的項目和原因。沒有變化就沿用原紀錄。若須改候選狀態，先列出來等我確認。',
    '沿用專案授權邊界。不改候選狀態、不入圖、不改 thesis、不寫資本決定、不下單、不使用付費來源。'].join('\n');
}

function reviewButton(payload) {
  const box = el('div', 'reading-actions');
  const button = el('button', 'ask-btn', '我要看這檔');
  button.title = '複製一次性補查指令，保留原關注設定';
  button.type = 'button';
  const status = el('span', 'dim ask-status', '要補查最新原件再複製。這次查核不改長期關注。');
  status.setAttribute('role', 'status');
  box.appendChild(button);
  box.appendChild(status);
  button.addEventListener('click', async () => {
    const text = reviewPrompt(payload);
    try {
      await navigator.clipboard.writeText(text);
      status.textContent = '已複製，貼到本專案的 Codex 或 Claude Code 對話後開始查核。';
    } catch (err) {
      status.textContent = '剪貼簿不給用，請手動複製後貼到本專案的對話。';
      if (!box.querySelector('textarea')) {
        const area = el('textarea', 'ask-text');
        area.value = text;
        area.readOnly = true;
        area.rows = 10;
        box.appendChild(area);
        area.select();
      }
    }
  });
  if (/[?&]ask=1\b/.test(window.location.search)) {
    const preview = el('pre', null, reviewPrompt(payload));
    preview.id = 'review-preview';
    preview.hidden = true;
    box.appendChild(preview);
  }
  return box;
}

/* ---------- 共用：導覽、行內強調、表格 ----------
   ⚠ 2026-10-28：「結構表」頁（renderStructureTable 與它專用的欄位函式：soleSourceBadge、edgeCell、subCell、anchorCell、
   hopsText、nodeLabel、RELATION_PLAIN、TABLE_COLUMNS、chainList、TABLE_VOCAB）拿掉——併進「圖」頁（使用者照推薦：11 頁收成 5 頁）。
   去處：「某一層有哪幾家在供貨」→圖頁每層的公司（結構表 supplies_to 那幾列）；「從需求端走到這一層經過哪幾層」→圖頁每層
   「讀法、引文與反證」裡的需求鏈；已知限制→圖頁「解讀前要知道」；搜尋→圖頁搜尋（只藏不排）。逐邊的可替代性、獨家、證據強度、
   合格狀態、離錨幾步是查核欄位：留在 structure_table artifact 與 `python -m query.structure`。 */

/** 標出目前那一頁，並把它回答的問題印在導覽列下面（2026-10-28：每一頁宣告它回答你的哪一個問題；字串只住
 * index.html 的 data-question，這裡照抄）。`question` 只給「借用導覽列上某一頁、但問的是另一件事」的頁（個股頁）。 */
function markNav(name, question) {
  let asked = question || '';
  document.querySelectorAll('.nav a').forEach((link) => {
    const active = link.dataset.view === name;
    link.classList.toggle('active', active);
    if (active) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
    if (link.dataset.question) link.title = link.dataset.question;
    if (active && !asked) asked = link.dataset.question || '';
  });
  const slot = document.getElementById('page-question');
  if (slot) slot.textContent = asked ? `這一頁回答：${asked}` : '';
}

/** authority 的固定文字帶著 markdown 強調（**x**、`x`）。這裡只把它們變成 <strong>／<code>，
    不改一個字——用 DOM 節點組，不用 innerHTML。 */
function mdInline(text) {
  const frag = document.createDocumentFragment();
  const source = String(text || '');
  const re = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0;
  let match;
  while ((match = re.exec(source)) !== null) {
    if (match.index > last) frag.appendChild(document.createTextNode(source.slice(last, match.index)));
    const token = match[0];
    if (token.startsWith('**')) frag.appendChild(el('strong', null, token.slice(2, token.length - 2)));
    else frag.appendChild(el('code', null, token.slice(1, token.length - 1)));
    last = match.index + token.length;
  }
  if (last < source.length) frag.appendChild(document.createTextNode(source.slice(last)));
  return frag;
}

function mdParagraph(text, className) {
  const p = el('p', className || 'note');
  p.appendChild(mdInline(text));
  return p;
}

function th(text) { return el('th', null, text); }

function companyCell(row, detailSet) {
  const cell = el('td', 'rank-company');
  const ticker = row.ticker || '—';
  if (row.ticker && detailSet.has(row.ticker)) {
    const link = el('a', 'ticker-link', ticker);
    link.href = '#/' + encodeURIComponent(row.ticker);
    link.title = '開單檔判讀（含 disproof 與催化劑）';
    cell.appendChild(link);
  } else {
    const plain = el('span', 'ticker-plain', ticker);
    plain.title = row.ticker ? '這檔尚未 materialize 單檔判讀' : 'registry 沒有登記 research ticker';
    cell.appendChild(plain);
  }
  const company = el('div', 'company', row.company_label || row.company_id);
  company.title = row.company_id;
  cell.appendChild(company);
  return cell;
}

function rankTable(rows, columns, detailSet) {
  const wrap = el('div', 'table-wrap');
  const table = el('table', 'rank');
  const head = el('thead');
  const headRow = el('tr');
  columns.forEach((col) => headRow.appendChild(th(col.title)));
  head.appendChild(headRow);
  table.appendChild(head);
  const body = el('tbody');
  rows.forEach((row) => {
    const tr = el('tr');
    columns.forEach((col) => tr.appendChild(col.cell(row, detailSet)));
    body.appendChild(tr);
  });
  table.appendChild(body);
  // 手機上每一列變一張小卡（2026-10-07：追蹤表兩條線在手機上右邊欄位被切掉；與計分表、層說明同一個 `stackTable`）
  wrap.appendChild(stackTable(table));
  return wrap;
}

/* ---------- 資產配置（beta state；照抄 Engine D beta monitor 的輸出，不重算、不排序） ----------
   圖表依 dataviz skill：形式先於顏色；色跟實體走（sleeve 的 slot 由 materialize 固定）；細的 mark、
   hairline 格線；圖上直接印數字（差距列印目標／容忍／實際／差距），tooltip 只加分不當唯一讀法。
   2026-10-07：「表格版」拿掉（使用者：「不需要給我看的…不是收起來 是拿掉」）——它與圖上印的數字重複。所有數字都是 artifact 的原值，
   這裡只做 ×100 的百分比排版與座標換算——沒有任何財務算術。 */

const SVG_NS = 'http://www.w3.org/2000/svg';

function svgEl(tag, attrs, text) {
  const node = document.createElementNS(SVG_NS, tag);
  Object.keys(attrs || {}).forEach((k) => node.setAttribute(k, String(attrs[k])));
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

/* （個股頁 S5b 的圖住這一段：與資產配置的圖一樣只做座標換算——首屏卡片那段有「不得自己算報酬」的檢查，畫圖不放在那裡。） */
/* ---------- 個股頁 S5b：圖（2026-10-08；schema v1.0 規則 6、8、9） ----------
   量化圖只畫系統裡的數字（三題、需求錨、吃到多少的值照抄，不另算）；意思交給 Y 軸與那一句讀法（規則 8），圖下不放一坨說明；
   圖上的字不准互相重疊——由 `?selfcheck=1` 機械量測（selfCheck），0 才算過（S5c）。
   2026-10-08 使用者回饋（電腦上看）：圖縮在左邊、看起來歪；柱狀圖要有 Y 軸（軸上寫這是什麼、標量），下面那一坨小字不用。
   所以圖照**這一頁內容欄的寬度 1:1 出圖**（`chartWidth`；手機約 340、電腦最多 880）。
   ⚠ 9C.6 拆掉個股頁舊的柱狀圖、參考尺、錨與吃到多少、營收占比幾張圖（`barChart`、`rulerChart` 等）：個股頁改版後沒有呼叫端。
   SVG 元素用資產配置那一段既有的 `svgEl`／`SVG_NS`（同一份，不另寫）。 */

/** 圖的寬（px）＝這一頁內容欄的寬，1:1 出圖：手機約 340、電腦最多 880（再寬字就太散）。 */
function chartWidth() {
  const w = (app && app.clientWidth) || 360;
  return Math.max(300, Math.min(880, w - 56));
}

/** 技術示意圖（層說明頁；個股頁的示意圖於 Phase 9C Step 9C.6 拆掉）：研究 session 畫的 SVG，materialize 檢查過才嵌、
 *  編成 data URI；用 <img> 顯示（SVG 在 img 裡不執行任何東西）。規則 6：標「示意」、附出處——出處摺起來，第一眼只看圖。
 *  `mine`＝那一層的節點：位置表（`d.boxes`，畫圖器記的每一格位置與節點）換成百分比疊一個框在圖上——只是座標換算，不改圖；
 *  圖上方一句話列出是哪幾格。手畫的圖沒有位置表＝照實說標不出。 */
function diagramFigure(d, mine, who) {
  const box = el('div', 'diagram');
  box.appendChild(el('div', 'diagram-title', d.title || '示意圖'));
  const want = new Set(mine || []);
  const hits = (Array.isArray(d.boxes) ? d.boxes : []).filter((b) => (b.nodes || []).some((n) => want.has(n)));
  const titles = (list) => list.map((b) => `「${b.title}」`).join('、');
  if (who && !Array.isArray(d.boxes)) {
    box.appendChild(el('div', 'diagram-where', '這張圖沒有記下每一格的位置（不是用畫圖工具畫的），標不出在哪一格'));
  } else if (who && hits.length) {
    box.appendChild(el('div', 'diagram-where', `${who} 在：${titles(hits)}`));
  }
  const frame = el('div', 'diagram-frame');
  const img = document.createElement('img');
  img.className = 'diagram-img';
  img.src = d.src;
  img.alt = `示意圖：${d.title || ''}`;
  img.loading = 'lazy';
  frame.appendChild(img);
  if (d.height > 0 && d.width > 0) {
    hits.forEach((b) => {
      const mark = el('div', 'diagram-mark');
      mark.style.top = `${(b.top / d.height) * 100}%`;
      mark.style.height = `${(b.height / d.height) * 100}%`;
      mark.style.left = `${(b.left / d.width) * 100}%`;
      mark.style.width = `${(b.span / d.width) * 100}%`;
      if (who) mark.appendChild(el('span', 'diagram-mark-tag', `${who} 在這裡`));
      frame.appendChild(mark);
    });
  }
  box.appendChild(frame);
  // 「圖上：…」是畫圖那天圖上的供應商（之後新入圖的不會自己出現在圖裡）——畫圖日 2026-10-29 起放進出處那一行，圖下不印日期
  box.appendChild(el('div', 'chart-legend', `示意｜${d.caption || ''}`));
  const sources = d.sources || [];
  if (sources.length) {
    box.appendChild(drill(`出處 ${sources.length} 份${d.drawn_at ? `（${d.drawn_at} 畫）` : ''}`, () => {
      const list = el('div', 'ss-cells');
      sources.forEach((s) => list.appendChild(el('div', 'attention-body', `${s.what || ''}　${s.ref || ''}`)));
      return list;
    }));
  }
  return box;
}

function fmtMoney(value, currency) {
  if (typeof value !== 'number' || !isFinite(value)) return null;
  const text = value.toLocaleString('zh-Hant', { maximumFractionDigits: 0 });
  return currency ? `${currency} ${text}` : text;
}

function fmtRatioPct(value, digits) {
  if (typeof value !== 'number' || !isFinite(value)) return null;
  return (value * 100).toLocaleString('zh-Hant', { minimumFractionDigits: digits, maximumFractionDigits: digits }) + '%';
}

function tile(label, valueText, subText, extraClass) {
  const box = el('div', 'tile ' + (extraClass || ''));
  box.appendChild(el('div', 'tile-label', label));
  box.appendChild(el('div', 'tile-value', valueText === null || valueText === undefined ? '—' : valueText));
  if (subText) box.appendChild(el('div', 'tile-sub', subText));
  return box;
}

function statusBadge(kind, text) {
  const icon = { good: '●', warning: '▲', serious: '▲', critical: '■', neutral: '○' }[kind] || '○';
  const badge = el('span', 'badge badge-' + ({ good: 'ready', warning: 'stale', serious: 'stale', critical: 'blocked', neutral: 'absence' }[kind] || 'absence'), `${icon} ${text}`);
  return badge;
}

/* 行情狀態 → 徽章（圖示＋文字，永遠不只靠顏色）。字彙來自 artifact.vocab，不在這裡另寫。 */
function priceStatusBadge(inst) {
  const table = (BETA_VOCAB && BETA_VOCAB.price_status_labels) || {};
  const status = inst.price_status;
  const kind = status === 'observed' ? 'good' : (status === 'insufficient_history' ? 'neutral' : 'critical');
  return statusBadge(kind, inst.status_label || table[status] || status);
}

/* ① 現在的配置：水平堆疊條（部分對整體，≤ 6 段，2px 表面間隙）＋ 圖例（≥ 2 系列必有） */
function allocationStack(sleeves) {
  const wrap = el('div');
  const stack = el('div', 'stack');
  const legend = el('div', 'legend');
  sleeves.forEach((s) => {
    if (typeof s.actual !== 'number') return;
    const seg = el('div');
    seg.className = 'swatch-' + s.slot;
    seg.style.flexGrow = String(s.actual);
    seg.title = `${s.label} ${fmtRatioPct(s.actual, 1)}`;
    stack.appendChild(seg);
    const item = el('span');
    item.appendChild(el('span', 'key swatch-' + s.slot));
    item.appendChild(document.createTextNode(`${s.label} ${fmtRatioPct(s.actual, 1) || '算不到'}`));
    legend.appendChild(item);
  });
  wrap.appendChild(stack);
  wrap.appendChild(legend);
  return wrap;
}

/* ② 距目標多遠：每個 sleeve 一條分歧條（低於目標往左、高於往右），灰帶＝容忍區間（到位、無偏好）。 */
function gapRows(sleeves) {
  const box = el('div', 'gaps');
  let extent = 0.02;
  sleeves.forEach((s) => {
    if (typeof s.gap === 'number') extent = Math.max(extent, Math.abs(s.gap));
    if (typeof s.band === 'number') extent = Math.max(extent, s.band);
  });
  extent = extent * 1.15;
  const pct = (ratio) => 50 + (ratio / extent) * 50;
  sleeves.forEach((s) => {
    const row = el('div', 'gap-row');
    const head = el('div', 'gap-head');
    const name = el('div');
    name.appendChild(el('span', 'key swatch-' + s.slot));
    name.appendChild(document.createTextNode(s.label));
    head.appendChild(name);
    // 只觀測（alpha 格，2026-11-01 落地）：不印目標與容忍區間、不畫灰帶與差距條——是刻意不比，不是缺值
    head.appendChild(el('div', 'gap-nums', s.observed_only
      ? `只觀測、不設目標｜實際 ${fmtRatioPct(s.actual, 1) || '算不到'}`
      : `目標 ${fmtRatioPct(s.target, 1)}｜容忍 ±${fmtRatioPct(s.band, 1)}｜實際 ${fmtRatioPct(s.actual, 1) || '算不到'}`));
    row.appendChild(head);
    const right = el('div');
    const track = el('div', 'gap-track');
    if (typeof s.band === 'number') {
      const band = el('div', 'gap-band');
      band.style.left = pct(-s.band) + '%';
      band.style.width = (pct(s.band) - pct(-s.band)) + '%';
      track.appendChild(band);
    }
    const zero = el('div', 'gap-zero');
    zero.style.left = '50%';
    track.appendChild(zero);
    if (typeof s.gap === 'number') {
      const bar = el('div', 'gap-bar ' + (s.gap < 0 ? 'neg' : 'pos'));
      const a = pct(Math.min(0, s.gap));
      const b = pct(Math.max(0, s.gap));
      bar.style.left = a + '%';
      bar.style.width = Math.max(b - a, 0.4) + '%';
      bar.title = `${s.label} 差距 ${fmtRatioPct(s.gap, 1)}`;
      track.appendChild(bar);
    }
    right.appendChild(track);
    const state = el('div', 'gap-state');
    state.appendChild(document.createTextNode(
      (typeof s.gap === 'number' ? `差距 ${s.gap > 0 ? '+' : ''}${fmtRatioPct(s.gap, 1)}　` : '') + (s.state_label || '')));
    if (s.unavailable_label) state.appendChild(el('span', 'dim', '　' + s.unavailable_label));
    right.appendChild(state);
    row.appendChild(right);
    box.appendChild(row);
  });
  return box;
}

/* ③ 儀表：單一比值對一個上限（同色系軌道；狀態色一定配圖示＋文字）。 */
function meter(ratio, cap, opts) {
  const o = opts || {};
  const wrap = el('div');
  const track = el('div', 'meter');
  const fill = el('div', 'meter-fill ' + (o.tone || ''));
  const scale = o.scale || cap || 1;
  fill.style.width = (typeof ratio === 'number' ? Math.max(0, Math.min(100, (ratio / scale) * 100)) : 0) + '%';
  track.appendChild(fill);
  if (typeof o.warn === 'number') { const w = el('div', 'meter-cap'); w.style.left = (o.warn / scale) * 100 + '%'; w.title = '警戒'; track.appendChild(w); }
  if (typeof cap === 'number' && cap < scale) { const c = el('div', 'meter-cap'); c.style.left = (cap / scale) * 100 + '%'; c.title = '上限'; track.appendChild(c); }
  wrap.appendChild(track);
  const labels = el('div', 'meter-labels');
  labels.appendChild(el('span', null, o.left || '0'));
  labels.appendChild(el('span', null, o.right || ''));
  wrap.appendChild(labels);
  return wrap;
}

/* ④ 52 週區間位置：軌道＝低點→高點，標記＝現在。純位置，不是訊號。 */
function rangeMeter(level) {
  const wrap = el('div');
  const track = el('div', 'meter');
  const p = level && typeof level.range_percentile_52w === 'number' ? level.range_percentile_52w : null;
  const fill = el('div', 'meter-fill');
  fill.style.width = (p === null ? 0 : p * 100) + '%';
  track.appendChild(fill);
  if (p !== null) { const mark = el('div', 'meter-mark'); mark.style.left = (p * 100) + '%'; track.appendChild(mark); }
  wrap.appendChild(track);
  const labels = el('div', 'meter-labels');
  labels.appendChild(el('span', null, '52 週低點'));
  labels.appendChild(el('span', null, p === null ? '位置：算不到' : `位置 ${fmtRatioPct(p, 0)}`));
  labels.appendChild(el('span', null, '52 週高點'));
  wrap.appendChild(labels);
  return wrap;
}

/* ⑤ 折線：單一系列（不需圖例）、2px、10% 面積淡色、hairline 格線、端點標籤、十字線 tooltip。 */
function niceTicks(lo, hi, count) {
  if (!(hi > lo)) return [lo];
  const span = hi - lo;
  const raw = span / count;
  const mag = Number('1e' + Math.floor(Math.log10(raw)));
  const norm = raw / mag;
  const step = (norm >= 5 ? 10 : (norm >= 2 ? 5 : (norm >= 1 ? 2 : 1))) * mag;
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) ticks.push(Number(v.toFixed(10)));
  return ticks;
}

function lineChart(series, opts) {
  const o = opts || {};
  const W = 640; const H = 200; const padL = 46; const padR = 60; const padT = 10; const padB = 24;
  const wrap = el('div', 'chart');
  if (!series || series.length < 2) {
    wrap.appendChild(el('p', 'note', o.emptyNote || '沒有足夠的序列可畫。'));
    return wrap;
  }
  const values = series.map((r) => r.close);
  const lo = Math.min.apply(null, values);
  const hi = Math.max.apply(null, values);
  const padY = (hi - lo) / 12.5 || Math.abs(hi) / 50 || 1;   // 座標留白，不是任何財務算術
  const yMin = lo - padY; const yMax = hi + padY;
  const x = (i) => padL + (i / (series.length - 1)) * (W - padL - padR);
  const y = (v) => padT + (1 - (v - yMin) / (yMax - yMin)) * (H - padT - padB);
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': o.ariaLabel || '' });
  niceTicks(yMin, yMax, 3).forEach((t) => {
    svg.appendChild(svgEl('line', { x1: padL, x2: W - padR, y1: y(t), y2: y(t), class: 'grid' }));
    svg.appendChild(svgEl('text', { x: padL - 6, y: y(t) + 3, 'text-anchor': 'end', class: 'tick' }, fmtNumber(t, decimalsFor(t))));
  });
  svg.appendChild(svgEl('line', { x1: padL, x2: W - padR, y1: H - padB, y2: H - padB, class: 'axis' }));
  const d = series.map((r, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(r.close).toFixed(1)}`).join(' ');
  svg.appendChild(svgEl('path', { d: `${d} L${x(series.length - 1).toFixed(1)},${H - padB} L${x(0).toFixed(1)},${H - padB} Z`, class: 'area' }));
  svg.appendChild(svgEl('path', { d: d, class: 'line' }));
  const last = series[series.length - 1];
  svg.appendChild(svgEl('circle', { cx: x(series.length - 1), cy: y(last.close), r: 4, class: 'dot' }));
  svg.appendChild(svgEl('text', { x: x(series.length - 1) + 8, y: y(last.close) + 4, class: 'end-label' }, fmtNumber(last.close, decimalsFor(last.close))));
  svg.appendChild(svgEl('text', { x: padL, y: H - 6, class: 'tick' }, series[0].session_date));
  svg.appendChild(svgEl('text', { x: W - padR, y: H - 6, 'text-anchor': 'end', class: 'tick' }, last.session_date));
  const cross = svgEl('line', { x1: 0, x2: 0, y1: padT, y2: H - padB, class: 'cross', visibility: 'hidden' });
  const hoverDot = svgEl('circle', { cx: 0, cy: 0, r: 4, class: 'dot', visibility: 'hidden' });
  svg.appendChild(cross);
  svg.appendChild(hoverDot);
  const hit = svgEl('rect', { x: padL, y: padT, width: W - padL - padR, height: H - padT - padB, class: 'hit', tabindex: 0 });
  svg.appendChild(hit);
  wrap.appendChild(svg);
  const tip = el('div', 'tip');
  wrap.appendChild(tip);
  const show = (i, clientX) => {
    const r = series[i];
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i)); cross.setAttribute('visibility', 'visible');
    hoverDot.setAttribute('cx', x(i)); hoverDot.setAttribute('cy', y(r.close)); hoverDot.setAttribute('visibility', 'visible');
    tip.textContent = '';
    const b = el('b', null, fmtNumber(r.close, decimalsFor(r.close)));
    tip.appendChild(el('span', 'k'));
    tip.appendChild(b);
    tip.appendChild(document.createTextNode(`　${r.session_date}`));
    tip.style.display = 'block';
    const box = wrap.getBoundingClientRect();
    const px = clientX === null ? (x(i) / W) * box.width : clientX - box.left;
    tip.style.left = Math.min(Math.max(px + 12, 0), box.width - tip.offsetWidth - 4) + 'px';
    tip.style.top = '4px';
  };
  const hide = () => { cross.setAttribute('visibility', 'hidden'); hoverDot.setAttribute('visibility', 'hidden'); tip.style.display = 'none'; };
  hit.addEventListener('pointermove', (ev) => {
    const box = svg.getBoundingClientRect();
    const rel = ((ev.clientX - box.left) / box.width) * W;
    const i = Math.round(((rel - padL) / (W - padL - padR)) * (series.length - 1));
    show(Math.max(0, Math.min(series.length - 1, i)), ev.clientX);
  });
  hit.addEventListener('pointerleave', hide);
  hit.addEventListener('focus', () => show(series.length - 1, null));
  hit.addEventListener('blur', hide);
  return wrap;
}

/** 帶正負號的百分比（預設一位小數）。只有這一份——2026-10-08 前追蹤表那邊另有一個同名函式，JS 後宣告的會蓋掉前面的，
 *  兩份剛好都印一位小數才沒出事（同一天新圖表的 `niceTicks` 撞名就讓整頁「無法載入」）。 */
function signedPct(value, digits = 1) {
  const text = fmtRatioPct(value, digits);
  return text === null ? '—' : (value > 0 ? '+' + text : text);
}

function instrumentCard(inst) {
  const card = el('section', 'panel inst');
  const head = el('div', 'inst-head');
  head.appendChild(el('span', 'ticker', inst.ticker));
  head.appendChild(el('span', 'company', inst.sleeve_label || inst.sleeve));
  head.appendChild(priceStatusBadge(inst));
  if (typeof inst.current_nominal_weight === 'number') head.appendChild(el('span', 'dim', `占 NAV ${fmtRatioPct(inst.current_nominal_weight, 1)}`));
  card.appendChild(head);

  const hb = inst.heartbeat || {};
  // 價格先於一切（看股網站的讀法）：最新完整交易日收盤＋1 日漲跌；單位未登記就明說，不猜。
  const latest = inst.latest_close;
  const priceRow = el('div', 'numbers');
  if (latest && typeof latest.close === 'number') {
    priceRow.appendChild(numberBlock('收盤（' + (latest.session_date || '—') + '）',
      fmtNumber(latest.close, decimalsFor(latest.close)) || '—',
      latest.quote_unit ? latest.quote_unit : '報價單位未登記（provider 原值）'));
  } else {
    priceRow.appendChild(numberBlock('收盤', '—', '沒有已收盤觀測——不是 0'));
  }
  priceRow.appendChild(numberBlock('1 日', signedPct(hb.return_1d, 1), hb.session_date ? '至 ' + hb.session_date : '',
    typeof hb.return_1d === 'number' ? signClass(hb.return_1d) : ''));
  card.appendChild(priceRow);
  const hbRow = el('div', 'hb');
  const dateNode = el('span');
  dateNode.appendChild(document.createTextNode('最新完整交易日 '));
  dateNode.appendChild(el('b', null, hb.session_date || '—'));
  hbRow.appendChild(dateNode);
  [['1日', hb.return_1d], ['5日', hb.return_5d], ['20日', hb.return_20d]].forEach(([k, v]) => {
    const n = el('span');
    n.appendChild(document.createTextNode(k + ' '));
    const b = el('b', null, signedPct(v, 1));
    if (typeof v === 'number') b.classList.add(signClass(v));
    n.appendChild(b);
    hbRow.appendChild(n);
  });
  card.appendChild(hbRow);
  if (hb.twse_reference) {
    const t = hb.twse_reference;
    card.appendChild(el('p', 'note', `TWSE 官方參考 ${t.session_date || ''}：${signedPct(t.return_1d, 1)}（只作最新日期與當日漲跌 reference，不混入自身序列）`));
  }

  const level = inst.water_level || {};
  card.appendChild(rangeMeter(level));
  const wl = el('div', 'status-line');
  wl.appendChild(el('span', null, `距 52 週高點 ${signedPct(level.pct_from_52w_high, 1)}`));
  wl.appendChild(el('span', null, `距 200 日均線 ${signedPct(level.pct_from_sma200, 1)}`));
  if (level.status && level.status !== 'observed') wl.appendChild(statusBadge('neutral', `水位：${level.status}`));
  card.appendChild(wl);

  (inst.blocker_labels || []).forEach((t) => card.appendChild(el('p', 'warn', '▲ ' + t)));
  (inst.warning_labels || []).forEach((t) => card.appendChild(el('p', 'note', t)));

  card.appendChild(lineChart(inst.series, { ariaLabel: `${inst.ticker} 已收盤收盤價`, emptyNote: inst.series_note }));
  card.appendChild(el('p', 'note', inst.series_note || ''));
  return card;
}

function riskTone(value, warn, cap) {
  if (typeof value !== 'number') return 'neutral';
  if (typeof cap === 'number' && value >= cap) return 'critical';
  if (typeof warn === 'number' && value >= warn) return 'warning';
  return 'good';
}

function riskItem(label, value, warn, cap, opts) {
  const o = opts || {};
  const box = el('div', 'tile risk-item');
  const head = el('div', 'tile-label');
  head.appendChild(el('span', null, label));
  const tone = riskTone(value, warn, cap);
  head.appendChild(statusBadge(tone, { good: '正常', warning: '警戒', critical: '達上限', neutral: '未知' }[tone]));
  box.appendChild(head);
  box.appendChild(el('div', 'tile-value', o.valueText || (typeof value === 'number' ? fmtRatioPct(value, 1) : '算不到')));
  box.appendChild(meter(value, cap, { warn: warn, scale: o.scale || cap, tone: tone === 'good' ? '' : tone,
    left: '0', right: o.rightText || (typeof cap === 'number' ? `上限 ${o.capText || fmtRatioPct(cap, 1)}` : '') }));
  if (o.sub) box.appendChild(el('div', 'tile-sub', o.sub));
  return box;
}

let BETA_VOCAB = null;

async function renderBeta() {
  markNav('beta');
  let payload;
  try {
    payload = await getJSON(`${API}/beta`);
  } catch (err) {
    renderStateError(err, '讀不到資產配置');
    return;
  }
  BETA_VOCAB = payload.vocab || {};
  const notes = payload.notes || {};
  const cap = payload.capital || {};
  const cur = cap.base_currency || '';
  app.textContent = '';
  footerWarning.textContent = payload.correlation_warning || '';

  const head = el('div', 'detail-head');
  head.appendChild(el('h1', null, payload.title));
  const badges = el('div', 'badges');
  if (payload.freshness && payload.freshness.state === 'stale') {
    const b = el('span', 'badge badge-stale', 'stale'); b.title = payload.freshness.rule; badges.appendChild(b);
  }
  badges.appendChild(el('span', 'badge badge-fresh', `monitor ${(payload.point_in_time || {}).report_as_of ? String(payload.point_in_time.report_as_of).slice(0, 16) : ''}`));
  head.appendChild(badges);
  app.appendChild(head);

  // ① 資本：一個主數字（可部署現金）＋三個小數字。
  const sec0 = el('section', 'panel');
  sec0.appendChild(el('h2', null, '現在有多少錢可以動'));
  const tiles = el('div', 'tiles');
  tiles.appendChild(tile('自有現金可部署', fmtMoney(cap.deployable_cash_base, cur), 'cash floor 以上，alpha／beta 共用', 'hero'));
  tiles.appendChild(tile('投資組合總值（NAV）', fmtMoney(cap.nav_base, cur), `其中已投入非現金 ${fmtMoney(cap.invested_non_cash_base, cur) || '—'}`));
  const credit = cap.credit || {};
  tiles.appendChild(tile('未動用貸款額度', fmtMoney(credit.undrawn_amount_base, cur), '不算自有現金；提款逐次人工核准'));
  tiles.appendChild(tile('已借款／月息', `${fmtMoney(credit.drawn_amount_base, cur) || '—'}`, `月息約 ${fmtMoney(credit.estimated_monthly_interest_base, cur) || '—'}｜條件 ${credit.terms_status || '—'}`));
  sec0.appendChild(tiles);
  sec0.appendChild(el('p', 'note', notes.loan || ''));
  app.appendChild(sec0);

  // ② 配置：堆疊條（現在長怎樣）＋ 分歧條（距目標多遠）。
  const alloc = payload.allocation || {};
  const sec1 = el('section', 'panel');
  sec1.appendChild(el('h2', null, '現在的配置 vs 目標'));
  if (alloc.status !== 'available') {
    sec1.appendChild(el('p', 'warn', '▲ 配置算不出來：' + (alloc.unavailable_reason || '未知原因') + '（不是 0，是沒讀到）'));
  } else {
    sec1.appendChild(el('div', 'panel-questions', `分母＝已投入的非現金部位 ${fmtMoney(alloc.invested_non_cash_base, cur) || ''}；不含現金，cash floor 是另一個 authority`));
    sec1.appendChild(allocationStack(alloc.sleeves || []));
    sec1.appendChild(el('div', 'group-title', '距目標多遠（灰帶＝容忍區間，落在裡面就是到位）'));
    sec1.appendChild(gapRows(alloc.sleeves || []));
    sec1.appendChild(el('p', 'note', notes.band || ''));
  }
  (alloc.correlation_warnings || []).forEach((w) => {
    const p = el('p', 'warn');
    p.appendChild(document.createTextNode('▲ ' + (w.name || '') + '：' + (w.detail || '')));
    sec1.appendChild(p);
  });
  app.appendChild(sec1);

  // ③ 風控：只量測，不建議。
  const risk = payload.risk || {};
  const snap = risk.snapshot || {};
  const th = risk.thresholds || {};
  const sec2 = el('section', 'panel');
  sec2.appendChild(el('h2', null, '風控儀表（只量測，不建議）'));
  const grid = el('div', 'risk-grid');
  grid.appendChild(riskItem('總曝險（持股＋槓桿 ETF＋借款）', snap.total_exposure_weight, th.total_exposure_warning, th.total_exposure_cap,
    { valueText: typeof snap.total_exposure_weight === 'number' ? snap.total_exposure_weight.toFixed(2) + 'x' : '算不到',
      capText: typeof th.total_exposure_cap === 'number' ? th.total_exposure_cap.toFixed(2) + 'x' : '',
      sub: typeof snap.wipeout_index_drawdown === 'number' ? `自有資本歸零門檻：指數跌 ${fmtRatioPct(snap.wipeout_index_drawdown, 0)}` : '' }));
  const etf = snap.etf_leverage || {};
  grid.appendChild(riskItem('槓桿 ETF 資金占比', etf.nominal_weight, th.leveraged_nominal_warning, th.leveraged_nominal_cap, { sub: '投入槓桿 ETF 的資金占 NAV' }));
  grid.appendChild(riskItem('換算槓桿曝險', etf.effective_weight, th.leveraged_effective_warning, th.leveraged_effective_cap, { sub: '乘上 2x／3x 之後' }));
  grid.appendChild(riskItem('已提款貸款占 NAV', snap.loan_leverage_weight, null, null, { scale: 0.25, rightText: '（只記錄，不設上限）' }));
  Object.keys(risk.issuer_focus || {}).forEach((issuer) => {
    const e = risk.issuer_focus[issuer];
    grid.appendChild(riskItem(`${issuer} 穿透曝險（已知至少）`, e.total_weight, th.issuer_concentration_warning, null,
      { scale: 0.5, rightText: `警戒 ${fmtRatioPct(th.issuer_concentration_warning, 0)}`,
        sub: `直接 ${fmtRatioPct(e.direct_weight, 1)}｜間接 ${fmtRatioPct(e.indirect_weight, 1)}；覆蓋 partial` }));
  });
  sec2.appendChild(grid);
  (risk.warning_labels || []).forEach((t) => sec2.appendChild(el('p', 'note', '· ' + t)));
  if (risk.hard_blocks && risk.hard_blocks.length) sec2.appendChild(el('p', 'warn', '■ 硬擋：' + risk.hard_blocks.join('、')));
  sec2.appendChild(el('p', 'note', notes.leverage_labels || ''));
  sec2.appendChild(el('p', 'note', notes.lookthrough || ''));
  app.appendChild(sec2);

  // ④ 逐檔：每一檔自己的心跳、52 週位置、自身收盤折線。
  const sec3 = el('section', 'panel');
  sec3.appendChild(el('h2', null, '每一檔現在在哪裡'));
  sec3.appendChild(el('p', 'note', notes.water_level || ''));
  app.appendChild(sec3);
  (payload.instruments || []).forEach((inst) => app.appendChild(instrumentCard(inst)));

  // ⑤ 這份畫面多新（一行；行情更新狀態跟著印——價格是這一頁唯一會自己舊掉的東西）。
  app.appendChild(stateFooter(payload, `行情更新 ${(payload.refresh || {}).status || '—'}`));
  window.scrollTo(0, 0);
}

function renderStateError(err, title) {
  app.textContent = '';
  const box = el('div', 'error');
  const detail = (err.body && err.body.error) || {};
  box.appendChild(el('h2', null, title));
  box.appendChild(el('p', null, detail.reason || detail.message || 'request failed'));
  if (detail.remedy) {
    const p = el('p', 'note');
    p.appendChild(document.createTextNode('修法：'));
    p.appendChild(el('code', null, detail.remedy));
    box.appendChild(p);
  }
  if (detail.note) box.appendChild(el('p', 'note', detail.note));
  app.appendChild(box);
}

/* ---------- 計數格（KPI tile 列） ----------
   ⚠ 2026-10-28：「走圖」頁（renderGraphWalk、walkFraction、walkHitList、duplicateSide）拿掉——併進「圖」頁。
   去處：研究缺口（薄層沒人讀、獨家且自報、供給側未填）→圖頁「還沒讀的地方」逐條；其餘六型是圖的整理工作→圖頁一行計數，
   逐條（含重複節點兩端的逐字，L18）在 `python -m query.graph_walk`（`tests/test_duplicate_nodes.py` 守它印逐字）；
   九型「命中／母體」一行→心跳段 3。 */

function kpiRow(items) {
  const row = el('div', 'tiles');
  items.forEach((it) => row.appendChild(tile(it.label, it.value, it.sub, it.cls)));
  return row;
}

/* ---------- 讀圖（structure_readings state）：狀態字、個股頁的層說明連結、圖預測對錯表 ----------
   讀圖是研究判斷（A3）：照抄 ledger 寫下的判讀、單位、引文與反證，加上 materialize 當下與圖比對的**狀態**。
   ⚠ 2026-10-28：「讀圖」頁（renderStructureReadings、readingRow）拿掉——每一份讀圖的判讀、引文、反證與狀態搬到「圖」頁的層卡片
   （「讀法、引文與反證」點開）；現行／該重讀計數→圖頁頂端一行；圖預測對錯表→追蹤表頁（「我們說過的話，後來對不對」）。 */

const READING_STATUS_TEXT = {
  current: '現行', stale: '跟圖不一致（該重讀）', stale_low: '只有證據等級變了（不必重讀）', expired: '過期（該重讀）',
};

/* ⚠ 2026-10-08：個股頁的「讀圖」卡（`readingsCard`）拿掉——坐的層讀成什麼搬進「技術鏈」那一塊的展開（`seatsDetail`，
   節點印名字不印 ID）；「圖上它供貨或開發的節點：tech:…」那一長串 ID 是給機器的，不再印。 */

/* ---------- 圖（2026-10-28 使用者照推薦：讀圖、走圖、層說明、結構表併成一頁；brainstorm 2026-10-28 定案 6：骨架＝層） ----------
   回答「圖的哪裡有機會」：哪一層押得下去、哪一層還要讀、那裡坐著哪幾家小公司、錢在不在變多。
   資料全由 /api/v1/graph 接好、排好（區照字彙表、區內照節點 id、層內公司照首頁的組序）；這裡只畫、只篩（搜尋只藏不排）。 */

function companyChip(c) {
  const chip = el(c.page ? 'a' : 'span', 'co' + (c.main ? ' co-main' : ' co-dim'));
  if (c.page) chip.href = '#/' + encodeURIComponent(c.ticker);
  chip.appendChild(el('span', 'co-name', c.name));
  if (c.state) chip.appendChild(el('i', null, c.state));
  chip.title = [c.ticker, c.name, c.state, c.page ? '' : '沒有個股頁'].filter(Boolean).join('｜');
  return chip;
}

/** 一層的「讀法、引文與反證」（原讀圖頁每一列的內容）：點開才畫。 */
function layerReading(layer) {
  const box = el('div', 'layer-reading');
  const r = layer.reading || {};
  if (layer.kind_plain) box.appendChild(el('p', 'note', `${layer.kind_label}＝${layer.kind_plain}`));
  if (r.text) box.appendChild(mdParagraph(r.text, 'layer-reading-text'));
  (r.citations || []).forEach((c) => {
    const quote = el('div', 'verbatim', c.quote);
    quote.appendChild(el('div', 'src', `${c.angle}｜${(c.edge || []).join(' ')}｜${c.source_id}`
      + (c.independent ? '｜外部印證' : '')));
    box.appendChild(quote);
  });
  (r.disproof || []).forEach((d) => {
    box.appendChild(el('span', 'rule', `反證／確認條件：${d.condition}（出處 ${d.source || '—'}｜`
      + `${d.watch_id ? '有 watch 在盯（' + (d.watch_status || '?') + '）' : '沒有登記 watch'}）`));
  });
  if ((layer.chain || []).length) box.appendChild(el('p', 'note', '從需求端走過來：' + layer.chain.join(' → ')));
  if (layer.reason) box.appendChild(el('p', 'note', '狀態：' + layer.reason));
  box.appendChild(el('p', 'note', `讀於 ${layer.read_on || '—'}｜到期 ${layer.expires || '—'}`));
  return box;
}

function layerCard(layer, zoneKey) {
  const card = el('div', 'layer-card');
  card.dataset.node = layer.node;
  const head = el('div', 'layer-head');
  head.appendChild(el('span', 'layer-name', layer.label));
  head.appendChild(el('span', 'layer-unit', layer.unit_label || ''));
  const kind = el('span', 'layer-kind kind-' + layer.kind, layer.kind_label);
  if (layer.kind_plain) kind.title = layer.kind_plain;
  head.appendChild(kind);
  if (layer.needs_reread) head.appendChild(el('span', 'layer-flag', READING_STATUS_TEXT[layer.status] || '該重讀'));
  if (layer.layer_note) {
    const note = el('a', 'layer-note-link', '層說明');
    note.href = '#/layer/' + encodeURIComponent(layer.node);
    note.title = layer.layer_note.title || '';
    head.appendChild(note);
  }
  head.appendChild(el('span', 'layer-read', `讀到 ${String(layer.read_on || '—').slice(0, 10)}`));
  card.appendChild(head);

  const cos = el('div', 'layer-cos');
  if ((layer.companies || []).length) layer.companies.forEach((c) => cos.appendChild(companyChip(c)));
  else cos.appendChild(el('span', 'co-none', '圖上還沒有這一層的供應商'));
  card.appendChild(cos);

  if (layer.growth) {
    const g = layer.growth;
    card.appendChild(el('div', 'layer-money', `錢在變多嗎：代表公司營收年增 ${signedPct(g.yoy, 0)}`
      + `（${g.period || '—'}；${(g.members || []).join('、')}）`));
  }
  // 押在還判不出的層上的缺 X：缺的多半就是這一份讀圖（F2：一層多半只押一檔，讀一層推一檔）
  if (zoneKey === 'undecided' && (layer.waiting || []).length) {
    card.appendChild(el('div', 'layer-wait', `押在這一層的缺 X：${layer.waiting.join('、')}——缺的多半就是這一份讀圖`));
  }
  if ((layer.also_linked || []).length) {
    card.appendChild(el('div', 'layer-also', '這份讀圖另外關聯（不是這一層的供應商）：' + layer.also_linked.join('、')));
  }
  (layer.reread_reasons || []).forEach((r) => card.appendChild(el('div', 'layer-flag-line', '該重讀：' + r)));
  const more = el('details', 'layer-more');
  more.appendChild(el('summary', null, '讀法、引文與反證'));
  more.addEventListener('toggle', () => {
    if (more.open && more.childElementCount === 1) more.appendChild(layerReading(layer));
  }, { once: false });
  card.appendChild(more);
  card._haystack = [layer.label, layer.node, ...(layer.companies || []).flatMap((c) => [c.name, c.ticker]),
    ...(layer.also_linked || [])].filter(Boolean).join(' ').toLowerCase();
  return card;
}

function graphHoles(holes) {
  const sec = el('section', 'panel');
  sec.appendChild(el('h2', null, '還沒讀的地方（研究下一步）'));
  if (holes.absence) {
    sec.appendChild(el('p', 'warn', `▲ ${holes.absence.reason}——不是 0`));
    return sec;
  }
  (holes.research || []).forEach((q) => {
    const block = el('div', 'hole');
    if (q.absence) {
      block.appendChild(el('p', 'warn', `▲ ${q.short}：${q.absence.reason}——不是 0`));
      sec.appendChild(block);
      return;
    }
    block.appendChild(el('div', 'hole-head', `${q.short}：${q.hit_n} 處`));
    block.appendChild(el('div', 'note', `算一處的條件：${q.hit_rule}（看的是：${q.scope_rule}，共 ${q.scope_n} 個）`));
    if ((q.hits || []).length) {
      const list = el('ul', 'weak');
      q.hits.forEach((h) => {
        const li = el('li');
        const link = el('a', null, h.label);
        link.href = '#/graph/' + encodeURIComponent(h.node);
        link.title = h.node;
        li.appendChild(link);
        if ((h.suppliers || []).length) li.appendChild(el('span', 'dim', `　供應商：${h.suppliers.join('、')}`));
        list.appendChild(li);
      });
      block.appendChild(list);
    }
    sec.appendChild(block);
  });
  const upkeep = (holes.upkeep || []).filter((q) => !q.absence);
  if (upkeep.length) {
    sec.appendChild(el('p', 'note', '圖的整理工作（研究 session 處理，逐條在 `python -m query.graph_walk`）：'
      + upkeep.map((q) => `${q.short} ${q.hit_n}`).join('、')));
  }
  (holes.upkeep || []).filter((q) => q.absence).forEach((q) => sec.appendChild(el('p', 'warn', `▲ ${q.short}：${q.absence.reason}`)));
  return sec;
}

async function renderGraph(focus) {
  markNav('graph');
  let payload;
  try {
    payload = await getJSON(`${API}/graph`);
  } catch (err) {
    renderStateError(err, '讀不到圖');
    return;
  }
  app.textContent = '';
  footerWarning.textContent = payload.correlation_warning || '';
  const c = payload.counts || {};
  const kindLabels = payload.kind_labels || {};
  const zones = payload.zones || [];

  const head = el('div', 'detail-head');
  head.appendChild(el('h1', null, payload.title || '圖'));
  app.appendChild(head);
  const tally = zones.map((z) => (z.kinds || []).map((k) => `${kindLabels[k] || k} ${(c.by_kind || {})[k] || 0}`).join('、'))
    .filter(Boolean).join('｜');
  app.appendChild(el('p', 'graph-tally', `${c.layers} 份讀圖：${tally}｜該重讀 ${c.needs_reread ?? '—'}`
    + `｜錢在變多嗎量得到 ${c.growth_measured} 層｜層說明 ${c.layer_notes ?? '—'} 份`));

  const controls = el('div', 'table-filter');
  const search = el('input');
  search.type = 'search';
  search.placeholder = '搜尋層或公司（例：InP、Coherent、3081）';
  search.setAttribute('aria-label', '搜尋圖');
  const shown = el('div', 'dim table-filter-count');
  controls.appendChild(search);
  controls.appendChild(shown);
  app.appendChild(controls);

  const cards = [];
  const sections = [];
  zones.forEach((zone) => {
    const sec = el('details', 'zone');
    sec.open = Boolean(zone.expanded);
    sec.appendChild(el('summary', 'zone-head', `${zone.label}（${(zone.layers || []).length}）`));
    const empty = el('p', 'note', '這一區沒有符合的層。');
    empty.hidden = true;
    sec.appendChild(empty);
    (zone.layers || []).forEach((layer) => {
      const card = layerCard(layer, zone.key);
      cards.push(card);
      sec.appendChild(card);
    });
    if (!(zone.layers || []).length) sec.appendChild(el('p', 'note', '現在 0 層。'));
    sections.push({ sec, empty, zone });
    app.appendChild(sec);
  });
  const apply = () => {
    const q = search.value.trim().toLowerCase();
    let visible = 0;
    cards.forEach((card) => {
      const hit = !q || card._haystack.includes(q);
      card.hidden = !hit;
      if (hit) visible += 1;
    });
    sections.forEach(({ sec, empty, zone }) => {
      const any = Array.from(sec.querySelectorAll('.layer-card')).some((card) => !card.hidden);
      empty.hidden = !q || any || !(zone.layers || []).length;
      if (q && any) sec.open = true;
    });
    shown.textContent = q ? `顯示 ${visible}／${cards.length} 層（藏起 ${cards.length - visible} 層，順序不變）` : `全部 ${cards.length} 層`;
  };
  search.addEventListener('input', apply);
  apply();

  app.appendChild(graphHoles(payload.holes || {}));

  const notes = payload.notes || {};
  const tail = el('section', 'panel');
  tail.appendChild(el('h2', null, '解讀前要知道'));
  const ol = el('ol', 'limits');
  (payload.limitations || []).forEach((text) => {
    const li = el('li');
    li.appendChild(mdInline(text));
    ol.appendChild(li);
  });
  if (ol.childElementCount) tail.appendChild(ol);
  [notes.companies, notes.growth, notes.order].filter(Boolean).forEach((text) => tail.appendChild(mdParagraph(text)));
  if ((payload.withdrawn || []).length) tail.appendChild(el('p', 'note', '有紀錄但已全部撤回的讀圖：' + payload.withdrawn.join('、')));
  const absences = payload.absences || {};
  [['structure_table', '坐在這一層的公司與需求鏈這次不印'], ['layer_notes', '層說明連結這次不印'],
    ['graph_walk', '研究缺口這次不印']].forEach(([key, effect]) => {
    if (absences[key]) tail.appendChild(el('p', 'warn', `▲ ${absences[key].reason}——${effect}（不是沒有）`));
  });
  if ((absences.unreadable_pages || []).length) {
    tail.appendChild(el('p', 'warn', `▲ 讀不到的個股頁 ${absences.unreadable_pages.length} 檔（它們的短名與狀態這次不印）：`
      + absences.unreadable_pages.join('、')));
  }
  app.appendChild(tail);
  app.appendChild(stateFooter(payload));

  const target = focus ? cards.find((card) => card.dataset.node === focus) : null;
  if (target) {
    const zone = target.closest('details.zone');
    if (zone) zone.open = true;
    const more = target.querySelector('details.layer-more');
    if (more) more.open = true;
    target.classList.add('layer-focus');
    target.scrollIntoView({ block: 'start' });
  } else {
    if (focus) app.insertBefore(el('p', 'warn', `▲ 圖上沒有 ${focus} 的現行讀圖（可能還沒讀、或已撤回）。`), app.firstChild);
    window.scrollTo(0, 0);
  }
}

/* 圖預測對錯表（Phase 5 Step 5.4）：每一份讀圖斷言一個機械的終局。判定只來自 supersede 鏈與互動判定的反證觸及；
   錯的分「當時已有反例」與「之後才出現」。只印不判、不排序（列序＝節點字典序、同節點按寫下時間）。
   2026-10-28（隨讀圖頁搬到成績單）：原本一張 237 列、印內部代號與英文讀法的長表——改成照終局分組（/api/v1/report-card 分好），
   對、錯、現行各一個點開才畫的清單（有錯的那一組預設打開）；不算對錯的（改寫、非斷言）只印件數，逐份留在 artifact
   （2026-10-07：不是收起來，是拿掉）。層名照 `config/node_labels_zh.json`，沒有中文名就印代號（不猜，INV-1）；
   「依據」那一欄（讀圖 id）是查核用，拿掉。 */
const PREDICTION_COLUMNS = [
  { title: '層', cell: (row) => el('td', null, (row.node_label || row.node) + (row.unit === 'socket' ? '［插槽］' : '')) },
  { title: '讀法', cell: (row) => el('td', 'nowrap', row.kind_label || row.kind) },
  { title: '寫下', cell: (row) => el('td', 'nowrap', row.created_on) },
  { title: '到期', cell: (row) => el('td', 'nowrap', row.expires) },
];
function predictionTable(rows, columns, labels) {
  const wrap = el('div', 'table-wrap');
  const t = el('table', 'rank');
  const head = el('thead');
  const hr = el('tr');
  columns.forEach((col) => hr.appendChild(th(col.title)));
  head.appendChild(hr);
  t.appendChild(head);
  const body = el('tbody');
  rows.forEach((row) => {
    const tr = el('tr');
    columns.forEach((col) => tr.appendChild(col.cell(row, labels)));
    body.appendChild(tr);
  });
  t.appendChild(body);
  wrap.appendChild(stackTable(t));
  return wrap;
}

function renderPredictions(table, groups) {
  const sec = el('section', 'panel');
  sec.appendChild(el('h2', null, '讀圖說的，後來對了嗎'));
  if (!table) {
    sec.appendChild(el('p', 'note', '這份 artifact 還沒有預測表——跑一次 `python -m webapp materialize --structure-readings` 產生（不是 0）。'));
    return sec;
  }
  if (table.absence) {
    sec.appendChild(el('p', 'warn', `▲ ${table.absence.reason}（${table.absence.kind}）——不是 0。`));
    return sec;
  }
  const c = table.counts || {};
  const wrongBy = (kind) => ['reversed', 'disproof_touched', 'retracted'].reduce((n, o) => n + ((c[o] || {})[kind] || 0), 0);
  sec.appendChild(kpiRow([
    { label: '對', value: String(c.held || 0), sub: '重讀後讀法沒變' },
    { label: '錯', value: String(table.wrong_total || 0),
      sub: `反證當時就有 ${wrongBy('already_available')}｜後來才出現 ${wrongBy('emerged_later')}｜日期不明 ${wrongBy('undated')}` },
    { label: '還在等', value: String(c.open || 0), sub: table.earliest_open_expiry ? `最早 ${table.earliest_open_expiry} 到期` : '—' },
    { label: '不算對錯', value: `${c.rewritten || 0}＋${c.non_assertion || 0}`, sub: '只是改寫＋當時就沒下判斷' },
  ]));
  const labels = table.labels || {};
  if (Array.isArray(groups)) {
    groups.filter((g) => g.judged).forEach((g) => {
      if (g.wrong) {
        // 錯的直接列出來、一行一份（2026-12-13：原本是表，手機上每一份被拆成十行標籤加值）
        if (!g.rows.length) return;
        sec.appendChild(el('h3', null, `錯的 ${g.n} 份`));
        const list = el('ul', 'fact-lines');
        g.rows.forEach((row) => {
          const line = el('li');
          line.appendChild(el('strong', null, (row.node_label || row.node) + (row.unit === 'socket' ? '［插槽］' : '')));
          const kind = row.wrong_kind ? ((labels.wrong_kinds || {})[row.wrong_kind] || row.wrong_kind) : '—';
          line.appendChild(document.createTextNode(`｜當時讀成「${row.kind_label || row.kind}」（${row.created_on} 寫下）｜${kind}`));
          list.appendChild(line);
        });
        sec.appendChild(list);
        return;
      }
      const more = el('details', 'claim-rows');
      more.appendChild(el('summary', null, `${g.label}：${g.n} 份`));
      more.addEventListener('toggle', () => {
        if (more.open && more.childElementCount === 1) more.appendChild(predictionTable(g.rows, PREDICTION_COLUMNS, labels));
      });
      sec.appendChild(more);
    });
  }
  if ((table.unreadable_nodes || []).length) {
    sec.appendChild(el('p', 'warn', `▲ ledger 有壞行的節點不在表內：${table.unreadable_nodes.map((n) => n.node).join('、')}`));
  }
  if (table.source_dates !== 'available') sec.appendChild(el('p', 'warn', '▲ SourceDoc 日期這次讀不到：錯的種類是「日期讀不到」，不是未定日。'));
  // 「圖變了、還沒重讀的 N 份不在這張表」：N 是 0 的時候是每次都一樣的說明，不印
  if (table.stale_note && !/還沒重讀的 0 份/.test(table.stale_note)) sec.appendChild(el('p', 'note', table.stale_note));
  return sec;
}

/* ⚠ 2026-10-28：「在等什麼」頁（renderWatches／watchList／watchRow）拿掉——併進首頁（使用者照推薦：11 頁收成 5 頁）。
   各段去處：重看日→首頁卡片與「接下來兩週會揭曉」；停滯、fired 未消化、追源需處置→每日心跳 watch 那一行（短版不是 0 才印）；
   反證與確認條件→個股頁（敘事的，每條帶盯它的 watch 狀態）與讀圖頁（讀圖的）；還在等的總數、可主動輪詢、喚醒去處、醒來待檢
   是 agent 的佇列→`python -m engine_b.event_watch counters`／`semantic-queue`、drain。`watches` artifact 與 `/api/v1/watches`
   已於 2026-12-06（Phase 9A）退役（不動 `library/leads/event_watches.json`）。 */

/* 共用頁尾：只留「這份畫面多新」一行（2026-10-07 使用者：「App 是要給人看的…不需要給我看的…不是收起來 是拿掉」）。
   authority、新鮮度身分、content digest 與「這一頁不是什麼」清單照樣在 artifact 裡（查核用、`/api/v1/*` 讀得到），不印。
   過期時把規則一起印——那是唯一需要你知道的事。`extra` 給個別頁面補一小段（例：資產配置的行情更新狀態）。 */
function stateFooter(payload, extra) {
  const f = payload.freshness || {};
  const age = Number(f.age_hours);
  // 本地時間（看的人在哪就印哪裡的鐘點）；解析不了就照原字串印，不猜
  const stamp = new Date(f.generated_at);
  const two = (n) => String(n).padStart(2, '0');
  const local = Number.isNaN(stamp.getTime()) ? String(f.generated_at || '—')
    : `${stamp.getFullYear()}-${two(stamp.getMonth() + 1)}-${two(stamp.getDate())} ${two(stamp.getHours())}:${two(stamp.getMinutes())}`;
  const when = `這份畫面產生於 ${local}（${Number.isFinite(age) ? age.toFixed(1) + ' 小時前' : '時間不明'}）`;
  const stale = f.state === 'stale' ? `｜▲ 已過期：${f.rule || ''}` : '';
  return el('p', 'note state-footer', when + (extra ? '｜' + extra : '') + stale);
}

/* ---------- 部位與問責（positions state；照抄 outcome 腳本與 Decision Store，不重算） ----------
   ⚠ 這一頁最容易被讀錯：兩種報酬的錨點語意不同，而且**樣本效度必須先於數字**——
   反過來排版的話，一份有效 n 接近 1 的觀測會看起來像 N 個獨立驗證。 */

function returnCell(value) {
  const cell = el('td', 'nowrap');
  const text = fmtRatioPct(value, 1);
  if (text === null) { cell.textContent = '—'; return cell; }
  cell.textContent = (value > 0 ? '+' : '') + text;
  cell.classList.add(signClass(value));
  return cell;
}

/* 欄位名一律白話（2026-09-08 使用者：「錨點前／入圖以來／超額是啥意思」——要查表才懂的詞不當欄名）。 */
/* 兩條線（Phase 5 Step 5.2）：live＝我們真的買的、paper＝我們寫下判斷的。**分母分開**——壓成一張表就是 L12。
   每一格照抄 artifact，不重算、不比、不排序；空的那條印「還沒有列」，不印 0%。
   2026-10-07 使用者（「舊店…連你都不會看就也沒必要給我看了…不是收起來 是拿掉」）：history（舊店入圖日）與舊店的
   ①–⑤（舊 Decision Store 計數、入圖日 cohort 的聚合與逐檔、賭注收斂）不再印——artifact 照樣帶著，心跳與 outcome 腳本照讀。 */
const LANE_ORDER = ['live', 'paper'];
const LANE_TITLES = {
  live: '真的買的（從成交價起算）',
  paper: '寫下判斷的（從寫下那天的收盤起算）',
};

/* 多主題等權組 S1（2026-10-06）：每一列只跟自己所屬的組比；沒有值的列印「為什麼沒有」，不印 0、不印空白。
   種類與短標籤都由產生缺席的程式宣告、跟著資料走（`alpha.theme_cohort.cohort_absence`）——前端不維護第二份對照表（L16）；
   舊 artifact 沒帶標籤時照印種類字串。 */
function cohortExcessCell(row) {
  if (row.excess_theme_cohort !== null && row.excess_theme_cohort !== undefined) return returnCell(row.excess_theme_cohort);
  const absence = row.theme_cohort_absence || {};
  if (absence.kind) return el('td', 'note', `不比（${absence.label || absence.kind}）`);
  return returnCell(null);
}

/* ⚠ 2026-10-28：paper 線的長表（PAPER_LANE_COLUMNS，照代號一張）拿掉——成績單照「當時說的」分組，欄位在 CLAIM_COLUMNS（「當時 → 現在」印中文，不印 `pass → retracted`）。 */

const LIVE_LANE_COLUMNS = [
  { title: '標的', cell: (row, set) => companyCell({ ticker: row.ticker, company_id: row.company_id }, set) },
  { title: '成交代號', cell: (row) => el('td', 'nowrap', row.execution_symbol || '—') },
  { title: '成交日', cell: (row) => el('td', 'nowrap', row.anchor_date || '—') },
  { title: '成交價', cell: (row) => el('td', 'nowrap', fmtQuantity(row.anchor_raw, row.trade_currency) || '—') },
  { title: '現在或賣出', cell: (row) => el('td', 'nowrap', fmtQuantity(row.current_price, row.anchor_ccy) || '—') },
  { title: '成交後到現在', cell: (row) => returnCell(row.absolute_return) },
  { title: '同期比 QQQ 多／少', cell: (row) => returnCell(row.excess_QQQ) },
  { title: '比自己所屬的主題等權組（排除本檔）', cell: (row) => cohortExcessCell(row) },
  { title: '當時的收據', cell: (row) => el('td', null, (row.receipt && row.receipt.label) || '—') },
];

function laneSummaryText(entry) {
  const agg = entry.aggregate || {};
  const ex = entry.theme_cohort_excess || {};
  const pl = entry.power_law || {};
  // 一行一件事（2026-12-13：原本用「｜」串成一長條，手機上讀不動）。樣本數與起算日排第一行，先於任何報酬。
  // 「不比」的逐類檔數是查核用（artifact 的 theme_cohort_excess.absent），畫面只印幾檔有組可比。
  return [`${entry.n} 檔（算得出報酬 ${entry.measured}），${entry.measurement_start || '—'} 起算`,
    `等權 ${signedPct(agg.absolute)}｜同期比 ${agg.benchmark || 'QQQ'} ${signedPct(agg.excess)}`,
    (ex.n ? `比自己所屬的題材組 ${signedPct(ex.mean)}（${ex.n}/${ex.of} 檔有組可比）` : '比自己所屬的題材組：還沒有值'),
    // 第二基準（registration 2026-11-03 ②）：觀察名單等權，只並印；舊 artifact 沒有這一格就照說
    !entry.watchlist_excess ? '比觀察名單等權：artifact 還沒有這一格'
      : (entry.watchlist_excess.n ? `比觀察名單等權 ${signedPct(entry.watchlist_excess.mean)}` : '比觀察名單等權：還沒有值'),
    `到過 2 倍的 ${pl.reached_2x_ever ?? '—'}/${pl.n ?? '—'} 檔（現在還在 2 倍以上 ${pl.reached_2x_now ?? '—'}）`];
}

/* power-law 三量（D15；AGENTS「追蹤表印三個 power-law 統計量」）：原本只在舊店那一格印，舊店拿掉後跟著每條線走。
   最大單檔與其餘合計是恆等式的兩端（籃子總報酬 ＝ 最大單檔 ＋ 其餘），刻意不做除法；12／24 個月的分母是「已滿那麼久的檔數」，
   分母 0 印「分母還沒出現」，不印 0%（L12）。全部照抄 artifact。 */
function lanePowerLawText(entry) {
  const pl = entry.power_law || {};
  if (!pl.n) return '';
  const top = pl.top_contributor || {};
  const mat = pl.maturity || {};
  const share = [['12m', '12 個月'], ['24m', '24 個月']].map(([k, name]) => {
    const m = mat[k] || {};
    return m.matured ? `滿 ${name}的 ${m.matured} 檔裡 ${m.reached_2x} 檔到 2 倍（${fmtRatioPct(m.share, 0) || '—'}）` : `還沒有一檔滿 ${name}`;
  }).join('、');
  return [`整籃 ${signedPct(pl.basket_total_return)}＝貢獻最多的一檔 ${top.ticker || '—'} ${signedPct(top.contribution)}`
      + `（它自己 ${signedPct(top.absolute_return)}）＋其餘 ${top.rest_n ?? '—'} 檔 ${signedPct(top.rest_contribution)}`,
    share].join('｜');
}

function renderPositionLanes(payload, detailSet, card) {
  const sec = el('section', 'panel callout');
  sec.appendChild(el('h2', null, '我們的判斷，後來怎麼樣'));
  const lanes = payload.lanes;
  if (!lanes) {
    sec.appendChild(el('p', 'note', '這份 artifact 還沒有三條 lane——跑一次 `python -m webapp materialize --positions` 產生（不是 0）。'));
    return sec;
  }
  // 2026-12-13 使用者（「太亂看不懂…只是把你的數字用表格印上來」）：分母怎麼算、主題等權組有哪幾組、每一列跟誰比的說明
  // 是每次都一樣的記帳說明——拿掉（artifact 的 notes.lanes 與 theme_cohort 照留）；出事（組讀不到、舊 artifact）才印。
  const cohort = payload.theme_cohort || {};
  if (cohort.absence) {
    sec.appendChild(el('p', 'warn', `主題等權組：${cohort.absence.reason}（${cohort.absence.kind}）——比主題等權組那一格全部缺席，不是 0。`));
  } else if (!Array.isArray(cohort.cohorts)) {
    sec.appendChild(el('p', 'note', '這份 artifact 早於「每一列只跟自己所屬的組比」——跑一次 `python -m webapp materialize --positions` 重算（不是 0）。'));
  }
  const budget = payload.price_budget || {};
  // 2026-10-29 使用者：取價上限拿掉（原本照代號截掉後段、美歐掛牌先被截）。每一檔都去抓；抓不到序列的檔數照印——
  // 一天突然變多＝取價出事（限流），不是那幾檔沒有價。代號不逐一列，逐檔表裡每一檔寫明。
  if ((budget.unpriced || []).length) {
    const limited = (budget.rate_limited || []).length;
    sec.appendChild(el('p', 'warn', `取價 ${budget.requested} 檔裡抓不到序列 ${budget.unpriced.length} 檔`
      + (limited ? `（其中被限流 ${limited} 檔——明天重抓會回來）` : '')
      + '——那幾檔的報酬格是缺席（逐檔表裡每一檔都寫明），不是 0。'));
  }
  const barsNote = closingBarsNote(budget);
  if (barsNote) sec.appendChild(barsNote);
  for (const lane of LANE_ORDER) {
    const entry = lanes[lane] || {};
    // 真的買的那條線是空的、也沒出事：頁首那一句已經說了「還沒有成交紀錄」，這裡不再放一個空的小節（同一件事全頁一次）
    if (lane === 'live' && !entry.n && !entry.absence && !(entry.unmatched_sells || []).length && !(entry.problems || []).length) continue;
    sec.appendChild(el('h3', null, LANE_TITLES[lane]));
    if (entry.absence) {
      sec.appendChild(el('p', 'warn', `▲ ${entry.absence.reason}（${entry.absence.kind}）——不是 0，也不是「還沒有列」。`));
      continue;
    }
    if (lane === 'live') {
      // 出事才印（配對不到的賣出、讀檔問題）；「beta 事件不進這條線」是每次都一樣的記帳說明，拿掉
      const trouble = ((entry.unmatched_sells || []).length ? `配對不到的賣出：${entry.unmatched_sells.join('；')}` : '')
        + ((entry.problems || []).length ? `▲ ${entry.problems.join('；')}` : '');
      if (trouble) sec.appendChild(el('p', 'warn', trouble));
    }
    if (!entry.n) {
      sec.appendChild(el('p', 'note', lane === 'live' ? '還沒有成交紀錄。' : (entry.empty_text || '還沒有列')));
      continue;
    }
    const facts = el('ul', 'fact-lines');
    laneSummaryText(entry).forEach((text) => facts.appendChild(el('li', null, text)));
    const powerLaw = lanePowerLawText(entry);
    if (powerLaw) facts.appendChild(el('li', null, powerLaw));
    sec.appendChild(facts);
    if (lane === 'paper') {
      // 成績單（2026-10-28）：照寫下判斷那天宣告的候選狀態分組（/api/v1/report-card 分好、組內照代號）；不照報酬排。
      // 各組的等權 2026-12-13 起印（使用者「上」；照抄 outcome 腳本那一格，前端不算）
      sec.appendChild(el('p', 'note', '下面照當時說的分組：一點一檔，越右邊漲越多。'));
      if (card && card.claims_absence) sec.appendChild(el('p', 'warn', `▲ ${card.claims_absence.reason}`));
      ((card && card.claims) || []).forEach((group) => sec.appendChild(claimGroup(group, detailSet)));
    }
    if (lane === 'live') sec.appendChild(rankTable(entry.rows || [], LIVE_LANE_COLUMNS, detailSet));
  }
  return sec;
}

/* ⚠ 2026-10-28：「追蹤表」頁（renderPositions）與「帳號計分表」頁（renderScorecard）併成「成績單」（renderReportCard，下面）。
   各段去處：兩條線的樣本數、量測起始、power-law 三量→照留在最上面；paper 線逐檔長表→照「當時說的」分組＋點圖，逐檔點開才畫；
   圖預測對錯表→照留；帳號計分表→最下面一段一帳號一列（三個基準並排），完整格點開那個帳號才畫；取價筆數與組成員清單是查核用，拿掉
   （截掉、缺價、組讀不到照樣說）。`/api/v1/positions` 2026-12-10 拆掉（畫面只讀 `/api/v1/report-card`）；舊 `account_scorecard` artifact 與 `/api/v1/account-scorecard` 已於 2026-12-06（Phase 9A）退役。 */

/* ---------- 成績單（2026-10-28 使用者照推薦：追蹤表、帳號計分表併成一頁；brainstorm 2026-10-28 定案 7） ----------
   回答「我們說過的話、追過的來源，後來對不對」。資料由 /api/v1/report-card 接好、分好（paper 線照寫下那天宣告的候選狀態分組，
   組內照代號）；這裡只畫。每組一張點圖：一點一檔、橫軸是寫下後到現在的報酬，落在同一格的往上疊——
   **不照報酬排**（量測才幾週，排出來的是雜訊；brainstorm F4）：點圖只讓你看分布長什麼樣、離 2 倍多遠。
   各組的等權與同期比 QQQ 原本也不印（同一條 F4）；2026-12-13 使用者改成印——數字照抄 outcome 腳本，這裡不算。 */

/** 一組的點圖。座標換算只住這裡：格寬從 5 個百分點起跳，點會擠在一起才放寬（版面，不是分級）。 */
function claimDots(rows) {
  const measured = rows.filter((r) => typeof r.absolute_return === 'number');
  if (!measured.length) return null;
  const W = chartWidth();
  const R = 4;                    // 點的直徑 8px
  const STEP = 2 * R + 2;         // 疊點之間留 2px
  const values = measured.map((r) => r.absolute_return);
  const lo = Math.min(-0.5, ...values);
  const hi = Math.max(1, ...values);           // 一定畫得到「2 倍」那條線（＋100%）
  const pad = 16;
  const x = (v) => pad + ((v - lo) / (hi - lo)) * (W - 2 * pad);
  let bin = 0.05;
  while (x(bin) - x(0) < STEP) bin *= 2;
  const level = {};
  const dots = measured.map((r) => {
    const k = Math.floor(r.absolute_return / bin);
    level[k] = (level[k] || 0) + 1;
    return { r, cx: x((k + 0.5) * bin), level: level[k] };
  });
  const top = Math.max(...dots.map((d) => d.level));
  const base = 8 + top * STEP;
  const H = base + 22;
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, class: 'claim-dots', role: 'img',
    'aria-label': `${measured.length} 檔：寫下後到現在的報酬，一點一檔` });
  [[-0.5, '−50%'], [0, '0'], [0.5, '+50%'], [1, '2 倍']].forEach(([v, text]) => {
    if (v < lo || v > hi) return;
    svg.appendChild(svgEl('line', { x1: x(v), x2: x(v), y1: 4, y2: base, class: v === 0 || v === 1 ? 'ref' : 'grid' }));
    svg.appendChild(svgEl('text', { x: x(v), y: base + 15, 'text-anchor': 'middle', class: 'tick' }, text));
  });
  svg.appendChild(svgEl('line', { x1: pad, x2: W - pad, y1: base, y2: base, class: 'axis' }));
  const readout = el('div', 'note dot-readout', '點一個點看是哪一檔');
  dots.forEach((d) => {
    const cy = base - R - 1 - (d.level - 1) * STEP;
    const text = `${d.r.ticker}：寫下後 ${signedPct(d.r.absolute_return)}（${d.r.anchor_date || '—'} 起；現在 ${d.r.current_label || '—'}）`;
    const g = svgEl('g', { class: 'dot', tabindex: 0 });
    g.appendChild(svgEl('title', null, text));
    g.appendChild(svgEl('circle', { cx: d.cx, cy, r: R + 4, class: 'hit' }));   // 感應區比點大
    g.appendChild(svgEl('circle', { cx: d.cx, cy, r: R, class: 'mark' }));
    const show = () => { readout.textContent = text; };
    ['mouseenter', 'click', 'focus'].forEach((type) => g.addEventListener(type, show));
    svg.appendChild(g);
  });
  const wrap = el('div', 'chart-wrap claim-chart');
  wrap.appendChild(svg);
  wrap.appendChild(readout);
  return wrap;
}

const CLAIM_COLUMNS = [
  { title: '標的', cell: (row, set) => companyCell({ ticker: row.ticker, company_id: row.company_id }, set) },
  { title: '寫下判斷那天', cell: (row) => el('td', 'nowrap', row.anchor_date || '—') },
  { title: '現在', cell: (row) => el('td', 'nowrap', row.current_label || '—') },
  { title: '寫下前 30 天', cell: (row) => returnCell(row.pre_anchor_return) },
  { title: '寫下後到現在', cell: (row) => (typeof row.absolute_return === 'number' ? returnCell(row.absolute_return)
      : el('td', 'note', (row.note || []).join('；') || '—')) },
  { title: '同期比 QQQ 多／少', cell: (row) => returnCell(row.excess_QQQ) },
  { title: '比自己所屬的主題等權組（排除本檔）', cell: (row) => cohortExcessCell(row) },
  { title: '最早點名它的來源', cell: (row) => el('td', null, row.first_named_by
      ? `${row.first_named_by.source}（${String(row.first_named_by.first_seen || '').slice(0, 10)}）`
      : (row.first_named_absence || '—')) },
];

function claimGroup(group, detailSet) {
  const box = el('div', 'claim-group');
  box.appendChild(el('h3', null, `當時說「${group.label}」：${group.n} 檔` + (group.n ? `（算得出報酬 ${group.measured}）` : '')));
  if (!group.n) return box;
  // 這一組的等權（2026-12-13 使用者「上」）：照抄 outcome 腳本算好的那一格；量不到的組不印這一行
  const agg = (group.summary || {}).aggregate || {};
  if (agg.measured) {
    box.appendChild(el('p', 'note', `等權 ${signedPct(agg.absolute)}｜同期比 ${agg.benchmark || 'QQQ'} ${signedPct(agg.excess)}`
      + `｜${group.summary.measurement_start || '—'} 起` + (group.summary.small_sample ? '｜小樣本' : '')));
  }
  box.appendChild(claimDots(group.rows) || el('p', 'note', '這一組還沒有一檔算得出報酬——每一檔的原因在逐檔表。'));
  const more = el('details', 'claim-rows');
  more.appendChild(el('summary', null, `逐檔（${group.n}，照代號）`));
  more.addEventListener('toggle', () => {
    if (more.open && more.childElementCount === 1) more.appendChild(rankTable(group.rows, CLAIM_COLUMNS, detailSet));
  });
  box.appendChild(more);
  return box;
}

/* ⚠ 2026-12-06（Phase 9A Step 9A.3）：舊股價帳號計分表（scorecardCell／scorecardFilterLine／excessTriple／
   scorecardExcessTable／accountDetail／scorecardAccounts）隨 account_scorecard state kind 退役；
   2026-12-12 由下面的「誰在指路」（Phase 9D Step 9D.3）接手。 */

/* ---------- 誰在指路（發現地圖：來源人 × 層；`discovery_map` state 由 /api/v1/report-card 接好） ----------
   這裡只排版。人照代號字母序、層照第一次指到的日子新到舊——都是 artifact 的列序，**不照命中率排**、不算總分。
   每份都一樣的警語不印（使用者 12-07）；只在那一格樣本不足時印「樣本不足」。字彙（開獎、缺層去向、當時圖上有沒有）跟著 artifact 走。 */

/* 2026-12-13 使用者讀完第一版：「太亂看不懂，太多空格，以及展開頁…只是把你的數字用表格印上來」。這一段的排法照四條：
   ①一張**不拆散**的小表，一人一列、四個數（手機上把表拆成一格一行，五個人就是五十行標籤加值——那就是「太多空格」）；
   ②空的不印（0 檔的管道併成一句）；③一人只留一個展開（他指過的層，一行一層）；
   ④記帳用語不上頁（Path Finder 寫成「最早點名的層」、過分類比例與等待筆數留在 artifact）。 */

function discoveryLabel(labels, group, key) {
  return ((labels || {})[group] || {})[key] || key || '—';
}

/** 欄少、字短的小表：手機上照樣是表（不走 `stackTable`）。`rows`＝每列一串 td。 */
function miniTable(heads, rows) {
  const table = el('table', 'rank compare mini');
  const head = el('thead');
  const hr = el('tr');
  heads.forEach((h) => hr.appendChild(th(h)));
  head.appendChild(hr);
  table.appendChild(head);
  const body = el('tbody');
  rows.forEach((cells) => {
    const tr = el('tr');
    cells.forEach((cell) => tr.appendChild(cell));
    body.appendChild(tr);
  });
  table.appendChild(body);
  return table;
}

const DISCOVERY_HEADS = ['帳號', '新的層', '證實', '打臉', '比一手'];
const DISCOVERY_LEGEND = '新的層＝他指過、圖上還沒有的層｜證實＝他講的層後來有一手文件證實（小字是那則貼文只講這一層的）'
  + '｜打臉＝被一手文件反駁的貼文｜比一手＝追得到一手的貼文裡，比一手早或晚的則數';

function discoveryPersonLine(p, labels) {
  const o = p.outcomes_rows || {};
  const d = p.days_early || {};
  const confirmed = el('td', 'nowrap', String(o.confirmed || 0));
  if (o.confirmed) confirmed.appendChild(el('div', 'dim', `單層 ${p.confirmed_rows_specific || 0}`));
  const waiting = o.waiting ? `｜${discoveryLabel(labels, 'outcomes', 'waiting')} ${o.waiting}` : '';
  const who = el('td', 'who', p.handle);
  who.appendChild(el('div', 'dim', `${p.posts} 則${waiting}`));
  return [who, el('td', 'nowrap', String(p.layers_not_on_graph || 0)), confirmed,
    el('td', 'nowrap', String(p.refuted || 0)),
    d.insufficient ? el('td', 'note', '樣本不足') : el('td', 'nowrap', `早 ${d.earlier_than_primary || 0}／晚 ${d.later_than_primary || 0}`)];
}

/** 他最早點名、當時圖上沒有的層——寫名字與後來的去向（已拆、已入圖、不拆、不養），不寫幾分之幾。 */
function discoveryFirstNamed(people, labels) {
  const box = el('div', 'first-named');
  people.forEach((p) => {
    const layers = (p.path_finder || {}).layers || [];
    if (!layers.length) return;
    const line = el('p', 'fact-line');
    line.appendChild(el('strong', null, `${p.handle}：`));
    line.appendChild(document.createTextNode(layers.map((l) => `${l.name}（${discoveryLabel(labels, 'fates', l.fate)}）`).join('、')));
    box.appendChild(line);
  });
  return box.childElementCount ? box : null;
}

function discoveryLayerLine(r, labels) {
  const where = r.kind === 'missing_layer' ? `圖上沒有·${discoveryLabel(labels, 'fates', r.fate)}`
    : discoveryLabel(labels, 'on_graph_then', r.on_graph_then);
  let outcome = discoveryLabel(labels, 'outcomes', r.outcome);
  if (typeof r.days_early === 'number' && r.days_early !== 0) {
    outcome += `（${r.days_early > 0 ? '早' : '晚'}於一手 ${Math.abs(r.days_early)} 天）`;
  }
  if (r.outcome === 'confirmed' && r.post_layers > 1) outcome += `·那則貼文對到 ${r.post_layers} 層`;
  const line = el('li');
  line.appendChild(el('strong', null, r.name));
  line.appendChild(document.createTextNode(`｜${r.first_pointed || '日期未知'}｜${where}｜${outcome}`));
  return line;
}

/** 找帳號的現況（`scout`，物化時照抄）：倒著查的結論一句、影子試用哪幾個一句。舊 artifact 沒有這一塊＝不印。 */
function discoveryScoutLines(map) {
  const scout = map.scout;
  if (!scout) return [];
  if (scout.absence) return [el('p', 'warn', `▲ ${scout.absence}——不是 0。`)];
  const out = [];
  const b = scout.backfill || {};
  if (b.events) {
    const twice = (b.early_twice || []).length ? b.early_twice.join('、') : '沒有人';
    out.push(el('p', 'fact-line', `倒著查：拿 ${b.events} 件已經證實的事回頭找誰先講（讀了 ${b.posts} 則貼文）——`
      + `${b.events_with_early} 件有人比我們的一手早，共 ${b.accounts_with_early} 個帳號；兩件以上都早的：${twice}。`
      + (b.unjudged ? `（還有 ${b.unjudged} 則沒讀）` : '')));
  }
  const accounts = scout.shadow_accounts || [];
  if (accounts.length) {
    const posts = (map.shadow || {}).posts || 0;
    out.push(el('p', 'fact-line', `影子試用（只觀察、不進線索）：${accounts.map((h) => '@' + h).join('、')}——`
      + (scout.enabled ? `每週抓一次，${scout.last_weekly ? '上次 ' + scout.last_weekly : '還沒抓過'}` : '每週那一步關著')
      + (posts ? `；已抓 ${posts} 則` : '') + '。'));
  }
  return out;
}

function channelLine(g) {
  if (!g.power_law) return `${g.label}：${g.n} 檔（樣本不足，不算報酬）`;
  const top = g.power_law.top_contributor;
  return `${g.label}：${g.n} 檔｜等權 ${signedPct(g.power_law.basket_total_return)}`
    + (top ? `｜貢獻最多的一檔 ${top.ticker} ${signedPct(top.contribution, 2)}` : '');
}

function channelTable(channels) {
  const box = el('div', 'channel-table');
  box.appendChild(el('h3', null, '我們追的每一檔，最早是哪個管道提到的'));
  if (channels.absence) {
    box.appendChild(el('p', 'warn', `▲ 這一段這次沒算：${channels.absence.reason}`));
    return box;
  }
  // 只印成績單上面那一條線（寫下判斷的）；入圖日起算的那一條 2026-10-07 起不上頁，artifact 照留
  (channels.lanes || []).filter((lane) => LANE_ORDER.includes(lane.lane)).forEach((lane) => {
    const groups = lane.groups || [];
    const list = el('ul', 'fact-lines');
    groups.filter((g) => g.n).forEach((g) => list.appendChild(el('li', null, channelLine(g))));
    box.appendChild(list);
    const empty = groups.filter((g) => !g.n).map((g) => g.label);
    if (empty.length) box.appendChild(el('p', 'note', `還沒有任何一檔的管道：${empty.join('、')}`));
  });
  box.appendChild(el('p', 'note', '「最早提到」不等於「因為它才挖」：日子用的是我們第一次登記那則線索的那天。'));
  return box;
}

function renderDiscoveryMap(map, absence) {
  const sec = el('section', 'panel');
  sec.id = 'accounts';
  sec.appendChild(el('h2', null, '誰在指路'));
  if (!map) {
    sec.appendChild(el('p', 'warn', `▲ 發現地圖這次讀不到：${(absence || {}).reason || '—'}——不是 0。`));
    return sec;
  }
  const labels = map.labels || {};
  const missing = Object.keys(map.absences || {});
  if (missing.length) sec.appendChild(el('p', 'warn', `▲ 有上游這次讀不到：${missing.map((k) => map.absences[k]).join('；')}`));
  const people = map.people || [];
  if (!people.length) {
    sec.appendChild(el('p', 'note', '還沒有任何 X 帳號的線索。'));
  } else {
    sec.appendChild(miniTable(DISCOVERY_HEADS, people.map((p) => discoveryPersonLine(p, labels))));
    sec.appendChild(el('p', 'note', DISCOVERY_LEGEND));
  }
  discoveryScoutLines(map).forEach((line) => sec.appendChild(line));
  const shadowPeople = (map.shadow || {}).people || [];
  if (shadowPeople.length) {
    sec.appendChild(el('h3', null, '影子試用的帳號（同一套算法，另外一張）'));
    sec.appendChild(miniTable(DISCOVERY_HEADS, shadowPeople.map((p) => discoveryPersonLine(p, labels))));
  }
  const firstNamed = discoveryFirstNamed(people, labels);
  if (firstNamed) {
    sec.appendChild(el('h3', null, '他們最早點名、當時圖上沒有的層（括號是我們後來怎麼處理）'));
    sec.appendChild(firstNamed);
  }
  if (people.length) {
    // 一人一個展開：他指過的每一層，一行一層（層照第一次指到的日子新到舊——artifact 的列序）
    const more = el('div', 'discovery-more');
    people.forEach((p) => {
      const box = el('details', 'discovery-person');
      box.appendChild(el('summary', null, `${p.handle} 指過的 ${p.layers} 層`));
      box.addEventListener('toggle', () => {
        if (!box.open || box.childElementCount > 1) return;
        const rows = (map.rows || []).filter((r) => r.handle === p.handle);
        if (!rows.length) { box.appendChild(el('p', 'note', '他的貼文一層都沒對到。')); return; }
        const list = el('ul', 'fact-lines layer-lines');
        rows.forEach((r) => list.appendChild(discoveryLayerLine(r, labels)));
        box.appendChild(list);
      });
      more.appendChild(box);
    });
    sec.appendChild(more);
  }
  sec.appendChild(channelTable(map.channels || {}));
  return sec;
}

/* 一眼（2026-12-13 使用者：「有沒有一個指標能一目了然，現在看不太出來」；同一則「照建議」把各組的等權搬上頁）：
   這一頁最上面先回答一件事——**照我們寫下判斷那天說「可開」的買，後來同期比 QQQ 多還是少**（跟每週一短版那一行
   「紙上籃子」同一格數字，不另立定義）。其餘各組並排當對照：可開那一條上色、其餘灰色（主角一個，其餘是脈絡）。
   每個數都是 outcome 腳本算好、/report-card 照抄的（`claims[].summary`）——這裡不相加、不相減、不排序：組序照字彙表宣告的
   順序。條的長度只是版面（同一把尺、零線＝QQQ），不是分級；樣本多短（最久幾天、滿 12 個月幾檔）印在同一塊，不印每次都一樣的警語。 */
const HEADLINE_CLAIM = 'open';

function reportCardGlance(payload) {
  const number = (g) => ((g.summary || {}).aggregate || {}).excess;
  const groups = (payload.claims || []).filter((g) => g.n);
  const measured = groups.filter((g) => typeof number(g) === 'number');
  // 小樣本的組不畫條（三檔的平均會把整把尺拉長、搶走主角）——數字照印在下面那一行，不消失；主角那一組再小也畫
  const drawn = measured.filter((g) => g.key === HEADLINE_CLAIM || !g.summary.small_sample);
  if (!drawn.length) return null;
  const lead = drawn.find((g) => g.key === HEADLINE_CLAIM);
  const bench = ((drawn[0].summary.aggregate || {}).benchmark) || 'QQQ';
  const box = el('section', 'panel glance');
  box.appendChild(el('h2', null, `照我們當時說的買，後來比 ${bench} 多還是少`));
  if (lead) {
    const hero = el('div', 'hero-num ' + signClass(number(lead)), signedPct(number(lead)));
    box.appendChild(hero);
    box.appendChild(el('p', 'hero-cap', `當時說「${lead.label}」的 ${lead.n} 檔等權，各從寫下那天起算`
      + `（最早 ${lead.summary.measurement_start || '—'}），同期比 ${bench}`
      + (lead.summary.small_sample ? '｜小樣本' : '')));
  } else {
    box.appendChild(el('p', 'hero-cap', '還沒有一檔是寫下時就說「可開」而且量得到報酬的——下面是其他各組。'));
  }
  let extent = 0.05;
  drawn.forEach((g) => { extent = Math.max(extent, Math.abs(number(g))); });
  extent *= 1.15;
  const pct = (v) => 50 + (v / extent) * 50;
  const rows = el('div', 'glance-rows');
  drawn.forEach((g) => {
    const v = number(g);
    const agg = g.summary.aggregate || {};
    const row = el('div', 'glance-row' + (g === lead ? ' lead' : ''));
    const who = el('div', 'who', g.label);
    who.appendChild(el('small', null, `${g.n} 檔` + (g.summary.small_sample ? '・小樣本' : '')));
    row.appendChild(who);
    const track = el('div', 'gap-track');
    const zero = el('div', 'gap-zero');
    zero.style.left = '50%';
    track.appendChild(zero);
    const bar = el('div', 'glance-bar ' + (v < 0 ? 'neg' : 'pos'));
    bar.style.left = pct(Math.min(0, v)) + '%';
    bar.style.width = Math.max(pct(Math.max(0, v)) - pct(Math.min(0, v)), 0.6) + '%';
    track.title = `當時說「${g.label}」：等權 ${signedPct(agg.absolute)}，同期比 ${bench} ${signedPct(v)}`
      + `（${agg.measured ?? '—'}/${g.n} 檔量得到，${g.summary.measurement_start || '—'} 起）`;
    track.appendChild(bar);
    row.appendChild(track);
    row.appendChild(el('div', 'val', signedPct(v)));
    rows.appendChild(row);
  });
  const axis = el('div', 'glance-row glance-axis');
  axis.appendChild(el('div'));
  const ends = el('div', 'ends');
  [`輸 ${bench}`, bench, `贏 ${bench}`].forEach((text) => ends.appendChild(el('span', null, text)));
  axis.appendChild(ends);
  axis.appendChild(el('div'));
  rows.appendChild(axis);
  box.appendChild(rows);
  const small = measured.filter((g) => !drawn.includes(g));
  const unmeasured = groups.filter((g) => typeof number(g) !== 'number');
  const left = small.map((g) => `「${g.label}」${g.n} 檔 ${signedPct(number(g))}（小樣本）`)
    .concat(unmeasured.map((g) => `「${g.label}」${g.n} 檔（還算不出，不是 0）`));
  if (left.length) box.appendChild(el('p', 'note', `沒畫的：${left.join('、')}`));
  const pl = (((payload.positions || {}).lanes || {}).paper || {}).power_law || {};
  const year = (pl.maturity || {})['12m'] || {};
  box.appendChild(el('p', 'note', `到過 2 倍的 ${pl.reached_2x_ever ?? '—'} 檔｜最久的一檔才 ${pl.max_days_held ?? '—'} 天`
    + `（滿 12 個月的 ${year.matured ?? '—'} 檔）`));
  return box;
}

/* 頁首幾句（2026-12-13 使用者：「想一下我會想看到甚麼，甚麼對我有幫助」）：這一頁每一段先給一句答案。
   數字全是 artifact 已經算好的那幾格——不相加、不另算、不比哪一組好。「我們寫下判斷的」那一句在上面那一塊（一眼）印過了就不再印。 */
function reportCardGist(payload, hasGlance) {
  const box = el('section', 'panel gist');
  const list = el('ul', 'fact-lines gist-lines');
  const add = (label, text) => {
    const line = el('li');
    line.appendChild(el('strong', null, `${label}：`));
    line.appendChild(document.createTextNode(text));
    list.appendChild(line);
  };
  const lanes = (payload.positions || {}).lanes || {};
  const paper = lanes.paper || {};
  if (paper.n && !hasGlance) {
    const agg = paper.aggregate || {};
    const pl = paper.power_law || {};
    add('我們寫下判斷的', `${paper.n} 檔（${paper.measurement_start || '—'} 起算）等權 ${signedPct(agg.absolute)}，`
      + `同期比 ${agg.benchmark || 'QQQ'} ${signedPct(agg.excess)}；到過 2 倍的 ${pl.reached_2x_ever ?? '—'} 檔。`);
  }
  const live = lanes.live || {};
  if (!live.absence) add('真的買的', live.n ? `${live.n} 筆，逐筆在下面。` : '還沒有成交紀錄。');
  const pred = payload.predictions;
  if (pred && !pred.absence) {
    const c = pred.counts || {};
    add('讀圖說的', `對 ${c.held || 0} 份、錯 ${pred.wrong_total || 0} 份；還在等 ${c.open || 0} 份`
      + (pred.earliest_open_expiry ? `（最早 ${pred.earliest_open_expiry} 到期）。` : '。'));
  }
  const map = payload.discovery_map;
  if (map) {
    const c = map.counts || {};
    const b = (map.scout || {}).backfill || {};
    const twice = (b.early_twice || []).length ? `${b.early_twice.length} 個帳號` : '沒有人';
    add('X 上的來源', `${c.people || 0} 個帳號指過 ${c.layers || 0} 層，其中 ${c.layers_not_on_graph || 0} 層圖上沒有`
      + (b.events ? `；倒著查 ${b.events} 件事，${twice}兩次比我們的一手早。` : '。'));
  }
  box.appendChild(list);
  return box;
}

async function renderReportCard(anchor) {
  markNav('positions');
  let payload;
  try {
    payload = await getJSON(`${API}/report-card`);
  } catch (err) {
    renderStateError(err, '讀不到成績單');
    return;
  }
  const positions = payload.positions || {};
  const detailSet = new Set(payload.analyst_view_tickers || []);
  app.textContent = '';
  footerWarning.textContent = payload.correlation_warning || '';

  const head = el('div', 'detail-head');
  head.appendChild(el('h1', null, payload.title || '成績單'));
  if (payload.freshness && payload.freshness.state === 'stale') {
    const badges = el('div', 'badges');
    const b = el('span', 'badge badge-stale', 'stale'); b.title = payload.freshness.rule; badges.appendChild(b);
    head.appendChild(badges);
  }
  app.appendChild(head);
  const glance = reportCardGlance(payload);
  if (glance) app.appendChild(glance);
  app.appendChild(reportCardGist(payload, Boolean(glance)));

  // 兩條線（Phase 5）：我們真的買的、我們寫下判斷的——分母分開；樣本數與量測起始日在每條線的第一行，先於報酬（樣本效度先於數字）。
  // paper 線照「寫下那天宣告的候選狀態」分組（不是一張照代號的長表）。
  app.appendChild(renderPositionLanes(positions, detailSet, payload));
  // 圖自己的預測也要量（AGENTS 量測）：圖預測對錯表 2026-10-28 隨讀圖頁併進圖頁時搬來這裡。
  const absences = payload.absences || {};
  if (absences.structure_readings) app.appendChild(el('p', 'warn', `▲ 圖預測對錯表這次讀不到：${absences.structure_readings.reason}——不是 0。`));
  else app.appendChild(renderPredictions(payload.predictions, payload.prediction_groups));
  // 誰在指路（Phase 9D Step 9D.3）：接替退役的帳號計分表，仍是這一頁最下面一段（`#/account-scorecard` 捲到這裡）
  app.appendChild(renderDiscoveryMap(payload.discovery_map, absences.discovery_map));
  app.appendChild(stateFooter(payload));
  const target = anchor ? document.getElementById(anchor) : null;
  if (target) target.scrollIntoView({ block: 'start' });
  else window.scrollTo(0, 0);
}

/* ⚠ 2026-10-28：「候選板」頁（renderCandidates／candidateRow 與它的三個常數）拿掉——併進首頁（同上）。
   各段去處：各組檔數（0 也印）與最老滯留→首頁最下面那一行；各組逐列→首頁卡片＋個股頁候選狀態那行（理由、在等什麼、哪天醒）；
   沒有敘事、不上板→首頁兩個收合組；敘事該重寫→卡片上的「敘事該重寫 N」；持股解析不到→每日短版；三題與四盞燈的 rollup、
   邊緣判定計數→心跳段 2／段 4（同一份 artifact）。artifact 與 `/api/v1/candidates` 照留。 */

/* ---------- 路由 ---------- */

/* ---------- 層說明（layer_notes state；個股頁 plan S4b）：純文字閱讀頁 ----------
   照印 ledger 全文（三段依 ①②③ 的固定順序）、每個出處的兩種等級（層說明寫的「誰說的」與文件自宣告，並列不合併）、
   每條主張的 watch 狀態、哪幾頁連過來。**不做版面、不畫圖**（版面與示意圖在 S5）；列序是節點 id 的字母序，不是名次。 */

/** 研究 session 寫的 markdown，照原文一行一行印：`##` 變標題、`|` 開頭的連續行變表格、其餘保留縮排與換行。
    不改一個字——強調與程式碼記號交給 `mdInline`。 */
function plainText(text) {
  const box = el('div', 'plain-text');
  const lines = String(text || '').split('\n');
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const heading = line.match(/^(#{1,4})\s+(.*)$/);
    const sub = line.match(/^-#\s+(.*)$/);
    if (sub) {
      // Discord 的小字（`-# …`；2026-10-28 起短版的說明都用它）：淡色小一號，字一個不改
      const row = el('div', 'pt-line pt-sub');
      row.appendChild(inlineWithCites(sub[1]));
      box.appendChild(row);
    } else if (heading) {
      const h = el(heading[1].length <= 2 ? 'h3' : 'h4');
      h.appendChild(mdInline(heading[2]));
      box.appendChild(h);
    } else if (line.trim().startsWith('|')) {
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) { rows.push(lines[i]); i += 1; }
      i -= 1;
      box.appendChild(markdownTable(rows));
    } else {
      const row = el('div', line.trim() ? 'pt-line' : 'pt-line pt-blank');
      row.appendChild(inlineWithCites(line));
      box.appendChild(row);
    }
  }
  return box;
}

/** 正文裡的行內出處（〔一手·供應商自述｜`檔名` p.82〕）印成淡色小字——**字一個不改**，只讓正文先被讀到。 */
function inlineWithCites(text) {
  const frag = document.createDocumentFragment();
  String(text || '').split(/(〔[^〕]*〕)/).forEach((part) => {
    if (!part) return;
    if (part.startsWith('〔') && part.endsWith('〕')) {
      const span = el('span', 'cite-inline');
      span.appendChild(mdInline(part));
      frag.appendChild(span);
    } else {
      frag.appendChild(mdInline(part));
    }
  });
  return frag;
}

/** markdown 表格 → 表格（第二行的 `|---|` 分隔線略過；格子文字一個字不改）。手機上每列變一張小卡（`stackTable`）。 */
function markdownTable(rows) {
  const cells = (row) => row.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim());
  const wrap = el('div', 'table-wrap');
  const table = el('table', 'rank pt-table');
  const head = el('thead');
  const body = el('tbody');
  rows.forEach((row, index) => {
    const parts = cells(row);
    if (parts.every((c) => /^:?-{3,}:?$/.test(c))) return;
    const tr = el('tr');
    parts.forEach((c) => {
      const cell = el(index === 0 ? 'th' : 'td');
      cell.appendChild(inlineWithCites(c));
      tr.appendChild(cell);
    });
    (index === 0 ? head : body).appendChild(tr);
  });
  table.appendChild(head);
  table.appendChild(body);
  wrap.appendChild(stackTable(table));
  return wrap;
}

/** 窄螢幕（手機）時每一列變成一張小卡、每一格上面印欄名——欄名照抄表頭，不另寫一份。
    寬螢幕照舊是表格。給 `thead` 第一列的欄名，`tbody` 每一格掛 `data-label`。 */
function stackTable(table) {
  const headers = Array.from(table.querySelectorAll('thead tr:first-child th')).map((th) => th.textContent.trim());
  table.querySelectorAll('tbody tr').forEach((tr) => {
    Array.from(tr.children).forEach((cell, i) => { if (headers[i]) cell.setAttribute('data-label', headers[i]); });
  });
  table.classList.add('stack-table');
  return table;
}

/** 出處旁的「文件自宣告」：文件自己帶的等級（附哪裡寫的）與檔頭的宣告段（逐字）；都沒有就印缺席的那一句。 */
function declaredBlock(declared) {
  const box = el('div', 'declared');
  if (declared.absence) {
    box.appendChild(el('span', 'rule', '文件自宣告：' + declared.absence.label));
    return box;
  }
  const tiers = (declared.tiers || []).map((t) => `tier ${t.tier}（${t.from}）`);
  if (tiers.length) box.appendChild(el('span', 'rule', '文件自宣告的等級：' + tiers.join('；')));
  (declared.lines || []).forEach((text) => {
    const quote = el('div', 'verbatim pt-decl', text);
    quote.appendChild(el('div', 'src', '文件檔頭的宣告（逐字）'));
    box.appendChild(quote);
  });
  return box;
}

function citationList(citations) {
  const list = el('ul', 'weak');
  (citations || []).forEach((c) => {
    const li = el('li');
    const head = el('div');
    head.appendChild(el('span', 'badge badge-evidence', '層說明寫：' + c.evidence_label));
    head.appendChild(document.createTextNode(' '));
    head.appendChild(el('code', null, c.ref || '（沒有出處：' + c.evidence_label + '）'));
    li.appendChild(head);
    if (c.quote) li.appendChild(el('div', 'verbatim', c.quote));
    if (c.declared) li.appendChild(declaredBlock(c.declared));
    list.appendChild(li);
  });
  return list;
}

function companyName(payload, id) {
  const label = (payload.company_labels || {})[id];
  return label ? `${label}（${id}）` : id;
}

function citedByBlock(payload, row) {
  const sec = el('section', 'panel');
  sec.appendChild(el('h2', null, '哪幾頁連過來（由圖推：公司對這個節點有供貨或開發邊）'));
  const cited = row.cited_by || {};
  if (cited.absence) {
    sec.appendChild(el('p', 'warn', `▲ ${cited.absence.reason}（${cited.absence.kind}）`));
    return sec;
  }
  const pages = cited.pages || [];
  const p = el('p', null, pages.length ? `${pages.length} 頁：` : '0 頁');
  pages.forEach((page, i) => {
    if (i) p.appendChild(document.createTextNode('、'));
    const link = el('a', null, page.ticker);
    link.href = '#/' + encodeURIComponent(page.ticker);
    p.appendChild(link);
    if (page.label) p.appendChild(el('span', 'dim', `（${page.label}）`));
  });
  sec.appendChild(p);
  (cited.without_page || []).forEach((w) => {
    sec.appendChild(el('p', 'note', `也坐在這一層、但沒有個股頁：${companyName(payload, w.company_id)}——${w.reason}`));
  });
  return sec;
}

function claimList(payload, claims) {
  const list = el('ul', 'weak');
  claims.forEach((c) => {
    const li = el('li');
    li.appendChild(mdParagraph(`${c.n}. ${c.claim}`, 'pt-claim'));
    li.appendChild(el('span', 'rule', `狀態：${c.state_label}`
      + (c.watch_id ? `｜watch ${c.watch_id}（${c.watch_status}）` : '') + (c.watch_expires ? `｜到期 ${c.watch_expires}` : '')));
    li.appendChild(el('span', 'rule', '什麼會讓它變假／什麼事件要叫醒：' + c.condition));
    li.appendChild(el('span', 'rule', `核查頻率：${c.check_frequency}｜觸發後 48 小時：${c.action_48h}`));
    li.appendChild(el('span', 'rule', `證據等級：${c.evidence_label}｜盯的公司：`
      + (c.entities || []).map((id) => companyName(payload, id)).join('、')));
    li.appendChild(citationList(c.citations));
    list.appendChild(li);
  });
  return list;
}

async function loadLayerNotes() {
  try {
    return await getJSON(`${API}/layer-notes`);
  } catch (err) {
    renderStateError(err, '讀不到層說明');
    return null;
  }
}

async function renderLayerNote(node) {
  // ⚠ 2026-10-28：層說明清單頁併進「圖」頁（有層說明的層卡片上有「層說明」連結）；這一頁只剩單一層的閱讀頁。
  markNav('graph', '這一層在供應鏈裡做什麼、客戶為什麼選這家、什麼會讓它被換掉？');
  const payload = await loadLayerNotes();
  if (!payload) return;
  app.textContent = '';
  footerWarning.textContent = payload.correlation_warning || '';
  const back = el('a', 'back', '← 圖（這一層）');
  back.href = '#/graph/' + encodeURIComponent(node);
  app.appendChild(back);
  const row = (payload.rows || []).find((r) => r.node === node);
  if (!row) {
    const box = el('div', 'error');
    box.appendChild(el('h2', null, `${node} 沒有現行的層說明`));
    box.appendChild(el('p', 'note', (payload.withdrawn || []).includes(node)
      ? '它有紀錄，但最新一筆是撤回——撤回後沒有現行的那一份（舊版不復活）。'
      : '這個節點還沒寫層說明，或節點 id 打錯了。'));
    app.appendChild(box);
    return;
  }
  // 2026-10-07 使用者回饋（「點進去看不懂、排版也歪」）：正文先、關於這份的資料放最後；行內出處淡化、每段出處清單摺起來。
  // 版面與示意圖（每塊一句讀法、鏈上的位置圖）仍在 S5——這一版只是讓手機讀得下去。
  const units = (payload.labels || {}).units || {};
  const head = el('div', 'detail-head');
  head.appendChild(el('h1', null, row.title));
  const pages = ((row.cited_by || {}).pages || []);
  const sub = el('div', 'company');
  sub.appendChild(document.createTextNode(`${units[row.unit] || row.unit}｜`));
  if (pages.length) {
    sub.appendChild(document.createTextNode('坐在這一層的個股頁：'));
    pages.forEach((page, i) => {
      if (i) sub.appendChild(document.createTextNode('、'));
      const link = el('a', null, page.ticker);
      link.href = '#/' + encodeURIComponent(page.ticker);
      sub.appendChild(link);
    });
  } else {
    sub.appendChild(document.createTextNode('還沒有個股頁連過來（原因見最下面）'));
  }
  head.appendChild(sub);
  // 寫於／重讀日一行（原本「關於這一份」一整塊，節點 id 與紀錄 id 不印——網址就是節點、紀錄 id 給互動 session 查）
  head.appendChild(el('div', 'dim', `寫於 ${String(row.created_at || '').slice(0, 10)}`
    + `${row.versions > 1 ? `（第 ${row.versions} 版）` : ''}｜重讀日 ${row.expires || '—'}：${row.reread_reason || '—'}`));
  app.appendChild(head);
  (row.reread || []).forEach((r) => app.appendChild(el('p', 'warn', '▲ 該重讀：' + r)));
  // 技術示意圖（2026-10-08，個股頁 S5b）：這一層在整條鏈的哪裡、光／電／熱怎麼走——放正文之前。
  (row.diagrams || []).forEach((d) => {
    const sec = el('section', 'panel layer-section');
    sec.appendChild(diagramFigure(d, [row.node], '這一層'));
    app.appendChild(sec);
  });

  (row.sections || []).forEach((section) => {
    const sec = el('section', 'panel layer-section');
    // 正文自己有段標題（`## ①…`）就不重複印；沒有才補契約的段名（段的順序由契約決定，materialize 已排好）
    if (!/^\s*#/.test(section.text || '')) sec.appendChild(el('h2', null, section.label));
    sec.appendChild(plainText(section.text));
    app.appendChild(sec);
  });

  const secC = el('section', 'panel');
  secC.appendChild(el('h2', null, '④ 主張：每條寫下即登記 watch'));
  if ((row.claims || []).length) secC.appendChild(claimList(payload, row.claims));
  else secC.appendChild(el('p', 'note', '這一份沒有自己的主張——牽涉個股的條件掛在那幾檔敘事的反證上（看個股頁）。'));
  app.appendChild(secC);

  // 出處（2026-10-07 使用者：「不是收起來 是拿掉」——原本每段一個摺疊）：正文裡的行內出處已經淡化在原位；
  // 這裡一次列完、不摺：每個出處並列「層說明寫」的等級與文件自己的宣告（第三方轉錄、AI 摘要、改寫過的節錄在這裡現形）。
  const cited = (row.sections || []).filter((s) => (s.citations || []).length);
  if (cited.length) {
    const secR = el('section', 'panel');
    secR.appendChild(el('h2', null, `出處（${cited.reduce((n, s) => n + s.citations.length, 0)} 個）`));
    secR.appendChild(el('p', 'note', '「層說明寫」看的是誰說的；「文件自宣告」是文件自己帶的等級與檔頭說明，沒有就印「文件沒宣告」。'));
    cited.forEach((s) => {
      secR.appendChild(el('div', 'group-title', s.label));
      secR.appendChild(citationList(s.citations));
    });
    app.appendChild(secR);
  }
  app.appendChild(citedByBlock(payload, row));

  app.appendChild(stateFooter(payload));
  window.scrollTo(0, 0);
}

/* ---------- 每日（daily state；2026-10-07 使用者指示：心跳太雜） ----------
   Discord 那一則（lead／市場大事／待你決定／狀態與健康度／下一次研究）照抄——daily ⑱ 寫的檔。
   完整心跳五段不印在這裡（同日使用者：「不需要給我看的…不是收起來 是拿掉」）：它照樣每天寫進 heartbeat 目錄，
   給互動 session 查細節；你要看的基本狀態已經在這一則的 ④。 */
// Phase 9C Step 9C.5：短版底下兩塊（不進 Discord）。缺席照 artifact 的理由印；空就說「今天沒有」，不讓區塊消失。
function renderTouched(t) {
  const sec = el('section', 'panel daily-touched');
  sec.appendChild(el('h2', null, '今天的事碰到圖上哪一層'));
  if (!t || t.absence) {
    sec.appendChild(el('p', 'warn', `▲ ${(t && t.absence && t.absence.reason) || '這一版每日頁沒算這一塊（舊版）'}`));
    return sec;
  }
  const c = t.counts || {};
  sec.appendChild(el('p', 'note', `今天 ${c.leads} 則：碰到層 ${c.layer}｜沒點名任何公司或節點 ${c.no_entities}｜只碰到樞紐 ${c.hub_only}`
    + `｜只碰到敘事或在盯條件 ${c.other_only}｜什麼都沒碰到 ${c.untouched}｜原文是中日韓字、對不到節點名 ${c.language_gap}`));
  if (!(t.groups || []).length) {
    sec.appendChild(el('p', null, '今天沒有'));
    return sec;
  }
  for (const g of t.groups) {
    const box = el('details', 'touch-layer');
    const sum = el('summary');
    const link = el('a', null, g.name);
    link.href = '#/graph/' + encodeURIComponent(g.node);
    sum.appendChild(link);
    sum.appendChild(el('span', 'touch-count', ` · ${g.count} 則`));
    box.appendChild(sum);
    for (const item of g.leads || []) box.appendChild(el('div', 'touch-lead', `${item.text}（${item.short}）`));
    sec.appendChild(box);
  }
  return sec;
}

function renderMissingLayers(m) {
  const sec = el('section', 'panel daily-missing-layers');
  sec.appendChild(el('h2', null, '浮出來、圖上還沒有的層'));
  if (!m || m.absence) {
    sec.appendChild(el('p', 'warn', `▲ ${(m && m.absence && m.absence.reason) || '這一版每日頁沒算這一塊（舊版）'}`));
    return sec;
  }
  // 已說不拆、之後沒有新線索的層（讀②修正 C）＋拆過而研究題都到終局的「不養」（9D.5）：收起來，只留一句層數——新線索點名就列回來
  const declined = m.declined || [];
  const closedCount = declined.filter((d) => d.decision === '不養').length;
  const declinedLine = declined.length
    ? `已說不拆／不養 ${declined.length} 層（不拆 ${declined.length - closedCount}、不養 ${closedCount}；之後有新線索點名同一層才列回來）`
    : null;
  // 沒過門檻的（9D.5）：只計數、不列名
  const belowLine = m.below_threshold ? `沒過門檻 ${m.below_threshold} 層（只計數；不同來源不到 2 家、也沒有買方資本承諾的一手）` : null;
  // 已說拆的層（排進研究）：不再等你說，只留名字和研究題走到哪
  const queued = m.queued || [];
  const leadWord = { pending: '待判斷', triaged_go: '排隊中', researching: '研究中', action_prepared: '等入圖核准',
    applied: '已入圖', parked: '停放', triaged_no_go: '判不做', '不在登記': '不在登記' };
  const queuedBlock = () => {
    if (!queued.length) return null;
    const box = el('div', 'missing-layer-queued');
    box.appendChild(el('div', 'note', `已排研究 ${queued.length} 層：`));
    for (const q of queued) {
      const st = (q.leads || []).map((l) => leadWord[l.status] || l.status).join('、') || '—';
      box.appendChild(el('div', 'touch-lead', `${q.name}｜${st}`));
    }
    return box;
  };
  if (!(m.groups || []).length) {
    sec.appendChild(el('p', null, '目前沒有等你說的'));
    if (belowLine) sec.appendChild(el('p', 'note', belowLine));
    const qb = queuedBlock();
    if (qb) sec.appendChild(qb);
    if (declinedLine) sec.appendChild(el('p', 'note', declinedLine));
    return sec;
  }
  for (const g of m.groups) {
    const row = el('div', 'missing-layer');
    const parents = (g.parents || []).map((p) => p.name).join('、');
    // 拆層提案的狀態（9D.5）：系統鑄了編號／go 了等研究 session 接／過門檻還沒鑄（同時最多 2 題）
    const mark = g.pq2 ? `｜pq2 [${g.pq2}] 待你決定`
      : g.go_unclaimed ? `｜[${g.go_unclaimed}] 已 go，等研究 session 登記研究題`
        : g.gate ? '｜過門檻、還沒鑄號（同時最多 2 題）' : '';
    row.appendChild(el('div', 'missing-layer-head',
      `${g.name}${parents ? `（掛在 ${parents}）` : ''}｜${g.count} 則｜最新 ${g.latest || '—'}｜${g.sources} 個來源${mark}`));
    if (g.gate) row.appendChild(el('div', 'note', `門檻：${g.gate}`));
    if (g.reask) {
      row.appendChild(el('div', 'warn',
        `▲ ${g.reask.at} 說過不拆（${g.reask.why || '沒寫理由'}），之後又來 ${g.reask.new_since} 則——再問一次`));
    }
    for (const t of g.titles || []) row.appendChild(el('div', 'touch-lead', `${t.text}（${t.short}）`));
    sec.appendChild(row);
  }
  if (belowLine) sec.appendChild(el('p', 'note', belowLine));
  const qb = queuedBlock();
  if (qb) sec.appendChild(qb);
  if (declinedLine) sec.appendChild(el('p', 'note', declinedLine));
  sec.appendChild(el('p', 'note', m.note || '要不要拆由你點名'));
  return sec;
}

function companyEarly(cards, compact, pending) {
  if (pending) return el('span', 'auto-research', 'A 軌薄卡待核 · 研究版本不同，晨間原文請看今日 Daily');
  if (!cards?.length) return null;
  if (!compact) return dailyThinCards({cards}, true);
  const box = el('span', 'auto-research');
  for (const c of cards) {
    box.appendChild(el('span', 'change-impact', 'A 軌早期問題 · ' + c.question));
    box.appendChild(el('span', 'change-stake', c.status + ' · ' + c.next));
  }
  return box;
}

function dailyThinCards(batch, company = false) {
  if (!batch) return null;
  if (batch.error) return el('p', 'warn', batch.error);
  if (!batch.cards || !batch.cards.length) return null;
  const panel = el('section', 'panel thin-cards');
  panel.appendChild(el('h2', null, company ? '今日相關的 A 軌早期假設' : 'A 軌早期假設'));
  panel.appendChild(el('p', 'thin-note', '線索提到的公司可能是買方。供貨關係與可開條件仍須分別查證。'));
  for (const [name, group] of [
    ['本期補到的證據與問題', batch.cards.filter(c => c.kind === 'early' && c.fresh)],
    ['追查中與等事件', batch.cards.filter(c => c.kind === 'early' && !c.fresh)],
    ['缺 X 回看 · 有 A 軌假設會標明', batch.cards.filter(c => c.kind === 'missing')]
  ]) {
    if (!group.length) continue;
    const shelf = el('details', 'thin-shelf');
    shelf.open = company || group[0].fresh;
    shelf.appendChild(el('summary', null, name + '　' + group.length));
    for (const c of group) {
      const card = el('details', 'thin-entry');
      // 展開一組後可直接往下讀，個別卡片仍能手動收合。
      card.open = true;
      const head = el('summary');
      head.append(el('strong', null, c.name), el('span', 'thin-state', c.status));
      if (c.question && c.question !== c.name) head.appendChild(el('span', 'thin-question', c.question));
      if (c.kind === 'missing' && c.change) {
        head.appendChild(el('span', 'thin-question', c.change.length > 76 ? c.change.slice(0, 76) + '…' : c.change));
      }
      card.appendChild(head);
      const add = (label, value) => {
        if (!value) return;
        const line = el('div', 'thin-line');
        line.append(el('b', null, label), el('span', null, value));
        card.appendChild(line);
      };
      if (c.kind === 'early') add('補回的證據', c.change);
      add(c.status.endsWith('受阻') ? '取件受阻' : '主動追查', c.checked);
      add('值得做深', c.confirm);
      add('推翻假設', c.disproof);
      add(c.kind === 'missing' ? '原本缺什麼' : '原研究與卡點', c.kind === 'missing' && c.change.length > 76 ? c.change : c.context);
      add('原敘事確認條件', c.conditions);
      const risks = c.original_disproof || [];
      if (risks.length === 1) add('原敘事反證條件', risks[0]);
      if (risks.length > 1) {
        const details = el('details', 'thin-risks');
        details.appendChild(el('summary', null, `原敘事反證條件　${risks.length} 條`));
        const list = el('ol');
        risks.forEach((text) => list.appendChild(el('li', null, text)));
        details.appendChild(list);
        card.appendChild(details);
      }
      add(c.kind === 'early' ? '接著查' : '起始門尚缺', c.next);
      add(c.date_label || '原等待日期', c.date);
      const refs = el('div', 'thin-links');
      for (const [label, url] of [[c.source || '原件', c.url], ['追查來源', c.evidence]]) {
        if (url && /^https:\/\//i.test(url)) {
          const a = el('a', null, label + ' ↗');
          a.href = url;
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          refs.appendChild(a);
        } else if (label === c.source) refs.appendChild(el('span', null, label));
      }
      card.appendChild(refs);
      shelf.appendChild(card);
    }
    panel.appendChild(shelf);
  }
  return panel;
}

// 只用同批已核的原句安排位置。多題同一行或同句多處出現時，保留逐題明細。
function dailyResearch(checked, sec) {
  let more = null, sources = null;
  if (checked.sources && checked.sources.length) {
    const links = el('div', 'thin-links');
    for (const item of checked.sources) {
      if (!/^https:\/\//i.test(item.url)) continue;
      const a = el('a', null, item.title + (item.published ? ' · ' + item.published : '') + ' ↗');
      a.href = item.url;
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      links.appendChild(a);
    }
    if (links.childElementCount) {
      sources = el('section', 'panel');
      sources.appendChild(el('h2', null, '同批來源'));
      sources.appendChild(links);
    }
  }
  if (checked.research) {
    const shown = checked.research.flat().filter(item => item.shown && item.note);
    const targets = new Map();
    for (const line of sec.querySelectorAll('.pt-line')) {
      const text = line.textContent;
      const hits = shown.filter(item => text.includes(item.note));
      for (const item of hits) {
        const unique = hits.length === 1 && !targets.has(item) && !item.in_focus;
        targets.set(item, unique ? line : null);
      }
    }
    more = el('section', 'panel');
    more.appendChild(el('h2', null, '查核明細與來源'));
    for (const group of checked.research) {
      if (group.length > 1 && group.some(item => !targets.get(item))) {
        more.appendChild(el('h3', null, '同一份申報，分題核對'));
      }
      for (const item of group) {
        const refs = el('div', 'thin-links');
        const dates = el('div', 'daily-dates');
        dates.appendChild(el('span', null, `原訊 ${item.published || '發布日未核'}`));
        if (item.link || item.original) dates.appendChild(el('span', null, `原件 ${item.original || '日期未核'}`));
        dates.appendChild(el('span', null, `收件 ${item.received}`));
        dates.appendChild(el('span', null, `查核 ${item.checked}`));
        refs.appendChild(dates);
        for (const [url, label] of new Map([[item.source, '原訊'], [item.link, '追查原件']])) {
          if (!url || !/^https:\/\//i.test(url)) continue;
          const a = el('a', null, label + ' ↗');
          a.href = url;
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
          refs.appendChild(a);
        }
        const line = targets.get(item);
        if (line) {
          line.after(refs);
          continue;
        }
        const card = el('article', 'thin-card');
        const label = item.in_focus ? item.in_focus + ' · 逐檔查核來源' : item.note;
        card.appendChild(el('p', null, (item.supplement ? '補查｜' : '') + label));
        card.appendChild(refs);
        more.appendChild(card);
      }
    }
    if (more.childElementCount <= 1) more = null;
  }
  return {more, sources};
}

function dailyReading(sec, thin, checked = {}) {
  const {more, sources} = dailyResearch(checked, sec);
  const headings = [...sec.querySelectorAll('h4')];
  const unique = (pattern) => {
    const hits = headings.filter(node => pattern.test(node.textContent.trim()));
    return hits.length === 1 ? hits[0] : null;
  };
  const decisions = unique(/^③\s+待你決定(?:（.*）)?$/);
  const next = unique(/^⑤\s+下一次研究$/);
  const cards = thin && thin.querySelector('h2');
  const jumps = (label, entries) => {
    const nav = el('nav', 'daily-jumps');
    nav.setAttribute('aria-label', label);
    for (const [text, target] of entries) {
      if (!target) continue;
      const jump = el('button', null, text);
      jump.type = 'button';
      jump.addEventListener('click', () => {
        // hash 留給換頁。直達後鍵盤也從新位置接續，避開會依螢幕寬度換行的頂欄。
        target.tabIndex = -1;
        target.focus({preventScroll: true});
        const top = document.querySelector('.topbar').getBoundingClientRect().height;
        window.scrollBy(0, target.getBoundingClientRect().top - top - 12);
      });
      nav.appendChild(jump);
    }
    if (nav.childElementCount) app.appendChild(nav);
  };
  const actions = [['待你決定', decisions], ['下一次研究', next]];
  if (thin && !cards) app.appendChild(thin);  // 薄卡讀不到時，警示仍在最前面。
  if (checked.research_error) app.appendChild(el('p', 'warn', checked.research_error));
  const extras = [['查核明細', more && more.querySelector('h2')], ['同批來源', sources && sources.querySelector('h2')]];
  jumps('每日直達', [...actions, ['A 軌薄卡', cards], ...extras]);
  app.appendChild(sec);
  if (cards) app.appendChild(thin);
  if (more) app.appendChild(more);
  if (sources) app.appendChild(sources);
  if (cards || more || sources) {
    jumps('延伸閱讀後', [['回到頁首', app.querySelector('h1')], ...actions]);
  }
}

async function renderDaily() {
  markNav('daily');
  let payload;
  try {
    payload = await getJSON(`${API}/daily`);
  } catch (err) {
    renderStateError(err, '讀不到每日');
    return;
  }
  app.textContent = '';
  footerWarning.textContent = payload.correlation_warning || '';
  const head = el('div', 'detail-head');
  head.appendChild(el('h1', null, payload.title));
  const badges = el('div', 'badges');
  if (payload.freshness && payload.freshness.state === 'stale') {
    const b = el('span', 'badge badge-stale', 'stale'); b.title = payload.freshness.rule; badges.appendChild(b);
  }
  head.appendChild(badges);
  app.appendChild(head);

  const brief = payload.brief || {};
  const thin = dailyThinCards(payload.early_cards);
  const sec = el('section', 'panel daily-brief');
  if (brief.markdown) sec.appendChild(plainText(brief.markdown));
  else sec.appendChild(el('p', 'warn', `▲ ${(brief.absence || {}).reason || '短版今天沒寫出來'}`));
  dailyReading(sec, thin, payload.early_cards || {});
  app.appendChild(renderTouched(payload.touched));
  app.appendChild(renderMissingLayers(payload.missing_layers));

  app.appendChild(stateFooter(payload));
  window.scrollTo(0, 0);
}

async function route() {
  const checkWidth = selfCheckWidth();
  if (checkWidth) document.documentElement.style.width = `${checkWidth}px`;   // 只在 ?selfcheck=1&w= 量測時
  const hash = window.location.hash || '#/';
  const target = decodeURIComponent(hash.replace(/^#\/?/, ''));
  app.textContent = '';
  app.appendChild(el('p', 'loading', '載入中…'));
  checkCodeFreshness();  // 不 await：橫幅與頁面各自載入，健康檢查慢不擋畫面
  try {
    if (!VOCAB) {
      const meta = await getJSON(`${API}/meta`);
      VOCAB = meta.vocabularies || {};
    }
    // 小寫或含連字號的路徑是保留字：ticker 一律大寫（store 的 slug 規則），所以不會撞到真實代碼。
    // ⚠ 2026-10-28：讀圖、走圖、層說明、結構表併成「圖」（`#/graph`；`#/graph/<node>` 打開那一層）；四個舊路徑落到圖頁並說一句。
    if (target === 'graph') await renderGraph();
    else if (target.startsWith('graph/')) await renderGraph(target.slice('graph/'.length));
    else if (['structure-table', 'graph-walk', 'structure-readings', 'layer-notes'].includes(target)) {
      await renderGraph();
      app.insertBefore(el('p', 'note', '「讀圖」「走圖」「層說明」「結構表」已併進這一頁：每一層讀成什麼、坐著誰、錢在不在變多都在層卡片上，'
        + '還沒讀的地方在下面。'), app.firstChild);
    }
    else if (target === 'beta') await renderBeta();
    else if (target === 'positions') await renderReportCard();
    // ⚠ 2026-10-28：`#/watches`（在等什麼）與 `#/candidates`（候選板）併進首頁；舊連結落到首頁並說一句，不落到「讀不到判讀」。
    else if (target === 'watches' || target === 'candidates') {
      await renderList();
      app.insertBefore(el('p', 'note',
        '「候選板」與「在等什麼」已併進這一頁：一檔一行的名單，各組檔數在最下面一行，重看日在日曆上。'), app.firstChild);
    }
    // 2026-10-02（Phase 5 Step 5.5）：帳號計分表頁——心跳段 5 一直寫「完整表在 APP」，這一頁之前其實不存在。
    // ⚠ 2026-10-28：帳號計分表頁併進「成績單」最下面一段；舊連結捲到那一段並說一句
    else if (target === 'account-scorecard') {
      await renderReportCard('accounts');
      app.insertBefore(el('p', 'note', '「帳號計分表」已於 2026-12-06 退役：這一頁最下面的「誰在指路」接手。'),
        app.firstChild);
    }
    // 2026-10-07（個股頁 plan S4b）：層說明。`layer/` 帶斜線與小寫，不會撞到 ticker（ticker 一律大寫、不含斜線）。
    else if (target === 'daily') await renderDaily();
    else if (target.startsWith('layer/')) await renderLayerNote(target.slice('layer/'.length));
    // 2026-10-28：首頁「依層」。小寫帶連字號，不會撞到 ticker（ticker 一律大寫）。
    else if (target === 'by-layer') await renderList('layer');
    else if (target === 'attention') await renderList('attention');
    else if (target === 'decisions') await renderList('decisions');
    // 舊版個股頁 2026-11-28 刪除：存著的舊連結（`old/` 小寫帶斜線，不會撞到 ticker）換成新版個股頁，不印「讀不到」。
    else if (target.startsWith('old/')) window.location.replace('#/' + target.slice('old/'.length));
    else if (target) await renderDetail(target);
    else await renderList();
    if (/[?&]selfcheck=1\b/.test(window.location.search)) setTimeout(selfCheck, 0);
  } catch (err) {
    app.textContent = '';
    const box = el('div', 'error');
    box.appendChild(el('h2', null, '無法載入'));
    // 讀不到判讀與頁面程式自己出錯是兩件事（L12）：伺服器回了錯（getJSON 帶 status）才是「讀不到」；其他照實印錯誤，
    // 不說成沒 materialize（2026-10-08：新圖表的程式錯被這一句蓋成「讀不到判讀」）
    const fromServer = Boolean(err && err.status);
    box.appendChild(el('p', null, fromServer ? 'APP 讀不到已 materialize 的判讀。' : '頁面程式出錯了（判讀本身讀得到）。'));
    if (fromServer) {
      const p = el('p', 'note');
      p.appendChild(document.createTextNode('請在本機跑：'));
      p.appendChild(el('code', null, 'python -m webapp materialize <TICKER>'));
      box.appendChild(p);
    }
    box.appendChild(el('p', 'note', `錯誤：${String((err && (err.stack || err.message)) || err).slice(0, 600)}`));
    app.appendChild(box);
  }
}

/** 個股頁 S5c 的機械量測（只在網址帶 `?selfcheck=1` 時跑；唯讀、不連網、不寫任何東西）：
 *  ①頁面橫向溢出（文件寬度超過視窗幾 px；逐一列出右緣超出視窗、又不在自己可捲動的容器裡的元素）
 *  ②圖上的字互相重疊的對數（schema v1.0 規則 9：0 才算過）③故事頁裡要左右捲才讀得完的表（`side_scroll`；故事頁 0 才算過）。
 *  結果寫進 `#selfcheck`，headless 瀏覽器的 DOM 傾印讀得到。 */
function selfCheckWidth() {
  const m = /[?&]selfcheck=1\b.*?[?&]w=(\d{3,4})\b/.exec(window.location.search);
  return m ? Number(m[1]) : null;
}

let selfCheckOpened = false;

function selfCheck() {
  // headless 瀏覽器的視窗最小約 496px：要量 390px 就用 `&w=390` 把根元素限寬（route 開頭套用），右緣跟 w 比。
  // 640px 以下的手機斷點在 390 與 496 都成立，限寬量到的就是手機版面。
  const vw = selfCheckWidth() || window.innerWidth;
  const doc = document.documentElement;
  // `&open=1`：先把每個展開打開再量（塊底下的論證與數字也要在 390px 不溢出、不疊字）。
  // 點開才畫的內容（toggle 事件：圖頁的引文、成績單的逐檔表與完整格）要等它畫完——量測延到下一輪（2026-10-28：
  // 原本同一輪就量，量到的是空的展開）。
  if (/[?&]open=1\b/.test(window.location.search) && !selfCheckOpened) {
    selfCheckOpened = true;
    app.querySelectorAll('details').forEach((d) => { d.open = true; });
    setTimeout(selfCheck, 50);
    return;
  }
  const offenders = [];
  const scrollsX = (node) => {
    for (let p = node.parentElement; p && p !== document.body; p = p.parentElement) {
      const ox = getComputedStyle(p).overflowX;
      if (ox === 'auto' || ox === 'scroll' || ox === 'hidden') return true;
    }
    return false;
  };
  app.querySelectorAll('*').forEach((node) => {
    const r = node.getBoundingClientRect();
    if (r.width > 0 && r.right > vw + 0.5 && !scrollsX(node)) {
      offenders.push({ el: node.tagName.toLowerCase() + (node.className && typeof node.className === 'string' ? '.' + node.className.split(' ').join('.') : ''),
        right: Math.round(r.right), text: (node.textContent || '').trim().slice(0, 40) });
    }
  });
  let overlaps = 0;
  const details = [];
  app.querySelectorAll('svg').forEach((svg) => {
    const boxes = Array.from(svg.querySelectorAll('text')).map((t) => ({ t: t.textContent, r: t.getBoundingClientRect() }));
    for (let i = 0; i < boxes.length; i += 1) {
      for (let j = i + 1; j < boxes.length; j += 1) {
        const a = boxes[i].r, b = boxes[j].r;
        if (a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5) {
          overlaps += 1;
          details.push(`${boxes[i].t} ↔ ${boxes[j].t}`);
        }
      }
    }
  });
  let maxRight = 0;
  app.querySelectorAll('*').forEach((node) => {
    const r = node.getBoundingClientRect();
    if (r.width > 0 && !scrollsX(node)) maxRight = Math.max(maxRight, r.right);
  });
  // ③故事頁裡要左右捲才讀得完的表：①把可捲容器裡的東西當成沒溢出，所以這種表①量不到、要另外數（2026-11-28 使用者在手機
  // 讀 COHR：表的右邊幾欄被切掉，「沒有數字，我不知道誰對誰」）。
  const sideScroll = [];
  app.querySelectorAll('.story-page .tw, .story-page table').forEach((node) => {
    const ox = getComputedStyle(node).overflowX;
    if ((ox === 'auto' || ox === 'scroll') && node.scrollWidth > node.clientWidth + 1) {
      sideScroll.push({ hidden_px: node.scrollWidth - node.clientWidth, text: (node.textContent || '').trim().slice(0, 40) });
    }
  });
  const result = { viewport: vw, doc_width: Math.round(Math.max(maxRight, doc.clientWidth > vw ? 0 : doc.scrollWidth)),
    page_overflow_px: Math.max(0, Math.round(maxRight - vw)),
    offenders: offenders.slice(0, 20), offenders_total: offenders.length,
    charts: app.querySelectorAll('svg').length, text_overlaps: overlaps, overlap_pairs: details.slice(0, 20),
    side_scroll: sideScroll.length, side_scroll_items: sideScroll.slice(0, 20) };
  let out = document.getElementById('selfcheck');
  if (!out) { out = document.createElement('pre'); out.id = 'selfcheck'; out.hidden = true; document.body.appendChild(out); }
  out.textContent = JSON.stringify(result);
  const focus = /[?&]focus=(\d)\b/.exec(window.location.search);   // 截圖看圖用：把第 n 張圖捲到頂端
  const wraps = app.querySelectorAll('.chart-wrap');
  if (focus && wraps[Number(focus[1])]) wraps[Number(focus[1])].scrollIntoView({ block: 'start' });
}

window.addEventListener('hashchange', route);
route();

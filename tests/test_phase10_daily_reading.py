"""每日保留短版原文和卡片。直達只捲動當頁，舊版與標題不明時仍可直讀。"""
from pathlib import Path
import shutil
import subprocess

import pytest


def test_daily_shortcuts_keep_the_original_and_use_real_headings():
    if not shutil.which("node"):
        pytest.skip("需要 Node.js")
    js = (Path(__file__).parents[1] / "webapp/static/app.js").read_text(encoding="utf-8")
    helpers = js[js.index("function dailyThinCards("):js.index("async function renderDaily(")]
    helpers += js[js.index("function plainText("):js.index("function inlineWithCites(")]
    helpers += js[js.index("function markEarlierPassages("):js.index("function foldChapters(")]
    script = r"""
const eq = require('node:assert/strict').deepEqual;
let focus, distance;
const document = {querySelector:q=>({getBoundingClientRect:()=>({height:75})})};
const window = {scrollBy:(x,y)=>{distance=y}};
function el(tag, cls, value) {
  const parts = [];
  return {tag, cls, parts, get childElementCount(){return parts.length},
    get textContent(){return [value||'',...parts.map(x=>x.textContent)].join('')},
    appendChild(x){parts.push(x)}, append(...nodes){parts.push(...nodes)},
    setAttribute(k,v){this[k]=v}, addEventListener(k,fn){this[k]=fn},
    getBoundingClientRect(){return {top:250}},
    focus(){focus=this},
    querySelector(k){return this.querySelectorAll(k)[0]},
    querySelectorAll(k){return parts.flatMap(n=>[...(n.tag===k?[n]:[]),...n.querySelectorAll(k)])}
  };
}
const mdInline = s=>el('span','',s), inlineWithCites = mdInline;
let app;
function view(text, batch, checked) {
  app = el('main');
  app.appendChild(el('h1',null,'每日'));
  const sec = el('section','daily-brief');
  sec.appendChild(plainText(text));
  const original = sec.textContent;
  dailyReading(sec, dailyThinCards(batch), checked);
  eq(app.parts.filter(p=>p===sec).length,1);
  eq(sec.textContent,original);
  return app.querySelector('nav')?.parts.map(x=>x.textContent) || [];
}
const decide = '### ③ 待你決定（含待核）';
const next = '### ⑤ 下一次研究';
const sample = {kind:'early', name:'甲', status:'待查', fresh:true, question:'查原件嗎？', url:'https://example.org/a'};
const batch = {cards:[sample, {...sample, fresh:false}, {...sample, kind:'missing', fresh:false, change:'原門未過'}]};
eq(view('進度\n'+decide+'\n決定內容\n'+next+'\n研究內容',batch), ['待你決定','下一次研究','A 軌薄卡']);
eq(app.parts.map(n=>n.tag), ['h1','nav','section','section','nav']);
eq(app.parts[2].cls,'daily-brief');
const buttons = app.querySelector('nav').parts;
for(const [i, target] of [...app.querySelectorAll('h4'), app.querySelector('h2')].entries()) {
  eq(buttons[i].type,'button');
  buttons[i].click();
  eq(focus===target,true);
  eq(focus.tabIndex,-1);
  eq(distance,250-75-12);
}
app.parts.at(-1).parts[0].click();
eq(focus.tag,'h1');
const groups = app.querySelectorAll('details');
eq(groups.filter(g=>g.cls==='thin-shelf').map(g=>g.open), [true,false,false]);
eq(groups.filter(g=>g.cls==='thin-entry').map(g=>g.open), [true,true,true]);
eq(app.querySelectorAll('a').map(a=>a.href), Array(3).fill(sample.url));
eq(view('舊短版\n⑤ 下一次研究\n### ③b 等你提供的文件',null), []);
eq(view(decide+'\n'+next+'\n'+next,{cards:[]}), ['待你決定']);
eq(view('### ③ 待你決定的傳聞\n'+next,{error:'薄卡原檔待核'}), ['下一次研究']);
eq(app.parts[1].textContent,'薄卡原檔待核');
eq(view('短版沒有這一段',batch), ['A 軌薄卡']);
eq(view('',null), []);
const report = {note:'新題尚待確認', published:'12/20', original:'12/19', received:'12/21', checked:'12/22',
                source:'https://example.org/source', link:'https://example.org/report'};
const brief = {...report, note:'短版已有', shown:true};
const sources = [{title:'原始公告', url:report.source}, {title:'內部路徑',url:'file:///test'}];
eq(view(next, batch, {research:[[brief, report],[brief]], sources}), ['下一次研究','A 軌薄卡','查核明細','同批來源']);
eq(app.querySelectorAll('h2').slice(-2).map(n=>n.textContent), ['本輪查核 · 短版以外','同批來源']);
for (const [i, target] of app.querySelectorAll('h2').slice(-2).entries()) {
  app.querySelector('nav').parts[2+i].click();
  eq(focus===target,true);
}
eq(app.querySelectorAll('a').slice(3).map(n=>n.href), [report.source,report.link,report.source]);
eq(app.textContent.includes('短版已有'),false);
eq(app.textContent.split('新題尚待確認').length,2);
eq(app.textContent.includes('同一份申報，分題核對'),true);
eq(view('',null,{research:[[brief]], sources:sources.slice(1)}),[]);
eq(view('',null,{research:[[{...brief,in_focus:'3167.TW'}]]}),['查核明細']);
eq(app.textContent.includes('3167.TW · 逐檔查核來源'),true);
eq(app.textContent.includes('短版已有'),false);
eq(app.querySelectorAll('a').map(n=>n.href),[report.source,report.link]);
eq(view('',null,{research:[[{...brief,in_focus:'3167.TW',supplement:true}]]}),['查核明細']);
eq(app.textContent.includes('補查｜3167.TW · 逐檔查核來源'),true);
eq(view('',null,{research:[[report]]}),['查核明細']);
eq(view('',null,{sources}),['同批來源']);
eq(view('',null,{research_error:'當天查核資料待核'}),[]);
eq(app.parts[1].textContent,'當天查核資料待核');
// 晨查只指出當時讀過的兩個位置，兩種版本可分開更新。
for (const [page_id, card_id, stale, expected] of [
  ['sp_a','tl_b',false,['故事','卡']], ['sp_c','tl_b',false,['卡']],
  ['sp_a','tl_d',false,['故事']], ['sp_c','tl_d',false,[]], ['sp_a','tl_b',true,['卡']]
]) {
  const marks = [], long = el('section');
  const title = el('h2');
  title.after = node=>marks.push('故事');
  const article = {querySelector:key=>key==='#sp-q4'?{querySelector:()=>title}:null};
  const pieces = {'card:q8':[{before:node=>marks.push('卡')}]};
  const passages = [{edition:'sp_a',section:'q4'},{edition:'tl_b',section:'q8'}];
  markEarlierPassages({research_update:{check:{passages}},story_page:{page_id,stale},
    three_lines:{card:{card_id}}},article,pieces,long);
  eq(marks,expected);
  eq(long.textContent.includes('未對上'),expected.length!==2);
}
"""
    subprocess.run(["node", "-"], input=helpers + script, encoding="utf-8", check=True, timeout=10)

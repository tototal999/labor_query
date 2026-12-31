// 用本機 Chrome 實際操作開著的勞保小助手並截圖。node tools/ui/screens.mjs <網址> <輸出資料夾> [Chrome 路徑]
import {spawn} from 'child_process';
import fs from 'fs';
import os from 'os';
import path from 'path';
const [url, out, given] = process.argv.slice(2);
const chrome = given || ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', 'C:/Program Files/Google/Chrome/Application/chrome.exe'].find(p => fs.existsSync(p));
fs.mkdirSync(out, {recursive: true});
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'shot-'));
const c = spawn(chrome, ['--headless=new', '--remote-debugging-port=9348', '--user-data-dir=' + dir, '--hide-scrollbars', '--no-first-run', 'about:blank'], {stdio: 'ignore'});
const sleep = t => new Promise(r => setTimeout(r, t));
let tab;
for (let i = 0; i < 100 && !tab; i++){ await sleep(300); try { tab = (await (await fetch('http://127.0.0.1:9348/json')).json()).find(x => x.type === 'page'); } catch {} }
const ws = new WebSocket(tab.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
let n = 0; const wait = {}, bad = [];
ws.onmessage = e => { const m = JSON.parse(e.data); if (wait[m.id]) wait[m.id](m.result ?? m.error); if (m.method === 'Runtime.exceptionThrown') bad.push(m.params.exceptionDetails.exception?.description); };
const cmd = (method, params = {}) => new Promise(r => { wait[++n] = r; ws.send(JSON.stringify({id: n, method, params})); });
const ev = async x => (await cmd('Runtime.evaluate', {expression: x, returnByValue: true, awaitPromise: true})).result?.value;
const until = async x => { for (let i = 0; i < 100; i++){ if (await ev(x)) return true; await sleep(200); } bad.push('等不到：' + x); };
const size = (w, h, mobile) => cmd('Emulation.setDeviceMetricsOverride', {width: w, height: h, deviceScaleFactor: 2, mobile});
const check = async (name, x) => { const ok = await ev(x); console.log(ok ? '通過' : '沒過', name); if (!ok) bad.push(name); };
await cmd('Runtime.enable'); await cmd('Page.enable');
async function open(q = ''){ await cmd('Page.navigate', {url: 'about:blank'}); await cmd('Page.navigate', {url: url + q}); await until('document.querySelectorAll("#demo tr").length === 6'); }
async function ask(t){ await ev('location.hash="ask"'); await sleep(200); await ev(`document.querySelector("#q").value=${JSON.stringify(t)};document.querySelector("#askForm .main").click()`); await until('location.hash !== "#ask" || document.querySelector("#qErr").textContent'); await sleep(200); }
async function shot(name){ await sleep(150); const p = await cmd('Page.captureScreenshot', {format: 'png'}); fs.writeFileSync(path.join(out, name + '.png'), Buffer.from(p.data, 'base64')); }
for (const [k, w, h] of [['pc', 1440, 900], ['phone', 375, 812]]){
  await size(w, h, k === 'phone'); await open(); await shot(k + '_ask');
  await check(k + ' 沒有草稿字樣', 'document.querySelector("#stage").hidden && document.querySelector("#pick").hidden');
  await ask('老闆叫我明天不用來了，可以拿多少錢？'); await check(k + ' 有收錄：到 A01', 'location.hash === "#a01"'); await shot(k + '_answer');
  await check(k + ' 答案標僅供參考', 'document.querySelector("#answer").textContent.includes("僅供參考，以勞保局核定為準")');
  await ask('機車強制險怎麼理賠'); await check(k + ' 沒收錄：明說並附官方管道', 'location.hash === "#none" && document.querySelector("#none").innerText.includes("沒有收錄") && document.querySelectorAll("#none a").length >= 2'); await shot(k + '_none');
  await ask('   '); await check(k + ' 空白問題會提醒', 'document.querySelector("#qErr").textContent === "請先打問題"');
  await ev('location.hash="calc"'); await sleep(200);
  await ev('document.querySelector("#p_salary").value="-5";document.querySelector("#fPremium .main").click()'); await until('document.querySelector("#calcOut .bad")'); await check(k + ' 試算擋下負數', '!!document.querySelector("#calcOut .bad")'); await shot(k + '_calc_bad');
  await ev('document.querySelector("#p_salary").value="40000";document.querySelector("#p_as_of").value="2026-12-26";document.querySelector("#fPremium .main").click()'); await until('document.querySelector("#calcOut table")'); await check(k + ' 試算結果', 'document.querySelector("#calcOut").textContent.includes("1,002 元")'); await shot(k + '_calc');
  // 右下角小幫手
  const bot = async t => { await ev(`document.querySelector("#botQ").value=${JSON.stringify(t)};document.querySelector("#botForm .main").click()`); await until('!document.querySelector("#botForm .main").disabled'); };
  await ev('location.hash="list"'); await sleep(200); await check(k + ' 小幫手一開始是收起的', 'document.querySelector("#bot").hidden && !document.querySelector("#fab").hidden'); await shot(k + '_bot_closed');
  await ev('document.querySelector("#fab").click()'); await check(k + ' 小幫手點一下打開', '!document.querySelector("#bot").hidden && document.activeElement.id === "botQ"');
  await bot('  '); await check(k + ' 小幫手空白問題會提醒', 'document.querySelector("#botErr").textContent === "請先打問題" && !document.querySelector("#log .me")');
  await bot('禮拜六被叫去上班怎麼算錢'); await check(k + ' 小幫手有收錄：E04', 'document.querySelector("#log .it:last-child [data-q]").dataset.go === "e04"'); await shot(k + '_bot_answer');
  await bot('機車強制險怎麼理賠'); await check(k + ' 小幫手沒收錄：明說並附電話', '["沒有收錄", "1955", "02-2396-1266"].every(t => document.querySelector("#log .it:last-child").textContent.includes(t))'); await shot(k + '_bot_none');
  await bot('<img src=x onerror=alert(1)>'); await check(k + ' 小幫手把輸入當文字', '!document.querySelector("#log img")');
  await check(k + ' 小幫手標僅供參考', 'document.querySelector("#bot").textContent.includes("僅供參考，以勞保局核定為準")');
  await ev('document.querySelector("#log [data-go=e04]").click()'); await sleep(300); await check(k + ' 小幫手跳到完整答案', 'location.hash === "#e04" && document.querySelector("#bot").hidden && document.querySelector("#answer").textContent.includes("你問的是：禮拜六被叫去上班怎麼算錢")');
  await ev('document.querySelector("#fab").click()'); await check(k + ' 換頁後對話還在', 'document.querySelectorAll("#log .me").length === 3');
  await ev('document.querySelector("#fab").click()'); await check(k + ' 再點一下收起', 'document.querySelector("#bot").hidden');
  await check(k + ' 沒有左右捲動', 'document.documentElement.scrollWidth <= innerWidth');
}
await size(1440, 900, false);
// 上一頁、下一頁、點相關題號：「你問的是」只能出現在原本的題目
{
  const says = `document.querySelector(location.hash === "#none" ? "#none" : "#answer").textContent`, A = '公司欠薪可以馬上走嗎', N = '機車強制險怎麼理賠';
  await open(); await ask(A); await ask(N);
  await ev('history.back()'); await sleep(300); await ev('history.back()'); await sleep(300);
  await check('上一頁回到欠薪那題，問句是原本那句', `location.hash === "#a06" && ${says}.includes("你問的是：${A}") && !${says}.includes("${N}")`);
  await ev('history.forward()'); await sleep(300); await ev('history.forward()'); await sleep(300);
  await check('下一頁回到沒收錄，問句是原本那句', `location.hash === "#none" && ${says}.includes("${N}")`);
  await open(); await ask(A); await ev('document.querySelector("#answer [data-go=a08], #answer [data-go=a01], #answer .card [data-go]").click()'); await sleep(300);
  await check('點相關題號後，不會帶著原本的問句', `location.hash !== "#a06" && !document.querySelector("#answer").textContent.includes("你問的是")`);
  await open(); await ask(A); await cmd('Page.reload'); await until('document.querySelector("#answer h1")'); await ask(N); await ev('history.back()'); await sleep(300); await ev('history.back()'); await sleep(300);
  await check('重新整理後再按上一頁，也不會掛錯問句', `location.hash === "#a06" && !${says}.includes("${N}")`);
  await check('瀏覽紀錄裡沒有問題內容', 'typeof (history.state ?? 0) === "number"');
}
// 「全部題目」也查答案內容，題目名稱符合的排前面
{
  const find = async w => { await ev(`location.hash="list"`); await sleep(200); await ev(`document.querySelector("#filter").value=${JSON.stringify(w)};document.querySelector("#filter").dispatchEvent(new Event("input"))`); await sleep(100); return await ev('[...document.querySelectorAll("#listOut .id")].map(x => x.textContent).join()'); };
  for (const [w, want] of [['喪葬', 'B08'], ['例假', 'E04'], ['生育', 'C05'], ['基本工資', 'E08']]){ const got = await find(w); console.log(got.split(',').includes(want) ? '通過' : '沒過', `全部題目搜尋「${w}」找得到 ${want}`, got); if (!got.split(',').includes(want)) bad.push('搜尋 ' + w); }
  const got = await find('資遣費'), n = await ev('[...document.querySelectorAll("#listOut tr")].map(r => r.cells[1].textContent.includes("資遣費"))'), ok = n[0] && n.lastIndexOf(true) < (n.indexOf(false) + 1 || 99);
  console.log(ok ? '通過' : '沒過', '題目名稱符合的排前面：資遣費', got); if (!ok) bad.push('搜尋排序'); await shot('pc_list_search');
  await check('搜尋沒有的字會說沒有', `(async () => { document.querySelector("#filter").value = "強制險"; document.querySelector("#filter").dispatchEvent(new Event("input")); return document.querySelector("#listOut").textContent.includes("沒有題目符合"); })()`);
}
await check('6 個範例都找到對的題目', `(async () => { for (const tr of document.querySelectorAll("#demo tr")){ const q = tr.querySelector("button").textContent, want = tr.cells[1].textContent.trim(); const {id} = await (await fetch("/api/ask", {method: "POST", body: JSON.stringify({q})})).json(); const a = (await (await fetch("/api/answers")).json()).find(x => x.id === id); if (!want.endsWith(a ? a.question : "沒有收錄")) return false; } return true; })()`);
for (const [d, want] of [['2026-12-31', false], ['2027-01-01', true], ['2027-07-01', true]]){
  await open('?today=' + d + '#a01'); await sleep(200);
  await ev('document.querySelector("#fab").click();document.querySelector("#botQ").value="被資遣可以拿多少資遣費";document.querySelector("#botForm .main").click()'); await until('!document.querySelector("#botForm .main").disabled');
  await check(`日期 ${d}：小幫手${want ? '有' : '沒有'}過期提醒`, `document.querySelector("#log .it:last-child").textContent.includes("資料日期是") === ${want}`); if (want) await shot('bot_stale_' + d);
  await ev('document.querySelector("#botX").click()');
  await check(`日期 ${d}：${want ? '有' : '沒有'}過期提醒`, `!!document.querySelector("#answer .warn") === ${want}`); if (want) await shot('stale_' + d);
}
// 每一題都看得到「僅供參考」
await check('50 題畫面都標僅供參考、以勞保局核定為準', `(async () => { let n = 0; for (const a of await (await fetch("/api/answers")).json()){ location.hash = a.id.toLowerCase(); await new Promise(r => setTimeout(r, 30)); n += document.querySelector("#answer h1").textContent === a.question && document.querySelector("#answer").textContent.includes("僅供參考，以勞保局核定為準"); } return n === 50; })()`);
// 100 題：小幫手、「問問題」頁、對照檔選的題目都要一樣（只確認接線，不是重新考試）
{
  const items = JSON.parse(fs.readFileSync(new URL('../../outputs/evidence/s4_3/wiring.json', import.meta.url), 'utf8')), diff = [];
  await open();
  for (const {q, pred} of items){
    await ev(`document.querySelector("#botQ").value=${JSON.stringify(q)};document.querySelector("#botForm .main").click()`); await until('!document.querySelector("#botForm .main").disabled');
    const b = await ev('document.querySelector("#log .it:last-child [data-q]")?.dataset.go'); await ask(q); const page = await ev('location.hash.slice(1)');
    if (b !== pred.toLowerCase() || page !== b) diff.push([q, pred, b, page]);
  }
  console.log(diff.length ? '沒過' : '通過', `小幫手和「問問題」頁 ${items.length} 題選到同一題，也和對照檔相同`, JSON.stringify(diff)); if (diff.length) bad.push('100 題不一致');
}
ws.close(); c.kill();
console.log(bad.length ? '沒過：' + JSON.stringify(bad) : '全部通過'); process.exit(bad.length ? 1 : 0);

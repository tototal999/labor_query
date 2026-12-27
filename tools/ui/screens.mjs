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
  await check(k + ' 沒有左右捲動', 'document.documentElement.scrollWidth <= innerWidth');
}
await size(1440, 900, false);
await check('6 個範例都找到對的題目', `(async () => { for (const tr of document.querySelectorAll("#demo tr")){ const q = tr.querySelector("button").textContent, want = tr.cells[1].textContent.trim(); const {id} = await (await fetch("/api/ask", {method: "POST", body: JSON.stringify({q})})).json(); const a = (await (await fetch("/api/answers")).json()).find(x => x.id === id); if (!want.endsWith(a ? a.question : "沒有收錄")) return false; } return true; })()`);
for (const [d, want] of [['2026-12-31', false], ['2027-01-01', true], ['2027-07-01', true]]){
  await open('?today=' + d + '#a01'); await sleep(200);
  await check(`日期 ${d}：${want ? '有' : '沒有'}過期提醒`, `!!document.querySelector("#answer .warn") === ${want}`); if (want) await shot('stale_' + d);
}
// 每一題都看得到「僅供參考」
await check('50 題畫面都標僅供參考、以勞保局核定為準', `(async () => { let n = 0; for (const a of await (await fetch("/api/answers")).json()){ location.hash = a.id.toLowerCase(); await new Promise(r => setTimeout(r, 30)); n += document.querySelector("#answer h1").textContent === a.question && document.querySelector("#answer").textContent.includes("僅供參考，以勞保局核定為準"); } return n === 50; })()`);
ws.close(); c.kill();
console.log(bad.length ? '沒過：' + JSON.stringify(bad) : '全部通過'); process.exit(bad.length ? 1 : 0);

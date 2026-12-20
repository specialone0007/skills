// Draws the recap in headless Chrome and turns it into a video. Needs Node 22 or later.
//
//   node record.mjs find-chrome            prints the browser it will use (exit 1 when there is none)
//   node record.mjs preview <folder>       one still per card, put together in <folder>/preview.png
//   node record.mjs render <folder> [fps]  the whole video, 60 fps by default (15 to 40 minutes):
//                                          <folder>/github-recap-<year>.mp4 and a silent copy next to it
//   node record.mjs music <folder>         a new soundtrack on the silent copy, in under a minute
//   node record.mjs stills <folder> 6 14   stills at those seconds, in <folder>/work/stills, for checking
//
// <folder> holds stats.json (from gather.py) and recap.json (the answers: year, theme, names,
// soundtrack). Working files go to <folder>/work.
import { spawn, execFileSync } from 'node:child_process';
import { mkdirSync, writeFileSync, readFileSync, rmSync, existsSync, readdirSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import os from 'node:os';
import path from 'node:path';

const here = path.dirname(fileURLToPath(import.meta.url));
const PY = process.env.RECAP_PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
const sleep = ms => new Promise(r => setTimeout(r, ms));

function findChrome() {
  if (process.env.CHROME_PATH) return existsSync(process.env.CHROME_PATH) ? process.env.CHROME_PATH : null;
  const env = process.env;
  const candidates = {
    win32: [env.PROGRAMFILES, env['PROGRAMFILES(X86)'], env.LOCALAPPDATA].filter(Boolean).flatMap(d => [
      path.join(d, 'Google/Chrome/Application/chrome.exe'),
      path.join(d, 'Chromium/Application/chrome.exe'),
      path.join(d, 'Microsoft/Edge/Application/msedge.exe')]),
    darwin: ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
      '/Applications/Chromium.app/Contents/MacOS/Chromium',
      '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge'],
  }[process.platform];
  if (candidates) return candidates.find(p => existsSync(p)) || null;
  for (const name of ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'microsoft-edge']) {
    try { return execFileSync('which', [name]).toString().trim(); } catch { /* next */ }
  }
  return null;
}

const [cmd, folderArg, ...rest] = process.argv.slice(2);
if (cmd === 'find-chrome') {
  const c = findChrome();
  if (!c) process.exit(1);
  console.log(c);
  process.exit(0);
}
if (!['preview', 'render', 'music', 'stills'].includes(cmd) || !folderArg) {
  console.error('usage: node record.mjs find-chrome | preview <folder> | render <folder> [fps] | music <folder> | stills <folder> <seconds...>');
  process.exit(1);
}
const folder = path.resolve(folderArg);
const work = path.join(folder, 'work');
mkdirSync(work, { recursive: true });
const recap = JSON.parse(readFileSync(path.join(folder, 'recap.json'), 'utf8'));
const year = recap.year;
const final = path.join(folder, `github-recap-${year}.mp4`);
const silent = path.join(folder, `github-recap-${year}-silent.mp4`);

function compose() {
  const wav = path.join(work, 'soundtrack.wav');
  console.log(execFileSync(PY, [path.join(here, 'compose.py'), path.join(work, 'timeline.json'), wav,
    recap.soundtrack || 'calm']).toString().trim());
  return wav;
}
function mux(wav, total, FADE = 1.5) {   // older saved timelines have no fade: 1.5 s, as they were made
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', silent, '-i', wav, '-map', '0:v', '-map', '1:a',
    '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
    '-af', `loudnorm=I=-14:TP=-1.5,afade=t=out:st=${(total - FADE).toFixed(2)}:d=${FADE}`, '-t', total.toFixed(2),
    '-movflags', '+faststart', final]);
  console.log(`wrote ${final}`);
}

if (cmd === 'music') {                     // no browser needed: the timeline is saved from the render
  if (!existsSync(silent)) { console.error(`no silent copy at ${silent}: run render first`); process.exit(1); }
  const tl = JSON.parse(readFileSync(path.join(work, 'timeline.json'), 'utf8'));
  mux(compose(), tl.total, tl.fade);
  process.exit(0);
}

// ---------- open the page in headless Chrome, with the stats and answers on it
const chrome = findChrome();
if (!chrome) { console.error('no Chrome found: install Google Chrome or set CHROME_PATH'); process.exit(1); }
const stats = readFileSync(path.join(folder, 'stats.json'), 'utf8');
const profile = path.join(os.tmpdir(), `github-recap-chrome-${process.pid}`);
rmSync(profile, { recursive: true, force: true });
const proc = spawn(chrome, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profile}`,
  '--hide-scrollbars', '--force-device-scale-factor=1', '--window-size=1080,1350', '--no-first-run',
  '--no-default-browser-check', 'about:blank'], { stdio: 'ignore' });
const done = code => { try { ws.close(); } catch { /* closed */ } proc.kill(); setTimeout(() => {
  rmSync(profile, { recursive: true, force: true, maxRetries: 5 }); process.exit(code); }, 500); };

let port;
for (let i = 0; i < 100 && !port; i++) {        // Chrome writes the port it picked into the profile
  try { port = readFileSync(path.join(profile, 'DevToolsActivePort'), 'utf8').split('\n')[0].trim(); }
  catch { await sleep(150); }
}
let target;
for (let i = 0; i < 50 && port && !target; i++) {
  try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page'); }
  catch { await sleep(200); }
}
if (!target) { console.error('Chrome did not start in headless mode'); proc.kill(); process.exit(1); }
const ws = new WebSocket(target.webSocketDebuggerUrl);
await new Promise(r => ws.addEventListener('open', r));
let id = 0; const pending = new Map();
ws.addEventListener('message', e => {
  const m = JSON.parse(e.data);
  if (pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); }
  if (m.method === 'Runtime.exceptionThrown') console.error(`page error: ${m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text}`);
});
const send = (method, params = {}) => new Promise(r => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
const value = async expr => {
  const r = await send('Runtime.evaluate', { expression: expr, returnByValue: true });
  if (r.result.exceptionDetails) throw new Error(r.result.exceptionDetails.exception?.description || 'page error');
  return r.result.result.value;
};

await send('Emulation.setDeviceMetricsOverride', { width: 1080, height: 1350, deviceScaleFactor: 1, mobile: false });
await send('Page.enable');
await send('Runtime.enable');
await send('Page.addScriptToEvaluateOnNewDocument', { source: `window.STATS = ${stats}; window.RECAP = ${JSON.stringify(recap)};` });
await send('Page.navigate', { url: pathToFileURL(path.join(here, 'page.html')).href + '?record' });
let total;
for (let i = 0; i < 50 && total === undefined; i++) {
  await sleep(200);
  total = await value('window.TOTAL');
}
if (total === undefined) { console.error('the page did not finish loading'); done(1); await sleep(1e9); }
await sleep(500);                                 // fonts settle
const cards = await value('window.CARDS');

const shoot = async t => {
  await send('Runtime.evaluate', { expression: `render(${t})` });
  const r = await send('Page.captureScreenshot', { format: 'png', clip: { x: 0, y: 0, width: 1080, height: 1350, scale: 1 } });
  return Buffer.from(r.result.data, 'base64');
};

if (cmd === 'preview') {
  // each card once everything on it has arrived, just before the next one slides in
  const pdir = path.join(work, 'preview'); rmSync(pdir, { recursive: true, force: true }); mkdirSync(pdir);
  for (const [i, c] of cards.entries()) {
    const t = Math.min(c.start + c.d - 1.05, total - 1.3);
    writeFileSync(path.join(pdir, `${String(i).padStart(2, '0')}.png`), await shoot(t));
  }
  const cols = 5, rows = Math.ceil(cards.length / cols);
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', path.join(pdir, '%02d.png'),
    '-vf', `scale=360:450,tile=${cols}x${rows}:padding=12:margin=12:color=0x202020`, '-frames:v', '1',
    path.join(folder, 'preview.png')]);
  console.log(cards.map((c, i) => `${String(i + 1).padStart(2)}  ${c.kicker.slice(0, 50)}`).join('\n'));
  console.log(`wrote ${path.join(folder, 'preview.png')} (${cards.length} cards, ${total.toFixed(0)} s of video)`);
  done(0);
} else if (cmd === 'stills') {
  const sdir = path.join(work, 'stills'); mkdirSync(sdir, { recursive: true });
  console.log(cards.map(c => `${c.start.toFixed(1).padStart(6)} s  ${String(c.d).padStart(2)} s  ${c.kicker.slice(0, 40)}`).join('\n'));
  for (const s of rest.map(Number)) writeFileSync(path.join(sdir, `t${String(s).replace('.', '_')}.png`), await shoot(s));
  done(0);
} else {
  const fps = Number(rest[0] || 60);
  const tl = await value('window.TIMELINE');
  tl.total = total;
  writeFileSync(path.join(work, 'timeline.json'), JSON.stringify(tl, null, 2));
  const wav = compose();
  const fdir = path.join(work, 'frames'); rmSync(fdir, { recursive: true, force: true }); mkdirSync(fdir);
  const n = Math.round(total * fps);
  // Motion blur the way a camera makes it: where things move fast, each frame is the average of
  // several moments across a 180-degree shutter (blend.py averages them).
  const motion = await value('window.MOTION');
  const moving = t => motion.windows.some(([a, b]) => t >= a && t <= b);
  let blended = 0;
  const started = Date.now();
  for (let f = 0; f < n; f++) {
    const t = f / fps, name = `f${String(f).padStart(5, '0')}`;
    if (moving(t)) {
      for (let k = 0; k < motion.subframes; k++) {
        const ts = Math.max(0, t + (k / (motion.subframes - 1) - 0.5) * motion.shutter);
        writeFileSync(path.join(fdir, `${name}_${k}.png`), await shoot(ts));
      }
      blended++;
    } else writeFileSync(path.join(fdir, `${name}.png`), await shoot(t));
    if (f % 300 === 0 && f) {
      const left = (Date.now() - started) / f * (n - f) / 60000;
      console.log(`frame ${f} of ${n}, about ${Math.ceil(left)} min left`);
    }
  }
  if (blended) execFileSync(PY, [path.join(here, 'blend.py'), fdir], { stdio: 'inherit' });
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-framerate', String(fps), '-i', path.join(fdir, 'f%05d.png'),
    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '18', '-movflags', '+faststart', silent]);
  rmSync(fdir, { recursive: true, force: true });
  mux(wav, total, tl.fade);
  console.log(`${n} frames, ${total.toFixed(1)} s, ${blended} motion-blurred`);
  done(0);
}

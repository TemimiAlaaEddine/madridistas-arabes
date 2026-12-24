// Filme videos/<dossier>/page.html avec Chrome et FFmpeg (/video).
//     node video.mjs videos/<dossier>               -> videos/<dossier>/<dossier>.mp4
//     node video.mjs videos/<dossier> 1.5,8,12      -> videos/<dossier>/planche.jpg : ces instants sur une seule image
// La page définit DUR (secondes), window.pret (promesse), frame(t) -> JPEG en base64 et son() -> PCM 16 bits mono 44,1 kHz en base64.
import {spawn} from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const [dossier, instants] = process.argv.slice(2), FPS = 30, ONGLETS = 3;
const attendre = ms => new Promise(r => setTimeout(r, ms));
const profil = fs.mkdtempSync(path.join(os.tmpdir(), 'video-'));
const chrome = spawn('C:/Program Files/Google/Chrome/Application/chrome.exe',
  ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${profil}`, '--no-first-run', 'about:blank'], {stdio: 'ignore'});
const ferme = new Promise(r => chrome.on('exit', r));

function ffmpeg() {
  const paquets = path.join(process.env.LOCALAPPDATA, 'Microsoft/WinGet/Packages');
  const gyan = fs.existsSync(paquets) && fs.readdirSync(paquets).find(d => d.startsWith('Gyan.FFmpeg'));
  if (!gyan) return 'ffmpeg';
  return path.join(paquets, gyan, fs.readdirSync(path.join(paquets, gyan)).find(d => d.startsWith('ffmpeg-')), 'bin/ffmpeg.exe');
}

async function port() {
  const f = path.join(profil, 'DevToolsActivePort');
  for (let i = 0; i < 80; i++, await attendre(100)) {
    const p = fs.existsSync(f) && fs.readFileSync(f, 'utf8').split('\n')[0];
    if (p) return p;
  }
  throw new Error('Chrome ne démarre pas');
}

async function onglet(p) { // ouvre la page et renvoie de quoi y évaluer une expression
  const url = pathToFileURL(path.resolve(dossier, 'page.html')).href, attente = new Map;
  const cible = await (await fetch(`http://127.0.0.1:${p}/json/new?${url}`, {method: 'PUT'})).json();
  const ws = new WebSocket(cible.webSocketDebuggerUrl);
  let id = 0;
  await new Promise((ok, ko) => { ws.onopen = ok; ws.onerror = ko; });
  ws.onmessage = m => { const d = JSON.parse(m.data); attente.get(d.id)?.(d); attente.delete(d.id); };
  const evaluer = expression => new Promise((ok, ko) => {
    attente.set(++id, d => {
      const e = d.result?.exceptionDetails;
      e ? ko(new Error(e.exception?.description || e.text)) : ok(d.result?.result?.value);
    });
    ws.send(JSON.stringify({id, method: 'Runtime.evaluate', params: {expression, awaitPromise: true, returnByValue: true}}));
  });
  // l'onglet neuf est d'abord une page vide, déjà « complete »
  for (let i = 0; i < 100 && !await evaluer('location.href!="about:blank"&&document.readyState=="complete"'); i++) await attendre(100);
  if (!await evaluer('!!window.pret')) throw new Error('page.html ne définit pas window.pret : erreur de script, à lire dans la console de Chrome');
  await evaluer('pret');
  return evaluer;
}

async function filmer(onglets, temps, options) { // images calculées en parallèle, envoyées à FFmpeg dans l'ordre
  const f = spawn(ffmpeg(), ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-c:v', 'mjpeg', '-r', `${FPS}`, '-i', '-', ...options],
    {stdio: ['pipe', 'inherit', 'inherit']});
  const code = new Promise(r => f.on('close', r));
  for (let i = 0; i < temps.length; i += onglets.length)
    for (const image of await Promise.all(temps.slice(i, i + onglets.length).map((t, j) => onglets[j](`frame(${t})`))))
      if (!f.stdin.write(Buffer.from(image, 'base64'))) await new Promise(r => f.stdin.once('drain', r));
  f.stdin.end();
  if (await code) throw new Error('échec de FFmpeg');
}

try {
  const p = await port(), onglets = await Promise.all(Array.from({length: ONGLETS}, () => onglet(p)));
  if (instants) {
    const temps = instants.split(',').map(Number), sortie = path.join(dossier, 'planche.jpg');
    await filmer(onglets, temps, ['-vf', `scale=480:-2,tile=4x${Math.ceil(temps.length / 4)}`, '-frames:v', '1', '-update', '1', sortie]);
    console.log(sortie);
  } else {
    const pcm = path.join(profil, 'son.pcm'), sortie = path.join(dossier, `${path.basename(path.resolve(dossier))}.mp4`);
    fs.writeFileSync(pcm, Buffer.from(await onglets[0]('son()'), 'base64'));
    const n = Math.round(await onglets[0]('DUR') * FPS);
    await filmer(onglets, Array.from({length: n}, (_, i) => i / FPS), ['-f', 's16le', '-ar', '44100', '-ac', '1', '-i', pcm,
      '-vf', 'scale=in_range=pc:in_color_matrix=bt601:out_range=tv:out_color_matrix=bt709,format=yuv420p', // JPEG -> couleurs vidéo HD
      '-color_range', 'tv', '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
      '-c:v', 'libx264', '-crf', '18', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', sortie]);
    console.log(sortie);
  }
} catch (e) {
  console.error(e.message);
  process.exitCode = 1;
} finally {
  chrome.kill();
  await ferme;
  await attendre(300);
  fs.rmSync(profil, {recursive: true, force: true, maxRetries: 5, retryDelay: 200});
}
process.exit();

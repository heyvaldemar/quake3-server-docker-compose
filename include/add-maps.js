// add-maps.js - serves the .pk3 files the operator put in /maps.
//
// Runs in the entrypoint before Apache and the game. For every /maps/*.pk3 it
// looks inside the archive (a .pk3 is a zip), copies it to where the browser
// client downloads files from, and lists it in assets/manifest.json.
//
// WHY A FILE CANNOT SIMPLY BE COPIED IN. QuakeJS picks files by name: besides
// id Software's two installers it loads baseq3/pak*.pk3 for everybody, and
// baseq3/<map>.pk3 only while <map> is played. A map in a file with any other
// name, "Blood Run v2.pk3", is listed and never loaded. So the name comes from
// the maps/<map>.bsp inside, and nobody has to rename anything.
//
// A BAD FILE NEVER STOPS THE SERVER. It is skipped with a WARNING that says
// why, and the game starts with the rest.
//
// THE ROTATION IS READ TOO. A map named in server.cfg that nothing here holds
// is reported at start; the game alone would only stop changing maps there.
//
// STARTING AGAIN GIVES THE SAME RESULT. The image's own manifest is kept
// beside the served one, and what an earlier start added is removed first, so
// a map taken out of /maps is gone after a restart.
'use strict';

const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const MAPS = process.env.QUAKE3_MAPS_DIR || '/maps';
const ASSETS = process.env.QUAKE3_ASSETS_DIR || '/var/www/html/assets';
const CFG = process.env.QUAKE3_SERVER_CFG || '/quakejs/base/baseq3/server.cfg';
const GAME = 'baseq3';

// The maps in id Software's demo and in its 1.32b point release.
const SHIPPED = ['q3dm1', 'q3dm7', 'q3dm17', 'q3tourney2', 'q3dm9', 'q3tourney6_ctf',
  'pro-q3dm6', 'pro-q3dm13', 'pro-q3tourney2', 'pro-q3tourney4'];

const say = (m) => console.log(`maps: ${m}`);
const warn = (m) => console.error(`WARNING: maps: ${m}`);

// The text of a file, or null when there is none. It opens the file instead of
// asking first whether it is there: between the two it could change.
function readIfThere(file) {
  try {
    return fs.readFileSync(file, 'utf8');
  } catch (e) {
    if (e.code === 'ENOENT') return null;
    throw e;
  }
}

// The names in a zip's central directory. Nothing is unpacked.
function namesInZip(buf) {
  let end = -1;
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 22 - 65535); i--) {
    if (buf.readUInt32LE(i) === 0x06054b50) { end = i; break; }
  }
  if (end < 0) throw new Error('it is not a .pk3 (a .pk3 is a zip archive)');
  const count = buf.readUInt16LE(end + 10);
  let at = buf.readUInt32LE(end + 16);
  const names = [];
  for (let n = 0; n < count; n++) {
    if (at + 46 > buf.length || buf.readUInt32LE(at) !== 0x02014b50) throw new Error('the archive is damaged');
    const len = buf.readUInt16LE(at + 28);
    names.push(buf.toString('latin1', at + 46, at + 46 + len).replace(/\\/g, '/'));
    at += 46 + len + buf.readUInt16LE(at + 30) + buf.readUInt16LE(at + 32);
  }
  return names;
}

// Every map a config starts: `map x` and `devmap x`, in quotes or not, and not
// in a comment. Only the names leave this function: the same file holds the
// rcon password.
function mapsInConfig(text) {
  const found = new Set();
  for (const line of text.split(/\r?\n/)) {
    const code = line.split('//')[0];
    for (const m of code.matchAll(/(?:^|[;"])[ \t]*(?:dev)?map[ \t]+([A-Za-z0-9_.+-]+)/g)) found.add(m[1]);
  }
  return [...found];
}

function main() {
  const manifestFile = path.join(ASSETS, 'manifest.json');
  const imageManifest = path.join(ASSETS, 'manifest.image.json');
  const addedFile = path.join(ASSETS, 'manifest.added.json');

  // Back to what the image shipped.
  try {
    fs.copyFileSync(manifestFile, imageManifest, fs.constants.COPYFILE_EXCL);
  } catch (e) {
    if (e.code !== 'EEXIST') throw e;
  }
  const manifest = JSON.parse(fs.readFileSync(imageManifest, 'utf8'));
  const earlier = readIfThere(addedFile);
  if (earlier !== null) {
    for (const f of JSON.parse(earlier)) fs.rmSync(path.join(ASSETS, GAME, f), { force: true });
  }

  let files = [];
  try {
    files = fs.readdirSync(MAPS).filter((f) => /\.(pk3|zip)$/i.test(f)).sort();
  } catch (e) {
    if (e.code !== 'ENOENT') warn(`cannot read ${MAPS}: ${e.code}`);
  }

  const added = [];
  const from = new Map(manifest.map((e) => [e.name, 'the image']));
  const maps = [];
  for (const file of files) {
    try {
      if (/\.zip$/i.test(file)) throw new Error('it is a .zip: unpack it and put the .pk3 from inside here');
      if (/^pak[0-8]\.pk3$/i.test(file)) {
        throw new Error('pak0.pk3 to pak8.pk3 are the files of the game you buy; this server would hand them to every visitor, and id Software does not allow that');
      }
      const buf = fs.readFileSync(path.join(MAPS, file));
      const inside = namesInZip(buf);
      const bsp = [...new Set(inside.map((n) => (/^maps\/([^/]+)\.bsp$/i.exec(n) || [])[1]).filter(Boolean).map((n) => n.toLowerCase()))].sort();
      // The engine keeps the list as "name@checksum@size name@checksum@size".
      const odd = bsp.filter((n) => !/^[a-z0-9_.+-]+$/.test(n));
      if (odd.length) throw new Error(`the map name "${odd[0]}" has a character the game's file list cannot hold`);
      const base = path.basename(file).slice(0, -4).toLowerCase().replace(/[^a-z0-9_.+-]+/g, '-');
      const wanted = bsp.length ? bsp.map((n) => `${n}.pk3`) : [/^pak./.test(base) ? `${base}.pk3` : `pak-${base}.pk3`];

      const crc = zlib.crc32(buf) >>> 0;
      let first = null;
      for (const name of wanted) {
        const entry = `${GAME}/${name}`;
        if (from.has(entry)) {
          warn(`${file}: skipped ${name.slice(0, -4)}, ${from.get(entry)} already has it`);
          continue;
        }
        const stored = `${crc}-${name}`;
        const target = path.join(ASSETS, GAME, stored);
        fs.mkdirSync(path.dirname(target), { recursive: true });
        if (first) fs.linkSync(first, target);
        else { fs.writeFileSync(target, buf, { mode: 0o644 }); first = target; }
        manifest.push({ name: entry, compressed: buf.length, checksum: crc });
        from.set(entry, file);
        added.push(stored);
        if (bsp.length) {
          const map = name.slice(0, -4);
          const bots = inside.some((n) => n.toLowerCase() === `maps/${map}.aas`);
          maps.push(map);
          say(`added ${map} (${file})${bots ? '' : ', without bots: the file has no .aas for it'}`);
        } else {
          say(`added ${file}: no map inside, so every player loads it (models, textures or sounds)`);
        }
      }
    } catch (e) {
      warn(`${file}: skipped, ${e.message}`);
    }
  }

  fs.writeFileSync(addedFile, JSON.stringify(added), { mode: 0o644 });
  const next = `${manifestFile}.new`;
  fs.writeFileSync(next, JSON.stringify(manifest), { mode: 0o644 });
  fs.renameSync(next, manifestFile);

  const cfg = readIfThere(CFG);
  if (cfg === null) return;
  const rotation = mapsInConfig(cfg);
  const here = new Set([...SHIPPED, ...maps]);
  for (const m of rotation) {
    if (here.has(m)) continue;
    const low = m.toLowerCase();
    if (here.has(low)) warn(`server.cfg plays "${m}": write it in lower case, ${low}, or players will not get the file`);
    else warn(`server.cfg plays ${m}, and no file here has that map: put its .pk3 into the maps folder, or take ${m} out of server.cfg`);
  }
  const idle = maps.filter((m) => !rotation.includes(m));
  if (idle.length) say(`not in server.cfg yet, so nobody plays them: ${idle.join(', ')}`);
}

main();

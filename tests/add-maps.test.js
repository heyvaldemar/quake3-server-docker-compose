// The rules of include/add-maps.js, each with the case that breaks it.
// Runs with node alone: node --test tests/add-maps.test.js
// The archives are made here, so no one else's map is in this repository.
'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const zlib = require('node:zlib');

const SCRIPT = path.join(__dirname, '..', 'include', 'add-maps.js');
const IMAGE = [
  { name: 'linuxq3ademo-1.11-6.x86.gz.sh', compressed: 1, checksum: 857908472 },
  { name: 'linuxq3apoint-1.32b-3.x86.run', compressed: 1, checksum: 296843703 },
];

// A zip with stored entries, which is all a .pk3 has to be.
function zip(names) {
  const local = [];
  const central = [];
  let at = 0;
  for (const n of names) {
    const name = Buffer.from(n);
    const data = Buffer.from(`data of ${n}`);
    const crc = zlib.crc32(data) >>> 0;
    const l = Buffer.alloc(30);
    l.writeUInt32LE(0x04034b50, 0); l.writeUInt16LE(20, 4); l.writeUInt32LE(crc, 14);
    l.writeUInt32LE(data.length, 18); l.writeUInt32LE(data.length, 22); l.writeUInt16LE(name.length, 26);
    const c = Buffer.alloc(46);
    c.writeUInt32LE(0x02014b50, 0); c.writeUInt16LE(20, 4); c.writeUInt16LE(20, 6); c.writeUInt32LE(crc, 16);
    c.writeUInt32LE(data.length, 20); c.writeUInt32LE(data.length, 24); c.writeUInt16LE(name.length, 28); c.writeUInt32LE(at, 42);
    local.push(l, name, data); central.push(c, name);
    at += 30 + name.length + data.length;
  }
  const cd = Buffer.concat(central);
  const e = Buffer.alloc(22);
  e.writeUInt32LE(0x06054b50, 0); e.writeUInt16LE(names.length, 8); e.writeUInt16LE(names.length, 10);
  e.writeUInt32LE(cd.length, 12); e.writeUInt32LE(at, 16);
  return Buffer.concat([...local, cd, e]);
}

function server() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'q3maps-'));
  const assets = path.join(dir, 'assets');
  const maps = path.join(dir, 'maps');
  fs.mkdirSync(assets); fs.mkdirSync(maps);
  fs.writeFileSync(path.join(assets, 'manifest.json'), JSON.stringify(IMAGE));
  const cfg = path.join(dir, 'server.cfg');
  return {
    maps,
    config: (text) => fs.writeFileSync(cfg, text),
    put: (f, body) => fs.writeFileSync(path.join(maps, f), body),
    start: () => {
      const r = spawnSync(process.execPath, [SCRIPT], { env: { ...process.env, QUAKE3_MAPS_DIR: maps, QUAKE3_ASSETS_DIR: assets, QUAKE3_SERVER_CFG: cfg }, encoding: 'utf8' });
      assert.equal(r.status, 0, r.stderr);
      const manifest = JSON.parse(fs.readFileSync(path.join(assets, 'manifest.json'), 'utf8'));
      const served = fs.existsSync(path.join(assets, 'baseq3')) ? fs.readdirSync(path.join(assets, 'baseq3')).sort() : [];
      return { out: r.stdout, err: r.stderr, manifest, names: manifest.map((e) => e.name).slice(IMAGE.length), served };
    },
  };
}

test('with no maps the image serves id Software\'s two files and nothing else', () => {
  const r = server().start();
  assert.deepEqual(r.manifest, IMAGE);
  assert.deepEqual(r.served, []);
});

test('no /maps at all is not an error', () => {
  const s = server();
  fs.rmdirSync(s.maps);
  assert.deepEqual(s.start().manifest, IMAGE);
});

test('a map is served under the name of the .bsp inside, whatever the file is called', () => {
  const s = server();
  const body = zip(['maps/MyMap.bsp', 'maps/mymap.aas', 'textures/a.tga']);
  s.put('My Map (final) v2.pk3', body);
  const r = s.start();
  const crc = zlib.crc32(body) >>> 0;
  assert.deepEqual(r.manifest.at(-1), { name: 'baseq3/mymap.pk3', compressed: body.length, checksum: crc });
  assert.deepEqual(r.served, [`${crc}-mymap.pk3`]);
  assert.match(r.out, /added mymap \(My Map \(final\) v2\.pk3\)\n/);
});

test('the rotation this repository ships needs no file of one\'s own', () => {
  const s = server();
  s.config(fs.readFileSync(path.join(__dirname, '..', 'server.cfg'), 'utf8'));
  assert.equal(s.start().err, '');
});

test('a map in the rotation that nothing holds is named', () => {
  const s = server();
  s.config('set d1 "map q3dm1 ; set nextmap vstr d2"\nset d2 "map ra3map1 ; set nextmap vstr d1"\n// map oldmap\nvstr d1\n');
  const r = s.start();
  assert.match(r.err, /server\.cfg plays ra3map1, and no file here has that map/);
  assert.equal(r.err.trim().split('\n').length, 1);
});

test('a map in the rotation in the wrong case is named, and one not in it yet', () => {
  const s = server();
  s.config('map Mine\n');
  s.put('x.pk3', zip(['maps/Mine.bsp', 'maps/other.bsp']));
  const r = s.start();
  assert.match(r.err, /plays "Mine": write it in lower case, mine/);
  assert.match(r.out, /nobody plays them: mine, other/);
});

test('nothing else from server.cfg is printed', () => {
  const s = server();
  s.config('seta rconpassword "do-not-print-me"\nseta g_motd "bring a map here"\nmap q3dm1\n');
  const r = s.start();
  assert.equal(r.err, '', 'the words "a map here" in a greeting are not a map');
  assert.doesNotMatch(r.out, /do-not-print-me/);
});

test('a map without an .aas says that bots stay out', () => {
  const s = server();
  s.put('a.pk3', zip(['maps/a.bsp']));
  assert.match(s.start().out, /added a \(a\.pk3\), without bots/);
});

test('one file with two maps serves both', () => {
  const s = server();
  s.put('pack.pk3', zip(['maps/one.bsp', 'maps/two.bsp']));
  assert.deepEqual(s.start().names, ['baseq3/one.pk3', 'baseq3/two.pk3']);
});

test('a file with no map is loaded by everybody, so its name starts with pak', () => {
  const s = server();
  s.put('Skins!.pk3', zip(['models/players/x/head.md3']));
  s.put('pak77.pk3', zip(['sound/x.wav']));
  assert.deepEqual(s.start().names, ['baseq3/pak-skins-.pk3', 'baseq3/pak77.pk3']);
});

test('the files of the game one buys are refused', () => {
  const s = server();
  s.put('pak0.pk3', zip(['maps/q3dm0.bsp']));
  const r = s.start();
  assert.deepEqual(r.names, []);
  assert.match(r.err, /WARNING: maps: pak0\.pk3: skipped/);
});

test('a bad file is skipped with a reason and the good one is served', () => {
  const s = server();
  s.put('broken.pk3', 'this is a web page, not an archive');
  s.put('download.zip', zip(['mymap.pk3']));
  s.put('odd.pk3', zip(['maps/two words.bsp']));
  s.put('good.pk3', zip(['maps/good.bsp']));
  const r = s.start();
  assert.deepEqual(r.names, ['baseq3/good.pk3']);
  assert.match(r.err, /broken\.pk3: skipped, it is not a \.pk3/);
  assert.match(r.err, /download\.zip: skipped, it is a \.zip: unpack it/);
  assert.match(r.err, /odd\.pk3: skipped, the map name "two words"/);
});

test('two files with the same map: the first is served, the second is named', () => {
  const s = server();
  s.put('a.pk3', zip(['maps/same.bsp']));
  s.put('b.pk3', zip(['maps/same.bsp', 'textures/b.tga']));
  const r = s.start();
  assert.deepEqual(r.names, ['baseq3/same.pk3']);
  assert.match(r.err, /b\.pk3: skipped same, a\.pk3 already has it/);
});

test('a second start changes nothing, and a map taken out is gone', () => {
  const s = server();
  s.put('a.pk3', zip(['maps/a.bsp']));
  s.put('b.pk3', zip(['maps/b.bsp']));
  const one = s.start();
  const two = s.start();
  assert.deepEqual(two.manifest, one.manifest);
  assert.deepEqual(two.served, one.served);
  fs.rmSync(path.join(s.maps, 'a.pk3'));
  const three = s.start();
  assert.deepEqual(three.names, ['baseq3/b.pk3']);
  assert.equal(three.served.length, 1);
});

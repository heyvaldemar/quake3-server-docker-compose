# Whose work is in this repository and in the image

| What | Whose | Terms |
|---|---|---|
| The Dockerfile, the entrypoint, the scripts, the tests, the compose file, the documentation | Vladimir Mikhalev | [MIT](../LICENSE) |
| QuakeJS, the browser client and its server scripts (`quakejs/`) | Anthony Pesch and contributors | MIT, as its `package.json` says |
| The game engine compiled into `ioquake3.js` and `ioq3ded.js`, from ioquake3 | id Software, the ioquake3 project and contributors | [GPL-2.0-or-later](GPL-2.0.txt). Source: [inolen/ioq3](https://github.com/inolen/ioq3), [ioquake/ioq3](https://github.com/ioquake/ioq3) |
| The Quake III Arena demo 1.11 (`linuxq3ademo-1.11-6.x86.gz.sh`) | id Software | [id Software's agreement](Q3A_DEMO_EULA.txt) |
| The Quake III Arena point release 1.32b (`linuxq3apoint-1.32b-3.x86.run`) | id Software, and Even Balance for PunkBuster | [id Software's agreement](Q3A_POINT_RELEASE_EULA.txt); PunkBuster's is inside the file |

The two game files are the ones id Software published, unchanged. Their agreement lets anyone pass them on without charge and for non-commercial purposes, with the agreement attached. It does not let anyone change those files, make extra levels for the demo or build works on it (section 2, points g and k). The browser client shows it to every player and downloads nothing until the player accepts. If you want to earn money with a server, read it first.

In the image these texts are in `/licenses`. The Ubuntu packages carry theirs in `/usr/share/doc`.

This project is not affiliated with or endorsed by id Software, Bethesda or ZeniMax. Quake is a trademark of its owner.

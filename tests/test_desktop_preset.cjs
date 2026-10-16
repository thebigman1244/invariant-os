// Mock the documented Plasma API. This is NOT a running Plasma desktop test.
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const assert = require('assert/strict');
const code = fs.readFileSync(path.join(__dirname, '..', 'packaging/root/usr/share/invariant/desktop-preset.js'), 'utf8');
function widget(type) { return {type, config:{}, writeConfig(k,v){this.config[k]=v}}; }
const desktop=widget('desktop');
const kickoff=widget('org.kde.plasma.kickoff'), tasks=widget('org.kde.plasma.icontasks'), tray=widget('org.kde.plasma.systemtray');
const panel={widgets:()=>[kickoff,tasks,tray]};
const logs=[];
const sandbox={desktops:()=>[desktop],panels:()=>[panel],print:x=>logs.push(x)};
vm.runInNewContext(code,sandbox,{timeout:1000});
assert.equal(panel.location,'bottom');
assert.equal(panel.height,48);
assert.equal(kickoff.config.icon,'file:///usr/share/icons/hicolor/scalable/apps/invariant-center.svg');
assert(tasks.config.launchers.includes('applications:invariant-launcher.desktop'));
assert(desktop.config.Image.endsWith('3840x2160.png'));
assert.equal(desktop.wallpaperPlugin,'org.kde.image');
assert.deepEqual(tray.config,{});
assert(logs.includes('INVARIANT_PRESET_OK'));
const before=JSON.stringify({desktop,kickoff,tasks,tray,panel});
vm.runInNewContext(code,sandbox,{timeout:1000});
assert.equal(JSON.stringify({desktop,kickoff,tasks,tray,panel}),before);
const emptyLogs=[];
vm.runInNewContext(code,{desktops:()=>[],panels:()=>[],print:x=>emptyLogs.push(x)},{timeout:1000});
assert.deepEqual(emptyLogs,['INVARIANT_PRESET_RETRY']);
console.log('PASS: 10 Plasma-preset assertions with a mock API; no real desktop tested.');

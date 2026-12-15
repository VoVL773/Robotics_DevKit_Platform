const path = require('node:path');
const fs = require('node:fs');
const { runTests } = require('@vscode/test-electron');
const root = path.resolve(__dirname, '..');
const workspace = path.join(root, '.test-workspace');
fs.mkdirSync(workspace, { recursive: true });
runTests({
    vscodeExecutablePath: '/usr/share/code/code',
    extensionDevelopmentPath: root,
    extensionTestsPath: path.join(__dirname, 'host.cjs'),
    launchArgs: [workspace, '--user-data-dir', path.join(root, '.test-profile'), '--extensions-dir', path.join(root, '.test-profile/extensions'), '--disable-workspace-trust', '--skip-welcome', '--skip-release-notes', '--disable-gpu', '--no-sandbox']
}).catch(error => { console.error(error); process.exit(1); });

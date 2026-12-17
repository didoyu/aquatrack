// Run with node --test connection.test.cjs. No Expo runtime or live endpoints.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const ts = require('typescript');
const axios = require('axios');

function load(file, modules) {
  const exports = {};
  const source = fs.readFileSync(__dirname + '/' + file + '.ts', 'utf8');
  const { outputText } = ts.transpileModule(source, { compilerOptions: {
    target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS, esModuleInterop: true,
  } });
  new Function('require', 'exports', outputText)(id => modules[id] ?? require(id), exports);
  return exports;
}

const disk = new Map();
const storage = {
  getItemAsync: async key => disk.get(key) ?? null,
  setItemAsync: async (key, value) => disk.set(key, value),
  deleteItemAsync: async key => disk.delete(key),
};
const mocks = { 'expo-secure-store': storage };
const session = load('store/session', mocks);
function boot() {
  return load('store/connection', { ...mocks, './session': session });
}
const connection = boot();
const { connect, useConnection, normalizeAddress, DEFAULT } = connection;
const state = useConnection.getState;
const auth = session.useSessionStore.getState;
const requests = [];
let offline = false;
let wrong = false;
let pauseRefresh;
axios.defaults.adapter = async config => {
  requests.push(config);
  if (offline) throw new axios.AxiosError('offline', 'ERR_NETWORK', config);
  let data = {};
  if (config.url.endsWith('/health/')) {
    assert.equal(config.headers.Authorization, undefined);
    data = { service: wrong ? 'other' : 'aquatrack', status: 'ok' };
  } else if (config.url.endsWith('/refresh/')) {
    if (pauseRefresh) await pauseRefresh();
    data = { access: 'renewed', refresh: 'rotated' };
  } else if (config.headers.Authorization === 'Bearer old') {
    throw new axios.AxiosError('expired', 'ERR_BAD_REQUEST', config, {}, { status: 401 });
  }
  return { data, status: 200, headers: {}, config };
};
const { api, errorMessage } = load('api/client', { '@/store/session': session, '@/store/connection': connection });

test('restrict addresses to local hosts and private IPv4', () => {
  assert.equal(normalizeAddress(' HUB.local:9000/api/ '), 'http://hub.local:9000');
  for (const host of ['8.8.8.8', 'example.org', '192.168.1.999', '172.32.0.1', 'x.local@evil.local',
    '10.1.1.2:0', '10.1.1.2:65536', 'hub.local/path', '']) assert.throws(() => normalizeAddress(host));
});

test('first launch, health validation, manual fallback and persistence', async () => {
  await auth().setSession('legacy', 'legacy', {});
  offline = true;
  await connect();
  assert.equal(requests.at(-1).url, DEFAULT + '/api/health/');
  assert.equal(state().status, 'disconnected');
  assert.equal(auth().accessToken, null);
  await assert.rejects(api.get('/households/'));
  offline = false;
  wrong = true;
  await connect('10.2.3.4');
  assert.equal(state().status, 'disconnected');
  assert.equal(disk.has('aquatrack.backend'), false);
  wrong = false;
  await connect('192.168.1.8');
  assert.equal(state().status, 'connected');
  const restart = boot();
  await restart.connect();
  assert.equal(restart.useConnection.getState().address, 'http://192.168.1.8:8000');
});

test('refresh and retry stay on the selected origin', async () => {
  await auth().setSession('old', 'original', {});
  await api.get('/households/');
  const [refresh, retry] = requests.slice(-2);
  assert.equal(refresh.url, state().address + '/api/auth/refresh/');
  assert.equal(retry.baseURL, state().address + '/api');
  assert.equal(retry.headers.Authorization, 'Bearer renewed');
  assert.equal(auth().refreshToken, 'rotated');
  await assert.rejects(api.get('http://other.local/'));
});

test('outage and reconnect preserve same-origin session', async () => {
  offline = true;
  await connect(undefined, true);
  assert.equal(state().status, 'connected');
  assert.ok(state().message);
  offline = false;
  await connect(undefined, true);
  assert.equal(state().message, '');
  offline = true;
  await connect(undefined, true);
  assert.equal(state().status, 'connected');
  await connect(undefined, true);
  assert.equal(state().status, 'disconnected');
  offline = false;
  await connect(undefined, true);
  assert.equal(state().status, 'connected');
  assert.equal(auth().accessToken, 'renewed');
});

test('switch discards a delayed refresh and removes credentials', async () => {
  await auth().setSession('old', 'previous', {});
  let release, started;
  const entered = new Promise(resolve => { started = resolve; });
  pauseRefresh = () => new Promise(resolve => { release = resolve; started(); });
  const pending = api.get('/households/');
  await entered;
  await connect('aquatrack.local');
  release();
  await assert.rejects(pending);
  await api.get('/households/');
  assert.equal(requests.at(-1).baseURL, DEFAULT + '/api');
  assert.equal(requests.at(-1).headers.Authorization, undefined);
  assert.equal(auth().user, null);
  assert.equal(disk.has('aquatrack.refresh'), false);
});

test('errorMessage surfaces DRF validation messages and network failures clearly', () => {
  const mkError = (data, status = 400) => new axios.AxiosError('bad request', 'ERR_BAD_REQUEST', {}, {}, { status, data });
  assert.equal(
    errorMessage(mkError({ detail: 'Invalid credentials.' }, 401)),
    'Invalid credentials.'
  );
  assert.equal(
    errorMessage(mkError({ password: ['Ensure this field has at least 12 characters.'] })),
    'Password: Ensure this field has at least 12 characters.'
  );
  assert.equal(
    errorMessage(mkError({ non_field_errors: ['This password is too common.'] })),
    'This password is too common.'
  );
  assert.equal(
    errorMessage(mkError({ email: ['An account with this email already exists.'], detail: 'Email: An account with this email already exists.' })),
    'Email: An account with this email already exists.'
  );
  assert.equal(
    errorMessage(new axios.AxiosError('offline', 'ERR_NETWORK')),
    'Cannot reach AquaTrack. Check your Wi-Fi and API address.'
  );
  assert.equal(errorMessage(new Error('unexpected')), 'Something went wrong. Please try again.');
});

test('change-password refreshes expired tokens while login does not', async () => {
  pauseRefresh = undefined;
  await auth().setSession('old', 'original', {});
  await api.post('/auth/change-password/', { old_password: 'old-password-123', new_password: 'new-password-456' });
  const [refresh, retry] = requests.slice(-2);
  assert.equal(refresh.url, state().address + '/api/auth/refresh/');
  assert.equal(retry.url, '/auth/change-password/');
  assert.equal(retry.headers.Authorization, 'Bearer renewed');

  await auth().setSession('old', 'original', {});
  const countBefore = requests.length;
  await assert.rejects(api.post('/auth/login/', { email: 'a@b.com', password: 'wrong' }));
  assert.equal(requests.length, countBefore + 1);
});

test('appUpdater compares versions and parses trusted GitHub release APKs', () => {
  const updater = load('utils/appUpdater', {
    'react-native': { NativeEventEmitter: class {}, NativeModules: {}, Platform: { OS: 'android' } },
  });
  assert.equal(updater.compareVersions('v1.2.0', '1.1.0'), 1);
  assert.equal(updater.compareVersions('1.10.0', '1.2.0'), 1);
  assert.equal(updater.compareVersions('v1.1.0', '1.1.0'), 0);
  assert.equal(updater.compareVersions('1.0.9', '1.1.0'), -1);

  const sha = '035694be6fe4cb4acefef57c228f66cc18fe3e00bdd3f129ab7d68efc24f0211';
  const info = updater.parseLatestRelease({
    tag_name: 'v1.2.0',
    name: 'AquaTrack 1.2.0',
    body: `Fixes\nSHA-256: ${sha.toUpperCase()}`,
    html_url: 'https://github.com/didoyu/aquatrack/releases/tag/v1.2.0',
    assets: [
      {
        name: 'evil.apk',
        size: 1000,
        browser_download_url: 'https://evil.example.com/AquaTrack-1.2.0.apk',
      },
      {
        name: 'AquaTrack-1.2.0.apk',
        size: 59_500_000,
        browser_download_url: 'https://github.com/didoyu/aquatrack/releases/download/v1.2.0/AquaTrack-1.2.0.apk',
      },
    ],
  }, '1.1.0');
  assert.equal(info.isUpdateAvailable, true);
  assert.equal(info.version, '1.2.0');
  assert.equal(info.apkName, 'AquaTrack-1.2.0.apk');
  assert.equal(info.expectedSha256, sha);
  assert.equal(updater.parseLatestRelease({ tag_name: 'v1.1.0', assets: [] }, '1.1.0').isUpdateAvailable, false);
});

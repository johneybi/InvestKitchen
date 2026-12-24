// Debug Tauri/WebView2 only: hidden window and an isolated synthetic profile.
import assert from 'node:assert/strict';
import { spawn, execFileSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { once } from 'node:events';
import { mkdtemp, realpath } from 'node:fs/promises';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { setTimeout as pause } from 'node:timers/promises';

const [exe, python, playwright] = process.argv.slice(2).map(arg => resolve(arg));
const { chromium } = await import(pathToFileURL(playwright).href);
const scratch = await mkdtemp(join(await realpath(tmpdir()), 'ik-native-'));
const profile = join(scratch, 'profile');
const signedFile = join(scratch, 'signed.json');
const password = randomBytes(24).toString('base64url');
let child, browser, page, servicePort, startupError;

async function freePort() {
  const server = createServer();
  await new Promise((resolve, reject) => server.listen(0, '127.0.0.1', resolve).on('error', reject));
  const port = server.address().port;
  await new Promise(resolve => server.close(resolve));
  return port;
}

async function launch() {
  const debugPort = await freePort();
  child = spawn(exe, ['--headless-fixture', '--test-profile', profile], {
    windowsHide: true, stdio: ['ignore', 'ignore', 'pipe'], env: {
      ...process.env, WEBVIEW2_USER_DATA_FOLDER: join(scratch, 'webview'),
      WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: `--remote-debugging-port=${debugPort} --remote-debugging-address=127.0.0.1 --disable-background-networking --disable-component-update --disable-sync --host-resolver-rules="MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"`,
    },
  });
  startupError = '';
  child.stderr.setEncoding('utf8');
  child.stderr.on('data', chunk => { startupError = (startupError + chunk).slice(-2000); });
  const deadline = Date.now() + 60000;
  let lastError;
  while (Date.now() < deadline) {
    if (child.exitCode !== null) throw new Error(`Native host exited (${child.exitCode}): ${startupError}`);
    try {
      const response = await fetch(`http://127.0.0.1:${debugPort}/json/list`, { signal: AbortSignal.timeout(1000) });
      if (response.ok && (await response.json()).some(item => item.type === 'page')) {
        browser = await chromium.connectOverCDP(`http://127.0.0.1:${debugPort}`, { timeout: 10000 });
        page = browser.contexts()[0].pages()[0];
        page.setDefaultTimeout(15000);
        return;
      }
    } catch (error) { lastError = error; }
    await pause(150);
  }
  throw new Error(`Native WebView2 did not become ready: ${startupError || lastError?.message || 'no CDP page'}`);
}

async function ipc(method, path, body = null) {
  return page.evaluate(({ method, path, body }) => window.__TAURI_INTERNALS__.invoke('local_request', { method, path, body }), { method, path, body });
}

async function get(path, status = 200) {
  const result = await ipc('GET', path);
  assert.equal(result.status, status, path);
  return JSON.parse(result.body);
}

async function login(subject = 'local') {
  await page.getByRole('heading', { name: '로컬 로그인' }).waitFor();
  await page.getByLabel('사용자').fill(subject);
  await page.getByLabel('암호', { exact: true }).fill(password);
  await page.getByRole('button', { name: '로그인', exact: true }).click();
  await page.getByRole('heading', { name: '로컬 로그인' }).waitFor({ state: 'hidden' });
  await page.getByText('제품 · 로컬 저장소').waitFor();
  await page.getByRole('link', { name: '내 계좌', exact: true }).waitFor();
  servicePort = (await get('/healthz')).port;
}

async function stop() {
  if (!child) return;
  const exit = child.exitCode === null ? once(child, 'exit') : Promise.resolve();
  // If WebView2 never connected, the fixture cannot invoke its exit command.
  // Keep the startup failure visible while cleaning up this isolated process.
  if (!page) {
    if (child.exitCode === null) child.kill();
    await exit;
    child = browser = page = undefined;
    return;
  }
  try { await page.evaluate(() => window.__TAURI_INTERNALS__.invoke('fixture_exit')); } catch {}
  const exited = await Promise.race([exit.then(() => true), pause(15000).then(() => false)]);
  if (!exited) { child.kill(); await exit; throw new Error('Native host failed graceful exit'); }
  await browser?.close().catch(() => {});
  if (servicePort) {
    for (let i = 0; i < 60; i++) {
      try { await fetch(`http://127.0.0.1:${servicePort}/healthz`, { signal: AbortSignal.timeout(300) }); }
      catch { child = browser = page = undefined; servicePort = undefined; return; }
      await pause(100);
    }
    throw new Error('Native child service remained running');
  }
  child = browser = page = undefined;
}

const setup = `
import json, sys
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from protocol.v1.deployment.local_web import SCOPE, register_publisher
from protocol.v1.runtime.web_market_import import signed_file
from protocol.v1.security.local_research_sessions import LocalResearchSessions, read_grants
root, output = map(Path, sys.argv[1:]); password = sys.stdin.read()
key = Ed25519PrivateKey.generate(); publisher = 'synthetic-publisher'
register_publisher(root, {'scope_id': SCOPE, 'publisher_id': publisher, 'public_key': key.public_key().public_bytes_raw().hex(), 'kinds': ['preopen']})
source = Path('protocol/v1/fixtures/local-web-edition.example.json').read_bytes()
output.write_text(json.dumps(signed_file(source, scope_id=SCOPE, publisher_id=publisher, key=key)), encoding='utf-8')
manifest = root / 'web-profile.json'; config = json.loads(manifest.read_text(encoding='utf-8'))
config['grants'].append({'subject': 'reader', 'permissions': ['portfolio.read'], 'portfolio_account_scope': config['grants'][0]['portfolio_account_scope']})
manifest.write_text(json.dumps(config), encoding='utf-8')
LocalResearchSessions(root / 'web-sessions.sqlite', read_grants(config['grants'])).set_password('reader', password)
`;

let failure;
try {
  await launch();
  await page.getByRole('heading', { name: '처음 사용할 로컬 프로필' }).waitFor();
  await page.getByLabel('암호', { exact: true }).fill(password);
  await page.getByLabel('암호 확인').fill(password);
  await page.getByRole('button', { name: '프로필 생성' }).click();
  await page.getByRole('heading', { name: '로컬 로그인' }).waitFor();
  await get('/api/v1/manual-portfolios', 401);
  await login();
  await page.getByRole('link', { name: '내 계좌', exact: true }).click();
  const accounts = page.getByRole('region', { name: '내 계좌' });
  await accounts.getByRole('heading', { name: '첫 수동 계좌 등록' }).waitFor();
  await accounts.getByLabel('계좌 이름').fill('합성 계좌');
  await accounts.getByRole('button', { name: '보유 종목 추가' }).click();
  const stock = accounts.getByRole('group', { name: '보유 종목' });
  await stock.getByLabel('종목 코드').fill('100001');
  await stock.getByLabel('종목 이름').fill('합성 주식');
  await stock.getByLabel('관측 수량').fill('3');
  await accounts.getByLabel('정밀도').selectOption('date_only');
  await accounts.getByLabel('관측 시각').fill('2026-11-18');
  await accounts.getByRole('button', { name: '변경 미리보기' }).click();
  let review = accounts.getByRole('region', { name: '저장 검토' });
  await review.getByRole('button', { name: '승인', exact: true }).click();
  const account = '/api/v1/manual-portfolios/manual-local/first-account';
  await accounts.getByRole('heading', { name: '합성 계좌' }).waitFor();
  assert.deepEqual((await get(account)).positions.map(({ symbol, quantity }) => [symbol, quantity]), [['100001', 3]]);
  await stop();
  console.log('PASS native first-profile, login, account approval and child shutdown');

  execFileSync(python, ['-c', setup, profile, signedFile], { input: password, stdio: ['pipe', 'ignore', 'pipe'] });
  await launch();
  await login();
  assert.equal((await get(account)).positions[0].quantity, 3);
  await page.evaluate(() => { location.hash = '/today?date=2026-11-20&phase=preopen'; });
  await page.getByText('첫 시장판 가져오기', { exact: true }).click();
  await page.getByLabel('시장판 파일').setInputFiles(signedFile);
  await page.getByRole('button', { name: '파일 검토' }).click();
  review = page.getByRole('region', { name: '저장 검토' });
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await page.getByText('저장 후 재조회 완료').waitFor();
  assert.equal((await get('/api/v1/market-editions?market=KR&trade_date=2026-11-20&kind=preopen')).revision, 1);
  await page.getByRole('link', { name: '지식', exact: true }).click();
  await page.getByLabel('원문', { exact: true }).fill('합성 공시.\n계약 연장 계획을 공표했다.');
  await page.getByLabel('인용할 구간').fill('계약 연장 계획을 공표했다.');
  await page.getByLabel('발행자', { exact: true }).fill('합성 자료실');
  await page.getByRole('button', { name: '원문 저장 검토' }).click();
  await page.getByRole('region', { name: '저장 검토' }).getByRole('button', { name: '승인', exact: true }).click();
  await page.getByText('저장 후 재조회 완료').waitFor();
  const source = (await get('/api/v1/knowledge-sources')).items[0];
  assert.equal(source.excerpts[0].text, '계약 연장 계획을 공표했다.');
  await page.getByRole('link', { name: '리서치', exact: true }).click();
  await page.getByRole('button', { name: '새 가설' }).click();
  await page.getByLabel('대상 식별자').fill('KRX:100001');
  await page.getByLabel('기간', { exact: true }).fill('한 달');
  await page.getByLabel('주장', { exact: true }).fill('첫 판의 가설');
  await page.getByLabel('확인 조건', { exact: true }).fill('공급계약 기간 확인');
  await page.getByLabel('원문 구간', { exact: true }).selectOption(source.excerpts[0].source_version);
  await page.getByRole('button', { name: '가설 저장 검토' }).click();
  review = page.getByRole('region', { name: '저장 검토' });
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await page.getByRole('heading', { name: '1판 · 한 달' }).waitFor();
  await page.getByRole('button', { name: '새 판 작성' }).click();
  await page.getByLabel('주장', { exact: true }).fill('두 번째 판의 가설');
  await page.getByLabel('확인 조건', { exact: true }).fill('후속 공시로 이행 확인');
  await page.getByRole('button', { name: '가설 저장 검토' }).click();
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await page.getByText(/판본 차이 · 주장 변경 · 확인 조건 변경 · 같은 원문 구간/).waitFor();
  assert.equal((await get('/api/v1/research-theses')).items[0].version, 2);
  await stop();
  await launch();
  await login();
  await page.getByRole('link', { name: '리서치', exact: true }).click();
  await page.getByRole('button', { name: 'KRX:100001 · 한 달 · 2판' }).click();
  await page.getByText('첫 판의 가설', { exact: true }).waitFor();
  await page.getByText('두 번째 판의 가설', { exact: true }).waitFor();
  console.log('PASS native source and two thesis versions after restart');
  await page.getByRole('link', { name: '설정', exact: true }).click();
  await page.getByRole('button', { name: '로그아웃', exact: true }).click();
  await login('reader');
  assert.equal((await get(account)).positions[0].quantity, 3);
  assert.equal((await ipc('POST', '/api/v1/watchlist/previews', {
    target: '', values: { action: 'add', base_version: 0, item: { market: 'KR', symbol: 'KRX:100001', name: 'synthetic', theme: 'synthetic' } },
  })).status, 403);
  await assert.rejects(ipc('POST', '/api/v1/order', {}));
  console.log('PASS native restart, signed edition, source, read-only scope and route denial');
} catch (error) {
  failure = error;
  throw error;
} finally {
  try { await stop(); }
  catch (cleanupError) {
    if (failure) throw new AggregateError([failure, cleanupError], 'Native fixture and cleanup failed');
    throw cleanupError;
  }
}

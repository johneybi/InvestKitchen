// Windows native local-web integration: disposable data and a remote-disabled Edge.
// node web_stage1_headless.mjs <python.exe> <web dist> <playwright-core index.mjs>
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { mkdtemp, realpath, rm } from 'node:fs/promises';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { setTimeout as pause } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';

const [pythonArg, distArg, playwrightArg] = process.argv.slice(2);
if (!pythonArg || !distArg || !playwrightArg) {
  throw new Error('Usage: node web_stage1_headless.mjs <python.exe> <web dist> <playwright-core index.mjs>');
}
const python = resolve(pythonArg);
const webDist = resolve(distArg);
const { chromium } = await import(pathToFileURL(resolve(playwrightArg)).href);
const temp = await realpath(tmpdir());
const scratch = await mkdtemp(join(temp, 'investkitchen-stage1-'));
const password = randomBytes(24).toString('base64url');
const editionId = '10000000-0000-4000-8000-000000000001';
const profile = join(scratch, 'profile');
const file = join(scratch, 'signed-synthetic.json');
let server;
let browser;
let denyProxy;

function run(args, input = '') {
  const child = spawn(python, args, { windowsHide: true, stdio: ['pipe', 'ignore', 'pipe'] });
  let output = '';
  child.stderr.setEncoding('utf8');
  child.stderr.on('data', chunk => { output += chunk; });
  child.stdin.end(input);
  const finished = new Promise((resolve, reject) => {
    child.on('error', reject);
    child.on('close', status => resolve({ status, output }));
  });
  return { child, finished };
}

const setup = `
import json, sys
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from protocol.v1.deployment.local_web import SCOPE, init_profile, register_publisher
from protocol.v1.runtime.web_market_import import signed_file
from protocol.v1.security.local_research_sessions import LocalResearchSessions, read_grants

root, output = map(Path, sys.argv[1:])
password = sys.stdin.read()
init_profile(root, password)
key = Ed25519PrivateKey.generate()
publisher = "synthetic-publisher"
register_publisher(root, {"scope_id": SCOPE, "publisher_id": publisher,
    "public_key": key.public_key().public_bytes_raw().hex(), "kinds": ["preopen"]})
source = Path("protocol/v1/fixtures/local-web-edition.example.json").read_bytes()
envelope = signed_file(source, scope_id=SCOPE, publisher_id=publisher, key=key)
output.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
manifest = root / "web-profile.json"
config = json.loads(manifest.read_text(encoding="utf-8"))
config["grants"].append({"subject": "reader", "permissions": ["portfolio.read"],
    "portfolio_account_scope": config["grants"][0]["portfolio_account_scope"]})
manifest.write_text(json.dumps(config), encoding="utf-8")
LocalResearchSessions(root / "web-sessions.sqlite", read_grants(config["grants"])).set_password("reader", password)
`;

async function visible(locator) {
  await locator.first().waitFor({ state: 'visible', timeout: 10_000 });
}

async function start(port) {
  server = run(['-m', 'protocol.v1.deployment.local_web', 'serve', '--profile', profile,
    '--web-dist', webDist, '--port', String(port)]);
  let running = true;
  void server.finished.then(() => { running = false; });
  const origin = `http://127.0.0.1:${port}`;
  for (let attempt = 0; attempt < 100 && running; attempt += 1) {
    try {
      const response = await fetch(origin + '/healthz', { signal: AbortSignal.timeout(500) });
      if (response.ok && (await response.json()).profile === 'local-web') return origin;
    } catch {}
    await pause(100);
  }
  if (!running) throw new Error((await server.finished).output);
  throw new Error('Timed out waiting for the native local-web service');
}

async function stopServer() {
  if (!server) return;
  server.child.kill();
  await server.finished;
  server = undefined;
}

try {
  const prepared = await run(['-c', setup, profile, file], password).finished;
  assert.equal(prepared.status, 0, prepared.output);
  const listener = createServer();
  await new Promise((resolve, reject) => listener.listen(0, '127.0.0.1', resolve).on('error', reject));
  const port = listener.address().port;
  await new Promise((resolve, reject) => listener.close(error => error ? reject(error) : resolve()));
  const origin = await start(port);
  // All non-loopback browser traffic goes to a local socket that closes immediately.
  denyProxy = createServer(socket => socket.destroy());
  await new Promise((resolve, reject) => denyProxy.listen(0, '127.0.0.1', resolve).on('error', reject));
  const proxyPort = denyProxy.address().port;
  browser = await chromium.launch({ channel: 'msedge', headless: true, args: [
    '--disable-background-networking', '--disable-component-update', '--disable-sync',
    `--proxy-server=http://127.0.0.1:${proxyPort}`, '--proxy-bypass-list=127.0.0.1',
    '--force-webrtc-ip-handling-policy=disable_non_proxied_udp',
    '--no-first-run', '--no-default-browser-check', '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
  ] });
  const context = await browser.newContext({ serviceWorkers: 'block' });
  const blocked = [];
  await context.route('**/*', async route => {
    const url = new URL(route.request().url());
    if (url.origin !== origin) {
      blocked.push(url.origin);
      await route.abort('blockedbyclient');
    } else await route.continue();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(10_000);
  const pageErrors = [];
  const sockets = [];
  page.on('pageerror', error => pageErrors.push(error.message));
  page.on('websocket', socket => sockets.push(socket.url()));
  const api = async path => {
    const response = await context.request.get(origin + path);
    assert.equal(response.status(), 200, `${path}: ${response.status()}`);
    return response.json();
  };
  await page.goto(origin + '/app/#/today?date=2026-11-20&phase=preopen');
  await visible(page.getByRole('heading', { name: '로컬 로그인' }));
  await page.getByLabel('사용자').fill('local');
  await page.getByLabel('암호').fill(password);
  await page.getByRole('button', { name: '로그인', exact: true }).click();
  await visible(page.getByText('선택한 거래일과 시점에 발행된 판이 없습니다.'));
  const editions = '/api/v1/market-editions?market=KR&trade_date=2026-11-20&kind=preopen';
  assert.equal((await api(editions)).status, 'not_published');

  await page.getByText('첫 시장판 가져오기', { exact: true }).click();
  await page.getByLabel('시장판 파일').setInputFiles(file);
  await page.getByRole('button', { name: '파일 검토' }).click();
  let review = page.getByRole('region', { name: '저장 검토' });
  await visible(review.getByText('synthetic-publisher'));
  await visible(review.getByText('장전 시장판', { exact: true }));
  assert.equal((await api(editions)).status, 'not_published');
  await review.getByRole('button', { name: '취소', exact: true }).click();
  await visible(page.getByText('검토를 취소했습니다.'));
  assert.equal((await api(editions)).status, 'not_published');
  await page.getByLabel('시장판 파일').setInputFiles(file);
  await page.getByRole('button', { name: '파일 검토' }).click();
  await visible(review);
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await visible(page.getByText('저장 후 재조회 완료'));
  assert.equal((await api(editions)).edition_id, editionId);
  await page.getByRole('link', { name: '가져온 원판 열기' }).click();
  await visible(page.getByRole('heading', { name: '장전 시장판' }));
  await page.getByRole('button', { name: '발행 원문 읽기' }).click();
  await visible(page.getByText(/합성종목 A의 계약 기간이 연장됐다/));
  assert.equal((await api('/api/v1/market-editions/' + editionId)).sources[0].excerpt, '계약 기간을 연장했다.');
  await page.reload();
  await visible(page.getByRole('heading', { name: '장전 시장판' }));
  await page.getByText('첫 시장판 가져오기', { exact: true }).click();
  await page.getByLabel('시장판 파일').setInputFiles(file);
  await page.getByRole('button', { name: '파일 검토' }).click();
  await visible(review.getByText('이미 보관된 같은 판입니다.'));
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await visible(page.getByText('저장 후 재조회 완료'));
  assert.equal((await api(editions)).revision, 1);
  console.log('PASS signed market import: preview, cancel, approve, pinned reread, reload and duplicate');

  await page.goto(origin + '/app/#/interest');
  const interest = page.getByRole('region', { name: '관심 종목·테마' });
  await visible(interest.getByText('등록된 관심 종목이 없습니다.', { exact: false }));
  await interest.getByLabel('시장', { exact: true }).fill('KR');
  await interest.getByLabel('종목 식별자').fill('KRX:000001');
  await interest.getByLabel('종목 이름').fill('합성종목 A');
  await interest.getByLabel('테마', { exact: true }).fill('합성 테마');
  await interest.getByRole('button', { name: '추가 검토' }).click();
  review = interest.getByRole('region', { name: '저장 검토' });
  await visible(review.getByText('변경 전:', { exact: false }));
  assert.equal((await api('/api/v1/watchlist')).items.length, 0);
  await review.getByRole('button', { name: '취소', exact: true }).click();
  assert.equal((await api('/api/v1/watchlist')).items.length, 0);
  await interest.getByRole('button', { name: '추가 검토' }).click();
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await visible(interest.getByRole('heading', { name: '합성 테마' }));
  await page.reload();
  await visible(interest.getByRole('heading', { name: '합성 테마' }));
  assert.equal((await api('/api/v1/watchlist')).items.length, 1);
  console.log('PASS interest: preview and cancel, approval, persistence after reload');

  await page.getByRole('searchbox', { name: '통합 검색' }).fill('합성종목 A');
  const search = page.getByRole('region', { name: '종목·테마 검색' });
  await visible(search.getByText('합성종목 A', { exact: true }));
  await search.getByLabel('유형').selectOption('stock');
  await visible(search.getByText('합성종목 A', { exact: true }));
  await search.getByLabel('시장').fill('US');
  await visible(search.getByText('검색 결과가 없습니다.'));
  await search.getByLabel('시장').fill('KR');
  await visible(search.getByText('합성종목 A', { exact: true }));
  await search.getByRole('link', { name: '합성종목 A', exact: true }).click();
  await visible(page.getByRole('heading', { name: '합성종목 A 근거' }));
  assert.equal(await page.getByRole('searchbox', { name: '통합 검색' }).inputValue(), '합성종목 A');
  await page.goto(origin + '/app/#/interest');
  await interest.getByRole('button', { name: '관심 해제' }).click();
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await visible(interest.getByText('등록된 관심 종목이 없습니다.', { exact: false }));
  assert.equal((await api('/api/v1/watchlist')).items.length, 0);
  await interest.getByRole('checkbox', { name: '테마만 추가' }).check();
  await interest.getByLabel('테마', { exact: true }).fill('단독 관찰 테마');
  await interest.getByRole('button', { name: '추가 검토' }).click();
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await visible(interest.getByRole('heading', { name: '단독 관찰 테마', exact: true }));
  await page.getByRole('link', { name: '설정', exact: true }).click();
  await page.getByRole('button', { name: '로그아웃', exact: true }).click();
  await page.getByLabel('사용자').fill('local');
  await page.getByLabel('암호').fill(password);
  await page.getByRole('button', { name: '로그인', exact: true }).click();
  await page.getByRole('link', { name: '관심 목록', exact: true }).click();
  await visible(interest.getByRole('heading', { name: '단독 관찰 테마', exact: true }));
  const onlyTheme = (await api('/api/v1/watchlist')).items[0];
  assert.equal(onlyTheme.symbol, '');
  assert.equal(onlyTheme.theme, '단독 관찰 테마');
  console.log('PASS search: stock and market filters, saved-edition link, interest removal');

  await page.goto(origin + '/app/#/accounts');
  const accounts = page.getByRole('region', { name: '내 계좌' });
  await visible(accounts.getByRole('heading', { name: '첫 수동 계좌 등록' }));
  await accounts.getByLabel('계좌 이름').fill('합성 계좌');
  await accounts.getByRole('button', { name: '보유 종목 추가' }).click();
  await accounts.getByRole('button', { name: '보유 종목 추가' }).click();
  const positions = accounts.getByRole('group', { name: '보유 종목' });
  await positions.nth(0).getByLabel('종목 코드').fill('100001');
  await positions.nth(0).getByLabel('종목 이름').fill('합성 주식');
  await positions.nth(0).getByLabel('관측 수량').fill('3');
  await positions.nth(1).getByLabel('종목 코드').fill('100002');
  await positions.nth(1).getByLabel('종목 이름').fill('보류 주식');
  await positions.nth(1).getByLabel('관측 수량').fill('7');
  await positions.nth(1).getByLabel('적용 선택', { exact: false }).uncheck();
  await accounts.getByRole('button', { name: '현금 추가' }).click();
  await accounts.getByRole('group', { name: '현금' }).getByLabel('관측 금액').fill('105');
  await accounts.getByLabel('정밀도').selectOption('date_only');
  await accounts.getByLabel('관측 시각').fill('2026-11-18');
  await accounts.getByRole('button', { name: '변경 미리보기' }).click();
  review = accounts.getByRole('region', { name: '저장 검토' });
  await visible(review.getByText(/보류 · 보류 주식/));
  const accountPath = '/api/v1/manual-portfolios/manual-local/first-account';
  assert.equal((await context.request.get(origin + accountPath)).status(), 404);

  // The server commits the real approval, but the browser loses its response.
  // Reload must recover the saved result rather than issue a second approval.
  let approvalStatus;
  await page.route('**/api/v1/reviews/*/decisions', async route => {
    const response = await route.fetch();
    approvalStatus = response.status();
    await route.abort('failed');
  }, { times: 1 });
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await visible(accounts.getByRole('button', { name: '저장 결과 확인' }));
  assert.equal(approvalStatus, 200);
  await page.reload();
  await visible(accounts.getByRole('button', { name: '저장 결과 확인' }));

  async function switchUser(subject) {
    await page.getByRole('link', { name: '설정', exact: true }).click();
    await page.getByRole('button', { name: '로그아웃', exact: true }).click();
    await page.getByLabel('사용자').fill(subject);
    await page.getByLabel('암호').fill(password);
    await page.getByRole('button', { name: '로그인', exact: true }).click();
    await visible(page.getByText(/연결됨/));
  }

  await switchUser('reader');
  await page.getByRole('link', { name: '내 계좌', exact: true }).click();
  await visible(accounts.getByRole('heading', { name: '합성 계좌' }));
  assert.equal(await accounts.getByRole('button', { name: '저장 결과 확인' }).count(), 0);
  await switchUser('local');
  await page.getByRole('link', { name: '내 계좌', exact: true }).click();
  await accounts.getByRole('button', { name: '저장 결과 확인' }).click();
  await visible(accounts.getByText('승인한 저장판 ID를 재조회에서 확인했습니다.'));
  let state = await api(accountPath);
  assert.deepEqual(state.positions.map(({ symbol, quantity }) => [symbol, quantity]), [['100001', 3]]);
  assert.deepEqual(state.cash.map(({ amount }) => amount), [105]);

  const table = accounts.getByRole('table', { name: '등록된 보유와 현금' });
  const stock = table.getByRole('row').filter({ hasText: '합성 주식' });
  const cash = table.getByRole('row').filter({ has: page.getByRole('textbox', { name: /^KRW / }) });
  await stock.getByRole('textbox').fill('13');
  await stock.getByRole('checkbox').check();
  await cash.getByRole('textbox').fill('111');
  await accounts.getByLabel('정밀도').selectOption('date_only');
  await accounts.getByLabel('관측 시각').fill('2026-11-19');
  await accounts.getByRole('button', { name: '변경 미리보기' }).click();
  await visible(review.getByText(/보류 · KRW/));
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await visible(accounts.getByText('승인한 저장판 ID를 재조회에서 확인했습니다.'));
  state = await api(accountPath);
  assert.deepEqual(state.positions.map(({ symbol, quantity }) => [symbol, quantity]), [['100001', 13]]);
  assert.deepEqual(state.cash.map(({ amount }) => amount), [105]);
  await page.reload();
  await visible(accounts.getByRole('heading', { name: '합성 계좌' }));
  assert.equal((await api(accountPath)).checkpoint_id, state.checkpoint_id);
  const releaseRead = Promise.withResolvers();
  await page.route(origin + accountPath, async route => {
    await releaseRead.promise;
    await route.continue();
  }, { times: 1 });
  await accounts.getByRole('button', { name: '다시 조회', exact: true }).click();
  try { await visible(accounts.getByText('계좌 정보를 확인 중…')); }
  finally { releaseRead.resolve(); }
  await visible(accounts.getByText('계좌 저장판을 조회했습니다.'));
  console.log('PASS first account: selective rows, lost approval response recovery, update and reload');

  await accounts.getByRole('link', { name: '계좌 맥락 보기' }).click();
  await visible(page.getByText('합성 계좌', { exact: true }));
  await page.getByLabel('질문 초안').fill('합성 계좌 확인');
  await page.getByRole('link', { name: '문맥 해제' }).click();
  await visible(page.getByRole('heading', { name: '새 대화' }));
  assert.equal(await page.getByLabel('질문 초안').inputValue(), '');

  await page.getByRole('link', { name: '지식', exact: true }).click();
  const original = '합성 공시.\n계약 연장 계획을 공표했다.\n후속 공시를 기다린다.';
  const excerpt = '계약 연장 계획을 공표했다.';
  await page.getByLabel('원문', { exact: true }).fill(original);
  await page.getByLabel('인용할 구간').fill(excerpt);
  await page.getByLabel('발행자', { exact: true }).fill('합성 자료실');
  await page.getByRole('button', { name: '원문 저장 검토' }).click();
  review = page.getByRole('region', { name: '저장 검토' });
  await visible(review.getByText(/lines 2-2, chars/));
  assert.equal((await api('/api/v1/knowledge-sources')).items.length, 0);
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await visible(page.getByText('저장 후 재조회 완료'));
  const source = (await api('/api/v1/knowledge-sources')).items[0];
  assert.equal(source.excerpts[0].text, excerpt);
  assert.equal((await api('/api/v1/knowledge-sources/' + encodeURIComponent(source.source_id))).text, original);
  await page.getByRole('link', { name: '이 원문 구간으로 대화' }).click();
  await visible(page.getByText(source.excerpts[0].source_locator, { exact: true }));
  await page.getByLabel('질문 초안').fill('원문 문맥');
  await page.getByRole('link', { name: '문맥 해제' }).click();
  assert.equal(await page.getByLabel('질문 초안').inputValue(), '');

  await page.getByRole('link', { name: '리서치', exact: true }).click();
  await page.getByRole('button', { name: '새 가설' }).click();
  await page.getByLabel('대상 식별자').fill('KRX:100001');
  await page.getByLabel('기간', { exact: true }).fill('한 달');
  await page.getByLabel('주장', { exact: true }).fill('첫 판의 가설');
  await page.getByLabel('확인 조건', { exact: true }).fill('공급계약 기간 확인');
  await page.getByLabel('원문 구간', { exact: true }).selectOption(source.excerpts[0].source_version);
  await page.getByRole('button', { name: '가설 저장 검토' }).click();
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await visible(page.getByRole('heading', { name: '1판 · 한 달' }));
  await page.getByRole('button', { name: '새 판 작성' }).click();
  await page.getByLabel('주장', { exact: true }).fill('두 번째 판의 가설');
  await page.getByLabel('확인 조건', { exact: true }).fill('후속 공시로 이행 확인');
  await page.getByRole('button', { name: '가설 저장 검토' }).click();
  await review.getByRole('button', { name: '승인', exact: true }).click();
  await visible(page.getByText(/판본 차이 · 주장 변경 · 확인 조건 변경 · 같은 원문 구간/));
  const thesis = (await api('/api/v1/research-theses')).items[0];
  assert.equal(thesis.version, 2);

  await stopServer();
  await start(port);
  await page.reload();
  await page.getByRole('button', { name: 'KRX:100001 · 한 달 · 2판' }).click();
  await visible(page.getByText('첫 판의 가설', { exact: true }));
  await visible(page.getByText('두 번째 판의 가설', { exact: true }));
  const versions = page.getByRole('region', { name: '가설 판본 비교' });
  assert.equal(await versions.getByText(source.excerpts[0].source_locator, { exact: true }).count(), 2);
  await versions.getByRole('link', { name: '이 가설 판본으로 대화' }).first().click();
  await visible(page.getByText('KRX:100001 · 한 달 · 1판', { exact: true }));
  await page.getByLabel('질문 초안').fill('가설 문맥');
  await page.getByRole('link', { name: '문맥 해제' }).click();
  await page.waitForFunction(() => !document.querySelector('.composer textarea')?.value);
  await page.getByText('KRX:100001 · 한 달 · 1판', { exact: true }).waitFor({ state: 'hidden' });
  assert.equal(await page.getByLabel('질문 초안').inputValue(), '');
  assert.equal(await page.getByText('KRX:100001 · 한 달 · 1판', { exact: true }).count(), 0);
  console.log('PASS source and two thesis versions: exact excerpt and coordinates, model-free save, restart and context clearance');

  await switchUser('reader');
  await page.getByRole('link', { name: '내 계좌', exact: true }).click();
  await visible(accounts.getByRole('heading', { name: '합성 계좌' }));
  await visible(accounts.getByText('읽기 전용 계좌입니다.'));
  assert.equal(await accounts.getByRole('button', { name: '변경 미리보기' }).count(), 0);
  console.log('PASS account read scope: delayed reconnection and read-only session');

  assert.deepEqual(blocked, []);
  assert.deepEqual(sockets, []);
  assert.deepEqual(pageErrors, []);
} finally {
  await browser?.close();
  if (denyProxy) await new Promise((resolve, reject) => denyProxy.close(error => error ? reject(error) : resolve()));
  await stopServer();
  if (dirname(await realpath(scratch)) === temp) await rm(scratch, { recursive: true, force: true });
}

// Windows CLI integration against a real Uvicorn process and an isolated browser.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { mkdtemp, realpath, rename, rm } from 'node:fs/promises';
import { createServer } from 'node:net';
import { tmpdir } from 'node:os';
import { dirname, join, resolve } from 'node:path';
import { setTimeout as pause } from 'node:timers/promises';
import { pathToFileURL } from 'node:url';

const [pythonArg, distArg, playwrightArg] = process.argv.slice(2);
if (!pythonArg || !distArg || !playwrightArg) {
  throw new Error('Usage: node local_web_headless.mjs <python.exe> <web dist> <playwright-core index.mjs>');
}
const python = resolve(pythonArg);
const webDist = resolve(distArg);
const { chromium } = await import(pathToFileURL(resolve(playwrightArg)).href);
const password = randomBytes(24).toString('base64url');
const temp = await realpath(tmpdir());
const scratch = await mkdtemp(join(temp, 'investkitchen-headless-'));
const prefix = '10000000-0000-4000-8000-00000000000';
const date = '2026-11-20';
const revisedId = prefix + '2';
const intradayId = prefix + '3';
const lateCorrectionId = prefix + '5';
const parkedId = prefix + '9';
const errors = [];
let server;
let browser;
let denyProxy;

function run(args, input = '') {
  const child = spawn(python, args, { windowsHide: true, stdio: ['pipe', 'ignore', 'pipe'] });
  let output = '';
  child.stderr.setEncoding('utf8');
  child.stderr.on('data', (chunk) => { output += chunk; });
  child.stdin.end(input);
  const finished = new Promise((resolve, reject) => {
    child.on('error', reject);
    child.on('close', (status) => resolve({ status, output }));
  });
  return { child, finished };
}

async function bind() {
  const current = createServer();
  await new Promise((resolve, reject) => current.listen(0, '127.0.0.1', resolve).on('error', reject));
  return current;
}

async function closeListener(listener) {
  await new Promise((resolve, reject) => listener.close((error) => error ? reject(error) : resolve()));
}

async function stopServer() {
  if (server) {
    server.child.kill();
    await server.finished;
    server = undefined;
  }
}

const fixtureSetup = `
import json, sys
from pathlib import Path
from protocol.v1.deployment.local_web import default_grants, init_profile, profile_path
from protocol.v1.security.local_research_sessions import LocalResearchSessions, read_grants

root = profile_path(sys.argv[1])
password = sys.stdin.read()
init_profile(root, password, sample=True)
init_profile(root.parent / "empty", password)
manifest = root / "web-profile.json"
config = json.loads(manifest.read_text())
config["grants"] += [
    {"subject": "no-market", "permissions": ["knowledge.read"]},
    {**default_grants()[0], "subject": "other", "market_edition_scope_id": "elsewhere"},
]
manifest.write_text(json.dumps(config))
sessions = LocalResearchSessions(root / "web-sessions.sqlite", read_grants(config["grants"]))
for subject in ("no-market", "other"):
    sessions.set_password(subject, password)
assert not {"mcp", "jwt", "fcntl"} & sys.modules.keys()
`;

// Hold the result of a real authenticated detail read until after navigation or logout.
async function holdBaseline(page, origin) {
  const received = Promise.withResolvers();
  const release = Promise.withResolvers();
  const finished = Promise.withResolvers();
  let intercepted = false;
  await page.route(origin + '/api/v1/market-editions/' + revisedId, async (route) => {
    intercepted = true;
    try {
      const response = await route.fetch({ timeout: 10_000 });
      received.resolve(response.status());
      await release.promise;
      // Navigation can abort the browser request while the upstream response is held.
      await route.fulfill({ response }).catch(() => {});
    } catch (error) {
      received.reject(error);
    } finally {
      finished.resolve();
    }
  }, { times: 1 });
  return {
    async status() {
      const timeout = new AbortController();
      try {
        return await Promise.race([
          received.promise,
          pause(10_000, undefined, { signal: timeout.signal }).then(() => {
            throw new Error('No pinned baseline response reached the test');
          }),
        ]);
      } finally {
        timeout.abort();
      }
    },
    async release() {
      release.resolve();
      if (intercepted) await finished.promise;
    },
  };
}

// Park the baseline row in the synthetic database without changing the intraday pin.
const moveFixtureBaseline = `
from contextlib import closing
import sqlite3, sys
database, old_id, new_id = sys.argv[1:]
with closing(sqlite3.connect(database)) as db, db:
    db.execute("PRAGMA foreign_keys=OFF")
    changed = db.execute("UPDATE editions SET edition_id=? WHERE edition_id=?", (new_id, old_id))
    assert changed.rowcount == 1
`;

async function visible(locator) {
  await locator.first().waitFor({ state: 'visible' });
}

async function login(page, subject) {
  await visible(page.getByRole('heading', { name: '로컬 로그인' }));
  await page.getByLabel('사용자').fill(subject);
  await page.getByLabel('암호').fill(password);
  await page.getByRole('button', { name: '로그인', exact: true }).click();
}

async function day(page, value) {
  await page.getByLabel('거래일').fill(value);
}

try {
  const profile = join(scratch, 'sample');
  const prepared = await run(['-c', fixtureSetup, profile], password).finished;
  assert.equal(prepared.status, 0, prepared.output);

  const listener = await bind();
  const port = listener.address().port;
  const origin = 'http://127.0.0.1:' + port;
  const entry = origin + '/app/';
  const serve = (directory, at = port) => run(['-m', 'protocol.v1.deployment.local_web', 'serve',
    '--profile', directory, '--web-dist', webDist, '--port', String(at)]);
  try {
    const collision = await serve(profile).finished;
    assert.notEqual(collision.status, 0);
    assert.equal(listener.listening, true);
  } finally {
    await closeListener(listener);
  }
  async function start(directory) {
    server = serve(directory);
    let running = true;
    void server.finished.then(() => { running = false; });
    for (let attempt = 0; attempt < 70 && running; attempt += 1) {
      try {
        const response = await fetch(origin + '/healthz', { signal: AbortSignal.timeout(500) });
        if (response.ok && (await response.json()).profile === 'local-web') return;
      } catch {}
      await pause(100);
    }
    if (!running) throw new Error((await server.finished).output);
    throw new Error('Timed out waiting for local web health');
  }

  await start(join(scratch, 'empty'));
  denyProxy = createServer(socket => socket.destroy());
  await new Promise((resolve, reject) => denyProxy.listen(0, '127.0.0.1', resolve).on('error', reject));
  browser = await chromium.launch({ channel: 'msedge', headless: true, args: [
    '--disable-background-networking', '--disable-component-update', '--disable-sync',
    `--proxy-server=http://127.0.0.1:${denyProxy.address().port}`, '--proxy-bypass-list=127.0.0.1',
    '--force-webrtc-ip-handling-policy=disable_non_proxied_udp',
    '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1',
  ] });
  const empty = await browser.newContext();
  const emptyPage = await empty.newPage();
  await emptyPage.goto(entry);
  await login(emptyPage, 'local');
  await day(emptyPage, date);
  await visible(emptyPage.getByText('선택한 거래일과 시점에 발행된 판이 없습니다.'));
  await empty.close();
  await stopServer();
  console.log('PASS Windows loopback bind, occupied port and empty profile');

  await start(profile);
  const rivalPort = await bind();
  try {
    const rival = await serve(profile, rivalPort.address().port).finished;
    assert.notEqual(rival.status, 0);
    assert.match(rival.output, /profile is already running/);
  } finally {
    await closeListener(rivalPort);
  }
  const context = await browser.newContext();
  const page = await context.newPage();
  page.on('pageerror', (error) => { errors.push(error.message); });
  const productApi = (path) => context.request.get(origin + path);
  const intradayRoute = '#/today?date=' + date + '&phase=intraday&edition=' + intradayId;
  const comparison = page.getByRole('region', { name: '장전 대비 변화' });
  const pinned = '#/today?date=' + date + '&phase=preopen&edition=' + revisedId + '&candidate=KRX%3A000002';
  await page.goto(entry + pinned);
  await login(page, 'wrong-user');
  await visible(page.getByText('사용자와 암호를 확인하세요.'));
  await login(page, 'local');
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
  await visible(page.getByText('제품 · 합성 시험 자료'));
  assert.equal((await productApi('/api/v1/market-editions/' + revisedId)).status(), 200);
  await page.getByRole('link', { name: '장전', exact: true }).click();
  await visible(page.getByRole('heading', { name: '장전 시장판 · 후속 정정' }));
  await visible(page.getByText('자료 일부 미도착', { exact: false }));
  const search = page.getByRole('searchbox', { name: '통합 검색' });
  await search.fill('합성종목 B');
  await page.getByLabel('검색 결과').getByRole('link', { name: '합성종목 B' }).click();
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
  await page.getByRole('button', { name: '공급계약 정정', exact: true }).click();
  assert.equal(await page.evaluate(() => document.activeElement.id), 'source-s1');
  const source = page.getByRole('article', { name: '공급계약 정정' });
  assert.equal(await source.getByRole('link', { name: '원문 열기' }).getAttribute('href'),
    'https://example.org/disclosures/fixture-1');
  await page.getByRole('link', { name: '이 종목 AI 상담' }).click();
  await visible(page.getByRole('heading', { name: '종목 상담' }));
  await visible(page.getByText(lateCorrectionId, { exact: true }));
  await visible(page.getByText('합성종목 B · KRX:000002'));
  assert.equal(await page.getByRole('navigation', { name: '시장 시점' }).count(), 0);
  await page.reload();
  await visible(page.getByText('합성종목 B · KRX:000002'));
  await page.goBack();
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
  assert.equal(await page.getByRole('link', { name: /합성종목 B KRX/ }).getAttribute('aria-current'), 'true');
  await page.getByRole('link', { name: '이 판으로 장세 질문' }).click();
  await visible(page.getByRole('heading', { name: '장세 질문' }));
  await visible(page.getByText(lateCorrectionId, { exact: true }));
  await page.getByRole('link', { name: '문맥 해제' }).click();
  await visible(page.getByRole('heading', { name: '새 대화' }));
  assert.equal(await page.getByText(lateCorrectionId, { exact: true }).count(), 0);
  console.log('PASS product stored edition, source, candidate, chat context, reload and Back');

  // Observe the browser call boundary during the stored-edition round trip.
  const q31Requests = [];
  const q31Sockets = [];
  const recordRequest = (request) => {
    const url = new URL(request.url());
    if (url.origin !== origin || request.method() !== 'GET' || !/^\/app\/(?:assets\/.*)?$/.test(url.pathname)) {
      q31Requests.push({ origin: url.origin, path: url.pathname, method: request.method() });
    }
  };
  const recordSocket = (socket) => q31Sockets.push(socket.url());
  page.on('request', recordRequest);
  page.on('websocket', recordSocket);
  try {
    const overview = page.getByRole('heading', { name: '시황과 전망' });
    const marketSummary = page.locator('.edition-header .summary');
    const themes = page.getByRole('list', { name: '이 판의 테마' });
    const materials = page.getByRole('button', { name: /관련 재료/ });
    const candidateLinks = page.locator('a.candidate');
    await page.goto(entry + '#/today?date=2026-11-19&phase=preopen');
    await visible(overview);
    await visible(themes.getByText('공급계약', { exact: true }));
    const zeroSummary = await marketSummary.innerText();
    assert.match(zeroSummary, /전망/);
    assert.match(zeroSummary, /확인/);
    await visible(page.getByText('이 판에 저장된 관련 종목이 없습니다.'));
    assert.equal(await candidateLinks.count(), 0);
    await page.getByRole('button', { name: '공급계약 정정 출처 보기' }).click();
    const zeroSource = page.getByRole('article', { name: '공급계약 정정' });
    assert.equal(await zeroSource.getByRole('link', { name: '원문 열기' }).getAttribute('href'),
      'https://example.org/disclosures/fixture-1');

    await page.goto(entry + '#/today?date=' + date + '&phase=preopen&edition=' + revisedId);
    await visible(overview);
    assert.equal(await marketSummary.innerText(), zeroSummary);
    assert.equal(await materials.getAttribute('aria-expanded'), 'false');
    assert.equal(await candidateLinks.count(), 0);
    assert.ok(await overview.evaluate((heading) => heading.compareDocumentPosition(
      document.getElementById('related-materials-heading')) & Node.DOCUMENT_POSITION_FOLLOWING));
    await materials.click();
    await visible(candidateLinks.first());
    const expectedOrder = await candidateLinks.allTextContents();
    assert.equal(expectedOrder.length, 2);
    assert.match(expectedOrder[0], /1번.*합성종목 A/s);
    assert.match(expectedOrder[1], /2번.*합성종목 B/s);
    await candidateLinks.first().click();
    await visible(page.getByRole('heading', { name: '합성종목 A 근거' }));
    await visible(page.getByText(/단기/));
    await candidateLinks.nth(1).click();
    await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
    await visible(page.getByText(/중장기/));
    await page.getByRole('button', { name: '공급계약 정정', exact: true }).click();
    const originalSource = page.getByRole('article', { name: '공급계약 정정' });
    assert.equal(await originalSource.getByRole('link', { name: '원문 열기' }).getAttribute('href'),
      'https://example.org/disclosures/fixture-1');

    async function checkReturn() {
      await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
      await visible(originalSource);
      await visible(page.locator('.edition-header').getByText(revisedId, { exact: true }));
      assert.equal(await materials.getAttribute('aria-expanded'), 'true');
      assert.deepEqual(await candidateLinks.allTextContents(), expectedOrder);
      assert.equal(await candidateLinks.nth(1).getAttribute('aria-current'), 'true');
    }

    await page.getByRole('link', { name: '이 종목 AI 상담' }).click();
    await visible(page.getByText(revisedId, { exact: true }));
    await page.goBack();
    await checkReturn();
    await page.getByRole('link', { name: '이 종목 AI 상담' }).click();
    await page.getByRole('link', { name: /저장판으로 돌아가기/ }).click();
    await checkReturn();
    await page.reload();
    await checkReturn();
    await page.getByRole('link', { name: '마감', exact: true }).click();
    await visible(page.getByText('마감판 자료는 아직 제공되지 않습니다.'));
    assert.equal(await overview.count(), 0);
  } finally {
    page.off('request', recordRequest);
    page.off('websocket', recordSocket);
  }
  assert.ok(q31Requests.filter((request) => request.path === '/api/v1/market-editions/' + revisedId).length >= 3);
  assert.deepEqual(q31Requests.filter(({ origin: requestOrigin, path, method }) =>
    requestOrigin !== origin || method !== 'GET' ||
      !/^\/(?:healthz|api\/v1\/(?:local-session|market-editions(?:\/[0-9a-f-]+)?))$/.test(path)), []);
  assert.deepEqual(q31Sockets, []);
  console.log('PASS Q31 market-first 0 and 2 candidates, saved sources and order on return, zero inference requests');

  await page.getByRole('link', { name: '오늘', exact: true }).click();
  await page.waitForURL(/#\/today$/);
  await page.waitForFunction(() => document.querySelector('.phases a[aria-current="page"]')?.textContent.trim() === '최신');
  await day(page, date);
  try {
    await visible(page.getByRole('heading', { name: '장중 시장판' }));
  } catch (error) {
    console.log('Market selection diagnostics', new URL(page.url()).hash,
      await page.getByLabel('거래일').inputValue(), await page.getByRole('heading').allTextContents());
    throw error;
  }
  await page.getByRole('link', { name: '장중', exact: true }).click();
  await visible(comparison.getByText(revisedId, { exact: true }));
  await visible(comparison.getByText('장전 시장판 · 정정 · 개정 2'));
  assert.equal(await comparison.getByText('후속 정정', { exact: false }).count(), 0);
  await page.waitForFunction(() => {
    const title = document.getElementById('edition-name');
    const comparisonTitle = document.getElementById('intraday-comparison');
    return title && comparisonTitle &&
      (title.compareDocumentPosition(comparisonTitle) & Node.DOCUMENT_POSITION_FOLLOWING);
  });
  await comparison.getByText('종목별 순위 변화와 자료 공백').click();
  const change = (name) => comparison.getByRole('article').filter({
    has: page.getByRole('heading', { name, exact: true }),
  });
  const b = change('합성종목 B');
  const a = change('합성종목 A');
  await visible(b.getByText('장전 2위 → 장중 1위'));
  await visible(b.getByText('납품 일정 공시를 확인해 우선 관찰로 올렸다.', { exact: false }));
  await visible(a.getByText('장중 거래대금 수신 지연 · 수치 미확인', { exact: false }));
  await visible(a.locator('time[datetime="2026-11-20T11:15:00+09:00"]'));
  await visible(page.locator('.edition-header time[datetime="2026-11-20T11:30:00+09:00"]'));
  await visible(page.locator('.edition-header').getByText('저장소 수신 시각'));
  await b.getByRole('link', { name: '합성종목 B 장전 근거 열기' }).click();
  await visible(page.getByText(revisedId, { exact: true }));
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
  await page.getByRole('button', { name: '공급계약 정정', exact: true }).click();
  const original = page.getByRole('article', { name: '공급계약 정정' });
  assert.equal(await original.getByRole('link', { name: '원문 열기' }).getAttribute('href'),
    'https://example.org/disclosures/fixture-1');
  await page.goBack();
  await visible(comparison.getByText(revisedId, { exact: true }));
  await b.getByRole('link', { name: '합성종목 B 장중 근거 열기' }).click();
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
  await visible(page.getByRole('button', { name: '장중 납품 일정 공시', exact: true }));
  await page.getByRole('link', { name: '이 종목 AI 상담' }).click();
  await visible(page.getByText(intradayId, { exact: true }));
  await visible(page.getByText('합성종목 B · KRX:000002'));
  await page.goBack();
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));
  console.log('PASS pinned intraday comparison, B 2 to 1, A gap clocks, original source and chat');

  const sampleDatabase = join(profile, 'editions.sqlite');
  async function moveBaseline(oldId, newId) {
    const result = await run(['-c', moveFixtureBaseline, sampleDatabase, oldId, newId]).finished;
    assert.equal(result.status, 0, result.output);
  }
  await moveBaseline(revisedId, parkedId);
  try {
    await page.goto(entry + intradayRoute);
    // Changing disclosure state on the same pinned edition keeps its current read.
    await page.reload();
    await visible(comparison.getByText('이 범위에서 지정된 장전판을 찾을 수 없습니다.'));
    await visible(page.getByRole('heading', { name: '장중 시장판' }));
    await page.getByRole('button', { name: /관련 재료/ }).click();
    await visible(page.getByRole('link', { name: /합성종목 B KRX/ }));
    assert.equal(await comparison.getByText('후속 정정', { exact: false }).count(), 0);
    assert.equal((await productApi('/api/v1/market-editions/' + revisedId)).status(), 404);
    assert.equal((await productApi('/api/v1/market-editions/' + intradayId)).status(), 200);
  } finally {
    await moveBaseline(parkedId, revisedId);
  }
  await comparison.getByRole('button', { name: '기준판 다시 조회' }).click();
  await visible(comparison.getByText(revisedId, { exact: true }));
  console.log('PASS missing baseline leaves the saved intraday edition open and retry restores comparison');

  const delayed = await holdBaseline(page, origin);
  const previousDay = page.getByRole('heading', { name: '11월 19일 장전 시장판' });
  try {
    await page.goto(entry + '#/today?date=' + date);
    await visible(comparison.getByText('기준 장전판 확인 중…'));
    assert.equal(await delayed.status(), 200);
    await day(page, '2026-11-19');
    await visible(previousDay);
  } finally {
    await delayed.release();
  }
  await visible(previousDay);
  assert.equal(await comparison.count(), 0);
  assert.equal(await page.getByText(revisedId, { exact: true }).count(), 0);
  console.log('PASS late baseline response cannot restore the previous trading date');

  await page.getByRole('link', { name: '마감', exact: true }).click();
  await visible(page.getByText('마감판 자료는 아직 제공되지 않습니다.'));
  const database = join(profile, 'editions.sqlite');
  const held = join(profile, 'editions.offline.sqlite');
  await rename(database, held);
  try {
    await page.goto(entry + pinned);
    await visible(page.getByText('저장판 조회가 지연되고 있습니다.', { exact: false }));
  } finally {
    await rename(held, database);
  }
  await page.getByRole('button', { name: '다시 조회' }).click();
  await visible(page.getByRole('heading', { name: '합성종목 B 근거' }));

  await stopServer();
  await page.getByRole('link', { name: '장전', exact: true }).click();
  await visible(page.getByText('로컬 서비스에 연결할 수 없습니다. 서버를 실행한 후 다시 시도하세요.'));
  await start(profile);
  await page.getByRole('button', { name: '다시 조회' }).click();
  await visible(page.getByRole('heading', { name: '장전 시장판 · 후속 정정' }));
  await page.getByRole('link', { name: '설정', exact: true }).click();
  const refresh = page.waitForResponse((response) => response.url().endsWith('/local-session/refresh'));
  await page.getByRole('button', { name: '세션 갱신' }).click();
  assert.equal((await refresh).status(), 200);
  const secondTab = await context.newPage();
  const pendingLogout = await holdBaseline(secondTab, origin);
  try {
    await secondTab.goto(entry + intradayRoute);
    await visible(secondTab.getByText('기준 장전판 확인 중…'));
    assert.equal(await pendingLogout.status(), 200);
    await page.getByRole('button', { name: '로그아웃', exact: true }).click();
    await visible(page.getByRole('heading', { name: '로컬 로그인' }));
    await visible(secondTab.getByRole('heading', { name: '로컬 로그인' }));
  } finally {
    await pendingLogout.release();
  }
  assert.equal(await secondTab.getByText('합성종목 B', { exact: true }).count(), 0);
  assert.equal(await secondTab.getByText(revisedId, { exact: true }).count(), 0);
  await secondTab.close();
  await page.goBack();
  await visible(page.getByRole('heading', { name: '로컬 로그인' }));
  assert.equal(await page.getByText('합성종목 B', { exact: true }).count(), 0);
  assert.equal((await productApi('/api/v1/market-editions/' + revisedId)).status(), 401);
  console.log('PASS socket failure, restart, session refresh and logout across history and tabs');

  await page.goto(entry + pinned);
  await login(page, 'no-market');
  await visible(page.getByText('이 사용자에게 시장판 읽기 권한이 없습니다.'));
  assert.equal((await productApi('/api/v1/market-editions/' + revisedId)).status(), 403);
  await page.getByRole('link', { name: '설정', exact: true }).click();
  await page.getByRole('button', { name: '로그아웃', exact: true }).click();
  await visible(page.getByRole('heading', { name: '로컬 로그인' }));
  await page.goto(entry + pinned);
  await login(page, 'other');
  await visible(page.getByText('이 범위에서 저장판을 찾을 수 없습니다.'));
  assert.equal((await productApi('/api/v1/market-editions/' + revisedId)).status(), 404);
  assert.equal(await page.getByText('합성종목 B', { exact: true }).count(), 0);
  console.log('PASS unauthorized user, missing permission and different scope');

  const requested = [];
  page.on('request', (request) => { if (request.url().includes('/api/') || request.url().endsWith('/healthz')) requested.push(request.method()); });
  await page.goto(entry + '?mode=example');
  await visible(page.getByText('예시 · 합성 자료'));
  await page.getByRole('button', { name: /관련 재료/ }).click();
  await page.getByRole('link', { name: /미래반도체/ }).click();
  await visible(page.getByRole('heading', { name: '미래반도체 근거' }));
  await page.getByRole('link', { name: '이 종목 AI 상담' }).click();
  await visible(page.getByText('미래반도체 · KRX:EX0002'));
  await page.goBack();
  await visible(page.getByRole('heading', { name: '미래반도체 근거' }));
  for (const [menu, link, badge] of [
    ['내 계좌', '합성 계좌로 대화', '합성 수동 계좌'],
    ['리서치', '합성 가설 1판으로 대화', '합성 공급계약 가설 · 1판'],
    ['지식', '합성 원문 구간으로 대화', '합성 공급계약 공시'],
  ]) {
    await page.getByRole('link', { name: menu, exact: true }).click();
    await page.getByRole('link', { name: link, exact: true }).click();
    await visible(page.getByText(badge, { exact: true }));
    await page.getByLabel('질문 초안').fill('문맥 해제 전에 작성한 예시');
    await page.getByRole('link', { name: '문맥 해제', exact: true }).click();
    await page.waitForFunction(() => document.querySelector('.composer textarea')?.value === '');
    await page.getByText(badge, { exact: true }).waitFor({ state: 'hidden' });
    assert.equal(await page.getByText(badge, { exact: true }).count(), 0);
  }
  assert.deepEqual(requested, []);
  assert.deepEqual(errors, []);
  console.log('PASS example isolation and route restoration');
} finally {
  await browser?.close();
  if (denyProxy) await closeListener(denyProxy);
  await stopServer();
  if (dirname(await realpath(scratch)) === temp) await rm(scratch, { recursive: true, force: true });
}

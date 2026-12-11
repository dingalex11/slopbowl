const fs = require('fs');
const path = require('path');
const { test, expect } = require('@playwright/test');

const PACKET = path.resolve(__dirname, '../../questions/m_round01_bank.json');

test('offline manual match: start, read, buzz, judge, export CSV', async ({ browser }) => {
  const context = await browser.newContext({ acceptDownloads: true });
  const page = await context.newPage();
  // Prove the page needs no internet: abort every non-loopback request before it loads,
  // and record any attempt so a silently aborted CDN asset still fails the test.
  const externalRequests = [];
  page.on('request', (request) => {
    const host = new URL(request.url()).hostname;
    if (host !== '127.0.0.1' && host !== 'localhost') externalRequests.push(request.url());
  });
  await page.route('**/*', (route) => {
    const host = new URL(route.request().url()).hostname;
    return host === '127.0.0.1' || host === 'localhost' ? route.continue() : route.abort();
  });

  await page.goto('/dev/owner#/in-person');
  await page.waitForFunction(() => Boolean(window.LocalMode && window.PacketPreflight));
  await page.check('#manual-offline-mode');
  await page.setInputFiles('#bank-file-input', PACKET);
  await expect(page.locator('#packet-preflight-panel')).toContainText(/ready/i);
  await expect(page.locator('#packet-preflight-panel')).toContainText(/First question preview/i);
  // Enter a real name for seat A-1: the export must carry it, not the seat label.
  await page.fill('#roster-A-1', 'Ada');

  await page.click('#btn-start-in-person-match');
  // The offline setup opens the HUD directly; the old BEGIN MATCH overlay stays hidden.
  await expect(page.locator('#btn-start-tossup')).toBeVisible();
  await page.click('#btn-start-tossup');

  await expect(page.locator('#reader-question-text')).not.toContainText('Load a packet');
  const liveQuestion = await page.locator('#reader-question-text').innerText();

  // A full refresh must recover the live question from the server, not lose the HUD.
  await page.reload();
  await page.waitForFunction(() => Boolean(window.LocalMode));
  await page.evaluate(() => window.LocalMode.resume());
  await expect(page.locator('#reader-question-text')).toContainText(liveQuestion.trim().slice(0, 30));
  const begin = page.locator('#match-start-overlay button');
  if (await begin.isVisible()) await begin.click();

  await page.locator('#manual-team-a-buzzers button').first().click();
  // The moderator marks the word the player buzzed on (required before a verdict).
  await page.locator('#reader-question-text .reader-token').first().click();
  await expect(page.locator('#btn-manual-incorrect')).toBeEnabled();
  await page.click('#btn-manual-incorrect');

  // The wrong answer keeps the other team live with no clock. Mark the question
  // dead so it ends and the verdict is mirrored.
  await expect(page.locator('#btn-dead-tossup')).toBeVisible();
  await page.click('#btn-dead-tossup');

  // A verdict must be durable before the export: the local mirror is written by SYNC_LOG.
  await page.waitForFunction(() => {
    const room = localStorage.getItem('slopbowl.local.room.current');
    return Boolean(room && localStorage.getItem('slopbowl.local.log.' + room));
  });

  await page.click('#btn-end-match');
  await expect(page.locator('#match-end-screen')).toBeVisible();
  const downloadPromise = page.waitForEvent('download');
  await page.click('#btn-export-csv-end');
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/csv$/i);

  // A right-named but empty export must not pass: read the row the judge wrote.
  const csv = fs.readFileSync(await download.path(), 'utf8');
  expect(csv).toContain('TOSSUP');
  expect(csv).toContain('Team A');
  expect(csv).toContain('-4');
  // The first buzzer is seat A-1, whose entered roster name is Ada.
  expect(csv).toMatch(/^1,TOSSUP,Team A,Ada,/m);
  expect(csv).not.toContain(',A-1,');
  const csvHeader = csv.split(/\r?\n/)[0];
  expect(csvHeader).toContain('Category');
  expect(csvHeader).toContain('Type');
  expect(csvHeader).toContain('QuestionText');
  expect(csvHeader).toContain('Answer');
  expect(csvHeader).toContain('BonusText');
  expect(csvHeader).toContain('BonusAnswer');
  // The exported row must carry the actual packet question, not just the headers.
  expect(csv).toContain(liveQuestion.trim().slice(0, 30));

  const logRows = await page.evaluate(async () => {
    const room = localStorage.getItem('slopbowl.local.room.current');
    return window.LocalMode.loadLog(room);
  });
  expect(Array.isArray(logRows)).toBe(true);
  expect(logRows.length).toBeGreaterThan(0);
  expect(externalRequests).toEqual([]);
  await context.close();
});

test('manual bossup: the bonus is played as a tossup and replaces the bonus', async ({ browser }) => {
  const context = await browser.newContext({ acceptDownloads: true });
  const page = await context.newPage();
  await page.route('**/*', (route) => {
    const host = new URL(route.request().url()).hostname;
    return host === '127.0.0.1' || host === 'localhost' ? route.continue() : route.abort();
  });

  await page.goto('/dev/owner#/in-person');
  await page.waitForFunction(() => Boolean(window.LocalMode && window.PacketPreflight));
  await page.check('#manual-offline-mode');
  await page.setInputFiles('#bank-file-input', PACKET);
  await expect(page.locator('#packet-preflight-panel')).toContainText(/ready/i);
  await page.click('#btn-start-in-person-match');
  await expect(page.locator('#btn-start-tossup')).toBeVisible();
  await page.click('#btn-start-tossup');

  // Win the tossup so the bonus prompt (and its Bossup action) appears.
  await page.locator('#manual-team-a-buzzers button').first().click();
  await page.locator('#reader-question-text .reader-token').first().click();
  await expect(page.locator('#btn-manual-correct')).toBeEnabled();
  await page.click('#btn-manual-correct');

  const bossup = page.locator('#btn-start-bossup');
  await expect(bossup).toBeVisible();
  await expect(page.locator('#hud-question-kind')).toHaveText('BONUS');
  const bonusText = await page.locator('#reader-question-text').innerText();

  // A refresh at the bonus prompt must restore the bonus question and the Bossup
  // action, not the tossup that earned the bonus.
  await page.reload();
  await page.waitForFunction(() => Boolean(window.LocalMode));
  await page.evaluate(() => window.LocalMode.resume());
  const resume = page.locator('#match-start-overlay button');
  if (await resume.isVisible()) await resume.click();
  await expect(bossup).toBeVisible();
  await expect(page.locator('#hud-question-kind')).toHaveText('BONUS');
  await expect(page.locator('#reader-question-text')).toContainText(bonusText.trim().slice(0, 30));
  await expect(page.locator('#manual-buzz-hint')).toContainText('Bossup');
  await bossup.click();

  // The bonus text is now a tossup for both teams, with no countdown.
  await expect(page.locator('#hud-question-kind')).toHaveText('TOSS-UP');
  await expect(page.locator('#manual-clock-wrap')).toBeHidden();
  await page.locator('#manual-team-b-buzzers button').first().click();
  await page.locator('#reader-question-text .reader-token').first().click();
  await expect(page.locator('#btn-manual-correct')).toBeEnabled();
  await page.click('#btn-manual-correct');

  // The bossup has replaced the bonus: the next tossup is armed and the row's bonus
  // column carries the bossup's tossup score.
  await expect(page.locator('#btn-start-tossup')).toBeVisible();
  await expect(page.locator('#scoresheet-body tr[data-qnum="1"] .tb-bonus')).toContainText('+4');
  await context.close();
});

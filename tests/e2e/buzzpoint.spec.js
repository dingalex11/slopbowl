const path = require('path');
const { test, expect } = require('@playwright/test');

const PACKET = path.resolve(__dirname, '../../questions/m_round01_bank.json');

const SPEECH_STUB = () => {
  const synth = window.speechSynthesis || {};
  synth.speak = (utterance) => {
    if (utterance.onstart) utterance.onstart();
    setTimeout(() => { if (utterance.onend) utterance.onend(); }, 120);
  };
  synth.cancel = () => {};
  synth.getVoices = () => [];
  synth.speaking = false;
  synth.pending = false;
  Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: synth });
};

test('Buzzpoint: create, join, answer, report, captain judge, board', async ({ browser }) => {
  const ownerContext = await browser.newContext();
  const playerContext = await browser.newContext();
  const owner = await ownerContext.newPage();
  const player = await playerContext.newPage();
  await player.addInitScript(SPEECH_STUB);

  await owner.goto('/dev/owner#/board');
  await owner.fill('#buk-captain-title', 'Playwright scrimmage');
  await owner.setInputFiles('#buk-captain-packet', PACKET);
  await owner.click('#buk-captain-create');
  await expect(owner.locator('#buk-captain-code')).not.toHaveText('', { timeout: 15_000 });
  const code = (await owner.locator('#buk-captain-code').innerText()).trim();
  expect(code).toMatch(/^[a-z0-9]{4,8}$/);

  await player.goto('/dev/player#/board');
  await player.fill('#buk-member-code', code);
  await player.fill('#buk-member-name', 'Ada');
  await player.click('#buk-member-join');
  await expect(player.locator('#buk-start-btn')).toBeVisible();
  await player.click('#buk-start-btn');
  await expect(player.locator('#buk-buzz-btn')).toBeEnabled();
  await player.click('#buk-buzz-btn');
  await expect(player.locator('#buk-answer-panel')).toBeVisible();
  await player.fill('#buk-answer-input', 'a deliberately wrong answer');
  await player.click('#buk-answer-submit');
  await expect(player.locator('#buk-report-btn')).toBeVisible();
  await player.click('#buk-report-btn');
  await expect(player.locator('#buk-report-status')).toContainText(/sent/i);

  await owner.goto(`/dev/owner#/analytics/${code}`);
  await expect(owner.locator('#bbx-report-queue')).toBeVisible();
  await owner.getByRole('button', { name: 'Mark correct' }).click();
  await expect(owner.locator('#bbx-report-queue')).toBeHidden();

  await owner.goto(`/dev/owner#/board`);
  await owner.fill('#buk-board-code', code);
  await owner.click('#buk-board-load');
  await expect(owner.locator('#buk-board')).toContainText(/Download CSV/i);

  // The board screen is the export control; its data must contain the judged run.
  const board = await owner.evaluate(async (challengeCode) => {
    const response = await fetch(`/api/challenges/${challengeCode}/board`, {
      headers: { Authorization: 'Bearer dev-owner-token' },
    });
    return response.json();
  }, code);
  expect(board.runs).toHaveLength(1);
  expect(board.runs[0].displayName).toBe('Ada');
  expect(board.runs[0].questions[0].verdict).toBe('captain-correct');

  await ownerContext.close();
  await playerContext.close();
});

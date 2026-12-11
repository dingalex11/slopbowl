const { test, expect } = require('@playwright/test');

// One match: Team A earns one bonus and plays one bossup; Team B earns one bonus
// but misses it. The bossup must add one tossup heard, while the rebound does not.
// Dead tossups and challenges have Team None: no fake team, but both real teams
// still hear those questions. The question columns are what the question cards use.
const MATCH_CSV = [
  'Q_Num,Event_Type,Team,Player,Correct,Points,Buzzpoint,Buzz_Time,Score_A,Score_B,Category,Type,QuestionText,Answer,BonusText,BonusAnswer',
  '1,TOSSUP,Team A,Alice,True,4,powerhouse,1.0,4,0,Life Science,Short Answer,What is the powerhouse of the cell?,Mitochondria,Name the folds.,Cristae',
  '1,BONUS,Team A,Captain,True,10,Full Read,0,14,0,Life Science,Short Answer,What is the powerhouse of the cell?,Mitochondria,Name the folds.,Cristae',
  '2,TOSSUP,Team A,Alice,True,4,Full Read,1.0,18,0,Chemistry,Short Answer,What element has symbol C?,Carbon,,',
  '2,BOSSUP,Team A,Alice,True,4,Full Read,1.0,22,0,Chemistry,Short Answer,What element has symbol C?,Carbon,,',
  '3,TOSSUP,Team B,Bob,True,4,Full Read,1.0,22,4,Physics,Short Answer,What force pulls objects down?,Gravity,,',
  '3,TOSSUP_REBOUND,Team A,Alice,True,4,Full Read,1.0,26,4,Physics,Short Answer,What force pulls objects down?,Gravity,,',
  '3,BONUS,Team A,Captain,False,0,Full Read,0,26,4,Physics,Short Answer,What force pulls objects down?,Gravity,,',
  // A score adjustment is not a tossup heard and must not lower PPTUH.
  '4,MANUAL_OVERRIDE,Team A,Moderator,True,5,Override,0,31,4,General Science,Short Answer,Score adjustment,,,',
  '5,DEAD_TOSSUP,None,None,False,0,Dead,0,31,4,Math,Short Answer,What is 2 plus 2?,4,,',
  '6,CHALLENGE,None,Moderator,False,0,Question Dead,0,31,4,Math,Short Answer,What is 3 plus 3?,6,,',
].join('\n');

test('match analytics: subject splits, filters and question buzzpoints', async ({ page }) => {
  await page.goto('/#/analytics');
  // The analytics route defaults to the Buzzboard panel; open the match tab under test.
  await page.locator('#analytics-tab-match').click();
  await page.setInputFiles('#csv-file-input', {
    name: 'analytics.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(MATCH_CSV, 'utf8'),
  });

  const rows = page.locator('#team-stats-body tr');
  await expect(rows).toHaveCount(2);
  await expect(rows.filter({ hasText: 'None' })).toHaveCount(0);

  const teamTable = page.locator('#team-stats-body').locator('xpath=ancestor::table[1]');
  await expect(teamTable.locator('thead th')).toHaveCount(8);

  const teamA = rows.filter({ hasText: 'Team A' });
  const teamB = rows.filter({ hasText: 'Team B' });
  await expect(teamA.locator('td')).toHaveCount(8);

  // Two bonuses heard, so 10 bonus points / 2 = 5.00. The correct bossup is not one.
  await expect(teamA.locator('td').nth(4)).toHaveText('5.00');
  // Three questions, one bossup, one dead tossup, and one challenge: 16 / 6 = 2.67.
  await expect(teamA.locator('td').nth(5)).toHaveText('2.67');
  await expect(teamB.locator('td').nth(4)).toHaveText('\u2014');
  await expect(teamB.locator('td').nth(5)).toHaveText('0.67');

  // Subject table: four packet subjects (the manual score adjustment is not one), and
  // both teams hear every question. Team A: 4/1, 8/2, 4/1, 0/2.
  const subjectRows = page.locator('#subject-stats-body tr');
  await expect(subjectRows).toHaveCount(2);
  await expect(page.locator('#subject-stats-head th')).toHaveCount(8);
  const subjectTeamA = subjectRows.filter({ hasText: 'Team A' });
  const subjectTeamB = subjectRows.filter({ hasText: 'Team B' });
  await expect(subjectTeamA.locator('td').nth(1)).toHaveText('6');
  await expect(subjectTeamA.locator('td').nth(2)).toHaveText('16');
  await expect(subjectTeamA.locator('td').nth(3)).toHaveText('2.67');
  await expect(subjectTeamA.locator('td').nth(4)).toHaveText('4.00'); // Biology
  await expect(subjectTeamA.locator('td').nth(5)).toHaveText('4.00'); // Chemistry
  await expect(subjectTeamA.locator('td').nth(6)).toHaveText('4.00'); // Physics
  await expect(subjectTeamA.locator('td').nth(7)).toHaveText('0.00'); // Math
  await expect(subjectTeamB.locator('td').nth(4)).toHaveText('0.00');
  await expect(subjectTeamB.locator('td').nth(5)).toHaveText('0.00');
  await expect(subjectTeamB.locator('td').nth(6)).toHaveText('4.00');
  await expect(subjectTeamB.locator('td').nth(7)).toHaveText('0.00');

  // Five question cards: the manual score adjustment is not a question.
  await expect(page.locator('#question-count-badge')).toHaveText('5 QUESTIONS');
  const cards = page.locator('#question-buzz-list .question-buzz-card');
  await expect(cards).toHaveCount(5);

  // The subject pills filter the cards without re-uploading the CSV.
  await page.locator('#question-subject-filters button[data-subject="Physics"]').click();
  await expect(page.locator('#question-count-badge')).toHaveText('1 OF 5 QUESTIONS');
  await expect(cards).toHaveCount(1);
  await page.locator('#question-subject-filters button[data-subject="ALL"]').click();
  await expect(cards).toHaveCount(5);

  // Open Q1: full text, answer toggle and the buzz row are all present.
  const q1 = page.locator('#question-buzz-list .question-buzz-card[data-q="1"]');
  await q1.locator('button').first().click();
  await expect(q1).toContainText('What is the powerhouse of the cell?');
  await q1.getByRole('button', { name: 'Show answer' }).click();
  await expect(q1).toContainText('Mitochondria');
  await expect(q1).toContainText('Cristae');
  await expect(q1).toContainText('Alice');
  await expect(q1).toContainText('Correct +4');
  // The buzzed word is highlighted in the prose, like the Buzzboard.
  await expect(q1.locator('mark.analytics-buzz-word')).toHaveText('powerhouse');
  await expect(q1.locator('mark.analytics-buzz-word')).toHaveAttribute('title', /Alice \(Team A\).*correct/);

  // The dead and challenge rows keep their question data and status.
  await expect(page.locator('.question-buzz-card[data-q="5"]')).toContainText('DEAD');
  await expect(page.locator('.question-buzz-card[data-q="6"]')).toContainText('CHALLENGE');
});

// An old export has no question columns. An unknown packet category must still get a
// subject column. A judge-outage row keeps its buzz as neutral, not as "no buzz".
const LEGACY_CSV = [
  'Q_Num,Event_Type,Team,Player,Correct,Points,Buzzpoint,Buzz_Time,Score_A,Score_B',
  '1,TOSSUP,Team A,Alice,True,4,Full Read,1.0,4,0',
  '2,UNJUDGED,Team B,Bob,,0,powerhouse,1.5,4,0',
].join('\n');

const ASTRONOMY_CSV = [
  'Q_Num,Event_Type,Team,Player,Correct,Points,Buzzpoint,Buzz_Time,Score_A,Score_B,Category,Type,QuestionText,Answer,BonusText,BonusAnswer',
  '1,TOSSUP,Team C,Carol,True,4,Full Read,1.0,4,0,Astronomy,Short Answer,What is a light year?,A distance,,',
].join('\n');

test('match analytics: legacy CSV, unknown subject and unjudged buzz', async ({ page }) => {
  await page.goto('/#/analytics');
  await page.locator('#analytics-tab-match').click();
  await page.setInputFiles('#csv-file-input', {
    name: 'legacy.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(LEGACY_CSV, 'utf8'),
  });

  await expect(page.locator('#team-stats-body tr')).toHaveCount(2);
  const cards = page.locator('#question-buzz-list .question-buzz-card');
  await expect(cards).toHaveCount(2);

  // No question text in the export: the card explains that instead of staying blank.
  const legacyQ1 = page.locator('.question-buzz-card[data-file="legacy.csv"][data-q="1"]');
  await legacyQ1.locator('button').first().click();
  await expect(legacyQ1).toContainText('This export did not carry the question text.');
  // With no Category column the question lands in the Uncategorized subject column.
  await expect(page.locator('#subject-stats-head')).toContainText('UNC');

  // A judge outage is neutral, not a missing buzz.
  const legacyQ2 = page.locator('.question-buzz-card[data-file="legacy.csv"][data-q="2"]');
  await legacyQ2.locator('button').first().click();
  await expect(legacyQ2).toContainText('Unjudged');

  // A packet category with no alias becomes its own subject column.
  await page.setInputFiles('#csv-file-input', {
    name: 'astronomy.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(ASTRONOMY_CSV, 'utf8'),
  });
  await expect(page.locator('#subject-stats-head')).toContainText('AST');
  await expect(page.locator('#question-subject-filters')).toContainText('Astronomy');
});

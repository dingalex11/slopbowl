const { test, expect } = require('@playwright/test');

// One match: Team A earns one bonus and plays one bossup; Team B earns one bonus
// but misses it. The bossup must add one tossup heard, while the rebound does not.
const MATCH_CSV = [
  'Q_Num,Event_Type,Team,Player,Correct,Points,Buzzpoint,Buzz_Time,Score_A,Score_B,Category,Type',
  '1,TOSSUP,Team A,Alice,True,4,Full Read,1.0,4,0,Life Science,Short Answer',
  '1,BONUS,Team A,Captain,True,10,Full Read,0,14,0,Life Science,Short Answer',
  '2,TOSSUP,Team A,Alice,True,4,Full Read,1.0,18,0,Chemistry,Short Answer',
  '2,BOSSUP,Team A,Alice,True,4,Full Read,1.0,22,0,Chemistry,Short Answer',
  '3,TOSSUP,Team B,Bob,True,4,Full Read,1.0,22,4,Physics,Short Answer',
  '3,TOSSUP_REBOUND,Team A,Alice,True,4,Full Read,1.0,26,4,Physics,Short Answer',
  '3,BONUS,Team A,Captain,False,0,Full Read,0,26,4,Physics,Short Answer',
  // A score adjustment is not a tossup heard and must not lower PPTUH.
  '4,MANUAL_OVERRIDE,Team A,Moderator,True,5,Override,0,31,4,General Science,Short Answer',
].join('\n');

test('match analytics: PPB counts bonuses and PPTUH counts a bossup once', async ({ page }) => {
  await page.goto('/#/analytics');
  await page.setInputFiles('#csv-file-input', {
    name: 'analytics.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(MATCH_CSV, 'utf8'),
  });

  const rows = page.locator('#team-stats-body tr');
  await expect(rows).toHaveCount(2);

  const teamTable = page.locator('#team-stats-body').locator('xpath=ancestor::table[1]');
  await expect(teamTable.locator('thead th')).toHaveCount(8);

  const teamA = rows.filter({ hasText: 'Team A' });
  const teamB = rows.filter({ hasText: 'Team B' });
  await expect(teamA.locator('td')).toHaveCount(8);

  // Two bonuses heard, so 10 bonus points / 2 = 5.00. The correct bossup is not one.
  await expect(teamA.locator('td').nth(4)).toHaveText('5.00');
  // Three questions plus one bossup heard: 16 tossup points / 4 = 4.00.
  await expect(teamA.locator('td').nth(5)).toHaveText('4.00');
  await expect(teamB.locator('td').nth(4)).toHaveText('\u2014');
  await expect(teamB.locator('td').nth(5)).toHaveText('1.00');
});

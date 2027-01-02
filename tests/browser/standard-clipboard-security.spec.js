const { test, expect } = require('@playwright/test');

test('standard editor preserves Word colors and tables with only allowed formatting', async ({page}) => {
  await page.goto('/admin.html');
  const result = await page.evaluate(() => {
    const source = '<style>.WordText {color:#123456}</style><p class="WordText" title="unused" style="position:fixed">Пример</p>';
    const html = cleanHTML(preserveStandardClipboardColors(source));
    const box = document.createElement('div');
    box.innerHTML = html;
    const table = parsePastedTableData('', '<table><tr><th>Товар</th></tr><tr><td><b>Рис</b></td></tr></table>');
    return [box.textContent, box.querySelector('p').style.color, box.querySelector('p').style.position,
      box.querySelectorAll('style,[class],[title]').length, table.headers, table.rows];
  });
  expect(result).toEqual(['Пример','rgb(18, 52, 86)','',0,['Товар'],[['Рис']]]);
});

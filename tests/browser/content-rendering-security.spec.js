const { test, expect } = require('@playwright/test');
const fs = require('node:fs');
const path = require('node:path');
const frontend = path.resolve(__dirname, '../../frontend');

function sourceSection(file, start, end) {
    const source = fs.readFileSync(path.join(frontend, file), 'utf8');
    const first = source.indexOf(start);
    const last = source.indexOf(end, first);
    if (first < 0 || last < 0) throw new Error('Production function not found');
    return source.slice(first, last);
}

test('Academy renders local download links as data, not executable code', async ({page}) => {
    await page.setContent('<div id="course-view"></div>');
    await page.addScriptTag({content: "const $ = id => document.getElementById(id); window.downloads = []; function downloadProtectedFile(url) { window.downloads.push(url); }\n" +
        sourceSection('academy.html', 'function formatContent(content) {', '// =========================================================')});
    await page.evaluate(() => {
        const input = "Text /uploads/fixture.pdf\n/api/download/legacy.docx\n" +
            "/uploads/bad'file.pdf <img src=x onerror=alert(1)> /uploads/a.pdf?x=1";
        document.getElementById('course-view').innerHTML = formatContent(input);
    });
    const links = page.locator('#course-view a');
    await expect(links).toHaveCount(2);
    await expect(page.locator('#course-view [onclick], #course-view img')).toHaveCount(0);
    await expect(page.locator('#course-view')).toContainText("/uploads/bad'file.pdf");
    await expect(page.locator('#course-view')).toContainText('/uploads/a.pdf?x=1');
    await links.first().click();
    expect(await page.evaluate(() => window.downloads)).toEqual(['/api/download/fixture.pdf']);
});

test('standard editor rebuilds safe markup and preserves document formatting', async ({page}) => {
    await page.setContent('<div id="editor"></div>');
    await page.addScriptTag({content: sourceSection('admin.js', 'function cleanHTML(html) {', '// Convert Word clipboard')});
    await page.evaluate(() => {
        const input = '<p style="color: red; font-weight: bold; position: fixed" onclick="alert(1)">Text</p>' +
            '<svg><foreignObject><p>hidden</p></foreignObject></svg><img src=x onerror=alert(1)>' +
            '<a href="javascript:alert(1)">Link text</a><script>window.unwanted=1</script>' +
            '<table><tr><td colspan="2">Cell</td></tr></table><font color="#123456">Color</font>';
        document.getElementById('editor').innerHTML = cleanHTML(input);
    });
    await expect(page.locator('#editor svg, #editor img, #editor script, #editor a, #editor [onclick], #editor [onerror]')).toHaveCount(0);
    await expect(page.locator('#editor p')).toHaveCSS('color', 'rgb(255, 0, 0)');
    await expect(page.locator('#editor p')).toHaveCSS('font-weight', '700');
    await expect(page.locator('#editor p')).toHaveCSS('position', 'static');
    await expect(page.locator('#editor td')).toHaveAttribute('colspan', '2');
    await expect(page.locator('#editor font')).toHaveCSS('color', 'rgb(18, 52, 86)');
    await expect(page.locator('#editor')).toContainText('Link text');
    expect(await page.evaluate(() => window.unwanted)).toBeUndefined();
});

import { expect, test } from '@playwright/test';
import { readFileSync } from 'node:fs';

const landingFixture = JSON.parse(
  readFileSync(new URL('../public/fixtures/landing_page.json', import.meta.url), 'utf8'),
);
const dashboardFixture = JSON.parse(
  readFileSync(new URL('../public/fixtures/data_table.json', import.meta.url), 'utf8'),
);

test('generates a page with header, hero, services content, and footer under 1.5 seconds', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByText('Không gian vẽ trống')).toBeVisible();

  const prompt = page.getByPlaceholder('Nhắn tin hoặc hỏi điều bạn cần...');
  const startedAt = Date.now();
  await prompt.fill('Create a landing page for a photography studio');
  await prompt.press('Enter');

  await expect(page.locator('[data-a2ui-wrapper="navbar"]')).toBeVisible();
  const firstSectionMs = Date.now() - startedAt;
  test.info().annotations.push({ type: 'first-canvas-section-ms', description: String(firstSectionMs) });
  expect(firstSectionMs).toBeLessThan(1500);

  await expect(page.locator('[data-a2ui-wrapper="hero"]')).toBeVisible();
  await expect(page.locator('[data-a2ui-wrapper="main-content"]')).toBeVisible();
  await expect(page.locator('[data-a2ui-wrapper="feature-1"]')).toBeVisible();
  await expect(page.locator('[data-a2ui-wrapper="footer"]')).toBeVisible();
});

test('selects and edits a heading through the inspector', async ({ page }) => {
  await page.goto('/');
  const prompt = page.getByPlaceholder('Nhắn tin hoặc hỏi điều bạn cần...');
  await prompt.fill('Create a landing page for a photography studio');
  await prompt.press('Enter');

  const heroHeading = page.locator('[data-a2ui-wrapper="hero-title"]');
  await expect(heroHeading).toBeVisible();
  await heroHeading.click();
  await expect(page.getByText('Thuộc tính Node')).toBeVisible();

  const newText = 'E2E kiểm tra tiêu đề mới';
  await page.locator('aside').filter({ hasText: 'Thuộc tính Node' }).locator('textarea').first().fill(newText);
  await expect(page.locator('[data-a2ui-id="hero-title"]')).toHaveText(newText);
});

test('chat edit changes one node while preserving other rendered sections', async ({ page }) => {
  await page.goto('/');
  const prompt = page.getByPlaceholder('Nhắn tin hoặc hỏi điều bạn cần...');
  await prompt.fill('Create a landing page for a photography studio');
  await prompt.press('Enter');
  await expect(page.locator('[data-a2ui-wrapper="hero-title"]')).toBeVisible();

  const getUnchangedContent = () => page.locator('[data-a2ui-wrapper]').evaluateAll((nodes) =>
    nodes
      .map((node) => ({
        id: node.getAttribute('data-a2ui-wrapper') || '',
        text: node.textContent || '',
      }))
      .filter(({ id }) => id !== 'root' && id !== 'hero' && id !== 'hero-title'),
  );
  const before = await getUnchangedContent();

  await prompt.fill('Đổi tiêu đề hero sang phong cách sang trọng');
  await prompt.press('Enter');
  await expect(page.locator('[data-a2ui-id="hero-title"]')).toHaveText(
    'Nâng tầm trải nghiệm với phong cách sang trọng',
  );

  expect(await getUnchangedContent()).toEqual(before);
});

test('invalid streamed candidate restores the existing canvas', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Mẫu thử' }).click();
  await page.getByRole('menuitem', { name: 'Minimalist Studio' }).click();
  await expect(page.getByText('LUMEN STUDIO', { exact: true })).toBeVisible();

  await page.route('**/api/agent/chat', async (route) => {
    const events = [
      {
        type: 'a2ui',
        payload: {
          version: '1.0',
          createSurface: {
            surfaceId: 'candidate-surface',
            catalogId: 'astryx-web-v1',
            title: 'Unvalidated candidate',
            components: [
              { id: 'root', component: 'Container', children: ['candidate-title'] },
              {
                id: 'candidate-title',
                component: 'Heading',
                props: { level: 1, text: 'Unvalidated candidate' },
              },
            ],
          },
        },
      },
      { type: 'validation', payload: { status: 'invalid', findings: [] } },
    ];
    const body = events.map((event) => `data: ${JSON.stringify(event)}\n\n`).join('')
      + 'data: [DONE]\n\n';
    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body,
    });
  });

  const prompt = page.getByPlaceholder('Nhắn tin hoặc hỏi điều bạn cần...');
  await prompt.fill('Create a page that fails validation');
  await prompt.press('Enter');

  await expect(page.getByText('LUMEN STUDIO', { exact: true })).toBeVisible();
  await expect(page.getByText('Unvalidated candidate', { exact: true })).toHaveCount(0);
});

test('dashboard renders data-bound charts and detailed project cards', async ({ page }) => {
  await page.goto('/');
  const prompt = page.getByPlaceholder('Nhắn tin hoặc hỏi điều bạn cần...');
  await prompt.fill(
    'Create a project dashboard with two charts: weekly task progress and status distribution',
  );
  await prompt.press('Enter');

  await expect(page.locator('[data-a2ui-wrapper="weekly-chart"] svg')).toBeVisible();
  await expect(page.locator('[data-a2ui-wrapper="status-chart"] svg')).toBeVisible();
  await expect(page.locator('[role="progressbar"]')).toHaveCount(3);
  await expect(page.locator('[data-a2ui-wrapper="project-1"]')).toContainText('Nền tảng học trực tuyến');

  await page.getByRole('button', { name: 'Dự án', exact: true }).click();
  await expect(page.locator('[data-a2ui-wrapper="projects-section"]')).toBeInViewport();
});

test('loads both offline fixtures with every component rendered', async ({ page }) => {
  await page.goto('/');
  const fixtures = [
    { label: 'Minimalist Studio', payload: landingFixture, title: 'LUMEN STUDIO' },
    { label: 'Analytics Dashboard', payload: dashboardFixture, title: 'Tổng quan dự án & Hiệu suất' },
  ];

  for (const fixture of fixtures) {
    await page.getByRole('button', { name: 'Mẫu thử' }).click();
    await page.getByRole('menuitem', { name: fixture.label }).click();
    await expect(page.getByText(fixture.title, { exact: true })).toBeVisible();

    const renderedIds = await page.locator('[data-a2ui-wrapper]').evaluateAll((nodes) =>
      nodes.map((node) => node.getAttribute('data-a2ui-wrapper')).filter(Boolean).sort(),
    );
    const expectedIds = fixture.payload.createSurface.components
      .map((node: { id: string }) => node.id)
      .sort();
    expect(renderedIds).toEqual(expectedIds);
  }
});

test('scores the actual rendered canvas without relying on prompt keywords', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Mẫu thử' }).click();
  await page.getByRole('menuitem', { name: 'Minimalist Studio' }).click();
  await expect(page.getByText('LUMEN STUDIO', { exact: true })).toBeVisible();

  await page.getByTestId('visual-quality-button').click();
  const report = page.getByTestId('visual-quality-report');
  await expect(report).toBeVisible();
  await expect(report).toContainText('Điểm chất lượng');
  await expect(report).toContainText('Bố cục');
  await expect(report).toContainText('Đọc');
  await expect(report).toContainText('Cấu trúc');
  await expect(report).toContainText('Mật độ');
});

import { expect, test } from '@playwright/test';
import { A2UIRuntime } from '../src/a2ui/runtime/a2ui-runtime';
import type { A2UIComponentNode, A2UIMessage } from '../src/a2ui/protocol/a2ui-types';
import { scopeSurfaceCss, surfaceScopeToken } from '../src/a2ui/renderer/scope-surface-css';
import { estimateGridMinimumWidths, resolveGridColumnCount } from '../src/a2ui/renderer/responsive-grid-layout';

const createSurface = (surfaceId: string, styles?: string): A2UIMessage => ({
  version: '1.0',
  createSurface: {
    surfaceId,
    catalogId: 'astryx-web-v1',
    styles,
    components: [{ id: 'root', component: 'Container' }],
  },
});

test('CSS-only edits update styles and component-only edits preserve them', () => {
  const initial = A2UIRuntime.processMessage(
    createSurface('css-runtime', '.card { color: red; }'),
    null,
  );
  expect(initial?.styles).toBe('.card { color: red; }');

  const cssOnlyEdit = A2UIRuntime.processMessage({
    version: '1.0',
    updateComponents: {
      surfaceId: 'css-runtime',
      components: [],
      styles: '.card { color: blue; }',
    },
  }, initial);
  expect(cssOnlyEdit?.styles).toBe('.card { color: blue; }');
  expect(cssOnlyEdit?.components).toEqual(initial?.components);

  const componentOnlyEdit = A2UIRuntime.processMessage({
    version: '1.0',
    updateComponents: {
      surfaceId: 'css-runtime',
      components: [{ id: 'root', component: 'Container', props: { title: 'Updated' } }],
    },
  }, cssOnlyEdit);
  expect(componentOnlyEdit?.styles).toBe('.card { color: blue; }');
  expect(componentOnlyEdit?.components.root.props).toEqual({ title: 'Updated' });

  const clearStyles = A2UIRuntime.processMessage({
    version: '1.0',
    updateComponents: {
      surfaceId: 'css-runtime',
      components: [],
      styles: '',
    },
  }, componentOnlyEdit);
  expect(clearStyles?.styles).toBe('');
});

test('Live Assembly component blocks without styles preserve the skeleton stylesheet', () => {
  const styles = '.card { color: rebeccapurple; }';
  const skeleton = A2UIRuntime.processMessage(createSurface('live-css', styles), null);

  const block = A2UIRuntime.processMessage({
    version: '1.0',
    updateComponents: {
      surfaceId: 'live-css',
      components: [{ id: 'hero', component: 'Container' }],
    },
  }, skeleton);

  expect(block?.styles).toBe(styles);
});

test('same class names remain isolated between surface stylesheets', async ({ page }) => {
  const firstScope = surfaceScopeToken('surface-a');
  const secondScope = surfaceScopeToken('surface-b');
  await page.setContent(`
    <div data-a2ui-surface-scope="${firstScope}"><span class="card">first</span></div>
    <div data-a2ui-surface-scope="${secondScope}"><span class="card">second</span></div>
  `);
  await page.addStyleTag({
    content: [
      scopeSurfaceCss('.card { color: rgb(255, 0, 0); }', firstScope),
      scopeSurfaceCss('.card { color: rgb(0, 0, 255); }', secondScope),
    ].join('\n'),
  });

  const colors = await page.locator('.card').evaluateAll((nodes) =>
    nodes.map((node) => getComputedStyle(node).color),
  );
  expect(colors).toEqual(['rgb(255, 0, 0)', 'rgb(0, 0, 255)']);
});

test('Grid estimates content width and adapts actual columns to the rendered surface', async ({ page }) => {
  const categoryGrid: A2UIComponentNode = {
    id: 'category-grid',
    component: 'Grid',
    props: { cols: { base: 4, sm: 4, md: 4, lg: 4 } },
    children: ['category-a', 'category-b'],
  };
  const categoryNodes: Record<string, A2UIComponentNode> = {
    'category-grid': categoryGrid,
    'category-a': {
      id: 'category-a',
      component: 'Card',
      props: { title: 'Category' },
      children: ['category-image'],
    },
    'category-image': {
      id: 'category-image',
      component: 'Image',
      props: { alt: 'Category image' },
    },
    'category-b': { id: 'category-b', component: 'Card', props: { title: 'Another category' } },
  };
  const categoryMinimum = estimateGridMinimumWidths(categoryGrid, categoryNodes);
  expect(resolveGridColumnCount(categoryGrid.props!.cols, 390, 358, 24, categoryMinimum.mobile)).toBe(2);

  const productGrid: A2UIComponentNode = {
    id: 'product-grid',
    component: 'Grid',
    props: { cols: { base: 1, sm: 2, md: 2, lg: 4 } },
    children: ['product'],
  };
  const productNodes: Record<string, A2UIComponentNode> = {
    'product-grid': productGrid,
    product: {
      id: 'product',
      component: 'Card',
      props: {
        title: 'Product name',
        description: 'A complete product description with features, benefits and shipping details.',
      },
      children: ['product-image', 'product-price', 'product-action'],
    },
    'product-image': { id: 'product-image', component: 'Image', props: { alt: 'Product photo' } },
    'product-price': { id: 'product-price', component: 'Text', props: { text: '$129.00' } },
    'product-action': { id: 'product-action', component: 'Button', props: { label: 'Add to cart' } },
  };
  const productMinimum = estimateGridMinimumWidths(productGrid, productNodes);
  expect(resolveGridColumnCount(productGrid.props!.cols, 390, 358, 24, productMinimum.mobile)).toBe(1);
  expect(resolveGridColumnCount(productGrid.props!.cols, 1280, 1216, 24, productMinimum.wide)).toBe(4);

  await page.goto('/');
  await page.getByRole('button', { name: 'Mẫu thử' }).click();
  await page.getByRole('menuitem', { name: 'Minimalist Studio' }).click();
  const surface = page.locator('[data-a2ui-surface-scope]').first();
  const grid = page.locator('[data-a2ui-id="services-grid"]');
  await expect(grid).toBeVisible();

  for (const [width, expectedColumns] of [
    [390, 1],
    [640, 2],
    [768, 2],
    [1024, 3],
  ]) {
    await page.setViewportSize({ width, height: 900 });
    await surface.evaluate((element, requestedWidth) => {
      const target = element as HTMLElement;
      target.style.width = `${requestedWidth}px`;
      target.style.minWidth = `${requestedWidth}px`;
      target.style.maxWidth = 'none';
      target.style.flex = '0 0 auto';
    }, width);
    await expect.poll(() =>
      grid.evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(' ').length),
    ).toBe(expectedColumns);
    const overflow = await surface.evaluate((element) => {
      const target = element as HTMLElement;
      return target.scrollWidth - target.clientWidth;
    });
    expect(overflow, `surface overflow at ${width}px`).toBeLessThanOrEqual(2);
  }
});

test('sibling Cards keep price baselines top-aligned and trailing CTAs bottom-aligned', async ({ page }) => {
  const pricingSurface: A2UIMessage = {
    version: '1.0',
    createSurface: {
      surfaceId: 'pricing-symmetry',
      catalogId: 'astryx-web-v1',
      title: 'Pricing Symmetry',
      components: [
        { id: 'root', component: 'Container', props: { maxWidth: 'xl', className: 'bg-white' }, children: ['pricing'] },
        { id: 'pricing', component: 'Container', props: { maxWidth: 'xl', paddingX: 'lg', className: 'py-16' }, children: ['pricing-grid'] },
        { id: 'pricing-grid', component: 'Grid', props: { cols: { base: 1, lg: 3 }, gap: 'lg' }, children: ['card-basic', 'card-pro', 'card-vip'] },
        {
          id: 'card-basic',
          component: 'Card',
          props: { title: 'Cơ bản', description: 'Gói khởi đầu cho cá nhân', variant: 'default' },
          children: ['basic-price', 'basic-f1', 'basic-f2', 'basic-cta'],
        },
        { id: 'basic-price', component: 'Text', props: { text: '2.500.000đ', size: '3xl', weight: 'semibold' } },
        { id: 'basic-f1', component: 'Text', props: { text: '✓ 1 concept chụp' } },
        { id: 'basic-f2', component: 'Text', props: { text: '✓ 2 giờ chụp' } },
        { id: 'basic-cta', component: 'Button', props: { label: 'Đặt lịch gói này', variant: 'outline', className: 'w-full' } },
        {
          id: 'card-pro',
          component: 'Card',
          props: { title: 'Tiêu chuẩn', description: 'Gói cân bằng cho gia đình', variant: 'elevated' },
          children: ['pro-price', 'pro-f1', 'pro-f2', 'pro-f3', 'pro-cta'],
        },
        { id: 'pro-price', component: 'Text', props: { text: '4.500.000đ', size: '3xl', weight: 'semibold' } },
        { id: 'pro-f1', component: 'Text', props: { text: '✓ 2 concept chụp' } },
        { id: 'pro-f2', component: 'Text', props: { text: '✓ 4 giờ chụp' } },
        { id: 'pro-f3', component: 'Text', props: { text: '✓ Album in 20x30cm' } },
        { id: 'pro-cta', component: 'Button', props: { label: 'Đặt lịch gói này', variant: 'primary', className: 'w-full' } },
        {
          id: 'card-vip',
          component: 'Card',
          props: { title: 'Cao cấp', description: 'Trọn gói cho sự kiện lớn', variant: 'default' },
          children: ['vip-price', 'vip-f1', 'vip-f2', 'vip-f3', 'vip-f4', 'vip-f5', 'vip-cta'],
        },
        { id: 'vip-price', component: 'Text', props: { text: '8.000.000đ', size: '3xl', weight: 'semibold' } },
        { id: 'vip-f1', component: 'Text', props: { text: '✓ 3 concept chụp' } },
        { id: 'vip-f2', component: 'Text', props: { text: '✓ 6 giờ chụp' } },
        { id: 'vip-f3', component: 'Text', props: { text: '✓ 100 ảnh chỉnh sửa' } },
        { id: 'vip-f4', component: 'Text', props: { text: '✓ Video behind-the-scenes' } },
        { id: 'vip-f5', component: 'Text', props: { text: '✓ Hỗ trợ styling' } },
        { id: 'vip-cta', component: 'Button', props: { label: 'Đặt lịch gói này', variant: 'outline', className: 'w-full' } },
      ],
    },
  };

  await page.route('**/api/agent/chat', async (route) => {
    const body = [
      `data: ${JSON.stringify({ type: 'a2ui', payload: pricingSurface })}\n\n`,
      'data: [DONE]\n\n',
    ].join('');
    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body,
    });
  });

  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto('/');
  const prompt = page.getByPlaceholder('Nhắn tin hoặc hỏi điều bạn cần...');
  await prompt.fill('Tạo bảng giá 3 gói');
  await prompt.press('Enter');

  await expect(page.locator('[data-a2ui-id="card-basic"]')).toBeVisible();
  await expect(page.locator('[data-a2ui-id="card-vip"]')).toBeVisible();

  const metrics = await page.evaluate(() => {
    const rect = (id: string) => {
      const el = document.querySelector(`[data-a2ui-id="${id}"]`);
      if (!el) throw new Error(`Missing ${id}`);
      const box = el.getBoundingClientRect();
      return { top: box.top, bottom: box.bottom, height: box.height };
    };
    return {
      cards: [rect('card-basic'), rect('card-pro'), rect('card-vip')],
      prices: [rect('basic-price'), rect('pro-price'), rect('vip-price')],
      ctas: [rect('basic-cta'), rect('pro-cta'), rect('vip-cta')],
    };
  });

  // Equal card heights across the row
  expect(Math.abs(metrics.cards[0].height - metrics.cards[2].height)).toBeLessThanOrEqual(1);
  expect(Math.abs(metrics.cards[1].height - metrics.cards[2].height)).toBeLessThanOrEqual(1);
  // Top-aligned prices (not pushed down by mt-auto on shorter cards)
  expect(Math.abs(metrics.prices[0].top - metrics.prices[2].top)).toBeLessThanOrEqual(1);
  expect(Math.abs(metrics.prices[1].top - metrics.prices[2].top)).toBeLessThanOrEqual(1);
  // Bottom-aligned CTA buttons
  expect(Math.abs(metrics.ctas[0].bottom - metrics.ctas[2].bottom)).toBeLessThanOrEqual(1);
  expect(Math.abs(metrics.ctas[1].bottom - metrics.ctas[2].bottom)).toBeLessThanOrEqual(1);
});

test('w-full form fields fill an aligned Column without stretching other children', async ({ page }) => {
  const formSurface: A2UIMessage = {
    version: '1.0',
    createSurface: {
      surfaceId: 'column-form-width',
      catalogId: 'astryx-web-v1',
      title: 'Form Width',
      components: [
        { id: 'root', component: 'Container', props: { maxWidth: 'full' }, children: ['form-column', 'start-column'] },
        { id: 'form-column', component: 'Column', props: { align: 'start', gap: 'md' }, children: ['form-input', 'form-submit'] },
        { id: 'form-input', component: 'Input', props: { placeholder: 'Họ và tên', type: 'text', className: 'w-full' } },
        { id: 'form-submit', component: 'Button', props: { label: 'Gửi yêu cầu', variant: 'primary', className: 'w-full' } },
        { id: 'start-column', component: 'Column', props: { align: 'start', gap: 'md' }, children: ['start-input'] },
        { id: 'start-input', component: 'Input', props: { placeholder: 'Compact input', type: 'text' } },
      ],
    },
  };

  await page.route('**/api/agent/chat', async (route) => {
    const body = [
      `data: ${JSON.stringify({ type: 'a2ui', payload: formSurface })}\n\n`,
      'data: [DONE]\n\n',
    ].join('');
    await route.fulfill({
      status: 200,
      contentType: 'text/event-stream',
      body,
    });
  });

  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto('/');
  const prompt = page.getByPlaceholder('Nhắn tin hoặc hỏi điều bạn cần...');
  await prompt.fill('Tạo form đặt lịch');
  await prompt.press('Enter');
  await expect(page.locator('[data-a2ui-id="form-input"]')).toBeVisible();
  await expect(page.locator('[data-a2ui-id="form-submit"]')).toBeVisible();
  await expect(page.locator('[data-a2ui-id="start-input"]')).toBeVisible();

  const widths = await page.evaluate(() => {
    const width = (selector: string) => {
      const element = document.querySelector(selector);
      if (!element) throw new Error(`Missing ${selector}`);
      return element.getBoundingClientRect().width;
    };
    return {
      column: width('[data-a2ui-id="form-column"]'),
      input: width('[data-a2ui-id="form-input"]'),
      button: width('[data-a2ui-id="form-submit"]'),
      compact: width('[data-a2ui-id="start-input"]'),
    };
  });

  expect(widths.column).toBeGreaterThan(300);
  expect(Math.abs(widths.input - widths.column)).toBeLessThanOrEqual(1);
  expect(Math.abs(widths.button - widths.column)).toBeLessThanOrEqual(1);
  expect(widths.compact).toBeLessThan(widths.input * 0.75);
});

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

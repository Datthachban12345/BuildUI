import { A2UIComponentNode, ResponsiveGridColumns } from '../protocol/a2ui-types';
import constraints from '../../../../shared/a2ui-design-constraints.json' with { type: 'json' };

const fit = constraints.responsive.layoutFit;
const componentMinimumWidths = fit.componentMinimumWidthsPx as Record<string, number>;
const breakpoints = fit.breakpointMinWidthsPx;

export interface GridMinimumWidths {
  mobile: number;
  wide: number;
}

export function gridMinimumWidthForSurface(
  surfaceWidth: number,
  minimumWidths: GridMinimumWidths,
): number {
  return surfaceWidth < breakpoints.sm ? minimumWidths.mobile : minimumWidths.wide;
}

function descendants(
  nodeId: string,
  components: Record<string, A2UIComponentNode>,
  visited = new Set<string>(),
): A2UIComponentNode[] {
  const node = components[nodeId];
  if (!node || visited.has(nodeId)) return [];
  visited.add(nodeId);
  return [
    node,
    ...(node.children || []).flatMap((childId) => descendants(childId, components, visited)),
  ];
}

function contentMetrics(nodes: A2UIComponentNode[]) {
  let informationCount = 0;
  let longestText = 0;
  let componentWidth = 0;
  const visibleKeys: Record<string, string[]> = {
    Card: ['title', 'description'],
    Heading: ['text'],
    Text: ['text'],
    Image: ['alt'],
    Button: ['label'],
    Badge: ['label'],
    MetricsCard: ['label', 'value', 'change'],
    Chart: ['title'],
    DataTable: ['columns'],
    Progress: ['label'],
    Avatar: ['name'],
  };

  for (const node of nodes) {
    componentWidth = Math.max(componentWidth, componentMinimumWidths[node.component] || 0);
    for (const key of visibleKeys[node.component] || []) {
      const value = node.props?.[key];
      if (typeof value === 'string' && value.trim()) {
        informationCount += 1;
        longestText = Math.max(longestText, value.length);
      } else if (key === 'columns' && Array.isArray(value)) {
        informationCount += value.length;
      }
    }
  }
  return { informationCount, longestText, componentWidth };
}

function estimateGroupWidth(
  root: A2UIComponentNode,
  nodes: A2UIComponentNode[],
  surfaceWidth: number,
): number {
  const { informationCount, longestText, componentWidth } = contentMetrics(nodes);
  const surcharge = Math.min(
    fit.maxInfoSurchargePx,
    Math.max(0, informationCount - 2) * fit.additionalInfoWidthPx,
  ) + (longestText > fit.longTextCharacters ? fit.longTextWidthPx : 0);
  const hasCard = nodes.some((node) => node.component === 'Card');
  let padding = 0;
  if (hasCard) {
    if (surfaceWidth < breakpoints.sm) {
      padding = fit.cardPaddingXPx.mobile;
    } else {
      const card = nodes.find((node) => node.component === 'Card');
      const compact = card?.props?.variant === 'soft' || card?.props?.variant === 'outline';
      padding = compact ? fit.cardPaddingXPx.compactWide : fit.cardPaddingXPx.wide;
    }
  } else if (['MetricsCard', 'Chart', 'DataTable'].includes(root.component)) {
    padding = surfaceWidth < breakpoints.sm ? 16 : 24;
  }
  return Math.max(fit.minimumContentWidthPx, componentWidth) + surcharge + (padding * 2);
}

function estimateItemWidth(
  nodeId: string,
  components: Record<string, A2UIComponentNode>,
  surfaceWidth: number,
): number {
  const nodes = descendants(nodeId, components);
  const cards = nodes.filter((node) => node.component === 'Card');
  if (cards.length) {
    return Math.max(...cards.map((card) =>
      estimateGroupWidth(card, descendants(card.id, components), surfaceWidth),
    ));
  }
  const root = components[nodeId];
  return root ? estimateGroupWidth(root, nodes, surfaceWidth) : fit.minimumContentWidthPx;
}

export function estimateGridMinimumWidths(
  grid: A2UIComponentNode,
  components: Record<string, A2UIComponentNode>,
): GridMinimumWidths {
  const children = grid.children || [];
  return {
    mobile: Math.max(
      fit.minimumContentWidthPx,
      ...children.map((childId) => estimateItemWidth(
        childId,
        components,
        fit.referenceSurfaceWidthsPx.base,
      )),
    ),
    wide: Math.max(
      fit.minimumContentWidthPx,
      ...children.map((childId) => estimateItemWidth(
        childId,
        components,
        fit.referenceSurfaceWidthsPx.sm,
      )),
    ),
  };
}

export function resolveGridColumnCount(
  columns: ResponsiveGridColumns | number | { base?: number; sm?: number; md?: number; lg?: number },
  surfaceWidth: number,
  gridWidth: number,
  gap: number,
  minimumItemWidth: number,
): number {
  let requested = typeof columns === 'number' ? columns : columns.base || 1;
  if (surfaceWidth >= breakpoints.sm && typeof columns !== 'number' && columns.sm) requested = columns.sm;
  if (surfaceWidth >= breakpoints.md && typeof columns !== 'number' && columns.md) requested = columns.md;
  if (surfaceWidth >= breakpoints.lg && typeof columns !== 'number' && columns.lg) requested = columns.lg;
  const fits = Math.max(1, Math.floor((gridWidth + gap) / (minimumItemWidth + gap)));
  return Math.max(1, Math.min(requested, fits));
}

import React from 'react';
import { Image as ImageIcon } from 'lucide-react';
import { twMerge } from 'tailwind-merge';
import { A2UIComponentNode } from '../../a2ui/protocol/a2ui-types';
import {
  gridMinimumWidthForSurface,
  resolveGridColumnCount,
} from '../../a2ui/renderer/responsive-grid-layout';
import catalog from '../../../../shared/a2ui-catalog.json';

interface AstryxComponentProps {
  node: A2UIComponentNode;
  children?: React.ReactNode;
  dataModel: Record<string, any>;
  onAction?: (actionName: string, payload?: any, componentId?: string) => void;
  onUpdateDataModel?: (path: string, value: any) => void;
  activeModalId?: string | null;
  gridMinimumWidths?: { mobile: number; wide: number };
}

const componentClasses = (node: A2UIComponentNode, ...structural: string[]) =>
  twMerge(
    typeof node.props?.className === 'string' ? node.props.className : '',
    ...structural,
  );

/** Tailwind spacing step is 0.25rem; only 4px-based tokens reach the renderer. */
const SPACING_STEP_REM = 0.25;

/**
 * Reads a model's vertical padding token so the renderer can compress it on
 * narrow surfaces instead of inheriting desktop-scale section rhythm.
 */
function mobileSectionPadding(node: A2UIComponentNode): string | undefined {
  const className = typeof node.props?.className === 'string' ? node.props.className : '';
  if (!className) return undefined;
  let largest = 0;
  for (const token of className.split(/\s+/)) {
    const match = /^(?:py|pt|pb)-(\d+)$/.exec(token);
    if (match) largest = Math.max(largest, Number(match[1]));
  }
  if (!largest) return undefined;
  return `${largest * SPACING_STEP_REM}rem`;
}

export const AstryxContainer: React.FC<AstryxComponentProps> = ({ node, children }) => {
  const maxWidthMap: Record<string, string> = {
    sm: 'max-w-screen-sm',
    md: 'max-w-screen-md',
    lg: 'max-w-screen-lg',
    xl: 'max-w-7xl',
    full: 'max-w-none',
  };
  const maxWidth = typeof node.props?.maxWidth === 'string' ? node.props.maxWidth : '';
  const maxW = maxWidth ? maxWidthMap[maxWidth] || maxWidthMap.xl : '';
  const paddingX = typeof node.props?.paddingX === 'string' ? node.props.paddingX : '';
  return (
    <div
      className={componentClasses(node, 'mx-auto w-full', maxW)}
      data-a2ui-component="Container"
      data-a2ui-pad={paddingX || undefined}
      style={{
        '--a2ui-pad-yt': mobileSectionPadding(node),
        '--a2ui-pad-yb': mobileSectionPadding(node),
      } as React.CSSProperties}
      data-a2ui-id={node.id}
    >
      {children}
    </div>
  );
};

export const AstryxColumn: React.FC<AstryxComponentProps> = ({ node, children }) => {
  const justifyMap: Record<string, string> = {
    start: 'justify-start',
    center: 'justify-center',
    end: 'justify-end',
    between: 'justify-between',
    around: 'justify-around',
  };
  const alignMap: Record<string, string> = {
    start: 'items-start',
    center: 'items-center',
    end: 'items-end',
  };
  const gapMap: Record<string, string> = {
    sm: 'gap-3',
    md: 'gap-4',
    lg: 'gap-8',
  };
  const align = node.props?.align;
  return (
    <div
      className={componentClasses(
        node,
        'flex flex-col min-w-0',
        justifyMap[node.props?.justify || 'start'] || 'justify-start',
        align ? alignMap[align] || '' : 'items-start',
        gapMap[node.props?.gap || 'md'] || 'gap-4',
      )}
      data-a2ui-component="Column"
      data-a2ui-justify={node.props?.justify || 'start'}
      data-a2ui-id={node.id}
    >
      {children}
    </div>
  );
};

export const AstryxRow: React.FC<AstryxComponentProps> = ({ node, children }) => {
  const justifyMap: Record<string, string> = {
    start: 'justify-start',
    center: 'justify-center',
    end: 'justify-end',
    between: 'justify-between',
    around: 'justify-around',
  };
  const alignMap: Record<string, string> = {
    start: 'items-start',
    center: 'items-center',
    end: 'items-end',
  };
  const gapMap: Record<string, string> = {
    sm: 'gap-3',
    md: 'gap-4',
    lg: 'gap-8',
  };
  const justify = justifyMap[node.props?.justify || 'start'] || 'justify-start';
  const align = alignMap[node.props?.align || 'center'] || 'items-center';
  const gap = gapMap[node.props?.gap || 'md'] || 'gap-4';

  return (
    <div
      className={componentClasses(node, 'flex flex-wrap min-w-0', justify, align, gap)}
      data-a2ui-component="Row"
      data-a2ui-id={node.id}
    >
      {children}
    </div>
  );
};

export const AstryxGrid: React.FC<AstryxComponentProps> = ({
  node,
  children,
  gridMinimumWidths,
}) => {
  const requestedCols = node.props?.cols ?? 3;
  const isValidCols = (value: unknown): value is number =>
    typeof value === 'number' && Number.isInteger(value) && value >= 1 && value <= 4;
  const responsiveCols: Record<string, number> = {};
  if (typeof requestedCols === 'number') {
    // A scalar is intentionally non-responsive: preserve the agent's exact
    // column count at every surface width. Responsive pages must use a map.
    const cols = isValidCols(requestedCols) ? requestedCols : 1;
    responsiveCols.base = cols;
  } else if (requestedCols && typeof requestedCols === 'object') {
    // Responsive maps are mobile-first. Omitted breakpoints inherit the last
    // declared value through CSS container-query ordering.
    responsiveCols.base = isValidCols(requestedCols.base) ? requestedCols.base : 1;
    for (const breakpoint of ['sm', 'md', 'lg']) {
      const value = requestedCols[breakpoint as keyof typeof requestedCols];
      if (isValidCols(value)) responsiveCols[breakpoint] = value;
    }
  } else {
    responsiveCols.base = 1;
  }
  const gapMap: Record<string, string> = { sm: 'gap-3', md: 'gap-6', lg: 'gap-8' };
  const gapCls = gapMap[node.props?.gap || 'md'] || gapMap.md;
  const gridRef = React.useRef<HTMLDivElement>(null);
  const colsBase = responsiveCols.base || 1;
  const colsSm = responsiveCols.sm;
  const colsMd = responsiveCols.md;
  const colsLg = responsiveCols.lg;
  const minMobile = gridMinimumWidths?.mobile || 112;
  const minWide = gridMinimumWidths?.wide || 112;

  React.useLayoutEffect(() => {
    const grid = gridRef.current;
    if (!grid) return undefined;

    const updateColumns = () => {
      const style = getComputedStyle(grid);
      const width = grid.clientWidth
        - (Number.parseFloat(style.paddingLeft) || 0)
        - (Number.parseFloat(style.paddingRight) || 0);
      const surfaceWidth = grid.closest<HTMLElement>('[data-a2ui-surface-scope]')?.clientWidth || width;
      const gap = Number.parseFloat(style.columnGap) || 0;
      const minimum = gridMinimumWidthForSurface(surfaceWidth, {
        mobile: minMobile,
        wide: minWide,
      });
      const effectiveColumns = resolveGridColumnCount(
        { base: colsBase, sm: colsSm, md: colsMd, lg: colsLg },
        surfaceWidth,
        width,
        gap,
        minimum,
      );
      grid.style.setProperty('--a2ui-cols-runtime', String(effectiveColumns));
    };

    updateColumns();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', updateColumns);
      return () => {
        window.removeEventListener('resize', updateColumns);
        grid.style.removeProperty('--a2ui-cols-runtime');
      };
    }
    const observer = new ResizeObserver(updateColumns);
    observer.observe(grid);
    const surface = grid.closest<HTMLElement>('[data-a2ui-surface-scope]');
    if (surface) observer.observe(surface);
    return () => {
      observer.disconnect();
      grid.style.removeProperty('--a2ui-cols-runtime');
    };
  }, [colsBase, colsSm, colsMd, colsLg, minMobile, minWide]);

  return (
    <div
      ref={gridRef}
      className={componentClasses(node, 'grid w-full min-w-0', gapCls)}
      data-a2ui-component="Grid"
      data-a2ui-cols-base={responsiveCols.base || 1}
      data-a2ui-grid-sm={responsiveCols.sm || undefined}
      data-a2ui-grid-md={responsiveCols.md || undefined}
      data-a2ui-grid-lg={responsiveCols.lg || undefined}
      style={{ '--a2ui-cols-base': String(responsiveCols.base || 1) } as React.CSSProperties}
      data-a2ui-id={node.id}
    >
      {children}
    </div>
  );
};

export const AstryxHeading: React.FC<AstryxComponentProps> = ({ node }) => {
  const requestedLevel = Number(node.props?.level);
  const level = [1, 2, 3, 4].includes(requestedLevel) ? requestedLevel : 2;
  const text = typeof node.props?.text === 'string' ? node.props.text : '';
  const Tag = `h${level}` as keyof JSX.IntrinsicElements;
  // Typography size is renderer-owned: the semantic scale/level is resolved in
  // a2ui.css against the surface width, never against the browser viewport.
  const toneStyles: Record<string, string> = {
    default: level === 1 ? 'text-zinc-950' : 'text-zinc-900',
    muted: 'text-zinc-600',
    accent: 'text-blue-700',
    inverse: 'text-white',
  };
  const alignStyles: Record<string, string> = {
    left: 'text-left',
    center: 'text-center',
    right: 'text-right',
  };
  const scale = typeof node.props?.scale === 'string' ? node.props.scale : '';
  const tone = typeof node.props?.tone === 'string' ? node.props.tone : 'default';
  const align = typeof node.props?.align === 'string' ? node.props.align : 'left';
  const weight = typeof node.props?.weight === 'string' ? node.props.weight : '';
  const weightStyles: Record<string, string> = {
    normal: 'font-normal',
    medium: 'font-medium',
    semibold: 'font-semibold',
    bold: 'font-bold',
  };
  return (
    <Tag
      data-a2ui-component="Heading"
      data-a2ui-heading-level={level}
      data-a2ui-scale={scale || undefined}
      className={componentClasses(
        node,
        'font-semibold tracking-tight leading-tight',
        weightStyles[weight] || '',
        toneStyles[tone] || toneStyles.default,
        alignStyles[align] || alignStyles.left,
      )}
      data-a2ui-id={node.id}
    >
      {text}
    </Tag>
  );
};

export const AstryxText: React.FC<AstryxComponentProps> = ({ node }) => {
  const toneStyles: Record<string, string> = {
    default: 'text-zinc-700',
    muted: 'text-zinc-600',
    accent: 'text-blue-700',
    inverse: 'text-white',
  };
  const weightStyles: Record<string, string> = {
    normal: 'font-normal',
    medium: 'font-medium',
    semibold: 'font-semibold',
  };
  const alignStyles: Record<string, string> = {
    left: 'text-left',
    center: 'text-center',
    right: 'text-right',
  };
  const size = typeof node.props?.size === 'string' ? node.props.size : 'base';
  const weight = typeof node.props?.weight === 'string' ? node.props.weight : 'normal';
  const tone = typeof node.props?.tone === 'string' ? node.props.tone : 'muted';
  const align = typeof node.props?.align === 'string' ? node.props.align : 'left';
  return (
    <p
      data-a2ui-component="Text"
      data-a2ui-size={size}
      className={componentClasses(
        node,
        weightStyles[weight] || 'font-normal',
        toneStyles[tone] || toneStyles.muted,
        alignStyles[align] || alignStyles.left,
        'leading-relaxed',
      )}
      data-a2ui-id={node.id}
    >
      {typeof node.props?.text === 'string' ? node.props.text : ''}
    </p>
  );
};

export const AstryxButton: React.FC<AstryxComponentProps> = ({ node, onAction }) => {
  const variant = node.props?.variant || 'primary';
  const size = node.props?.size || 'md';

  // Apple-grade Button Styling: crisp black primary, clean borders, smooth hover scale
  const variants: Record<string, string> = {
    primary: 'bg-zinc-900 text-white hover:bg-black font-medium shadow-[0_2px_8px_rgba(0,0,0,0.12)] active:scale-[0.98]',
    secondary: 'bg-zinc-100 text-zinc-900 hover:bg-zinc-200/80 font-medium active:scale-[0.98]',
    outline: 'border border-zinc-300 text-zinc-800 hover:border-zinc-400 hover:bg-zinc-50/80 font-medium active:scale-[0.98]',
    ghost: 'text-zinc-600 hover:text-zinc-950 hover:bg-zinc-100/80 font-medium active:scale-[0.98]',
  };
  const sizes: Record<string, string> = {
    sm: 'px-3 py-2 text-xs rounded-full',
    md: 'px-5 py-3 text-sm rounded-full',
    lg: 'px-7 py-4 text-base rounded-full',
  };

  const handleClick = () => {
    if (onAction && node.props?.action) {
      onAction(node.props.action, node.props?.actionPayload, node.id);
    }
  };

  return (
    <button
      onClick={handleClick}
      className={componentClasses(node, 'transition-all duration-200 cursor-pointer inline-flex items-center justify-center', variants[variant] || variants.primary, sizes[size] || sizes.md)}
      data-a2ui-component="Button"
      data-a2ui-id={node.id}
    >
      {node.props?.label || 'Button'}
    </button>
  );
};

export const AstryxCard: React.FC<AstryxComponentProps> = ({ node, children, activeModalId }) => {
  const variants: Record<string, string> = {
    default: 'rounded-2xl p-7 border border-zinc-200/90 bg-white shadow-sm hover:shadow-lg transition-all duration-300',
    soft: 'rounded-2xl p-6 border border-zinc-100 bg-zinc-50',
    outline: 'rounded-2xl p-6 border border-zinc-300 bg-white',
    elevated: 'rounded-2xl p-7 border border-zinc-200 bg-white shadow-md hover:shadow-xl transition-shadow duration-300',
  };
  const variant = node.props?.variant || 'default';
  const isModal = typeof node.props?.className === 'string' && /(?:^|\s)fixed(?:\s|$)/.test(node.props.className);
  const modalVisibility = isModal
    ? activeModalId === node.id ? 'flex' : 'hidden'
    : '';
  return (
    <div
      className={componentClasses(node, 'h-full flex min-w-0 flex-col', variants[variant] || variants.default, modalVisibility)}
      data-a2ui-component="Card"
      data-a2ui-id={node.id}
    >
      {node.props?.title && (
        <h3 className="mb-2 line-clamp-2 text-lg font-semibold tracking-tight text-zinc-900">{node.props.title}</h3>
      )}
      {node.props?.description && (
        <p className="mb-4 line-clamp-3 text-sm font-normal leading-relaxed text-zinc-600">{node.props.description}</p>
      )}
      {React.Children.count(children) > 0 && (
        <div data-a2ui-card-body="" className="flex w-full flex-1 flex-col gap-3">
          {children}
        </div>
      )}
    </div>
  );
};

export const AstryxBadge: React.FC<AstryxComponentProps> = ({ node }) => {
  const variants: Record<string, string> = {
    default: 'bg-zinc-100 text-zinc-800 border-zinc-200',
    success: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    warning: 'bg-amber-50 text-amber-800 border-amber-300',
    danger: 'bg-rose-50 text-rose-700 border-rose-200',
  };
  return (
    <span
      className={componentClasses(node, 'inline-flex items-center px-3 py-1 rounded-full text-xs font-medium tracking-wide uppercase border', variants[node.props?.variant || 'default'] || variants.default)}
      data-a2ui-id={node.id}
    >
      {node.props?.label || ''}
    </span>
  );
};

function readDataPath(dataModel: Record<string, any>, path: unknown): any {
  if (typeof path !== 'string' || !path) return undefined;
  return path
    .replace(/^\//, '')
    .split(/[./]/)
    .filter(Boolean)
    .reduce((current, key) => current?.[key], dataModel);
}

export const AstryxInput: React.FC<AstryxComponentProps> = ({ node, dataModel, onUpdateDataModel }) => {
  const inputType = typeof node.props?.type === 'string' ? node.props.type : 'text';
  const dataPath = node.props?.dataPath;
  const modelValue = readDataPath(dataModel, dataPath);
  const [localValue, setLocalValue] = React.useState<string | number | boolean>('');
  const isCheckbox = inputType === 'checkbox';
  const value = modelValue === undefined ? localValue : modelValue;

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const next = isCheckbox ? e.target.checked : e.target.value;
    setLocalValue(next);
    if (typeof dataPath === 'string' && dataPath && onUpdateDataModel) {
      onUpdateDataModel(dataPath, next);
    }
  };

  return (
    <input
      type={inputType}
      checked={isCheckbox ? Boolean(value) : undefined}
      value={isCheckbox ? undefined : String(value ?? '')}
      onChange={handleChange}
      placeholder={node.props?.placeholder || ''}
      className={componentClasses(node, 'w-full bg-zinc-50 border border-zinc-200 focus:border-zinc-400 focus:bg-white focus:ring-4 focus:ring-zinc-100 rounded-xl px-4 py-3 text-sm text-zinc-900 placeholder-zinc-400 outline-none transition duration-200')}
      data-a2ui-component="Input"
      data-a2ui-id={node.id}
    />
  );
};

export const AstryxMetricsCard: React.FC<AstryxComponentProps> = ({ node }) => {
  const trend = node.props?.trend;
  return (
    <div className={componentClasses(node, 'bg-white border border-zinc-200/90 rounded-2xl p-6 shadow-[0_2px_10px_rgba(0,0,0,0.03)]')} data-a2ui-id={node.id}>
      <div className="text-xs uppercase tracking-wider text-zinc-500 font-medium mb-2">{node.props?.label || 'Metric'}</div>
      <div className="text-3xl font-semibold text-zinc-950 tracking-tight">{node.props?.value || '0'}</div>
      {node.props?.change && (
        <div className={`inline-flex items-center gap-1 text-xs mt-3 font-medium px-2 py-1 rounded-full ${
          trend === 'up' ? 'text-emerald-700 bg-emerald-50 border border-emerald-200/60' : 'text-rose-700 bg-rose-50 border border-rose-200/60'
        }`}>
          {trend === 'up' ? '↑' : '↓'} {node.props.change}
        </div>
      )}
    </div>
  );
};

export const AstryxProgress: React.FC<AstryxComponentProps> = ({ node }) => {
  const rawValue = Number(node.props?.value);
  const value = Number.isFinite(rawValue) ? Math.max(0, Math.min(100, rawValue)) : 0;
  const tone = node.props?.tone;
  const fillClass = tone === 'success'
    ? 'bg-emerald-700'
    : tone === 'accent'
      ? 'bg-blue-700'
      : 'bg-zinc-900';
  return (
    <div className={componentClasses(node, 'w-full space-y-2')} data-a2ui-id={node.id}>
      {(node.props?.label || node.props?.value !== undefined) && (
        <div className="flex items-center justify-between gap-3 text-xs">
          <span className="text-zinc-600">{node.props?.label || 'Tiến độ'}</span>
          <span className="font-medium tabular-nums text-zinc-800">{value}%</span>
        </div>
      )}
      <div
        className="h-2 w-full overflow-hidden rounded-full bg-zinc-100"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={value}
        aria-label={node.props?.label || 'Tiến độ'}
      >
        <div className={`h-full rounded-full transition-all duration-300 ${fillClass}`} style={{ width: `${value}%` }} />
      </div>
    </div>
  );
};

export const AstryxAvatar: React.FC<AstryxComponentProps> = ({ node }) => {
  const name = String(node.props?.name || node.props?.initials || '');
  const initials = String(node.props?.initials || name.split(/\s+/).slice(0, 2).map((part) => part[0]).join('')).slice(0, 2).toUpperCase();
  return (
    <span
      className={componentClasses(node, 'inline-flex h-8 w-8 items-center justify-center rounded-full border border-white bg-zinc-200 text-[10px] font-semibold text-zinc-700')}
      role="img"
      aria-label={name}
      title={name}
      data-a2ui-id={node.id}
    >
      {initials}
    </span>
  );
};

export const AstryxChart: React.FC<AstryxComponentProps> = ({ node, dataModel }) => {
  const dataPath = typeof node.props?.dataPath === 'string' ? node.props.dataPath : '';
  const labelKey = typeof node.props?.labelKey === 'string' ? node.props.labelKey : '';
  const valueKey = typeof node.props?.valueKey === 'string' ? node.props.valueKey : '';
  const rows = Array.isArray(dataModel[dataPath])
    ? dataModel[dataPath].filter((row: Record<string, unknown>) =>
        row && typeof row === 'object' &&
        (typeof row[labelKey] === 'string' || typeof row[labelKey] === 'number') &&
        typeof row[valueKey] === 'number' && Number.isFinite(row[valueKey]) && row[valueKey] >= 0)
    : [];
  const title = String(node.props?.title || 'Biểu đồ');

  if (!rows.length) {
    return (
      <section className={componentClasses(node, 'w-full rounded-2xl border border-zinc-200 bg-white p-5')} data-a2ui-id={node.id}>
        <h3 className="text-sm font-semibold text-zinc-900">{title}</h3>
        <p className="mt-4 text-xs text-zinc-500">Chưa có dữ liệu biểu đồ.</p>
      </section>
    );
  }

  const colors = ['#18181b', '#3f3f46', '#71717a', '#a1a1aa', '#d4d4d8'];
  const values = rows.map((row: Record<string, number | string>) => Number(row[valueKey]));
  const total = values.reduce((sum: number, value: number) => sum + value, 0);

  return (
    <section className={componentClasses(node, 'w-full min-w-0 rounded-2xl border border-zinc-200 bg-white p-5')} data-a2ui-id={node.id}>
      <h3 className="text-sm font-semibold text-zinc-900">{title}</h3>
      {node.props?.chartType === 'donut' ? (
        <div className="mt-5 grid grid-cols-1 items-center gap-5 sm:grid-cols-2">
          <svg viewBox="0 0 160 160" className="mx-auto h-40 w-40" role="img" aria-label={title}>
            {(() => {
              const radius = 54;
              const circumference = 2 * Math.PI * radius;
              let offset = 0;
              return values.map((value: number, index: number) => {
                const length = total > 0 ? (value / total) * circumference : 0;
                const circle = (
                  <circle
                    key={`${String(rows[index][labelKey])}-${index}`}
                    cx="80"
                    cy="80"
                    r={radius}
                    fill="none"
                    stroke={colors[index % colors.length]}
                    strokeWidth="28"
                    strokeDasharray={`${length} ${circumference - length}`}
                    strokeDashoffset={-offset}
                    transform="rotate(-90 80 80)"
                  />
                );
                offset += length;
                return circle;
              });
            })()}
            <text x="80" y="77" textAnchor="middle" className="fill-zinc-900 text-xl font-semibold">{total}</text>
            <text x="80" y="96" textAnchor="middle" className="fill-zinc-500 text-[9px]">Công việc</text>
          </svg>
          <ul className="space-y-3">
            {rows.map((row: Record<string, string | number>, index: number) => (
              <li key={`${String(row[labelKey])}-${index}`} className="flex items-center justify-between gap-3 text-xs">
                <span className="flex min-w-0 items-center gap-2 text-zinc-600">
                  <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ backgroundColor: colors[index % colors.length] }} />
                  <span className="truncate">{String(row[labelKey])}</span>
                </span>
                <span className="font-medium tabular-nums text-zinc-900">{Number(row[valueKey])}</span>
              </li>
            ))}
          </ul>
        </div>
      ) : (
        <div className="mt-5 w-full">
          <svg viewBox={`0 0 ${Math.max(300, rows.length * 72)} 220`} className="h-52 w-full overflow-visible" role="img" aria-label={title} preserveAspectRatio="xMidYMid meet">
            {[0, 1, 2, 3].map((line) => {
              const y = 176 - line * 48;
              return <line key={line} x1="24" x2={Math.max(276, rows.length * 72 - 12)} y1={y} y2={y} stroke="#e4e4e7" strokeDasharray="3 4" />;
            })}
            {rows.map((row: Record<string, string | number>, index: number) => {
              const chartWidth = Math.max(300, rows.length * 72);
              const slotWidth = (chartWidth - 48) / rows.length;
              const barHeight = total > 0 ? Math.max(2, (Number(row[valueKey]) / Math.max(...values, 1)) * 144) : 0;
              const x = 24 + index * slotWidth + slotWidth * 0.22;
              const width = slotWidth * 0.56;
              return (
                <g key={`${String(row[labelKey])}-${index}`}>
                  <rect x={x} y={176 - barHeight} width={width} height={barHeight} rx="6" fill={colors[index % colors.length]} />
                  <text x={x + width / 2} y={Math.max(22, 166 - barHeight)} textAnchor="middle" className="fill-zinc-700 text-[10px]">{Number(row[valueKey])}</text>
                  <text x={x + width / 2} y="198" textAnchor="middle" className="fill-zinc-500 text-[9px]">{String(row[labelKey])}</text>
                </g>
              );
            })}
          </svg>
        </div>
      )}
    </section>
  );
};

export const AstryxDataTable: React.FC<AstryxComponentProps> = ({ node, dataModel }) => {
  const [search, setSearch] = React.useState('');
  const [sortKey, setSortKey] = React.useState<string | null>(null);
  const [sortAsc, setSortAsc] = React.useState(true);
  const [page, setPage] = React.useState(1);

  const dataPath = node.props?.dataPath;
  const pageSize: number = Number(node.props?.pageSize) || 5;

  let records: any[] = [];
  if (dataPath && Array.isArray(dataModel[dataPath])) {
    records = dataModel[dataPath];
  } else if (Array.isArray(node.props?.data)) {
    records = node.props.data;
  }

  if (search) {
    const q = search.toLowerCase();
    records = records.filter(r => Object.values(r).some(v => String(v).toLowerCase().includes(q)));
  }

  if (sortKey) {
    records = [...records].sort((a, b) => {
      const av = a[sortKey], bv = b[sortKey];
      if (av < bv) return sortAsc ? -1 : 1;
      if (av > bv) return sortAsc ? 1 : -1;
      return 0;
    });
  }

  // Pagination is fully client-side (60fps, no server round-trip).
  const totalPages = Math.max(1, Math.ceil(records.length / pageSize));
  const safePage = Math.min(page, totalPages);
  const pagedRecords = records.slice((safePage - 1) * pageSize, safePage * pageSize);

  const columns: Array<{ key: string; title: string; sortable?: boolean; type?: string }> = node.props?.columns || [];

  return (
    <div className={componentClasses(node, 'space-y-4')} data-a2ui-component="DataTable" data-a2ui-id={node.id}>
      {node.props?.searchable && (
        <input
          type="text"
          value={search}
          onChange={(e) => { setSearch(e.target.value); setPage(1); }}
          placeholder="Lọc dữ liệu..."
          className="w-full bg-zinc-50 border border-zinc-200 rounded-xl px-4 py-2 text-xs text-zinc-900 outline-none focus:border-zinc-400 focus:bg-white placeholder-zinc-400 transition"
        />
      )}
      <div className="overflow-x-auto rounded-xl border border-zinc-200 bg-white shadow-sm">
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b border-zinc-200 bg-zinc-50/80">
              {columns.map(col => (
                <th
                  key={col.key}
                  onClick={() => {
                    if (col.sortable) {
                      if (sortKey === col.key) setSortAsc(!sortAsc);
                      else { setSortKey(col.key); setSortAsc(true); }
                      setPage(1);
                    }
                  }}
                  className={`px-4 py-4 text-left font-medium text-zinc-600 uppercase tracking-wider ${col.sortable ? 'cursor-pointer hover:text-zinc-900 select-none' : ''}`}
                >
                  {col.title}
                  {sortKey === col.key && <span className="ml-1 text-zinc-900">{sortAsc ? '↑' : '↓'}</span>}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-100">
            {pagedRecords.map((row, i) => (
              <tr key={i} className="hover:bg-zinc-50/70 transition">
                {columns.map(col => (
                  <td key={col.key} className="px-4 py-4 text-zinc-700 font-normal">
                    {col.type === 'badge' ? (
                      <span className="px-2 py-1 rounded-full text-[11px] font-medium bg-zinc-100 text-zinc-800 border border-zinc-200">
                        {row[col.key]}
                      </span>
                    ) : (
                      String(row[col.key] ?? '')
                    )}
                  </td>
                ))}
              </tr>
            ))}
            {pagedRecords.length === 0 && (
              <tr><td colSpan={columns.length} className="text-center py-10 text-zinc-400">Không tìm thấy dữ liệu</td></tr>
            )}
          </tbody>
        </table>
      </div>
      {totalPages > 1 && (
        <div className="flex items-center justify-between text-xs text-zinc-500">
          <span>
            {(safePage - 1) * pageSize + 1}–{Math.min(safePage * pageSize, records.length)} / {records.length} bản ghi
          </span>
          <div className="flex items-center gap-2">
            <button
              onClick={() => setPage(p => Math.max(1, p - 1))}
              disabled={safePage === 1}
              className="px-3 py-2 rounded-full border border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50 disabled:opacity-40 disabled:cursor-not-allowed transition"
            >
              Trước
            </button>
            <span className="px-2 font-medium text-zinc-700">{safePage} / {totalPages}</span>
            <button
              onClick={() => setPage(p => Math.min(totalPages, p + 1))}
              disabled={safePage === totalPages}
              className="px-3 py-2 rounded-full border border-zinc-200 bg-white text-zinc-700 hover:bg-zinc-50 disabled:opacity-40 disabled:cursor-not-allowed transition"
            >
              Sau
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

export const AstryxImage: React.FC<AstryxComponentProps> = ({ node }) => {
  const rawSrc = typeof node.props?.src === 'string' ? node.props.src.trim() : '';
  const isHttpUrl = /^https?:\/\//i.test(rawSrc);
  const isRelativePath = /^(?!\/\/)(?:\/|\.\/|\.\.\/)/.test(rawSrc);
  const src = isHttpUrl || isRelativePath ? rawSrc : '';
  const alt = String(node.props?.alt || '');
  const ratio = node.props?.ratio;
  const ratioCls = ratio === 'wide'
    ? 'aspect-[2/1]'
    : ratio === 'tall'
      ? 'aspect-[3/4]'
      : ratio === 'square'
        ? 'aspect-square'
        : 'aspect-video';
  const fitStyles: Record<string, string> = {
    cover: 'object-cover',
    contain: 'object-contain',
  };
  const positionStyles: Record<string, string> = {
    center: 'object-center',
    top: 'object-top',
    bottom: 'object-bottom',
    left: 'object-left',
    right: 'object-right',
  };
  const fit = typeof node.props?.fit === 'string' ? node.props.fit : 'cover';
  const position = typeof node.props?.position === 'string' ? node.props.position : 'center';
  const [imageFailed, setImageFailed] = React.useState(false);
  React.useEffect(() => setImageFailed(false), [src]);
  if (src && !imageFailed) {
    return (
      <div
        className={componentClasses(node, 'overflow-hidden rounded-2xl border border-zinc-200 bg-zinc-50', ratioCls)}
        data-a2ui-component="Image"
        data-a2ui-id={node.id}
      >
        <img
          src={src}
          alt={alt}
          className={twMerge(
            'h-full w-full',
            fitStyles[fit] || fitStyles.cover,
            positionStyles[position] || positionStyles.center,
          )}
          loading="lazy"
          onError={() => setImageFailed(true)}
        />
      </div>
    );
  }
  // No src: Apple-style placeholder tile so layouts with image slots stay balanced.
  return (
    <div
      className={componentClasses(node, 'flex items-center justify-center rounded-2xl border border-zinc-200 bg-zinc-100', ratioCls)}
      data-a2ui-component="Image"
      data-a2ui-id={node.id}
    >
      <ImageIcon className="h-6 w-6 text-zinc-400" aria-hidden />
      {alt && <span className="ml-3 text-xs font-medium text-zinc-500">{alt}</span>}
    </div>
  );
};

export const AstryxFallbackComponent: React.FC<{ node: A2UIComponentNode }> = ({ node }) => {
  return (
    <div className="p-4 rounded-xl border border-dashed border-amber-300 bg-amber-50 text-xs text-amber-800 font-mono" data-a2ui-id={node.id}>
      ⚠ Component &lt;{node.component}&gt; is not registered in Astryx Catalog.
    </div>
  );
};

type AstryxComponentName = keyof typeof catalog.components;

export const ASTRYX_REGISTRY: Record<AstryxComponentName, React.FC<AstryxComponentProps>> = {
  Container: AstryxContainer,
  Row: AstryxRow,
  Column: AstryxColumn,
  Grid: AstryxGrid,
  Heading: AstryxHeading,
  Text: AstryxText,
  Button: AstryxButton,
  Card: AstryxCard,
  Badge: AstryxBadge,
  Input: AstryxInput,
  MetricsCard: AstryxMetricsCard,
  DataTable: AstryxDataTable,
  Image: AstryxImage,
  Chart: AstryxChart,
  Progress: AstryxProgress,
  Avatar: AstryxAvatar,
};

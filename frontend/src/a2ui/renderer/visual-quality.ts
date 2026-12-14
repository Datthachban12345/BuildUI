export interface VisualQualityCategory {
  name: string;
  score: number;
  finding: string;
}

export interface VisualQualityReport {
  overall: number;
  categories: VisualQualityCategory[];
  viewport: 'desktop' | 'tablet' | 'mobile';
  measuredAt: number;
}

function clamp(value: number, minimum = 0, maximum = 100): number {
  return Math.max(minimum, Math.min(maximum, value));
}

function luminance(color: string): number | null {
  const match = color.match(/rgba?\(([^)]+)\)/);
  if (!match) return null;
  const channels = match[1].split(',').map((value) => Number.parseFloat(value));
  if (channels.length < 3 || channels.some((value) => !Number.isFinite(value))) return null;
  const linear = channels.slice(0, 3).map((channel) => {
    const normalized = channel / 255;
    return normalized <= 0.03928
      ? normalized / 12.92
      : ((normalized + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

function contrastRatio(foreground: string, background: string): number | null {
  const foregroundLum = luminance(foreground);
  const backgroundLum = luminance(background);
  if (foregroundLum === null || backgroundLum === null) return null;
  const lighter = Math.max(foregroundLum, backgroundLum);
  const darker = Math.min(foregroundLum, backgroundLum);
  return (lighter + 0.05) / (darker + 0.05);
}

function effectiveBackground(element: HTMLElement): string {
  let current: HTMLElement | null = element;
  while (current) {
    const background = getComputedStyle(current).backgroundColor;
    if (background && background !== 'rgba(0, 0, 0, 0)' && background !== 'transparent') {
      return background;
    }
    current = current.parentElement;
  }
  return 'rgb(255, 255, 255)';
}

export function assessVisualQuality(
  canvas: HTMLElement,
  viewport: 'desktop' | 'tablet' | 'mobile',
): VisualQualityReport {
  const surface = canvas.querySelector<HTMLElement>('[data-a2ui-surface-scope]');
  const root = surface || canvas;
  const wrappers = Array.from(root.querySelectorAll<HTMLElement>('[data-a2ui-wrapper]'));
  const headings = Array.from(root.querySelectorAll<HTMLElement>('h1, h2, h3'));
  const h1s = root.querySelectorAll('h1');
  const textElements = Array.from(root.querySelectorAll<HTMLElement>('h1, h2, h3, p, button, label'));

  const layoutOverflow = wrappers.filter((element) => {
    const rect = element.getBoundingClientRect();
    if (!rect) return false;
    const canvasRect = root.getBoundingClientRect();
    return canvasRect
      ? rect.right > canvasRect.right + 2 || rect.left < canvasRect.left - 2
      : false;
  }).length;
  const horizontalOverflow = Math.max(0, root.scrollWidth - root.clientWidth);
  const layoutScore = clamp(
    100 - (layoutOverflow * 18) - (horizontalOverflow > 2 ? 35 : 0),
  );

  let contrastSamples = 0;
  let contrastFailures = 0;
  for (const element of textElements) {
    const style = getComputedStyle(element);
    if (!element.textContent?.trim()) continue;
    const ratio = contrastRatio(style.color, effectiveBackground(element));
    if (ratio === null) continue;
    contrastSamples += 1;
    const fontSize = Number.parseFloat(style.fontSize);
    const fontWeight = Number.parseInt(style.fontWeight, 10) || 400;
    const threshold = fontSize >= 24 || (fontSize >= 18.66 && fontWeight >= 700) ? 3 : 4.5;
    if (ratio < threshold) contrastFailures += 1;
  }
  const readabilityScore = contrastSamples
    ? clamp(100 - ((contrastFailures / contrastSamples) * 100))
    : 70;

  const h1Score = h1s.length === 1 ? 35 : h1s.length === 0 ? 0 : 20;
  const sectionScore = wrappers.length >= 6 ? 35 : wrappers.length >= 3 ? 25 : 12;
  const headingScore = headings.length >= 3 ? 30 : headings.length >= 1 ? 18 : 0;
  const structureScore = clamp(h1Score + sectionScore + headingScore);

  const rootHeight = root.getBoundingClientRect().height;
  const densityTarget = viewport === 'mobile' ? 900 : 700;
  const densityScore = rootHeight < 320
    ? 25
    : rootHeight > densityTarget * 4
      ? 72
      : clamp(65 + (Math.min(rootHeight, densityTarget) / densityTarget) * 35);

  const categories: VisualQualityCategory[] = [
    {
      name: 'Bố cục',
      score: layoutScore,
      finding: horizontalOverflow > 2
        ? `Nội dung rộng hơn canvas ${horizontalOverflow}px`
        : layoutOverflow
          ? `${layoutOverflow} thành phần vượt ngoài vùng nhìn`
          : 'Không phát hiện tràn ngang',
    },
    {
      name: 'Đọc',
      score: readabilityScore,
      finding: contrastSamples
        ? `${contrastFailures}/${contrastSamples} mẫu chữ có tương phản thấp`
        : 'Chưa đủ mẫu chữ để kiểm tra tương phản',
    },
    {
      name: 'Cấu trúc',
      score: structureScore,
      finding: h1s.length === 1
        ? `Phân cấp rõ; ${wrappers.length} thành phần`
        : h1s.length === 0
          ? 'Thiếu tiêu đề H1'
          : `Có ${h1s.length} tiêu đề H1`,
    },
    {
      name: 'Mật độ',
      score: Math.round(densityScore),
      finding: rootHeight < 320
        ? 'Canvas quá ngắn so với nội dung có thể chứa'
        : rootHeight > densityTarget * 4
          ? 'Trang khá dài; nên phân nhóm bằng tiêu đề rõ'
          : 'Chiều cao và lượng nội dung ở mức cân đối',
    },
  ];

  const overall = clamp(Math.round(
    categories[0].score * 0.32
    + categories[1].score * 0.23
    + categories[2].score * 0.30
    + categories[3].score * 0.15,
  ));

  return {
    overall,
    categories,
    viewport,
    measuredAt: Date.now(),
  };
}

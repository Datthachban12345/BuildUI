import React from 'react';
import { SurfaceState, ComponentId } from '../../a2ui/protocol/a2ui-types';
import { A2UIRendererView } from '../../a2ui/renderer/a2ui-renderer-view';
import { Sparkles } from 'lucide-react';
import { ViewportBarView } from './viewport-bar/viewport-bar-view';
import { usePreviewStore } from './preview-store';
import { assessVisualQuality, VisualQualityReport } from '../../a2ui/renderer/visual-quality';
import type { VisualQualityPayload } from '../../services/agent-api';

export interface PreviewViewProps {
  surface: SurfaceState | null;
  selectedId: ComponentId | null;
  onSelectComponent: (id: ComponentId | null) => void;
  onAction?: (actionName: string, payload?: any, componentId?: string) => void;
  onUpdateDataModel?: (path: string, value: any) => void;
  activeModalId?: string | null;
  isGenerating: boolean;
  onUndo?: () => void;
  onRedo?: () => void;
  canUndo?: boolean;
  canRedo?: boolean;
  onVisualQualityChange?: (quality: VisualQualityPayload) => void;
  fullscreen: boolean;
  onToggleFullscreen: () => void;
}

export const PreviewView: React.FC<PreviewViewProps> = ({
  surface,
  selectedId,
  onSelectComponent,
  onAction,
  onUpdateDataModel,
  activeModalId,
  isGenerating,
  onUndo,
  onRedo,
  canUndo,
  canRedo,
  onVisualQualityChange,
  fullscreen,
  onToggleFullscreen,
}) => {
  const artboardRef = React.useRef<HTMLDivElement>(null);
  const [quality, setQuality] = React.useState<VisualQualityReport | null>(null);
  const [qualityOpen, setQualityOpen] = React.useState(false);
  const {
    viewport,
    setViewport,
    zoom,
    zoomIn,
    zoomOut,
    resetZoom,
    viewportWidths,
  } = usePreviewStore();

  const runQualityCheck = React.useCallback(() => {
    if (!artboardRef.current) return;
    const surface = artboardRef.current.querySelector<HTMLElement>('[data-a2ui-surface-scope]');
    if (!surface) return;
    const report = assessVisualQuality(surface, viewport);
    setQuality(report);
    onVisualQualityChange?.(report);
  }, [viewport, onVisualQualityChange]);

  React.useEffect(() => {
    if (!surface) {
      setQuality(null);
      setQualityOpen(false);
      return;
    }
    const timer = window.setTimeout(runQualityCheck, 180);
    return () => window.clearTimeout(timer);
  }, [surface, viewport, zoom, runQualityCheck]);

  return (
    <main
      className={fullscreen
        ? 'fixed inset-0 z-[100] flex h-screen w-screen flex-col overflow-hidden bg-white select-none'
        : 'flex-1 flex flex-col h-full bg-[#f5f5f7] overflow-hidden select-none'}
      data-a2ui-presentation={fullscreen ? 'true' : 'false'}
    >
      {/* Top Canvas Bar */}
      <ViewportBarView
        title={surface ? surface.title : 'Live Preview Canvas'}
        componentCount={surface ? Object.keys(surface.components).length : undefined}
        viewport={viewport}
        onViewportChange={setViewport}
        zoom={zoom}
        onZoomIn={zoomIn}
        onZoomOut={zoomOut}
        onResetZoom={resetZoom}
        onUndo={onUndo}
        onRedo={onRedo}
        canUndo={canUndo}
        canRedo={canRedo}
        fullscreen={fullscreen}
        onToggleFullscreen={onToggleFullscreen}
      />

      {/* Canvas Viewport Scroll Area */}
      <div className={fullscreen
        ? 'relative flex-1 overflow-auto bg-white'
        : 'relative flex-1 overflow-auto p-10 flex items-start justify-center'}>
        {surface && (
          <div className="fixed bottom-5 right-5 z-30 flex flex-col items-end gap-2">
            {qualityOpen && quality && (
              <div
                data-testid="visual-quality-report"
                className="w-[280px] rounded-2xl border border-zinc-200/90 bg-white/95 p-4 shadow-[0_16px_48px_rgba(0,0,0,0.12)] backdrop-blur-md"
              >
                <div className="flex items-end justify-between border-b border-zinc-100 pb-3">
                  <div>
                    <div className="text-[11px] font-semibold uppercase tracking-[0.16em] text-zinc-400">
                      Điểm chất lượng
                    </div>
                    <div className="mt-1 text-xs text-zinc-500">{viewport} view</div>
                  </div>
                  <div className="text-3xl font-semibold tracking-tight text-zinc-950">
                    {quality.overall}<span className="text-sm text-zinc-400">/100</span>
                  </div>
                </div>
                <div className="mt-3 space-y-3">
                  {quality.categories.map((category) => (
                    <div key={category.name}>
                      <div className="flex items-center justify-between text-xs">
                        <span className="font-medium text-zinc-800">{category.name}</span>
                        <span className="tabular-nums text-zinc-500">{category.score}/100</span>
                      </div>
                      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-zinc-100">
                        <div
                          className="h-full rounded-full bg-zinc-800"
                          style={{ width: `${category.score}%` }}
                        />
                      </div>
                      <div className="mt-1 text-[11px] leading-relaxed text-zinc-500">
                        {category.finding}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
            <button
              type="button"
              data-testid="visual-quality-button"
              onClick={() => {
                runQualityCheck();
                setQualityOpen((open) => !open);
              }}
              className="rounded-full border border-zinc-200 bg-white px-3 py-2 text-xs font-semibold text-zinc-700 shadow-lg transition hover:border-zinc-300 hover:text-zinc-950"
            >
              Chấm điểm
            </button>
          </div>
        )}
        {!surface ? (
          /* Apple-style Empty Canvas */
          <div className="my-auto max-w-md text-center p-10 rounded-3xl border border-zinc-200/80 bg-white shadow-[0_4px_24px_rgba(0,0,0,0.04)] space-y-4">
            <div className="w-16 h-16 rounded-3xl bg-zinc-50 border border-zinc-200/80 flex items-center justify-center mx-auto text-zinc-900 shadow-sm">
              <Sparkles className="w-7 h-7 text-zinc-800" />
            </div>
            <div>
              <h3 className="text-base font-semibold text-zinc-900 tracking-tight mb-1.5">Không gian vẽ trống</h3>
              <p className="text-xs text-zinc-500 leading-relaxed">
                Nhập yêu cầu vào khung chat bên trái (ví dụ: <em>"Tạo landing page cho studio chụp ảnh tối giản"</em>). Agent sẽ lập kế hoạch và dựng giao diện trực tiếp lên màn hình này.
              </p>
            </div>
            {isGenerating && (
              <div className="pt-3 flex items-center justify-center gap-2 text-xs text-zinc-700 font-medium">
                <span className="w-2 h-2 rounded-full bg-zinc-900 animate-ping" />
                <span>Agent đang dựng cấu trúc trang...</span>
              </div>
            )}
          </div>
        ) : (
          /* Live Interactive Surface Artboard - Apple floating display */
          <div
            ref={artboardRef}
            className={fullscreen
              ? 'min-h-full w-full overflow-hidden bg-white'
              : `w-full ${viewportWidths[viewport]} bg-white border border-zinc-200/90 rounded-3xl shadow-[0_24px_70px_rgba(0,0,0,0.08)] overflow-hidden transition-all duration-300`}
            style={fullscreen ? undefined : {
              transform: `scale(${zoom})`,
              transformOrigin: 'top center',
            }}
          >
            <div className={fullscreen ? 'min-h-full w-full bg-white' : 'min-h-[720px] p-2 bg-white'}>
              <A2UIRendererView
                surface={surface}
                selectedId={selectedId}
                onSelectComponent={onSelectComponent}
                onAction={onAction}
                onUpdateDataModel={onUpdateDataModel}
                activeModalId={activeModalId}
                isGenerating={isGenerating}
              />
            </div>
          </div>
        )}
      </div>
    </main>
  );
};

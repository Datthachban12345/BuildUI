import React from 'react';
import { SurfaceState, A2UIMessage } from '../a2ui/protocol/a2ui-types';
import type { StreamChunk } from '../services/agent-api';
import { useWorkspaceStore } from './workspace-store';
import { ChatView } from './chat/chat-view';
import { PreviewView } from './preview/preview-view';
import { InspectorDrawer } from './inspector/inspector-drawer';

export interface WorkspaceViewProps {
  onSendPromptToBackend: (
    prompt: string,
    currentSurface: SurfaceState | null,
    onStreamChunk: (chunk: StreamChunk) => void,
    visualQuality?: import('../services/agent-api').VisualQualityPayload
  ) => Promise<void>;
  onLoadFixtureData: (fixtureName: string) => Promise<A2UIMessage | null>;
  onSurfaceAction?: (actionName: string, payload: any, componentId: string) => void;
}

export const WorkspaceView: React.FC<WorkspaceViewProps> = ({
  onSendPromptToBackend,
  onLoadFixtureData,
  onSurfaceAction,
}) => {
  const [previewFullscreen, setPreviewFullscreen] = React.useState(false);

  React.useEffect(() => {
    if (!previewFullscreen) return undefined;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setPreviewFullscreen(false);
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [previewFullscreen]);

  const {
    surface,
    selectedId,
    setSelectedId,
    activeModalId,
    setActiveModalId,
    setVisualQuality,
    messages,
    isGenerating,
    handleSendMessage,
    handleUpdateComponent,
    handleUpdateDataModel,
    handleLoadFixture,
    undo,
    redo,
    canUndo,
    canRedo,
  } = useWorkspaceStore({
    onSendPromptToBackend,
    onLoadFixtureData,
  });

  const handleSurfaceAction = React.useCallback((
    actionName: string,
    payload: any,
    componentId?: string,
  ) => {
    const targetId = typeof payload?.targetId === 'string' ? payload.targetId : undefined;
    if ((actionName === 'scroll_to' || actionName === 'navigate') && targetId) {
      const target = Array.from(document.querySelectorAll<HTMLElement>('[data-a2ui-wrapper]'))
        .find((element) => element.dataset.a2uiWrapper === targetId);
      if (target) {
        target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      }
      console.warn(`[A2UI] Action target "${targetId}" was not found.`);
      return;
    }

    if (actionName === 'navigate' && typeof payload?.url === 'string') {
      try {
        const destination = new URL(payload.url, window.location.href);
        if (destination.protocol === 'http:' || destination.protocol === 'https:') {
          window.open(destination.href, '_blank', 'noopener,noreferrer');
          return;
        }
        console.warn(`[A2UI] Refused unsupported navigation protocol "${destination.protocol}".`);
      } catch (error) {
        console.warn('[A2UI] Refused invalid navigation URL.', error);
      }
      return;
    }

    if (actionName === 'open_modal') {
      const modalId = typeof payload?.modalId === 'string' ? payload.modalId : undefined;
      if (modalId && surface?.components[modalId]) {
        setActiveModalId(modalId);
        return;
      }
      console.warn(`[A2UI] Modal target "${modalId || ''}" was not found.`);
      return;
    }

    if (actionName === 'close_modal') {
      setActiveModalId(null);
      return;
    }

    if (onSurfaceAction) {
      onSurfaceAction(actionName, payload, componentId || '');
      return;
    }
    console.warn(`[A2UI] No host handler is registered for action "${actionName}".`);
  }, [onSurfaceAction, setActiveModalId, surface]);

  return (
    <div className="flex w-screen h-screen overflow-hidden bg-[#f5f5f7] text-zinc-900 font-sans">
      {/* Chat remains mounted so its conversation state survives fullscreen mode. */}
      <div className={previewFullscreen ? 'hidden' : 'contents'}>
        <ChatView
          messages={messages}
          onSendMessage={handleSendMessage}
          isGenerating={isGenerating}
          onLoadFixture={handleLoadFixture}
        />
      </div>

      {/* Live Canvas Artboard */}
      <PreviewView
        fullscreen={previewFullscreen}
        onToggleFullscreen={() => setPreviewFullscreen((value) => !value)}
        surface={surface}
        selectedId={selectedId}
        onSelectComponent={setSelectedId}
        onAction={handleSurfaceAction}
        onUpdateDataModel={handleUpdateDataModel}
        activeModalId={activeModalId}
        isGenerating={isGenerating}
        onUndo={undo}
        onRedo={redo}
        canUndo={canUndo}
        canRedo={canRedo}
        onVisualQualityChange={setVisualQuality}
      />

      {/* Inspector is part of the editor split view, not the published preview. */}
      {!previewFullscreen && selectedId && (
        <InspectorDrawer
          surface={surface}
          selectedId={selectedId}
          onClose={() => setSelectedId(null)}
          onUpdateComponent={handleUpdateComponent}
        />
      )}
    </div>
  );
};

export default WorkspaceView;

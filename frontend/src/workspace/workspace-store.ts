import { useState, useCallback, useEffect, useRef } from 'react';
import { SurfaceState, ComponentId, A2UIComponentNode, A2UIMessage } from '../a2ui/protocol/a2ui-types';
import { A2UIRuntime } from '../a2ui/runtime/a2ui-runtime';
import { ChatMessage } from './chat/chat-store';
import type { ConsoleEventPayload, MetricsPayload, StreamChunk, ValidationStatusPayload } from '../services/agent-api';
import type { VisualQualityPayload } from '../services/agent-api';

export type { ChatMessage } from './chat/chat-store';

export interface WorkspaceStoreProps {
  onSendPromptToBackend: (
    prompt: string,
    currentSurface: SurfaceState | null,
    onStreamChunk: (chunk: StreamChunk) => void,
    visualQuality?: VisualQualityPayload
  ) => Promise<void>;
  onLoadFixtureData: (fixtureName: string) => Promise<A2UIMessage | null>;
}

function normalizeChunk(chunk: StreamChunk): {
  text?: string;
  steps?: string[];
  message?: A2UIMessage;
  console?: ConsoleEventPayload;
  metrics?: MetricsPayload;
  validation?: ValidationStatusPayload;
} {
  if ('type' in chunk) {
    if (chunk.type === 'text' && typeof chunk.payload === 'string') return { text: chunk.payload };
    if (chunk.type === 'steps' && Array.isArray(chunk.payload)) return { steps: chunk.payload };
    if (chunk.type === 'a2ui') return { message: chunk.payload as A2UIMessage };
    if (chunk.type === 'console' && isConsoleEventPayload(chunk.payload)) return { console: chunk.payload };
    if (chunk.type === 'metrics' && isMetricsPayload(chunk.payload)) return { metrics: chunk.payload };
    if (chunk.type === 'validation' && isValidationPayload(chunk.payload)) return { validation: chunk.payload };
    return {};
  }
  const legacy = chunk as { text?: string; steps?: string[]; message?: A2UIMessage };
  return {
    text: legacy.text,
    steps: legacy.steps,
    message: legacy.message,
  };
}

function isMetricsPayload(value: unknown): value is MetricsPayload {
  return Boolean(value && typeof value === 'object');
}

function isValidationPayload(value: unknown): value is ValidationStatusPayload {
  if (!value || typeof value !== 'object') return false;
  const status = (value as { status?: unknown }).status;
  return ['invalid', 'normalized', 'rendered_with_findings', 'valid'].includes(String(status));
}

function isConsoleEventPayload(value: unknown): value is ConsoleEventPayload {
  if (!value || typeof value !== 'object') return false;
  const payload = value as Partial<ConsoleEventPayload>;
  return (
    typeof payload.message === 'string' &&
    ['info', 'success', 'warning', 'error'].includes(payload.level || '')
  );
}

export function useWorkspaceStore({ onSendPromptToBackend, onLoadFixtureData }: WorkspaceStoreProps) {
  const [surface, setSurface] = useState<SurfaceState | null>(null);
  const [visualQuality, setVisualQuality] = useState<VisualQualityPayload | null>(null);
  const [selectedId, setSelectedId] = useState<ComponentId | null>(null);
  const [activeModalId, setActiveModalId] = useState<ComponentId | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isGenerating, setIsGenerating] = useState<boolean>(false);
  const [undoStack, setUndoStack] = useState<SurfaceState[]>([]);
  const [redoStack, setRedoStack] = useState<SurfaceState[]>([]);
  const surfaceRef = useRef<SurfaceState | null>(null);

  const cloneSurface = useCallback((value: SurfaceState | null): SurfaceState | null =>
    value ? JSON.parse(JSON.stringify(value)) as SurfaceState : null,
  []);

  const commitSurface = useCallback((nextSurface: SurfaceState | null, recordHistory = true) => {
    const current = surfaceRef.current;
    if (JSON.stringify(current) === JSON.stringify(nextSurface)) return;
    if (current && recordHistory) {
      setUndoStack((stack) => [...stack.slice(-49), cloneSurface(current)!]);
    }
    if (recordHistory) setRedoStack([]);
    surfaceRef.current = nextSurface;
    setSurface(nextSurface);
  }, [cloneSurface]);

  const applyA2UIMessage = useCallback((message: A2UIMessage, recordHistory = true) => {
    const nextSurface = A2UIRuntime.processMessage(message, surfaceRef.current);
    if (nextSurface !== surfaceRef.current) commitSurface(nextSurface, recordHistory);
  }, [commitSurface]);

  const undo = useCallback(() => {
    setUndoStack((stack) => {
      if (!stack.length) return stack;
      const previous = stack[stack.length - 1];
      if (surfaceRef.current) {
        setRedoStack((redo) => [...redo.slice(-49), cloneSurface(surfaceRef.current)!]);
      }
      surfaceRef.current = cloneSurface(previous);
      setSurface(surfaceRef.current);
      return stack.slice(0, -1);
    });
  }, [cloneSurface]);

  const redo = useCallback(() => {
    setRedoStack((stack) => {
      if (!stack.length) return stack;
      const next = stack[stack.length - 1];
      if (surfaceRef.current) {
        setUndoStack((undoItems) => [...undoItems.slice(-49), cloneSurface(surfaceRef.current)!]);
      }
      surfaceRef.current = cloneSurface(next);
      setSurface(surfaceRef.current);
      return stack.slice(0, -1);
    });
  }, [cloneSurface]);

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      if (!(event.ctrlKey || event.metaKey)) return;
      const key = event.key.toLowerCase();
      if (key === 'z' && event.shiftKey) {
        event.preventDefault();
        redo();
      } else if (key === 'z') {
        event.preventDefault();
        undo();
      } else if (key === 'y') {
        event.preventDefault();
        redo();
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [undo, redo]);

  // 1. Send Prompt to Agent
  const handleSendMessage = useCallback(async (prompt: string) => {
    const userMsgId = Date.now().toString();
    const userMsg: ChatMessage = {
      id: userMsgId,
      sender: 'user',
      content: prompt,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    };

    const agentMsgId = (Date.now() + 1).toString();
    const agentMsg: ChatMessage = {
      id: agentMsgId,
      sender: 'agent',
      content: '',
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
      steps: ['Đang phân tích prompt...', 'Lên kế hoạch cấu trúc trang...'],
      isStreaming: true,
    };
    const surfaceBeforeRequest = cloneSurface(surface);
    const undoStackBeforeRequest = undoStack;
    const redoStackBeforeRequest = redoStack;
    const restoreBeforeRequest = () => {
      commitSurface(surfaceBeforeRequest, false);
      setUndoStack(undoStackBeforeRequest);
      setRedoStack(redoStackBeforeRequest);
    };

    setMessages((prev) => [...prev, userMsg, agentMsg]);
    setIsGenerating(true);

    try {
      await onSendPromptToBackend(
        prompt,
        surface,
        (rawChunk) => {
          const chunk = normalizeChunk(rawChunk);
          if (chunk.text) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === agentMsgId ? { ...m, content: (m.content || '') + chunk.text } : m
              )
            );
          }
          if (chunk.steps) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === agentMsgId ? { ...m, steps: chunk.steps } : m
              )
            );
          }
          if (chunk.console) {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === agentMsgId
                  ? { ...m, console: [...(m.console || []), chunk.console!] }
                  : m
              )
            );
          }
          if (chunk.validation) {
            if (chunk.validation.status === 'invalid') restoreBeforeRequest();
            const statusLabels = {
              invalid: 'Candidate không hợp lệ; canvas cũ được giữ nguyên.',
              normalized: 'Candidate đã được normalize an toàn trước khi render.',
              rendered_with_findings: 'Surface đã render nhưng còn findings thiết kế/layout.',
              valid: 'Candidate hợp lệ và đã render.',
            } as const;
            setMessages((prev) => prev.map((m) => m.id === agentMsgId
              ? { ...m, console: [...(m.console || []), {
                  level: chunk.validation!.status === 'invalid' ? 'error' : chunk.validation!.status === 'rendered_with_findings' ? 'warning' : 'info',
                  message: statusLabels[chunk.validation!.status],
                  data: chunk.validation,
                }] }
              : m));
          }
          if (chunk.metrics) {
            const metrics = chunk.metrics;
            const message = [
              metrics.first_a2ui_ms != null ? `First A2UI: ${metrics.first_a2ui_ms.toFixed(0)} ms` : '',
              metrics.usage?.total_tokens != null ? `Tokens: ${metrics.usage.total_tokens}` :
                metrics.estimated_tokens != null ? `Estimated tokens: ~${metrics.estimated_tokens}` : '',
            ].filter(Boolean).join(' · ');
            if (message) {
              setMessages((prev) => prev.map((m) => m.id === agentMsgId
                ? { ...m, console: [...(m.console || []), { level: 'info', message }] }
                : m));
            }
          }
          if (chunk.message) {
            applyA2UIMessage(chunk.message);
          }
        },
        visualQuality || undefined,
      );
    } catch (err: unknown) {
      restoreBeforeRequest();
      const errorMessage = err instanceof Error ? err.message : String(err);
      setMessages((prev) =>
        prev.map((m) =>
          m.id === agentMsgId
            ? {
                ...m,
                content: `${m.content ? `${m.content}\n\n` : ''}Lỗi kết nối Agent: ${errorMessage}`,
                isStreaming: false,
              }
            : m
        )
      );
    } finally {
      setIsGenerating(false);
      setMessages((prev) =>
        prev.map((m) => (m.id === agentMsgId ? { ...m, isStreaming: false } : m))
      );
    }
  }, [
    onSendPromptToBackend,
    surface,
    visualQuality,
    applyA2UIMessage,
    cloneSurface,
    commitSurface,
    undoStack,
    redoStack,
  ]);

  // 2. Direct property edit from Inspector
  const handleUpdateComponent = useCallback((updatedComp: A2UIComponentNode) => {
    if (!surface) return;
    const msg: A2UIMessage = {
      version: '1.0',
      updateComponents: {
        surfaceId: surface.surfaceId,
        components: [updatedComp],
      },
    };
    applyA2UIMessage(msg);
  }, [surface, applyA2UIMessage]);

  // 3. Update reactive data model
  const handleUpdateDataModel = useCallback((path: string, value: any) => {
    if (!surface) return;
    const msg: A2UIMessage = {
      version: '1.0',
      updateDataModel: {
        surfaceId: surface.surfaceId,
        path,
        value,
        operation: 'set',
      },
    };
    // Keystrokes and checkbox changes are data edits, not structural edits;
    // keep undo focused on canvas changes rather than creating one entry per key.
    applyA2UIMessage(msg, false);
  }, [surface, applyA2UIMessage]);

  // 4. Load fixture test
  const handleLoadFixture = useCallback(async (fixtureName: string) => {
    const fixture = await onLoadFixtureData(fixtureName);
    if (fixture) {
      const nextSurface = A2UIRuntime.processMessage(fixture, null);
      commitSurface(nextSurface);
      setSelectedId(null);
      setMessages((prev) => [
        ...prev,
        {
          id: Date.now().toString(),
          sender: 'agent',
          content: `Đã nạp fixture kiểm thử deterministic: [${fixtureName}]. Bạn có thể xem và tương tác trực tiếp trên canvas.`,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
          steps: ['Nạp JSON Fixture v1.0', 'Render component tree', 'Khởi tạo dataModel reactive'],
        },
      ]);
    }
  }, [onLoadFixtureData, commitSurface]);

  return {
    surface,
    visualQuality,
    setVisualQuality,
    selectedId,
    setSelectedId,
    activeModalId,
    setActiveModalId,
    messages,
    isGenerating,
    handleSendMessage,
    handleUpdateComponent,
    handleUpdateDataModel,
    handleLoadFixture,
    undo,
    redo,
    canUndo: undoStack.length > 0,
    canRedo: redoStack.length > 0,
  };
}

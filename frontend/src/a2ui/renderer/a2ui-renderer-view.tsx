import React from 'react';
import { SurfaceState, ComponentId, A2UIComponentNode } from '../protocol/a2ui-types';
import { ASTRYX_REGISTRY, AstryxFallbackComponent } from '../../catalog/adapters/astryx-adapter-view';
import { scopeSurfaceCss, surfaceScopeToken } from './scope-surface-css';
import { estimateGridMinimumWidths } from './responsive-grid-layout';

interface A2UIRendererProps {
  surface: SurfaceState;
  selectedId: ComponentId | null;
  onSelectComponent: (id: ComponentId | null) => void;
  onAction?: (actionName: string, payload?: any, componentId?: string) => void;
  onUpdateDataModel?: (path: string, value: any) => void;
  activeModalId?: ComponentId | null;
  /** While true, section containers awaiting their Live Assembly block shimmer. */
  isGenerating?: boolean;
}

/** Apple-style shimmer bar used by pending Live Assembly sections. */
const ShimmerBar: React.FC<{ width: string }> = ({ width }) => (
  <div className={`h-3 rounded-full bg-zinc-100 animate-pulse ${width}`} />
);

export const A2UIRendererView: React.FC<A2UIRendererProps> = ({
  surface,
  selectedId,
  onSelectComponent,
  onAction,
  onUpdateDataModel,
  activeModalId = null,
  isGenerating = false,
}) => {
  const rootNode = surface.rootId ? surface.components[surface.rootId] : undefined;
  const sectionIds = new Set(rootNode?.children || []);

  const renderNode = (nodeId: ComponentId): React.ReactNode => {
    const node: A2UIComponentNode | undefined = surface.components[nodeId];
    if (!node) return null;

    const ComponentImpl = Object.prototype.hasOwnProperty.call(ASTRYX_REGISTRY, node.component)
      ? ASTRYX_REGISTRY[node.component as keyof typeof ASTRYX_REGISTRY]
      : undefined;
    const isSelected = selectedId === node.id;

    const childElements = node.children?.map(childId => renderNode(childId));
    // Live Assembly: while the agent is streaming, a section container that
    // has not received its children block yet renders a shimmer placeholder.
    const isPendingSection =
      isGenerating &&
      sectionIds.has(node.id) &&
      node.component === 'Container' &&
      (node.children === undefined || node.children.length === 0);
    const gridMinimumWidths = node.component === 'Grid'
      ? estimateGridMinimumWidths(node, surface.components)
      : undefined;

    let content: React.ReactNode;
    if (!ComponentImpl) {
      content = <AstryxFallbackComponent node={node} />;
    } else if (isPendingSection && (childElements?.length ?? 0) === 0) {
      // Shimmer skeleton while the block for this section is still streaming.
      content = (
        <div
          className="w-full p-8 space-y-4"
          style={{ minHeight: 120 }}
          aria-busy="true"
        >
          <div className="flex items-center gap-2 text-[11px] font-medium text-zinc-400 uppercase tracking-wider">
            <span className="w-2 h-2 rounded-full bg-zinc-300 animate-pulse" />
            Đang lắp ráp khối...
          </div>
          <ShimmerBar width="w-1/3" />
          <ShimmerBar width="w-2/3" />
          <ShimmerBar width="w-full" />
        </div>
      );
    } else {
      content = (
        <ComponentImpl
          node={node}
          dataModel={surface.dataModel}
          onAction={onAction}
          onUpdateDataModel={onUpdateDataModel}
          activeModalId={activeModalId}
          gridMinimumWidths={gridMinimumWidths}
        >
          {childElements}
        </ComponentImpl>
      );
    }

    const hasFullWidthClass =
      typeof node.props?.className === 'string' &&
      node.props.className.split(/\s+/).includes('w-full');

    return (
      <div
        key={node.id}
        onClick={(e) => {
          e.stopPropagation();
          onSelectComponent(node.id);
        }}
        data-a2ui-wrapper={node.id}
        data-a2ui-node-component={node.component}
        data-a2ui-full-width={hasFullWidthClass ? 'true' : undefined}
        className={`relative min-w-0 transition-all duration-150 ${
          isSelected
            ? 'ring-2 ring-zinc-950 ring-offset-2 ring-offset-white'
            : 'hover:outline hover:outline-1 hover:outline-zinc-300'
        }`}
      >
        {isSelected && (
          <div className="absolute -top-3 left-3 px-2 py-0.5 rounded-full bg-zinc-900 text-white font-mono text-[9px] uppercase tracking-wider z-20 pointer-events-none shadow-md">
            {node.component} #{node.id}
          </div>
        )}
        {content}
      </div>
    );
  };

  if (!surface.rootId || !surface.components[surface.rootId]) {
    return (
      <div className="p-8 text-center text-zinc-500 text-sm">
        Empty surface structure.
      </div>
    );
  }

  const surfaceScope = surfaceScopeToken(surface.surfaceId);
  const scopedStyles = surface.styles
    ? scopeSurfaceCss(surface.styles, surfaceScope)
    : '';

  return (
    <div
      className="w-full h-full"
      data-a2ui-surface-scope={surfaceScope}
      onClick={() => onSelectComponent(null)}
    >
      {scopedStyles && <style>{scopedStyles}</style>}
      {renderNode(surface.rootId)}
    </div>
  );
};

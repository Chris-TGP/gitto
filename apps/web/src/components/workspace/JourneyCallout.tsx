"use client";

import { useLayoutEffect, useRef, useState } from "react";
import type { ReactFlowInstance } from "@xyflow/react";
import type { RefObject } from "react";
import type { Journey, RepoOverview } from "../../lib/contracts";

type FlatStop = { id: string; stepIndex: number };

type Props = {
  activeJourney: { journey: Journey; stepIndex: number; walkIndex: number };
  flatStops: FlatStop[];
  overview: RepoOverview;
  flowInstance: ReactFlowInstance | null;
  flowViewport: { x: number; y: number; zoom: number };
  containerRef: RefObject<HTMLDivElement | null>;
  onDismiss: () => void;
  onPrev: () => void;
  onNext: () => void;
};

const CALLOUT_W = 240;
const NODE_HEIGHT = 48;
const GAP = 12;
const MARGIN = 8;

export function JourneyCallout({
  activeJourney,
  flatStops,
  overview,
  flowInstance,
  flowViewport,
  containerRef,
  onDismiss,
  onPrev,
  onNext,
}: Props) {
  const { journey, walkIndex } = activeJourney;
  const isConceptDriven = flatStops.length === 0;
  const calloutRef = useRef<HTMLDivElement>(null);
  const [calloutH, setCalloutH] = useState(140);

  useLayoutEffect(() => {
    if (calloutRef.current) {
      setCalloutH(calloutRef.current.offsetHeight);
    }
  });

  const stop = flatStops[walkIndex];
  const node = stop ? (overview.graph.nodes.find((n) => n.id === stop.id) ?? null) : null;

  if (isConceptDriven) return null;
  if (!node) return null;

  const flowNode = flowInstance?.getNodes().find((n) => n.id === stop?.id);
  const nodePos = flowNode?.position ?? { x: 0, y: 0 };

  const screenX = nodePos.x * flowViewport.zoom + flowViewport.x;
  const screenY = nodePos.y * flowViewport.zoom + flowViewport.y;

  const containerW = containerRef.current?.clientWidth ?? 800;

  // Preferred: above the node's top edge
  let top = screenY - NODE_HEIGHT / 2 - calloutH - GAP;
  let arrowDirection: "down" | "up" = "down";

  if (top < MARGIN) {
    top = screenY + NODE_HEIGHT / 2 + GAP;
    arrowDirection = "up";
  }

  // Horizontal: center over node, clamped to viewport
  const leftRaw = screenX - CALLOUT_W / 2;
  const left = Math.max(MARGIN, Math.min(leftRaw, containerW - CALLOUT_W - MARGIN));
  const arrowLeft = Math.max(12, Math.min(screenX - left, CALLOUT_W - 12));

  const usedByCount = overview.graph.edges.filter(
    (e) => e.target === stop?.id && e.kind === "imports",
  ).length;
  const moduleData = node.kind === "module"
    ? overview.modules.find((m) => m.id === stop?.id)
    : null;
  const fileCount = moduleData?.fileCount;
  const lineCount = node.metrics?.lines;

  return (
    <div
      ref={calloutRef}
      className={`journey-callout journey-callout--arrow-${arrowDirection}`}
      style={{ left, top, "--arrow-left": `${arrowLeft}px` } as React.CSSProperties}
    >
      <div className="journey-callout-header">
        <span className="journey-callout-title-pill">{journey.title}</span>
        <span className="journey-callout-stop">Stop {walkIndex + 1} of {flatStops.length}</span>
        <button type="button" className="journey-callout-dismiss" onClick={onDismiss} aria-label="Dismiss journey">✕</button>
      </div>

      <div className="journey-callout-node-label">{node.label}</div>

      <div className="journey-callout-stats">
        {node.kind === "module" && fileCount != null && (
          <span className="journey-callout-stat">{fileCount} files</span>
        )}
        {node.kind !== "module" && node.kind && (
          <span className="journey-callout-stat">{node.kind}</span>
        )}
        {lineCount != null && (
          <span className="journey-callout-stat">{lineCount} lines</span>
        )}
        {usedByCount > 0 && (
          <span className="journey-callout-stat">imported by {usedByCount}</span>
        )}
      </div>

      <div className="journey-callout-nav">
        <button type="button" onClick={onPrev} disabled={walkIndex === 0}>← Prev</button>
        <button type="button" onClick={onNext} disabled={walkIndex === flatStops.length - 1}>Next →</button>
      </div>
    </div>
  );
}

"use client";

import { useState, useRef, useEffect, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import * as Dialog from "@radix-ui/react-dialog";
import { cn } from "@/lib/utils";

const MOBILE_QUERY = "(max-width: 639px)";
const EDGE_MARGIN = 8;

function useIsMobile() {
  const [isMobile, setIsMobile] = useState(false);
  useEffect(() => {
    const mql = window.matchMedia(MOBILE_QUERY);
    setIsMobile(mql.matches);
    const onChange = (e: MediaQueryListEvent) => setIsMobile(e.matches);
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  }, []);
  return isMobile;
}

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  anchorRef: RefObject<HTMLElement | null>;
  panelId: string;
  /** Shown as the bottom-sheet header on mobile; used as the aria-label on desktop. */
  title: string;
  width?: number;
  estimatedHeight?: number;
  className?: string;
  children: ReactNode;
}

/**
 * Anchored popover on desktop (clamped to the viewport so it can never run off
 * the right/left edge, unlike a plain `left: rect.left`), bottom sheet with
 * backdrop on mobile (an anchored popover is awkward to tap precisely and
 * easy to clip on a narrow screen). Used by NoteEdit and CategoryEdit.
 */
export function FloatingPanel({
  open, onOpenChange, anchorRef, panelId, title,
  width = 260, estimatedHeight = 140, className, children,
}: Props) {
  const isMobile = useIsMobile();
  const [pos, setPos] = useState({ top: 0, left: 0 });
  const [keyboardInset, setKeyboardInset] = useState(0);
  const panelRef = useRef<HTMLDivElement>(null);

  // On-screen keyboards resize the visual viewport, not the layout viewport
  // our `fixed; bottom: 0` sheet is anchored to — without this, iOS/Android
  // leave the sheet pinned behind the keyboard instead of above it.
  useEffect(() => {
    if (!open || !isMobile) return;
    const vv = window.visualViewport;
    if (!vv) return;
    const onResize = () => {
      setKeyboardInset(Math.max(0, window.innerHeight - vv.height - vv.offsetTop));
    };
    onResize();
    vv.addEventListener("resize", onResize);
    vv.addEventListener("scroll", onResize);
    return () => {
      vv.removeEventListener("resize", onResize);
      vv.removeEventListener("scroll", onResize);
    };
  }, [open, isMobile]);

  useEffect(() => {
    if (!open) setKeyboardInset(0);
  }, [open]);

  useEffect(() => {
    if (!open || isMobile || !anchorRef.current) return;
    const rect = anchorRef.current.getBoundingClientRect();
    const spaceBelow = window.innerHeight - rect.bottom;
    const openAbove = spaceBelow < estimatedHeight && rect.top > estimatedHeight;
    const left = Math.min(
      Math.max(rect.left, EDGE_MARGIN),
      window.innerWidth - width - EDGE_MARGIN
    );
    const top = openAbove ? rect.top - estimatedHeight - 4 : rect.bottom + 4;
    setPos({ top, left });
  }, [open, isMobile, anchorRef, width, estimatedHeight]);

  useEffect(() => {
    if (!open || isMobile) return;
    const onMouseDown = (e: MouseEvent) => {
      if (panelRef.current?.contains(e.target as Node)) return;
      if (anchorRef.current?.contains(e.target as Node)) return;
      onOpenChange(false);
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") onOpenChange(false);
    };
    // The panel is position:fixed and anchored once on open — if the page
    // scrolls underneath it, it'd stay floating in place, detached from its
    // trigger. Closing on scroll (capture phase, ignoring scrolls inside the
    // panel itself) avoids needing to re-track position on every scroll tick.
    const onScroll = (e: Event) => {
      if (panelRef.current?.contains(e.target as Node)) return;
      onOpenChange(false);
    };
    document.addEventListener("mousedown", onMouseDown);
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("scroll", onScroll, true);
    return () => {
      document.removeEventListener("mousedown", onMouseDown);
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("scroll", onScroll, true);
    };
  }, [open, isMobile, onOpenChange, anchorRef]);

  if (isMobile) {
    return (
      <Dialog.Root open={open} onOpenChange={onOpenChange}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-[9999] bg-black/50 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0" />
          <Dialog.Content
            id={panelId}
            tabIndex={-1}
            // Don't let Radix auto-focus the first input inside — that pops
            // the keyboard the instant the sheet opens, before the user asked
            // for it. Focus the sheet itself instead.
            onOpenAutoFocus={(e) => {
              e.preventDefault();
              panelRef.current?.focus();
            }}
            className={cn(
              "fixed inset-x-0 z-[9999] rounded-t-xl border bg-popover text-popover-foreground shadow-xl p-4 pb-[max(1rem,env(safe-area-inset-bottom))] space-y-3 flex flex-col overflow-y-auto data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:slide-out-to-bottom data-[state=open]:slide-in-from-bottom duration-200",
              className
            )}
            style={{ bottom: keyboardInset, maxHeight: `calc(100dvh - ${keyboardInset}px - ${EDGE_MARGIN}px)` }}
            ref={panelRef}
          >
            <div className="mx-auto h-1 w-10 rounded-full bg-muted-foreground/30 -mt-1 mb-2 shrink-0" />
            <Dialog.Title className="text-sm font-medium shrink-0">{title}</Dialog.Title>
            <Dialog.Description className="sr-only">{title} editor</Dialog.Description>
            <div className="min-h-0 flex-1 flex flex-col">{children}</div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    );
  }

  if (!open) return null;

  return createPortal(
    <div
      ref={panelRef}
      id={panelId}
      style={{ position: "fixed", top: pos.top, left: pos.left, width, zIndex: 9999 }}
      className={cn("rounded-lg border bg-popover text-popover-foreground shadow-xl", className)}
      role="dialog"
      aria-label={title}
    >
      {children}
    </div>,
    document.body
  );
}

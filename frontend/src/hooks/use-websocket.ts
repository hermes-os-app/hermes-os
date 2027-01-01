"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import type { SystemEvent, EventSeverity } from "@/types/hermes";

// NEXT_PUBLIC_WS_URL is an *origin* — that is how hooks/use-events.ts and
// lib/events.ts read it, and how .env.local.example documents it. This hook
// alone treated it as a complete URL and defaulted to a "/ws/events" path the
// backend does not serve, so setting the documented value pointed the socket at
// the bare origin and the Cockpit sat on "WS OFF" (R-003). The endpoint is /ws.
//
// Same-origin fallback, read lazily inside `connect()` rather than at module
// scope: "use client" marks the hydration boundary, but Next still renders
// this module once on the server for the initial HTML, where `window`
// doesn't exist — crashed every page with a real collaborator sharing this
// via a Cloudflare tunnel, 2026-09-30.
function wsUrl(): string {
  const origin = (
    process.env.NEXT_PUBLIC_WS_URL ||
    `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}`
  ).replace(/\/$/, "");
  return `${origin}/ws`;
}

interface UseWebSocketOptions {
  sources?: string[];
  enabled?: boolean;
  onEvent?: (event: SystemEvent) => void;
  maxEvents?: number;
}

interface UseWebSocketReturn {
  events: SystemEvent[];
  connected: boolean;
  error: string | null;
  clearEvents: () => void;
}

export function useWebSocket(options: UseWebSocketOptions = {}): UseWebSocketReturn {
  const { sources, enabled = true, onEvent, maxEvents = 200 } = options;
  const [events, setEvents] = useState<SystemEvent[]>([]);
  const [connected, setConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // `onEvent` et `sources` arrivent le plus souvent comme littéraux
  // recréés à chaque rendu. Dépendance de la connexion, ils fermaient et
  // rouvraient la socket à *chaque* rendu (2026-09-30, Benchmark Suite :
  // « WS déconnecté » en permanence) — et chaque fermeture programmait une
  // reconnexion que plus aucun nettoyage n'annulait. Le rappel est lu par
  // référence ; seule la valeur des sources compte.
  const onEventRef = useRef(onEvent);
  onEventRef.current = onEvent;
  const maxEventsRef = useRef(maxEvents);
  maxEventsRef.current = maxEvents;
  const sourcesKey = sources?.length ? sources.join(",") : "";

  useEffect(() => {
    if (!enabled) return;
    let ws: WebSocket | null = null;
    let reconnect: ReturnType<typeof setTimeout> | undefined;
    let ferme = false;

    const connect = () => {
      if (ferme) return;
      try {
        const base = wsUrl();
        ws = new WebSocket(sourcesKey ? `${base}?sources=${sourcesKey}` : base);
        ws.onopen = () => {
          setConnected(true);
          setError(null);
        };
        ws.onmessage = (msg) => {
          try {
            const event: SystemEvent = JSON.parse(msg.data);
            setEvents((prev) => {
              const next = [event, ...prev];
              return next.length > maxEventsRef.current ? next.slice(0, maxEventsRef.current) : next;
            });
            onEventRef.current?.(event);
          } catch {
            // Ignore malformed messages
          }
        };
        ws.onerror = () => {
          setError("WebSocket connection error");
        };
        ws.onclose = () => {
          setConnected(false);
          if (!ferme) reconnect = setTimeout(connect, 3000);
        };
      } catch (e) {
        setError(e instanceof Error ? e.message : "Failed to connect");
      }
    };

    connect();
    return () => {
      ferme = true;
      if (reconnect) clearTimeout(reconnect);
      ws?.close();
    };
  }, [enabled, sourcesKey]);

  const clearEvents = useCallback(() => setEvents([]), []);

  return { events, connected, error, clearEvents };
}

export function severityColor(severity: EventSeverity): string {
  switch (severity) {
    case "CRITICAL": return "text-red-500";
    case "ERROR": return "text-red-400";
    case "WARNING": return "text-amber-400";
    case "INFO": return "text-blue-400";
    default: return "text-gray-400";
  }
}

export function severityBg(severity: EventSeverity): string {
  switch (severity) {
    case "CRITICAL": return "bg-red-500/20 border-red-500/40";
    case "ERROR": return "bg-red-400/15 border-red-400/30";
    case "WARNING": return "bg-amber-400/15 border-amber-400/30";
    case "INFO": return "bg-blue-400/15 border-blue-400/30";
    default: return "bg-gray-400/15 border-gray-400/30";
  }
}

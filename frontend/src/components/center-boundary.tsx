"use client";

import React from "react";

/** Keeps one Center's failure inside that Center.
 *
 *  Every Center render error observed during local validation escaped upward and
 *  unmounted the whole Cockpit: the sidebar, the topbar and the status bar all
 *  disappeared, leaving a blank page with no way to navigate anywhere else. A
 *  bad response from a single endpoint should cost you that one panel, not the
 *  entire application (R-004).
 *
 *  The boundary also surfaces the error instead of hiding it — a silent
 *  fallback would just be a prettier blank page.
 */
interface Props {
  /** Changing this remounts the boundary, so navigating away clears the error. */
  viewKey: string;
  /** Autour d'un onglet, à l'intérieur d'un écran : rien n'est ajouté à la mise en page, et le message parle d'onglet. */
  onglet?: boolean;
  children: React.ReactNode;
}

interface State {
  error: Error | null;
}

export class CenterBoundary extends React.Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidUpdate(prev: Props) {
    if (prev.viewKey !== this.props.viewKey && this.state.error) {
      this.setState({ error: null });
    }
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    // Keep it in the console for diagnosis; the panel below is for the operator.
    console.error(`Écran « ${this.props.viewKey} » en panne`, error, info);
  }

  render() {
    if (!this.state.error) {
      // The height chain (cockpit-shell → this wrapper → the AnimatePresence
      // motion.div → the Center's own h-full root) only works if every link
      // actually sets a height — returning children bare here was the
      // missing link that let the page scroll instead of the Center's own
      // internal panes.
      if (this.props.onglet) return this.props.children;
      return <div className="h-full">{this.props.children}</div>;
    }

    return (
      <div className="rounded-lg border border-hermes-red/40 bg-hermes-red/5 p-5">
        <div className="text-sm font-bold text-hermes-red font-mono mb-2">
          Ce panneau n&apos;a pas pu s&apos;afficher
        </div>
        <div className="text-xs text-hermes-text font-mono mb-3">
          <span className="text-hermes-muted">{this.props.onglet ? "Onglet :" : "Écran :"}</span> {this.props.viewKey}
        </div>
        <pre className="text-petit text-hermes-muted font-mono whitespace-pre-wrap break-words max-h-40 overflow-y-auto">
          {this.state.error.message}
        </pre>
        <div className="text-petit text-hermes-muted font-mono mt-3">
          {this.props.onglet ? "Les autres onglets marchent toujours." : "Le reste marche toujours : choisis un autre lieu dans la barre."}
        </div>
      </div>
    );
  }
}

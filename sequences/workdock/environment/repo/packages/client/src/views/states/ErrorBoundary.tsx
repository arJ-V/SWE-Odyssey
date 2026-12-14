// Keeps a failure while rendering one part of a page (the board, the task drawer) from blanking the
// whole app: the part shows what happened, and the rest of the page goes on working. `resetKey`
// starts the part again when what it shows changes (another task, another project).
import { Component, type ErrorInfo, type ReactNode } from "react";
import { t } from "../../i18n";

interface Props {
  /** Where this boundary is, for the console message. */
  name: string;
  resetKey?: string | number | null;
  children: ReactNode;
}

interface State {
  error: unknown;
  key: Props["resetKey"];
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null, key: this.props.resetKey };

  static getDerivedStateFromError(error: unknown): Partial<State> {
    return { error: error ?? new Error("render failed") };
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    if (props.resetKey !== state.key) return { error: null, key: props.resetKey };
    return null;
  }

  componentDidCatch(error: unknown, info: ErrorInfo): void {
    console.error(`workdock: ${this.props.name} failed to render`, error, info.componentStack);
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <div className="state state-error" role="alert">
        <p className="state-title">{t("state.error.render")}</p>
        <p className="state-body muted">{t("state.error.render.detail")}</p>
        <div className="state-action">
          <button type="button" onClick={() => window.location.reload()}>
            {t("state.reload")}
          </button>
        </div>
      </div>
    );
  }
}

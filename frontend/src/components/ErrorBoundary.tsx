import { Component, type ErrorInfo, type ReactNode } from "react";
import { RefreshCw, ShieldAlert } from "lucide-react";

interface Props {
  children: ReactNode;
}

interface State {
  hasError: boolean;
  message: string;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: "" };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error?.message || "خطأ غير متوقع في الواجهة" };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Soony UI boundary caught error:", error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div
          role="alert"
          className="h-full w-full flex flex-col items-center justify-center p-6 text-center space-y-3"
        >
          <div className="w-12 h-12 rounded-2xl bg-rose-500/20 text-rose-400 flex items-center justify-center">
            <ShieldAlert className="w-6 h-6" aria-hidden="true" />
          </div>
          <div className="text-base font-extrabold">حصل عطل بسيط أثناء عرض الشاشة</div>
          <div className="text-xs opacity-75 max-w-md font-mono">{this.state.message}</div>
          <button
            type="button"
            onClick={() => this.setState({ hasError: false, message: "" })}
            className="px-4 py-2 rounded-xl btn-accent text-xs font-bold inline-flex items-center gap-1.5"
          >
            <RefreshCw className="w-3.5 h-3.5" aria-hidden="true" />
            إعادة المحاولة
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}

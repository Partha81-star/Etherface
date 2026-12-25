import { ArrowLeft, Compass } from "lucide-react";
import { AppHeader } from "../components/AppHeader";

export function NotFoundPage({ navigate }: { navigate: (path: string) => void }) {
  return (
    <div className="app-shell">
      <AppHeader navigate={navigate} />
      <main className="page-loader">
        <span className="context-icon"><Compass size={28} /></span>
        <h1 className="not-found-title">This page doesn’t exist.</h1>
        <p>The link may be mistyped, or the page has moved.</p>
        <button type="button" className="button-primary" onClick={() => navigate("/")}><ArrowLeft size={17} /> Back to EtherFace</button>
      </main>
    </div>
  );
}

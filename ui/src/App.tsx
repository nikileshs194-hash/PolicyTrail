import { Link, Route, Routes, useLocation } from "react-router-dom";
import { useEffect } from "react";
import { AppProvider } from "./ctx";
import Nav from "./components/Nav";
import Home from "./pages/Home";
import Ask from "./pages/Ask";
import AtlasPage from "./pages/AtlasPage";
import Accuracy from "./pages/Accuracy";
import Schemes from "./pages/Schemes";
import NewWords from "./pages/NewWords";
import SearchBox from "./components/SearchBox";
import { Footer, Masthead } from "./components/Editorial";

function NotFound() {
  useEffect(() => {
    document.title = "Page not found · PolicyTrail";
  }, []);
  return (
    <main id="main" className="page">
      <Masthead no="404" kicker="Page not found" title={<>That page is not <em>in the speech.</em></>}
        lede="The address may be mistyped or the link may be old. Look up a theme instead, or go back to the start." />
      <div style={{ maxWidth: 720, marginTop: 36 }}>
        <SearchBox id="q-404" />
      </div>
      <p style={{ marginTop: 28, display: "flex", gap: 12, flexWrap: "wrap" }}>
        <Link className="btn" to="/">Back to the start</Link>
        <Link className="btn ghost" to="/atlas">Browse the theme atlas</Link>
      </p>
    </main>
  );
}

function ScrollReset() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
    if (pathname === "/") document.title = "PolicyTrail: six Union Budgets, one theme, every paragraph cited";
  }, [pathname]);
  return null;
}

function Page() {
  const location = useLocation();
  return (
    <div key={location.pathname} className="route">
      <Routes location={location}>
        <Route path="/" element={<Home />} />
        <Route path="/ask" element={<Ask />} />
        <Route path="/atlas" element={<AtlasPage />} />
        <Route path="/schemes" element={<Schemes />} />
        <Route path="/new-words" element={<NewWords />} />
        <Route path="/accuracy" element={<Accuracy />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
      <Footer />
    </div>
  );
}

export default function App() {
  return (
    <AppProvider>
      <a className="skip" href="#main">Skip to content</a>
      <div className="grain" aria-hidden="true" />
      <Nav />
      <ScrollReset />
      <Page />
    </AppProvider>
  );
}

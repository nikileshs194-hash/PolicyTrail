import { Link, Route, Routes, useLocation } from "react-router-dom";
import { useEffect } from "react";
import { AppProvider } from "./ctx";
import Nav from "./components/Nav";
import Home from "./pages/Home";
import Ask from "./pages/Ask";
import AtlasPage from "./pages/AtlasPage";
import Accuracy from "./pages/Accuracy";

function NotFound() {
  useEffect(() => {
    document.title = "Page not found · PolicyTrail";
  }, []);
  return (
    <main id="main" className="page">
      <div className="empty">
        <h1 style={{ fontSize: "3rem" }}>That page is not in the speech.</h1>
        <p>The address may be mistyped. Start again from the home page, or look up a theme.</p>
        <p><Link className="btn" to="/">Back to the start</Link></p>
      </div>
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

export default function App() {
  return (
    <AppProvider>
      <a className="skip" href="#main">Skip to content</a>
      <div className="grain" aria-hidden="true" />
      <Nav />
      <ScrollReset />
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/ask" element={<Ask />} />
        <Route path="/atlas" element={<AtlasPage />} />
        <Route path="/accuracy" element={<Accuracy />} />
        <Route path="*" element={<NotFound />} />
      </Routes>
    </AppProvider>
  );
}

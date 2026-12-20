import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";

const stored = () => localStorage.getItem("pt.theme");
const systemDark = () => window.matchMedia("(prefers-color-scheme: dark)").matches;

export default function Nav() {
  const [dark, setDark] = useState(() => (stored() ? stored() === "dark" : systemDark()));
  useEffect(() => {
    document.documentElement.dataset.theme = dark ? "dark" : "light";
  }, [dark]);
  const toggle = () => {
    localStorage.setItem("pt.theme", dark ? "light" : "dark");
    setDark(!dark);
  };
  const [solid, setSolid] = useState(false);
  const { pathname } = useLocation();

  useEffect(() => {
    const on = () => setSolid(window.scrollY > 30);
    on();
    window.addEventListener("scroll", on, { passive: true });
    return () => window.removeEventListener("scroll", on);
  }, [pathname]);

  return (
    <header className={`nav ${solid || pathname !== "/" ? "solid" : ""}`}>
      <Link to="/" className="brand" aria-label="PolicyTrail home">
        Policy<i>Trail</i>
      </Link>
      <nav className="nav-links" aria-label="Main">
        <NavLink to="/atlas">Atlas</NavLink>
        <NavLink to="/schemes">Schemes</NavLink>
        <NavLink to="/new-words" className="hide-s">New words</NavLink>
        <NavLink to="/accuracy">How accurate<span className="hide-s"> is this</span>?</NavLink>
        <button type="button" className="theme-toggle" onClick={toggle} aria-pressed={dark} aria-label="Dark mode" title="Dark mode">{dark ? "☀" : "☾"}</button>
      </nav>
    </header>
  );
}

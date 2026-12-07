import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { useApp } from "../ctx";

export default function Nav() {
  const [solid, setSolid] = useState(false);
  const { openPalette } = useApp();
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
        <NavLink to="/accuracy">How accurate<span className="hide-s"> is this</span>?</NavLink>
        <button className="btn small ghost hide-s" onClick={openPalette} aria-label="Open the command palette (Control K)">
          Search <span className="kbd">Ctrl K</span>
        </button>
      </nav>
    </header>
  );
}

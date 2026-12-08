import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";

export default function Nav() {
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
        <NavLink to="/ask" className="nav-search" aria-keyshortcuts="Control+K /">
          Search<span className="hide-s"> themes</span>
          <span className="kbd hide-s" aria-hidden="true">Ctrl K</span>
        </NavLink>
        <NavLink to="/atlas">Atlas</NavLink>
        <NavLink to="/accuracy">How accurate<span className="hide-s"> is this</span>?</NavLink>
      </nav>
    </header>
  );
}

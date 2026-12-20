import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";
import Lenis from "lenis";
import Cursor from "../components/Cursor";
import { useApp } from "../ctx";
import { fmtDate, hasWebGL, prefersReducedMotion, SHORT } from "../lib";
import { sceneState, storyIndex, STORY_END, STORY_START } from "../scene/state";
import type { SheetSpec } from "../scene/Scene";
import { IconArrow } from "../components/Icons";

gsap.registerPlugin(ScrollTrigger);
const Scene = lazy(() => import("../scene/Scene"));

const DEFAULT_ORDER = ["2022-23", "2023-24", "2024-25-interim", "2024-25", "2025-26", "2026-27"];

export default function Home() {
  const { speeches, serverDown } = useApp();
  const wrap = useRef<HTMLDivElement>(null);
  const wordmark = useRef<HTMLDivElement>(null);
  const heroCopy = useRef<HTMLDivElement>(null);
  const plate = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState(-1);
  const [gl] = useState(hasWebGL);
  const reduced = prefersReducedMotion();

  const list = useMemo(
    () =>
      speeches.length
        ? speeches
        : DEFAULT_ORDER.map((id, i) => ({ speech_id: id, label: `Budget ${SHORT[id]}`, date: null, order: i, paragraphs: null, sha256: null })),
    [speeches],
  );
  const sheets: SheetSpec[] = useMemo(
    () =>
      list.map((s) => ({
        label: SHORT[s.speech_id] ?? s.speech_id,
        caption: s.paragraphs ? `${s.paragraphs} numbered paragraphs` : "Union Budget speech",
      })),
    [list],
  );

  useEffect(() => {
    sceneState.reduced = reduced;
    const el = wrap.current!;
    let lenis: Lenis | null = null;
    let tick: ((t: number) => void) | null = null;
    if (!reduced) {
      lenis = new Lenis({ lerp: 0.09, wheelMultiplier: 0.9 });
      lenis.on("scroll", ScrollTrigger.update);
      tick = (t) => lenis!.raf(t * 1000);
      gsap.ticker.add(tick);
      gsap.ticker.lagSmoothing(0);
    }
    const update = () => {
      const max = el.offsetHeight - window.innerHeight;
      const p = Math.min(1, Math.max(0, (window.scrollY - el.offsetTop) / Math.max(1, max)));
      sceneState.progress = p;
      el.style.setProperty("--hero", String(Math.max(0, 1 - p / 0.1)));
      el.classList.toggle("in-hero", p < 0.1); // the drop shadow costs a filter pass: hero only
      // progress dashes: dash i fills on the way to speech i, so the row loads like a progress bar
      const n = DEFAULT_ORDER.length;
      const t = (p - STORY_START) / (STORY_END - STORY_START);
      el.querySelectorAll<HTMLElement>(".story-progress .dash").forEach((d, i) => {
        d.style.setProperty("--f", Math.min(1, Math.max(0, t * (n - 1) - i + 1)).toFixed(3));
      });
      // captions fade in only once the camera has settled on their sheet, and fade out before it moves on,
      // so the text never sits over the swinging thread / bookmark mid-rotation
      const nSp = DEFAULT_ORDER.length;
      const tf = t * (nSp - 1);
      const edge = Math.min(1, Math.max(0, (p - 0.115) / 0.02)) * Math.min(1, Math.max(0, (0.945 - p) / 0.02));
      el.querySelectorAll<HTMLElement>(".caption").forEach((c, i) => {
        const x = Math.min(1, Math.max(0, (0.36 - Math.abs(tf - i)) / 0.2)); // 1 near the sheet, 0 once 0.36 away
        const v = x * x * (3 - 2 * x) * edge;
        c.style.opacity = v.toFixed(3);
        c.style.transform = `translateY(${((1 - v) * 22).toFixed(1)}px)`;
        c.style.pointerEvents = v > 0.6 ? "auto" : "none";
      });
      setActive((a) => {
        const n = storyIndex(p, DEFAULT_ORDER.length);
        return a === n ? a : n;
      });
    };
    update();
    window.addEventListener("scroll", update, { passive: true });
    const onMove = (e: PointerEvent) => {
      sceneState.px = (e.clientX / window.innerWidth) * 2 - 1;
      sceneState.py = -((e.clientY / window.innerHeight) * 2 - 1);
    };
    window.addEventListener("pointermove", onMove, { passive: true });

    const ctx = gsap.context(() => {
      if (reduced) return;
      gsap.from(".wordmark span", { yPercent: 105, duration: 1.4, ease: "expo.out", stagger: 0.035, delay: 0.1 });
      gsap.from(".hero-copy > *", { opacity: 0, y: 24, filter: "blur(6px)", duration: 1, ease: "expo.out", stagger: 0.12, delay: 0.45 });
      // entrances animate children / clip-path only, so they never fight the scroll tweens below
      gsap.from(".hero-search > *", { opacity: 0, y: 24, duration: 1, ease: "expo.out", stagger: 0.08, delay: 0.8 });
      gsap.fromTo(plate.current, { clipPath: "inset(6% 4% 6% 4% round 40px)" },
        { clipPath: "inset(0% 0% 0% 0% round 28px)", duration: 1.3, ease: "expo.out", clearProps: "clipPath" });

      // scroll tweens: explicit start AND end values, so scrolling back up always restores the full hero
      const st = (start: string, end: string) => ({ trigger: el, start, end, scrub: true, invalidateOnRefresh: true });
      gsap.fromTo(plate.current, { scale: 1, opacity: 1, borderRadius: 28 },
        { scale: 0.9, opacity: 0, borderRadius: 48, ease: "none", immediateRender: false, scrollTrigger: st("2% top", "11% top") });
      gsap.fromTo(wordmark.current, { yPercent: 0, opacity: 1 },
        { yPercent: -14, opacity: 0, ease: "none", immediateRender: false, scrollTrigger: st("top top", "12% top") });
      gsap.fromTo([heroCopy.current, ".hero-search"], { opacity: 1, y: 0, pointerEvents: "auto" },
        { opacity: 0, y: -40, pointerEvents: "none", ease: "none", immediateRender: false, scrollTrigger: st("1% top", "9% top") });
    }, wrap);

    return () => {
      ctx.revert();
      window.removeEventListener("scroll", update);
      window.removeEventListener("pointermove", onMove);
      if (tick) gsap.ticker.remove(tick);
      lenis?.destroy();
      sceneState.progress = 0;
    };
  }, [reduced]);

  const jump = (i: number) => {
    const el = wrap.current!;
    const max = el.offsetHeight - window.innerHeight;
    const t = 0.13 + (i / (DEFAULT_ORDER.length - 1)) * (0.93 - 0.13);
    window.scrollTo({ top: el.offsetTop + max * t, behavior: reduced ? "auto" : "smooth" });
  };

  return (
    <main id="main">
      <Cursor />
      <div ref={wrap} className="scene-wrap">
        <div className="scene-sticky">
          <div ref={plate} className="hero-plate" aria-hidden="true" />
          <div ref={wordmark} className="wordmark" aria-hidden="true">
            {"Policy".split("").map((c, i) => (
              <span key={i} style={{ display: "inline-block", overflow: "hidden", verticalAlign: "bottom", paddingBottom: "0.08em" }}>
                <span style={{ display: "inline-block" }}>{c}</span>
              </span>
            ))}
            <i>
              {"Trail".split("").map((c, i) => (
                <span key={i} style={{ display: "inline-block", overflow: "hidden", verticalAlign: "bottom", paddingBottom: "0.08em" }}>
                  <span style={{ display: "inline-block" }}>{c}</span>
                </span>
              ))}
            </i>
          </div>

          {gl && !reduced ? (
            <Suspense fallback={null}>
              <Scene sheets={sheets} />
            </Suspense>
          ) : (
            <div className="scene-fallback" aria-hidden="true">
              {/* still rendered in Blender from the same model as the WebGL hero */}
              <img src="/models/bahi-khata.webp" alt="" width={723} height={900} decoding="async" />
            </div>
          )}

          <div ref={heroCopy} className="hero-copy">
            <h1>
              Six budgets. One theme. <em>Every paragraph cited.</em>
            </h1>
            <p className="lede">
              Type a theme and see what each Union Budget speech from 2022 to 2026 said about it, or that it said nothing,
              with the paragraph to check.
            </p>
          </div>
          <div className="hero-search">
            <Link to="/ask" className="hero-cta">
              <span>Search themes</span>
              <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
                <path d="M5 12h13M13 6l6 6-6 6" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </Link>
            {serverDown && (
              <p role="alert" className="banner alert" style={{ marginTop: 12 }}>
                The PolicyTrail server is not reachable right now, so searches will fail. If it is waking up, wait a minute and try again.
              </p>
            )}
          </div>
          <div className="scroll-cue" aria-hidden="true">
            Scroll to follow the thread
          </div>

          {list.map((s, i) => (
            <div key={s.speech_id} className={`caption ${i % 2 ? "right" : "left"} ${active === i ? "on" : ""}`} style={{ top: "30vh" }} aria-hidden={active !== i}>
              <h2>{SHORT[s.speech_id] ?? s.speech_id}</h2>
              <p className="meta">
                {s.speech_id === "2024-25-interim" ? "Interim Budget" : "Union Budget"}
                {s.date ? `, presented ${fmtDate(s.date)}` : ""}.{" "}
                {s.paragraphs ? `${s.paragraphs} numbered paragraphs, each one searchable and citable.` : ""}
              </p>
              <Link className="btn small ghost" to={`/year/${s.speech_id}`} tabIndex={active === i ? 0 : -1}>
                Read the {SHORT[s.speech_id] ?? s.speech_id} summary <IconArrow />
              </Link>
            </div>
          ))}
          <div className={`story-progress ${active >= 0 ? "on" : ""}`} role="group" aria-label="Jump to a speech">
            {list.map((s, i) => (
              <button key={s.speech_id} className="dash" onClick={() => jump(i)} aria-current={active === i} aria-label={`Show ${SHORT[s.speech_id]}`}>
                <span aria-hidden="true" />
              </button>
            ))}
          </div>
        </div>
      </div>

      <section className="section" aria-labelledby="how">
        <h2 id="how">It answers for every speech, and says so when there is nothing.</h2>
        <p className="lede">
          PolicyTrail does not summarise the Budget from memory. It searches the paragraphs of each speech, and
          shows its working.
        </p>
        <div className="check-grid">
          <div className="check-row">
            <h3>All six speeches, every time</h3>
            <p>
              A search never skips a year. Each speech is searched on its own, so a theme that dominates one speech cannot
              crowd out the others.
            </p>
          </div>
          <div className="check-row">
            <h3>A paragraph for every line</h3>
            <p>
              Each statement carries a chip such as [Budget 2025-26, Para 63]. Open it to read the full paragraph with the
              quoted sentence marked, and jump to the original PDF page.
            </p>
          </div>
          <div className="check-row">
            <h3>“No mention” is an answer</h3>
            <p>
              When a speech does not cover a theme, PolicyTrail says so and shows the three closest paragraphs with
              their scores, including any paragraph that uses a search word without being about the theme.
            </p>
          </div>
          <div className="check-row">
            <h3>It never judges</h3>
            <p>
              Questions about whether a policy worked, who was best or what to invest in are declined, and the neutral
              timeline is shown instead. Every refusal and every removed sentence is logged.
            </p>
          </div>
        </div>
      </section>

      <section className="cta-band" aria-labelledby="cta">
        <div className="inner">
          <h2 id="cta">Start with a theme you already know.</h2>
          <Link to="/atlas" className="btn">
            Browse the theme atlas <IconArrow />
          </Link>
        </div>
      </section>
    </main>
  );
}

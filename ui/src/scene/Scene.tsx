import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Environment, Lightformer, useGLTF } from "@react-three/drei";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { sceneState, STORY_END, STORY_START } from "./state";

/**
 * The signature visual. Hero: the bahi-khata, the red cloth folder carried on Budget day, modelled
 * in Blender (ui/blender/bahi_khata.py) and loaded as /models/bahi-khata.glb. On scroll it shrinks
 * to the start of the trail, the six speeches come out of it as paper sheets on a rising spiral, and
 * a marigold thread draws itself through them with one bead travelling along it. Nothing is fetched
 * from a third party: the model is served by PolicyTrail itself, lighting is procedural.
 */

export interface SheetSpec {
  label: string; // "2025–26"
  caption: string; // small line printed on the sheet
}

const smooth = (x: number) => x * x * (3 - 2 * x);
const clamp01 = (x: number) => Math.min(1, Math.max(0, x));
/** 0 in the hero, 1 once the pages are out: drives the folder, the sheets and the thread. */
const emerge = (p: number, delay = 0) => smooth(clamp01((p - 0.025 - delay) / 0.085));

const KHATA_TUCK = new THREE.Vector3(-1.75, -2.45, 1.25); // where the thread begins
const R = 3.1; // spiral radius
const RISE = 0.55; // vertical step per sheet
const TURN = 0.98; // radians per sheet

function sheetPose(i: number) {
  const a = i * TURN - 0.5;
  const pos = new THREE.Vector3(Math.sin(a) * R, (i - 2.5) * RISE, Math.cos(a) * R - R);
  const yaw = a; // sheet faces outward along its radius
  return { pos, yaw, a };
}

function makeTexture(spec: SheetSpec): THREE.CanvasTexture {
  const w = 640;
  const h = 880;
  const c = document.createElement("canvas");
  c.width = w;
  c.height = h;
  const g = c.getContext("2d")!;
  g.fillStyle = "#fcf8f2";
  g.fillRect(0, 0, w, h);
  // faint ruled lines like a printed speech
  g.strokeStyle = "rgba(40,36,70,0.13)";
  g.lineWidth = 2;
  for (let y = 430; y < h - 70; y += 34) {
    const len = 60 + ((y * 7) % 90);
    g.beginPath();
    g.moveTo(64, y);
    g.lineTo(w - 64 - len, y);
    g.stroke();
  }
  g.fillStyle = "#635f76";
  g.font = '500 30px "Schibsted Grotesk Variable", system-ui, sans-serif';
  g.fillText("UNION BUDGET", 64, 96);
  g.fillStyle = "#1c1a2b";
  const [a, b] = spec.label.split("–");
  let size = 176; // shrink long labels ("Interim 2024") to fit the sheet
  g.font = `400 ${size}px "Instrument Serif", serif`;
  while (g.measureText(a).width > w - 112 && size > 60) {
    size -= 4;
    g.font = `400 ${size}px "Instrument Serif", serif`;
  }
  g.fillText(a, 56, 290);
  if (b) {
    g.fillStyle = "#b8321f";
    g.font = 'italic 400 120px "Instrument Serif", serif';
    g.fillText("–" + b, 62, 392);
  }
  g.fillStyle = "#635f76";
  g.font = '400 28px "Schibsted Grotesk Variable", system-ui, sans-serif';
  g.fillText(spec.caption, 64, h - 36);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

function Sheet({ spec, index }: { spec: SheetSpec; index: number }) {
  const ref = useRef<THREE.Group>(null);
  const { pos, yaw } = useMemo(() => sheetPose(index), [index]);
  const [map, setMap] = useState<THREE.CanvasTexture | null>(null);

  useEffect(() => {
    let live = true;
    const draw = () => live && setMap(makeTexture(spec));
    Promise.all([
      document.fonts.load('176px "Instrument Serif"'),
      document.fonts.load('30px "Schibsted Grotesk Variable"'),
    ]).then(draw, draw);
    return () => {
      live = false;
    };
  }, [spec]);
  useEffect(() => () => map?.dispose(), [map]);

  const geo = useMemo(() => {
    // a gently curled page: subtle bend along x so light rolls across it
    const g = new THREE.PlaneGeometry(1.9, 2.6, 24, 1);
    const p = g.attributes.position;
    for (let i = 0; i < p.count; i++) {
      const x = p.getX(i);
      p.setZ(i, Math.pow(x / 0.95, 2) * 0.09);
    }
    g.computeVertexNormals();
    return g;
  }, []);
  useEffect(() => () => geo.dispose(), [geo]);

  useFrame(({ clock }) => {
    const g = ref.current;
    if (!g) return;
    const e = emerge(sceneState.progress, index * 0.011);
    g.visible = e > 0.002;
    g.position.lerpVectors(KHATA_TUCK, pos, e);
    g.scale.setScalar(0.12 + 0.88 * e);
    g.rotation.set(0, yaw * e - 0.4 * (1 - e), (1 - e) * 0.5);
    if (!sceneState.reduced) g.position.y += Math.sin(clock.elapsedTime * 0.6 + index) * 0.035 * e;
  });

  return (
    <group ref={ref} position={pos} rotation={[0, yaw, 0]} visible={false}>
      <mesh geometry={geo} castShadow>
        <meshPhysicalMaterial
          key={map ? "textured" : "plain"}
          map={map}
          emissive="#fff8ec"
          emissiveMap={map}
          emissiveIntensity={0.35}
          color={map ? "#ffffff" : "#fbf8f2"}
          roughness={0.82}
          sheen={0.6}
          sheenColor={new THREE.Color("#fff4dd")}
          side={THREE.FrontSide}
        />
      </mesh>
      <mesh geometry={geo} rotation={[0, Math.PI, 0]} position={[0, 0, -0.004]}>
        <meshStandardMaterial color="#efe7d8" roughness={0.9} side={THREE.FrontSide} />
      </mesh>
    </group>
  );
}

function useThread() {
  return useMemo(() => {
    const pts: THREE.Vector3[] = [KHATA_TUCK.clone().add(new THREE.Vector3(0.1, 0.25, 0))];
    for (let i = 0; i < 6; i++) {
      const { pos, yaw } = sheetPose(i);
      // pass through the sheet slightly in front of and behind its plane
      const n = new THREE.Vector3(Math.sin(yaw), 0, Math.cos(yaw));
      pts.push(pos.clone().addScaledVector(n, 0.22).add(new THREE.Vector3(0, -0.5, 0)));
      pts.push(pos.clone().addScaledVector(n, -0.22).add(new THREE.Vector3(0, 0.15, 0)));
    }
    const last = pts[pts.length - 1];
    pts.push(last.clone().add(new THREE.Vector3(1.1, 0.8, 0.9)));
    return new THREE.CatmullRomCurve3(pts, false, "centripetal", 0.4);
  }, []);
}

function Thread() {
  const curve = useThread();
  const beadRef = useRef<THREE.Mesh>(null);
  const tube = useMemo(() => new THREE.TubeGeometry(curve, 360, 0.016, 10, false), [curve]);
  useEffect(() => () => tube.dispose(), [tube]);

  useFrame(() => {
    // the thread unspools out of the folder, then the bead rides it through the story
    const drawn = emerge(sceneState.progress, 0.02);
    const total = tube.index ? tube.index.count : 0;
    tube.setDrawRange(0, Math.floor((total * drawn) / 3) * 3);
    if (!beadRef.current) return;
    beadRef.current.visible = drawn > 0.6;
    const t = THREE.MathUtils.clamp(
      0.04 + ((sceneState.progress - 0.02) / (STORY_END - 0.02)) * 0.92,
      0,
      1,
    );
    beadRef.current.position.copy(curve.getPointAt(t));
  });

  return (
    <group>
      <mesh geometry={tube}>
        <meshStandardMaterial color="#e2a43a" metalness={1} roughness={0.25} envMapIntensity={1.4} />
      </mesh>
      <mesh ref={beadRef}>
        <sphereGeometry args={[0.085, 32, 32]} />
        <meshStandardMaterial color="#f6c46b" metalness={1} roughness={0.12} envMapIntensity={2} />
      </mesh>
    </group>
  );
}

function Dust() {
  const geo = useMemo(() => {
    const n = 160;
    const arr = new Float32Array(n * 3);
    let s = 7;
    const rnd = () => ((s = (s * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < n; i++) {
      arr[i * 3] = (rnd() - 0.5) * 12;
      arr[i * 3 + 1] = (rnd() - 0.5) * 7;
      arr[i * 3 + 2] = (rnd() - 0.5) * 9 - 2;
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(arr, 3));
    return g;
  }, []);
  useEffect(() => () => geo.dispose(), [geo]);
  const ref = useRef<THREE.Points>(null);
  useFrame((_, dt) => {
    if (ref.current && !sceneState.reduced) ref.current.rotation.y += dt * 0.012;
  });
  return (
    <points ref={ref} geometry={geo}>
      <pointsMaterial color="#e2a43a" size={0.028} sizeAttenuation transparent opacity={0.55} depthWrite={false} />
    </points>
  );
}



const MODEL_URL = "/models/bahi-khata.glb";

/** A fine woven-cloth normal map, drawn once, so the folder reads as fabric rather than plastic. */
function weaveNormal(): THREE.CanvasTexture {
  const n = 64;
  const c = document.createElement("canvas");
  c.width = c.height = n;
  const g = c.getContext("2d")!;
  const img = g.createImageData(n, n);
  for (let y = 0; y < n; y++)
    for (let x = 0; x < n; x++) {
      const over = ((x >> 2) + (y >> 2)) % 2 === 0; // basket weave: warp over weft, alternating
      const u = Math.sin(((over ? x : y) % 4) / 4 * Math.PI);
      const nx = over ? 0 : (u - 0.5) * 0.9;
      const ny = over ? (u - 0.5) * 0.9 : 0;
      const i = (y * n + x) * 4;
      img.data[i] = 128 + nx * 127;
      img.data[i + 1] = 128 + ny * 127;
      img.data[i + 2] = 255;
      img.data[i + 3] = 255;
    }
  g.putImageData(img, 0, 0);
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.repeat.set(26, 26);
  return t;
}

function Khata() {
  const { scene } = useGLTF(MODEL_URL, false);
  const ref = useRef<THREE.Group>(null);
  const narrow = typeof window !== "undefined" && window.innerWidth < 880;
  const hero = useMemo(
    () => ({ pos: narrow ? new THREE.Vector3(0.15, -0.35, 1.4) : new THREE.Vector3(0.3, -0.78, 1.6), scale: narrow ? 1.05 : 1.28 }),
    [narrow],
  );
  useEffect(() => {
    const weave = weaveNormal();
    scene.traverse((o) => {
      const m = (o as THREE.Mesh).material as THREE.MeshPhysicalMaterial | undefined;
      if (!m) return;
      if (m.name.startsWith("Cloth")) {
        // a shade brighter and warmer than the plate behind it, so the folder lifts off the field
        m.color.set(m.name === "ClothFlap" ? "#c73a22" : "#d8492c");
        m.sheenColor = new THREE.Color("#ffc2a6");
        m.sheen = 0.9;
        m.normalMap = weave;
        m.normalScale = new THREE.Vector2(0.45, 0.45);
        m.needsUpdate = true;
      }
      if (m.name === "Gold" || m.name === "Cord") {
        m.envMapIntensity = 2.2;
        m.roughness = Math.max(m.roughness, 0.32);
      }
    });
    return () => weave.dispose();
  }, [scene]);

  useFrame(({ clock }) => {
    const g = ref.current;
    if (!g) return;
    const p = sceneState.progress;
    const e = emerge(p);
    const time = sceneState.reduced ? 0 : clock.elapsedTime;
    g.position.lerpVectors(hero.pos, KHATA_TUCK, e);
    g.position.y += Math.sin(time * 0.8) * 0.06 * (1 - e);
    g.scale.setScalar(THREE.MathUtils.lerp(hero.scale, 0.42, e));
    // the LUMEN diagonal in the hero, settling flat as it becomes the start of the trail
    g.rotation.set(
      0.12 - sceneState.py * 0.12 * (1 - e) + e * 0.25,
      -0.42 + Math.sin(time * 0.35) * 0.12 * (1 - e) + sceneState.px * 0.25 * (1 - e) + e * 0.9,
      -0.5 * (1 - e) - 0.1 * e,
    );
  });
  return (
    <group ref={ref}>
      <primitive object={scene} />
    </group>
  );
}
useGLTF.preload(MODEL_URL, false);

function Rig({ count }: { count: number }) {
  const { camera } = useThree();
  const look = useRef(new THREE.Vector3());
  const desired = useRef(new THREE.Vector3());
  const wantLook = useRef(new THREE.Vector3());
  const overview = useMemo(() => ({ pos: new THREE.Vector3(0.6, 0.15, 8.8), look: new THREE.Vector3(0, 0, -1.2) }), []);

  useFrame((_, dt) => {
    const p = sceneState.progress;
    const k = 1 - Math.pow(0.0015, dt); // frame-rate independent smoothing
    // story position along the sheets (float index)
    const t = THREE.MathUtils.clamp((p - STORY_START) / (STORY_END - STORY_START), 0, 1) * (count - 1);
    const i0 = Math.floor(t);
    const i1 = Math.min(count - 1, i0 + 1);
    const f = smooth(t - i0);
    const poseFor = (i: number) => {
      const { pos, yaw } = sheetPose(i);
      const n = new THREE.Vector3(Math.sin(yaw), 0, Math.cos(yaw));
      const right = new THREE.Vector3(n.z, 0, -n.x);
      // captions alternate left/right: put the sheet on the opposite side of the screen
      const shift = (i % 2 === 0 ? -1 : 1) * 1.9 * (window.innerWidth > 880 ? 1 : 0);
      return {
        cam: pos.clone().addScaledVector(n, 6.6).addScaledVector(right, shift).add(new THREE.Vector3(0, 0.1, 0)),
        look: pos.clone().addScaledVector(right, shift),
      };
    };
    const a = poseFor(i0);
    const b = poseFor(i1);
    const storyPos = a.cam.clone().lerp(b.cam, f);
    const storyLook = a.look.clone().lerp(b.look, f);

    // blend overview -> story -> overview at the ends
    const intro = smooth(THREE.MathUtils.clamp((p - 0.02) / (STORY_START - 0.02), 0, 1));
    const outro = smooth(THREE.MathUtils.clamp((p - STORY_END) / (1 - STORY_END), 0, 1));
    desired.current.copy(overview.pos).lerp(storyPos, intro).lerp(overview.pos, outro);
    wantLook.current.copy(overview.look).lerp(storyLook, intro).lerp(overview.look, outro);

    // pointer parallax (small, the camera stays readable)
    const par = sceneState.reduced ? 0 : 1;
    desired.current.x += sceneState.px * 0.35 * par;
    desired.current.y += sceneState.py * 0.22 * par;

    camera.position.lerp(desired.current, k);
    look.current.lerp(wantLook.current, k);
    camera.lookAt(look.current);
  });
  return null;
}

function Lights() {
  return (
    <>
      <ambientLight intensity={0.6} color="#fff4ea" />
      <directionalLight position={[4, 6, 5]} intensity={2.1} color="#fff1d6" />
      <directionalLight position={[-5, 2, -3]} intensity={0.5} color="#ffe2c2" />
      <Environment resolution={256} frames={1}>
        <Lightformer form="rect" intensity={3.2} color="#fff3dc" position={[0, 5, 4]} scale={[10, 2.5, 1]} />
        <Lightformer form="rect" intensity={1.6} color="#ffd9a8" position={[-6, 1, 2]} rotation-y={Math.PI / 2} scale={[8, 3, 1]} />
        <Lightformer form="ring" intensity={2} color="#ffffff" position={[5, 2, -3]} scale={4} />
        <Lightformer form="rect" intensity={2.4} color="#fff8ee" position={[0, 0, 8]} scale={[6, 6, 1]} />
      </Environment>
    </>
  );
}

export default function Scene({ sheets }: { sheets: SheetSpec[] }) {
  const [visible, setVisible] = useState(true);
  const host = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => setVisible(e.isIntersecting), { threshold: 0 });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  return (
    <div ref={host} className="scene-canvas" aria-hidden="true">
      <Canvas
        dpr={[1, 1.75]}
        frameloop={visible && !sceneState.reduced ? "always" : "demand"}
        camera={{ fov: 34, near: 0.1, far: 60, position: [0.6, 0.15, 8.8] }}
        gl={{ alpha: true, antialias: true, powerPreference: "high-performance" }}
        onCreated={({ gl }) => {
          gl.setClearColor(0x000000, 0);
          gl.toneMapping = THREE.ACESFilmicToneMapping;
          gl.toneMappingExposure = 1.05;
        }}
      >
        <Lights />
        <Rig count={sheets.length} />
        <group>
          {sheets.map((s, i) => (
            <Sheet key={s.label + i} spec={s} index={i} />
          ))}
          <Thread />
          <Dust />
          <Suspense fallback={null}>
            <Khata />
          </Suspense>
        </group>
      </Canvas>
    </div>
  );
}

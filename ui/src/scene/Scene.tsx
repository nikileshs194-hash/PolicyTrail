import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Environment, Lightformer } from "@react-three/drei";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { sceneState, STORY_END, STORY_START } from "./state";

/**
 * The signature visual: six paper sheets (the six Budget speeches) standing on a rising spiral, a
 * golden thread (the "trail") running through all of them, and one bead travelling along it as the
 * visitor scrolls. Everything is procedural: no external models, textures or HDRIs are downloaded.
 */

export interface SheetSpec {
  label: string; // "2025–26"
  caption: string; // small line printed on the sheet
}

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
  g.fillStyle = "#fbf8f2";
  g.fillRect(0, 0, w, h);
  // faint ruled lines like a printed speech
  g.strokeStyle = "rgba(60,48,32,0.14)";
  g.lineWidth = 2;
  for (let y = 430; y < h - 70; y += 34) {
    const len = 60 + ((y * 7) % 90);
    g.beginPath();
    g.moveTo(64, y);
    g.lineTo(w - 64 - len, y);
    g.stroke();
  }
  g.fillStyle = "#6a6054";
  g.font = '500 30px "Schibsted Grotesk Variable", system-ui, sans-serif';
  g.fillText("UNION BUDGET", 64, 96);
  g.fillStyle = "#1a1612";
  g.font = '400 176px "Instrument Serif", serif';
  const [a, b] = spec.label.split("–");
  g.fillText(a, 56, 290);
  if (b) {
    g.fillStyle = "#8a2818";
    g.font = 'italic 400 120px "Instrument Serif", serif';
    g.fillText("–" + b, 62, 392);
  }
  g.fillStyle = "#6a6054";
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
    if (!ref.current || sceneState.reduced) return;
    ref.current.position.y = pos.y + Math.sin(clock.elapsedTime * 0.6 + index) * 0.035;
  });

  return (
    <group ref={ref} position={pos} rotation={[0, yaw, 0]}>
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
    const pts: THREE.Vector3[] = [new THREE.Vector3(-1.6, -2.2, 1.4)];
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
    if (!beadRef.current) return;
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
        <meshStandardMaterial color="#c79b52" metalness={1} roughness={0.22} envMapIntensity={1.5} />
      </mesh>
      <mesh ref={beadRef}>
        <sphereGeometry args={[0.085, 32, 32]} />
        <meshStandardMaterial color="#e6c27a" metalness={1} roughness={0.12} envMapIntensity={2} />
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
      <pointsMaterial color="#b08a4a" size={0.028} sizeAttenuation transparent opacity={0.55} depthWrite={false} />
    </points>
  );
}

const smooth = (x: number) => x * x * (3 - 2 * x);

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
      <ambientLight intensity={0.55} color="#fff6e6" />
      <directionalLight position={[4, 6, 5]} intensity={1.7} color="#fff1d6" />
      <directionalLight position={[-5, 2, -3]} intensity={0.5} color="#ffe2c2" />
      <Environment resolution={256} frames={1}>
        <Lightformer form="rect" intensity={3.2} color="#fff3dc" position={[0, 5, 4]} scale={[10, 2.5, 1]} />
        <Lightformer form="rect" intensity={1.6} color="#ffd9a8" position={[-6, 1, 2]} rotation-y={Math.PI / 2} scale={[8, 3, 1]} />
        <Lightformer form="ring" intensity={2} color="#ffffff" position={[5, 2, -3]} scale={4} />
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
        </group>
      </Canvas>
    </div>
  );
}

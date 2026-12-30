import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";

const W = 3.37;
const H = 2.12;
const R = 0.19;

function roundedRect(w: number, h: number, r: number) {
  const s = new THREE.Shape();
  s.moveTo(-w / 2 + r, -h / 2);
  s.lineTo(w / 2 - r, -h / 2).quadraticCurveTo(w / 2, -h / 2, w / 2, -h / 2 + r);
  s.lineTo(w / 2, h / 2 - r).quadraticCurveTo(w / 2, h / 2, w / 2 - r, h / 2);
  s.lineTo(-w / 2 + r, h / 2).quadraticCurveTo(-w / 2, h / 2, -w / 2, h / 2 - r);
  s.lineTo(-w / 2, -h / 2 + r).quadraticCurveTo(-w / 2, -h / 2, -w / 2 + r, -h / 2);
  return s;
}

/** The printing on the card's face: mark, chip and an obviously made-up holder. */
function printCard() {
  const c = document.createElement("canvas");
  c.width = 1348;
  c.height = 848;
  const g = c.getContext("2d")!;
  // Brushed black metal, lighter where the light falls.
  const metal = g.createLinearGradient(0, 0, 1348, 848);
  for (const [at, shade] of [[0, "#4a4440"], [0.28, "#1c1917"], [0.5, "#0f0d0c"], [0.72, "#37302b"], [1, "#141110"]] as const) metal.addColorStop(at, shade);
  g.fillStyle = metal;
  g.beginPath();
  g.roundRect(0, 0, 1348, 848, 76);
  g.fill();
  g.save();
  g.clip();
  for (let y = 0; y < 848; y += 2) {
    g.fillStyle = `rgba(255,236,214,${(Math.sin(y * 12.9898) * 0.5 + 0.5) * 0.035})`;
    g.fillRect(0, y, 1348, 1);
  }
  g.strokeStyle = "rgba(255,122,0,.2)";
  g.lineWidth = 3;
  for (let i = 0; i < 5; i++) {
    g.beginPath();
    g.moveTo(-40, 520 + i * 74);
    g.bezierCurveTo(260, 300 + i * 74, 520, 300 + i * 74, 720, 520 + i * 74);
    g.bezierCurveTo(920, 740 + i * 74, 1160, 740 + i * 74, 1420, 480 + i * 74);
    g.stroke();
  }
  g.restore();
  const orange = g.createLinearGradient(90, 90, 230, 230);
  orange.addColorStop(0, "#ff5500");
  orange.addColorStop(1, "#ffb347");
  g.lineCap = "round";
  g.lineWidth = 15;
  const wave = (x: number, y: number, s: number) => {
    g.beginPath();
    g.moveTo(x, y);
    g.bezierCurveTo(x + 18 * s, y - 22 * s, x + 37 * s, y - 22 * s, x + 55 * s, y);
    g.bezierCurveTo(x + 73 * s, y + 22 * s, x + 92 * s, y + 22 * s, x + 110 * s, y);
    g.stroke();
  };
  g.strokeStyle = orange;
  wave(96, 120, 1);
  g.strokeStyle = "#f5f5f5";
  wave(96, 160, 1);
  g.fillStyle = "#f5f5f5";
  g.font = "600 52px 'Space Grotesk Variable', sans-serif";
  g.fillText("PayStream AI", 236, 158);
  const chip = g.createLinearGradient(96, 330, 250, 450);
  chip.addColorStop(0, "#ffdca8");
  chip.addColorStop(0.5, "#c67a2c");
  chip.addColorStop(1, "#ffc777");
  g.fillStyle = chip;
  g.beginPath();
  g.roundRect(96, 322, 160, 122, 24);
  g.fill();
  g.strokeStyle = "rgba(70,38,10,.65)";
  g.lineWidth = 4;
  g.strokeRect(148, 322, 56, 122);
  g.beginPath();
  g.moveTo(96, 362); g.lineTo(148, 362); g.moveTo(96, 404); g.lineTo(148, 404);
  g.moveTo(204, 362); g.lineTo(256, 362); g.moveTo(204, 404); g.lineTo(256, 404);
  g.stroke();
  g.fillStyle = "rgba(245,245,245,.92)";
  g.font = "500 62px 'Space Grotesk Variable', sans-serif";
  g.fillText("@yourname", 96, 640);
  g.fillStyle = "rgba(245,245,245,.6)";
  g.font = "400 38px 'Inter Variable', sans-serif";
  g.fillText("Simulated wallet", 96, 740);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}

/** Reflections for the metal: a black room with a few strip lights, baked once. */
function StudioLight() {
  const { gl, scene } = useThree();
  useEffect(() => {
    const room = new THREE.Scene();
    const strip = (color: string, power: number, at: [number, number, number], size: [number, number]) => {
      const m = new THREE.Mesh(new THREE.PlaneGeometry(...size), new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(power), side: THREE.DoubleSide }));
      m.position.set(...at);
      m.lookAt(0, 0, 0);
      room.add(m);
    };
    strip("#ff5500", 16, [-6, 1.5, 2], [1.4, 8]);
    strip("#ffb347", 9, [6, 3, 3], [1, 7]);
    strip("#fff4e6", 7, [0, 6, 4], [10, 3]);
    strip("#ffd9b0", 2.2, [3, 1, 8], [5, 5]);
    strip("#ff7a00", 5, [2, -6, 3], [8, 1.2]);
    const pmrem = new THREE.PMREMGenerator(gl);
    const target = pmrem.fromScene(room, 0.02);
    scene.environment = target.texture;
    return () => {
      scene.environment = null;
      target.dispose();
      pmrem.dispose();
    };
  }, [gl, scene]);
  return null;
}

function Card() {
  const body = useMemo(() => {
    const g = new THREE.ExtrudeGeometry(roundedRect(W, H, R), { depth: 0.05, bevelEnabled: true, bevelSize: 0.018, bevelThickness: 0.018, bevelSegments: 4, curveSegments: 20 });
    g.center();
    return g;
  }, []);
  const rim = useMemo(() => {
    const points = roundedRect(W + 0.045, H + 0.045, R + 0.02).getPoints(24).map((p) => new THREE.Vector3(p.x, p.y, 0));
    return new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points, true), 260, 0.008, 6, true);
  }, []);
  const print = useMemo(printCard, []);
  return (
    <group>
      <mesh geometry={body}>
        <meshPhysicalMaterial color="#1b1817" metalness={1} roughness={0.27} clearcoat={0.7} clearcoatRoughness={0.18} envMapIntensity={1.15} />
      </mesh>
      <mesh geometry={rim}>
        <meshBasicMaterial color="#ff7a1a" toneMapped={false} />
      </mesh>
      <mesh position={[0, 0, 0.0445]}>
        <planeGeometry args={[W, H]} />
        <meshStandardMaterial map={print} transparent metalness={0.6} roughness={0.42} envMapIntensity={1.6} />
      </mesh>
    </group>
  );
}

/** A payment in orbit: a bright head and the arc of light behind it. */
function Orbit({ radius, tilt, speed, phase, color }: { radius: number; tilt: [number, number, number]; speed: number; phase: number; color: string }) {
  const spin = useRef<THREE.Group>(null);
  const trail = useMemo(() => {
    const arc = 1.5;
    const g = new THREE.TorusGeometry(radius, 0.011, 6, 90, arc);
    const c = new THREE.Color(color);
    const at = g.attributes.position;
    const colors = new Float32Array(at.count * 3);
    for (let i = 0; i < at.count; i++) {
      const k = Math.max(0, Math.min(1, Math.atan2(at.getY(i), at.getX(i)) / arc)) ** 2.4;
      colors.set([c.r * k, c.g * k, c.b * k], i * 3);
    }
    g.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    g.rotateZ(-arc);
    return g;
  }, [radius, color]);
  useFrame((_, dt) => {
    if (spin.current) spin.current.rotation.z += Math.min(dt, 0.05) * speed;
  });
  return (
    <group rotation={tilt}>
      <mesh>
        <torusGeometry args={[radius, 0.0028, 4, 160]} />
        <meshBasicMaterial color="#ff7a00" transparent opacity={0.17} />
      </mesh>
      <group ref={spin} rotation={[0, 0, phase]}>
        <mesh geometry={trail} scale={[1, Math.sign(speed), 1]}>
          <meshBasicMaterial vertexColors transparent blending={THREE.AdditiveBlending} depthWrite={false} toneMapped={false} />
        </mesh>
        <mesh position={[radius, 0, 0]}>
          <sphereGeometry args={[0.052, 18, 18]} />
          <meshBasicMaterial color={color} toneMapped={false} />
        </mesh>
      </group>
    </group>
  );
}

/** A soft round point; the default is a square. */
function roundDot() {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d")!;
  const glow = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  glow.addColorStop(0, "#fff");
  glow.addColorStop(0.35, "rgba(255,255,255,.85)");
  glow.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = glow;
  g.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}

/** Drops to one pixel per point on a graphics chip that can't keep up. */
function KeepsUp() {
  const setDpr = useThree((s) => s.setDpr);
  const seen = useRef({ frames: 0, time: 0, done: false });
  useFrame((_, dt) => {
    const s = seen.current;
    if (s.done || dt > 0.2) return; // a paused tab isn't a slow one
    s.frames += 1;
    s.time += dt;
    if (s.frames < 90) return;
    s.done = true;
    if (s.time / s.frames > 1 / 45) setDpr(1);
  });
  return null;
}

/** Wallets far behind the card, and payments running between them. */
function Network() {
  const { nodes, links, linkGeometry, nodeGeometry } = useMemo(() => {
    let seed = 7;
    const rand = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const nodes = Array.from({ length: 46 }, () => new THREE.Vector3((rand() - 0.5) * 15, (rand() - 0.5) * 8, -3 - rand() * 3));
    const links: [THREE.Vector3, THREE.Vector3][] = [];
    nodes.forEach((a, i) => nodes.slice(i + 1).forEach((b) => a.distanceTo(b) < 2.5 && links.push([a, b])));
    return { nodes, links, linkGeometry: new THREE.BufferGeometry().setFromPoints(links.flat()), nodeGeometry: new THREE.BufferGeometry().setFromPoints(nodes) };
  }, []);
  const pulses = useMemo(() => Array.from({ length: 14 }, (_, i) => ({ link: (i * 5) % links.length, t: i / 14, speed: 0.25 + (i % 4) * 0.09 })), [links]);
  const pulseGeometry = useMemo(() => new THREE.BufferGeometry().setFromPoints(pulses.map(() => new THREE.Vector3())), [pulses]);
  const at = useMemo(() => new THREE.Vector3(), []);
  const dot = useMemo(roundDot, []);
  useFrame((_, dt) => {
    const position = pulseGeometry.attributes.position as THREE.BufferAttribute;
    pulses.forEach((p, i) => {
      p.t += Math.min(dt, 0.05) * p.speed;
      if (p.t > 1) {
        p.t = 0;
        p.link = (p.link + 11) % links.length;
      }
      at.lerpVectors(links[p.link][0], links[p.link][1], p.t);
      position.setXYZ(i, at.x, at.y, at.z);
    });
    position.needsUpdate = true;
  });
  return (
    <group>
      <lineSegments geometry={linkGeometry}>
        <lineBasicMaterial color="#ff7a00" transparent opacity={0.13} />
      </lineSegments>
      <points geometry={nodeGeometry} key={nodes.length}>
        <pointsMaterial color="#c98a55" size={0.075} map={dot} transparent opacity={0.7} />
      </points>
      <points geometry={pulseGeometry} frustumCulled={false}>
        <pointsMaterial color="#ffb347" size={0.16} map={dot} transparent blending={THREE.AdditiveBlending} depthWrite={false} toneMapped={false} />
      </points>
    </group>
  );
}

function Stage() {
  const rig = useRef<THREE.Group>(null);
  const world = useRef<THREE.Group>(null);
  const pointer = useRef({ x: 0, y: 0 });
  const { viewport } = useThree();
  useEffect(() => {
    const move = (e: PointerEvent) => {
      pointer.current = { x: (e.clientX / window.innerWidth) * 2 - 1, y: (e.clientY / window.innerHeight) * 2 - 1 };
    };
    window.addEventListener("pointermove", move, { passive: true });
    return () => window.removeEventListener("pointermove", move);
  }, []);
  useFrame(({ clock }, dt) => {
    const t = clock.elapsedTime;
    const { x, y } = pointer.current;
    const ease = 1 - Math.exp(-4 * Math.min(dt, 0.05));
    if (rig.current) {
      const intro = 1 - Math.exp(-1.6 * t); // turns in to face you
      const r = rig.current.rotation;
      r.y += (-0.42 + x * 0.38 + (1 - intro) * 2.4 - r.y) * ease;
      r.x += (0.2 + y * 0.24 - r.x) * ease;
      r.z = 0.1 + Math.sin(t * 0.5) * 0.025;
      rig.current.position.y = Math.sin(t * 0.8) * 0.09;
    }
    if (world.current) {
      world.current.position.x += (-x * 0.25 - world.current.position.x) * ease;
      world.current.position.y += (y * 0.18 - world.current.position.y) * ease;
    }
  });
  return (
    <>
      <group ref={world}>
        <Network />
      </group>
      <group position={[viewport.width * 0.262, 0.16, 0]} scale={Math.min(0.98, viewport.width / 9.8)}>
        <group ref={rig} rotation={[0.2, 1.6, 0.1]}>
          <Card />
        </group>
        <Orbit radius={2.35} tilt={[1.2, 0.25, 0]} speed={0.62} phase={0} color="#ff7a1a" />
        <Orbit radius={2.7} tilt={[1.42, -0.42, 0.3]} speed={-0.42} phase={2.2} color="#ffb347" />
        <Orbit radius={2.05} tilt={[1.05, -0.75, 0]} speed={0.85} phase={4} color="#ff5500" />
      </group>
    </>
  );
}

export default function HeroScene({ running }: { running: boolean }) {
  return (
    <Canvas dpr={[1, 1.6]} frameloop={running ? "always" : "never"} camera={{ position: [0, 0, 6.4], fov: 40 }} gl={{ antialias: true, alpha: true, powerPreference: "high-performance" }} style={{ pointerEvents: "none" }}>
      <StudioLight />
      <KeepsUp />
      <ambientLight intensity={0.35} />
      <directionalLight position={[3, 4, 5]} intensity={1.6} color="#ffe7cc" />
      <pointLight position={[-4, -1, 3]} intensity={26} color="#ff5500" />
      <Stage />
    </Canvas>
  );
}

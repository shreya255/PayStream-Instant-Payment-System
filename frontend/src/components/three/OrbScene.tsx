import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import type { OrbState } from "../fx/Orb";

/** How lively each part is in each state. The scene eases between them. */
const MOOD: Record<OrbState, { speed: number; swell: number; rings: number; glow: number; wave: number }> = {
  idle: { speed: 0.35, swell: 0.07, rings: 0.22, glow: 0.55, wave: 0.012 },
  thinking: { speed: 1.1, swell: 0.13, rings: 0.8, glow: 0.8, wave: 0.03 },
  tools: { speed: 0.8, swell: 0.1, rings: 2, glow: 0.95, wave: 0.05 },
  responding: { speed: 1.35, swell: 0.18, rings: 0.55, glow: 1, wave: 0.15 },
};

const vertex = /* glsl */ `
  uniform float uTime;
  uniform float uSwell;
  varying vec3 vNormal;
  varying vec3 vView;
  varying float vLift;
  float field(vec3 p) {
    return sin(p.x * 2.1 + uTime) * cos(p.y * 2.6 - uTime * 0.7) + 0.5 * sin(p.z * 4.3 + uTime * 1.3 + p.x * 2.0);
  }
  void main() {
    float lift = field(position) * uSwell;
    vec4 view = modelViewMatrix * vec4(position + normal * lift, 1.0);
    vLift = lift / max(uSwell, 0.001);
    vNormal = normalize(normalMatrix * normal);
    vView = normalize(-view.xyz);
    gl_Position = projectionMatrix * view;
  }
`;
const fragment = /* glsl */ `
  uniform float uGlow;
  varying vec3 vNormal;
  varying vec3 vView;
  varying float vLift;
  void main() {
    float facing = clamp(dot(normalize(vNormal), normalize(vView)), 0.0, 1.0);
    float rim = pow(1.0 - facing, 2.0);
    float core = pow(facing, 3.0);
    vec3 deep = vec3(0.10, 0.025, 0.005);
    vec3 hot = vec3(1.0, 0.27, 0.0);
    vec3 amber = vec3(1.0, 0.70, 0.28);
    vec3 color = mix(deep, hot, smoothstep(-0.9, 1.1, vLift) * 0.75 + rim * 0.5);
    color = mix(color, amber, core * 0.55 * uGlow + rim * 0.35);
    gl_FragColor = vec4(color * (0.55 + 0.75 * uGlow), 1.0);
  }
`;

const WAVE_POINTS = 160;
const PARTICLES = 90;

function halo() {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 128;
  const ctx = canvas.getContext("2d")!;
  const g = ctx.createRadialGradient(64, 64, 0, 64, 64, 64);
  g.addColorStop(0, "rgba(255,150,60,.95)");
  g.addColorStop(0.35, "rgba(255,85,0,.4)");
  g.addColorStop(1, "rgba(255,85,0,0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(canvas);
}

function Orb({ state }: { state: OrbState }) {
  const mood = useRef({ ...MOOD.idle });
  const time = useRef(0);
  const ringA = useRef<THREE.Mesh>(null);
  const ringB = useRef<THREE.Mesh>(null);
  const dust = useRef<THREE.Points>(null);
  const glow = useRef<THREE.SpriteMaterial>(null);
  const uniforms = useMemo(() => ({ uTime: { value: 0 }, uSwell: { value: 0.07 }, uGlow: { value: 0.55 } }), []);
  const texture = useMemo(halo, []);
  const wave = useMemo(() => {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array((WAVE_POINTS + 1) * 3), 3));
    return new THREE.Line(geometry, new THREE.LineBasicMaterial({ color: "#ffb347", transparent: true, opacity: 0.85 }));
  }, []);
  const specks = useMemo(() => {
    const at = new Float32Array(PARTICLES * 3);
    for (let i = 0; i < PARTICLES; i++) {
      // Evenly spread over a sphere, at varying distance.
      const y = 1 - (2 * (i + 0.5)) / PARTICLES;
      const turn = i * 2.39996;
      const r = 1.45 + ((i * 7919) % 100) / 160;
      const flat = Math.sqrt(1 - y * y);
      at.set([Math.cos(turn) * flat * r, y * r, Math.sin(turn) * flat * r], i * 3);
    }
    return at;
  }, []);

  useFrame((_, delta) => {
    const d = Math.min(delta, 0.05);
    const m = mood.current;
    const goal = MOOD[state];
    const ease = 1 - Math.exp(-d * 3);
    for (const k of Object.keys(goal) as (keyof typeof goal)[]) m[k] += (goal[k] - m[k]) * ease;
    time.current += d * m.speed;
    const t = time.current;
    uniforms.uTime.value = t * 2.2;
    uniforms.uSwell.value = m.swell;
    uniforms.uGlow.value = m.glow * (0.94 + 0.06 * Math.sin(t * 3));
    if (glow.current) glow.current.opacity = m.glow * 0.62;
    if (ringA.current) ringA.current.rotation.z += d * m.rings;
    if (ringB.current) ringB.current.rotation.z -= d * m.rings * 0.7;
    if (dust.current) dust.current.rotation.y += d * (0.08 + m.rings * 0.18);
    const line = wave.geometry.attributes.position as THREE.BufferAttribute;
    for (let i = 0; i <= WAVE_POINTS; i++) {
      const a = (i / WAVE_POINTS) * Math.PI * 2;
      const r = 1.28 + m.wave * Math.sin(a * 9 + t * 7) * (0.5 + 0.5 * Math.sin(a * 4 - t * 3));
      line.setXYZ(i, Math.cos(a) * r, Math.sin(a) * r, 0);
    }
    line.needsUpdate = true;
  });

  return (
    <group>
      <sprite scale={4.6}>
        <spriteMaterial ref={glow} map={texture} transparent depthWrite={false} blending={THREE.AdditiveBlending} />
      </sprite>
      <mesh>
        <icosahedronGeometry args={[1, 24]} />
        <shaderMaterial uniforms={uniforms} vertexShader={vertex} fragmentShader={fragment} />
      </mesh>
      <primitive object={wave} />
      <group rotation={[1.15, 0.25, 0]}>
        <mesh ref={ringA}>
          <torusGeometry args={[1.62, 0.011, 8, 120, Math.PI * 1.55]} />
          <meshBasicMaterial color="#ff7a00" />
        </mesh>
      </group>
      <group rotation={[1.3, -0.7, 0]}>
        <mesh ref={ringB}>
          <torusGeometry args={[1.86, 0.007, 8, 120, Math.PI * 1.2]} />
          <meshBasicMaterial color="#ffb347" transparent opacity={0.75} />
        </mesh>
      </group>
      <points ref={dust}>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" args={[specks, 3]} />
        </bufferGeometry>
        <pointsMaterial map={texture} color="#ffb870" size={0.075} transparent depthWrite={false} blending={THREE.AdditiveBlending} />
      </points>
    </group>
  );
}

export default function OrbScene({ state, running }: { state: OrbState; running: boolean }) {
  return (
    <Canvas camera={{ position: [0, 0, 5.6], fov: 42 }} dpr={[1, 1.5]} gl={{ antialias: true, alpha: true, powerPreference: "low-power" }} frameloop={running ? "always" : "never"}>
      <Orb state={state} />
    </Canvas>
  );
}

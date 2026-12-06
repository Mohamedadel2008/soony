import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils, type VRM } from "@pixiv/three-vrm";
import soonyOrbImg from "../../assets/soony-icon.png";
import type { SoonyPhase, TtsLipState } from "../types";

interface Props {
  phase: SoonyPhase;
  micLevel: number;
  lipSync?: TtsLipState;
  theme?: string;
  modelUrl?: string;
  onClick?: () => void;
  ariaLabel?: string;
  compact?: boolean;
  sizeClass?: string;
}

const DEFAULT_LIP: TtsLipState = { level: 0, open: 0, wide: 0, round: 0 };

export function SoonyAvatar3D({
  phase,
  micLevel,
  lipSync = DEFAULT_LIP,
  theme,
  modelUrl,
  onClick,
  ariaLabel,
  compact = false,
  sizeClass,
}: Props) {
  const hostRef = useRef<HTMLDivElement>(null);
  const [webglOk, setWebglOk] = useState(true);
  const [tilt, setTilt] = useState({ x: 0, y: 0 });
  const pointerRef = useRef({ x: 0, y: 0 });
  const liveRef = useRef({ phase, micLevel, lipSync, theme });
  liveRef.current = { phase, micLevel, lipSync, theme };

  const cleanUrl = !compact ? (modelUrl || "").trim() : "";
  const isJsdom = typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent || "");

  // Optional custom VRM / GLB 3D humanoid loader when modelUrl is explicitly provided
  useEffect(() => {
    if (!cleanUrl) return;
    const host = hostRef.current;
    if (!host) return;

    let renderer: THREE.WebGLRenderer | null = null;
    try {
      if (isJsdom) {
        setWebglOk(false);
        return;
      }
      const testCanvas = document.createElement("canvas");
      const gl = testCanvas.getContext("webgl2") || testCanvas.getContext("webgl");
      if (!gl) {
        setWebglOk(false);
        return;
      }
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "low-power" });
    } catch {
      setWebglOk(false);
      return;
    }

    const w = host.clientWidth || 144;
    const h = host.clientHeight || 144;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.25));
    renderer.setSize(w, h);
    renderer.domElement.style.width = "100%";
    renderer.domElement.style.height = "100%";
    renderer.domElement.style.display = "block";
    host.innerHTML = "";
    host.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, w / Math.max(1, h), 0.1, 25);
    camera.position.set(0, 0.04, 1.55);

    scene.add(new THREE.AmbientLight(0xffffff, 1.0));
    const keyLight = new THREE.DirectionalLight(0xffffff, 1.4);
    keyLight.position.set(1.8, 2.2, 2.5);
    scene.add(keyLight);

    const root = new THREE.Group();
    scene.add(root);

    let loadedVrm: VRM | null = null;
    let customScene: THREE.Object3D | null = null;
    let disposed = false;

    const loader = new GLTFLoader();
    loader.register((parser) => new VRMLoaderPlugin(parser));
    loader.load(
      cleanUrl,
      (gltf) => {
        if (disposed) return;
        const vrm = gltf.userData?.vrm as VRM | undefined;
        const obj = vrm ? vrm.scene : gltf.scene;
        if (!obj) return;
        if (vrm) {
          VRMUtils.rotateVRM0(vrm);
          const leftArm = vrm.humanoid?.getNormalizedBoneNode("leftUpperArm");
          const rightArm = vrm.humanoid?.getNormalizedBoneNode("rightUpperArm");
          if (leftArm) leftArm.rotation.z = -1.18;
          if (rightArm) rightArm.rotation.z = 1.18;
          obj.updateMatrixWorld(true);
          const headNode = vrm.humanoid?.getNormalizedBoneNode("head");
          if (headNode) {
            const hp = new THREE.Vector3();
            headNode.getWorldPosition(hp);
            obj.position.y -= hp.y - 0.03;
          } else {
            obj.position.set(0, -1.42, 0);
          }
          camera.position.set(0, 0.02, 0.72);
          camera.updateProjectionMatrix();
        } else {
          obj.position.set(0, -1.35, 0);
        }
        loadedVrm = vrm || null;
        customScene = obj;
        root.add(obj);
      },
      undefined,
      () => {
        if (!disposed) setWebglOk(false);
      }
    );

    let rafId = 0;
    let blinkTimer = 0;
    let curOpen = 0;
    let curWide = 0;
    let curRound = 0;
    let prevTs = performance.now();
    let lastRenderTs = 0;

    const animate = (now: number) => {
      rafId = requestAnimationFrame(animate);
      if (document.hidden || now - lastRenderTs < 28) return;
      lastRenderTs = now;
      const dt = Math.min(0.05, (now - prevTs) / 1000);
      prevTs = now;

      const { phase: ph, micLevel: ml, lipSync: ls } = liveRef.current;
      const speakingFallback =
        ph === "speaking" && ls.level < 0.04 ? 0.25 + 0.25 * Math.abs(Math.sin(now * 0.016)) : 0;
      const tgtOpen = Math.max(ls.open, speakingFallback, ph === "listening" ? ml * 0.22 : 0);

      const k = Math.min(1, dt * 18);
      curOpen += (tgtOpen - curOpen) * k;
      curWide += (ls.wide - curWide) * k;
      curRound += (ls.round - curRound) * k;
      blinkTimer += dt;
      const blinkClosed = blinkTimer % 3.2 > 3.06;

      if (loadedVrm) {
        loadedVrm.expressionManager?.setValue("aa", Math.min(1, curOpen * 1.1));
        loadedVrm.expressionManager?.setValue("ih", Math.min(1, curWide * 0.85));
        loadedVrm.expressionManager?.setValue("ou", Math.min(1, curRound * 0.85));
        loadedVrm.expressionManager?.setValue("blink", blinkClosed ? 1.0 : 0.0);
        loadedVrm.update(dt);
      }

      root.rotation.y += (pointerRef.current.x * 0.28 - root.rotation.y) * Math.min(1, dt * 6);
      root.rotation.x += (pointerRef.current.y * 0.16 - root.rotation.x) * Math.min(1, dt * 6);
      renderer?.render(scene, camera);
    };

    rafId = requestAnimationFrame(animate);

    const onResize = () => {
      if (!host || !renderer) return;
      const nw = host.clientWidth || w;
      const nh = host.clientHeight || h;
      camera.aspect = nw / Math.max(1, nh);
      camera.updateProjectionMatrix();
      renderer.setSize(nw, nh);
    };
    window.addEventListener("resize", onResize);

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      window.removeEventListener("resize", onResize);
      if (customScene) root.remove(customScene);
      renderer?.dispose();
    };
  }, [cleanUrl, isJsdom]);

  const dimCls = sizeClass || (compact ? "w-14 h-14" : "w-28 h-28");
  const useCustomVrm = Boolean(cleanUrl) && webglOk && !isJsdom;
  const reactiveLevel =
    phase === "speaking"
      ? Math.max(0.28, lipSync.open, lipSync.level)
      : phase === "listening"
      ? Math.max(0.18, micLevel)
      : phase === "thinking" || phase === "researching"
      ? 0.22
      : 0;

  const containerClass = useCustomVrm
    ? `relative ${dimCls} rounded-full flex items-center justify-center border border-accent shadow-lg overflow-hidden transition-transform hover:scale-[1.03] active:scale-95 focus:outline-none shrink-0`
    : `relative ${dimCls} rounded-full flex items-center justify-center bg-transparent transition-transform duration-150 hover:scale-[1.04] active:scale-95 focus:outline-none shrink-0`;

  const containerStyle = useCustomVrm
    ? { background: "radial-gradient(circle at 50% 35%, var(--accent-soft), rgba(10,10,14,0.92))" }
    : undefined;

  const orbScale = 1.08 + reactiveLevel * 0.055;
  const glowOpacity = 0.32 + reactiveLevel * 0.45;

  const body = useCustomVrm ? (
    <div ref={hostRef} className="w-full h-full pointer-events-none" data-testid="soony-avatar-3d" />
  ) : (
    <div
      className="relative w-full h-full flex items-center justify-center pointer-events-none select-none"
      data-testid={isJsdom ? "soony-avatar-fallback" : "soony-avatar-3d"}
      style={{
        transform: `perspective(600px) rotateX(${(-tilt.y * 8).toFixed(2)}deg) rotateY(${(tilt.x * 8).toFixed(2)}deg) scale(${orbScale.toFixed(3)})`,
        transition: "transform 140ms ease-out",
      }}
    >
      {/* Soft warm aura radiating directly behind the isolated sphere */}
      <span
        aria-hidden="true"
        className="absolute inset-0 rounded-full pointer-events-none"
        style={{
          background:
            "radial-gradient(circle, rgba(255, 118, 25, 0.48) 0%, rgba(255, 94, 0, 0.16) 52%, transparent 74%)",
          opacity: glowOpacity,
          transform: `scale(${(1.16 + reactiveLevel * 0.14).toFixed(3)})`,
        }}
      />
      <img
        src={soonyOrbImg}
        alt=""
        aria-hidden="true"
        draggable={false}
        className="relative z-10 w-full h-full object-contain drop-shadow-[0_10px_24px_rgba(255,94,0,0.34)]"
      />
    </div>
  );

  const handleMove = (clientX: number, clientY: number, rect: DOMRect) => {
    const nx = ((clientX - rect.left) / Math.max(1, rect.width) - 0.5) * 2;
    const ny = ((clientY - rect.top) / Math.max(1, rect.height) - 0.5) * 2;
    pointerRef.current = { x: nx, y: ny };
    if (!useCustomVrm) setTilt({ x: nx, y: ny });
  };

  const handleLeave = () => {
    pointerRef.current = { x: 0, y: 0 };
    if (!useCustomVrm) setTilt({ x: 0, y: 0 });
  };

  if (!onClick) {
    return (
      <div
        role="presentation"
        onPointerMove={(e) => handleMove(e.clientX, e.clientY, e.currentTarget.getBoundingClientRect())}
        onPointerLeave={handleLeave}
        className={containerClass}
        style={containerStyle}
      >
        {body}
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={ariaLabel || "شخصية سوني"}
      onPointerMove={(e) => handleMove(e.clientX, e.clientY, e.currentTarget.getBoundingClientRect())}
      onPointerLeave={handleLeave}
      className={containerClass}
      style={containerStyle}
    >
      {body}
    </button>
  );
}

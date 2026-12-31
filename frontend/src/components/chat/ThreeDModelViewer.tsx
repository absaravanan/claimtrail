import { useCallback, useEffect, useRef, useState } from 'react';
import { Box, Download, Maximize2, Minimize2, RotateCcw, TriangleAlert } from 'lucide-react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { resolveApiAssetUrl } from '../../api/client';
import { downloadAsset } from '../../utils/download';
import { getFilenameFromUrl } from '../../utils/extra';

interface ThreeDModelViewerProps {
  url: string;
  compact?: boolean;
}

interface StressLegend {
  min: number;
  max: number;
  scale: number;
  units: string;
}

export function ThreeDModelViewer({ url, compact = false }: ThreeDModelViewerProps) {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const materialsRef = useRef<THREE.Material[]>([]);
  const resetViewRef = useRef<() => void>(() => {});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [wireframe, setWireframe] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);
  const [legend, setLegend] = useState<StressLegend | null>(null);
  const resolvedUrl = resolveApiAssetUrl(url);
  const isGltf = /\.(glb|gltf)(\?|#|$)/i.test(url) || /\.(glb|gltf)(\?|#|$)/i.test(resolvedUrl);

  useEffect(() => {
    materialsRef.current.forEach((material) => {
      (material as THREE.MeshStandardMaterial).wireframe = wireframe;
    });
  }, [wireframe]);

  useEffect(() => {
    if (!fullscreen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setFullscreen(false);
    };
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', onKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', onKeyDown);
    };
  }, [fullscreen]);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return;
    let disposed = false;
    let frameId = 0;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x09101f);
    const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 100000);
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.domElement.style.display = 'block';
    mount.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.screenSpacePanning = true;

    scene.add(new THREE.HemisphereLight(0xd9eeff, 0x182033, 2.2));
    const keyLight = new THREE.DirectionalLight(0xffffff, 3.4);
    keyLight.position.set(4, 6, 5);
    scene.add(keyLight);
    const rimLight = new THREE.DirectionalLight(0x48a9ff, 2.2);
    rimLight.position.set(-5, 1, -4);
    scene.add(rimLight);

    let geometry: THREE.BufferGeometry | null = null;
    let material: THREE.MeshStandardMaterial | null = null;
    let loadedRoot: THREE.Object3D | null = null;

    const frameToRadius = (rawRadius: number) => {
      const radius = Math.max(rawRadius, 0.001);
      camera.near = Math.max(radius / 1000, 0.001);
      camera.far = radius * 100;
      camera.updateProjectionMatrix();
      const resetView = () => {
        camera.position.set(radius * 1.8, radius * 1.25, radius * 2.1);
        controls.target.set(0, 0, 0);
        controls.minDistance = radius * 0.25;
        controls.maxDistance = radius * 12;
        controls.update();
      };
      resetViewRef.current = resetView;
      resetView();
    };

    const resize = () => {
      const width = Math.max(mount.clientWidth, 1);
      const height = Math.max(mount.clientHeight, 1);
      renderer.setSize(width, height);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    };
    const resizeObserver = new ResizeObserver(resize);
    resizeObserver.observe(mount);
    resize();

    const animate = () => {
      controls.update();
      renderer.render(scene, camera);
      frameId = window.requestAnimationFrame(animate);
    };
    animate();

    setLoading(true);
    setError(null);
    setLegend(null);

    const loadStl = (buffer: ArrayBuffer) => {
      geometry = new STLLoader().parse(buffer);
      geometry.computeVertexNormals();
      geometry.center();
      material = new THREE.MeshStandardMaterial({
        color: 0x44aaf2,
        metalness: 0.18,
        roughness: 0.45,
        wireframe,
        side: THREE.DoubleSide,
      });
      materialsRef.current = [material];
      const mesh = new THREE.Mesh(geometry, material);
      scene.add(mesh);
      geometry.computeBoundingSphere();
      frameToRadius(geometry.boundingSphere?.radius || 1);
      setLoading(false);
    };

    const loadGltf = (buffer: ArrayBuffer) => {
      new GLTFLoader().parse(
        buffer,
        '',
        (gltf) => {
          if (disposed) return;
          const object = gltf.scene;
          loadedRoot = object;
          const materials: THREE.Material[] = [];
          object.traverse((child) => {
            const mesh = child as THREE.Mesh;
            if (!(mesh as unknown as { isMesh?: boolean }).isMesh) return;
            const meshMaterials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
            meshMaterials.forEach((entry) => {
              if (!entry) return;
              const standard = entry as THREE.MeshStandardMaterial;
              standard.vertexColors = true;
              standard.side = THREE.DoubleSide;
              standard.metalness = 0.05;
              standard.roughness = 0.75;
              standard.wireframe = wireframe;
              materials.push(standard);
            });
          });
          materialsRef.current = materials;

          const box = new THREE.Box3().setFromObject(object);
          const center = box.getCenter(new THREE.Vector3());
          object.position.sub(center);
          scene.add(object);
          const sphere = box.getBoundingSphere(new THREE.Sphere());
          frameToRadius(sphere.radius || 1);

          const sceneData = gltf.scene.userData as Record<string, unknown>;
          const rootData = (gltf.userData ?? {}) as Record<string, unknown>;
          const meta = sceneData && Object.keys(sceneData).length ? sceneData : rootData;
          if (meta && (meta.colorby || meta.stress_max_mpa !== undefined)) {
            setLegend({
              min: Number(meta.stress_min_mpa ?? 0),
              max: Number(meta.stress_max_mpa ?? 0),
              scale: Number(meta.deformation_scale ?? 1),
              units: typeof meta.units === 'string' ? meta.units : 'MPa',
            });
          }
          setLoading(false);
        },
        () => {
          if (disposed) return;
          setError('Unable to load 3D model');
          setLoading(false);
        },
      );
    };

    fetch(resolvedUrl, { credentials: 'include' })
      .then(async (response) => {
        if (!response.ok) throw new Error(`Model request failed (${response.status})`);
        return response.arrayBuffer();
      })
      .then((buffer) => {
        if (disposed) return;
        if (isGltf) loadGltf(buffer);
        else loadStl(buffer);
      })
      .catch((cause: unknown) => {
        if (disposed) return;
        setError(cause instanceof Error ? cause.message : 'Unable to load 3D model');
        setLoading(false);
      });

    return () => {
      disposed = true;
      window.cancelAnimationFrame(frameId);
      resizeObserver.disconnect();
      controls.dispose();
      geometry?.dispose();
      material?.dispose();
      loadedRoot?.traverse((child) => {
        const mesh = child as THREE.Mesh;
        if (!(mesh as unknown as { isMesh?: boolean }).isMesh) return;
        mesh.geometry?.dispose();
        const meshMaterials = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
        meshMaterials.forEach((entry) => entry?.dispose());
      });
      materialsRef.current = [];
      renderer.dispose();
      renderer.domElement.remove();
    };
  }, [resolvedUrl, fullscreen]);

  const download = useCallback(async () => {
    await downloadAsset(resolvedUrl, getFilenameFromUrl(resolvedUrl) || 'model.stl');
  }, [resolvedUrl]);

  return (
    <div
      className={`group/model-viewer overflow-hidden border border-white/10 bg-[#09101f] shadow-inner ${
        fullscreen
          ? 'fixed inset-3 z-[70] rounded-2xl shadow-2xl sm:inset-8'
          : compact
            ? 'relative h-full w-full rounded-md'
            : 'relative h-full min-h-52 w-full rounded-lg'
      }`}
      data-id="rfq-3d-model-viewer"
    >
      <div ref={mountRef} className="absolute inset-0" aria-label="Interactive 3D model" />
      <div className="pointer-events-none absolute inset-x-0 top-0 flex items-center justify-between bg-gradient-to-b from-black/70 to-transparent px-2.5 py-2 text-white">
        <span className="flex min-w-0 items-center gap-1.5 text-[10px] font-medium sm:text-xs">
          <Box className="h-3.5 w-3.5 shrink-0" />
          <span className="truncate">{compact ? '3D' : getFilenameFromUrl(url)}</span>
        </span>
        {!compact && <span className="text-[9px] text-white/60">Drag to orbit · Scroll to zoom</span>}
      </div>

      {legend && !compact && (
        <div className="pointer-events-none absolute bottom-2 left-2 rounded-md bg-black/60 px-2 py-1.5 text-[9px] text-white/90 backdrop-blur">
          <div className="mb-1 flex items-center justify-between gap-3 font-medium">
            <span>von Mises</span>
            {legend.scale > 1.001 && (
              <span className="text-white/60">deform ×{legend.scale.toFixed(legend.scale >= 10 ? 0 : 1)}</span>
            )}
          </div>
          <div
            className="h-1.5 w-24 rounded-sm"
            style={{ background: 'linear-gradient(to right, #30123b, #4661d6, #36c9c0, #7ff35b, #f9c72c, #f56317, #7a0403)' }}
          />
          <div className="mt-0.5 flex w-24 justify-between tabular-nums text-white/70">
            <span>{legend.min.toFixed(legend.max < 10 ? 2 : 0)}</span>
            <span>
              {legend.max.toFixed(legend.max < 10 ? 2 : 0)} {legend.units}
            </span>
          </div>
          <div className="mt-1 flex items-center gap-2 text-white/70">
            <span className="flex items-center gap-1">
              <span className="inline-block h-1.5 w-1.5 rounded-full" style={{ background: '#3a8cff' }} />
              fixed
            </span>
            <span className="flex items-center gap-1">
              <span className="inline-block h-1.5 w-1.5 rounded-full" style={{ background: '#ff485c' }} />
              load
            </span>
          </div>
        </div>
      )}

      {loading && (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-xs text-white/70">
          Loading 3D model…
        </div>
      )}
      {error && (
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 bg-[#09101f] px-3 text-center text-xs text-white/70">
          <TriangleAlert className="h-5 w-5 text-amber-400" />
          {error}
        </div>
      )}

      <div className={`absolute bottom-2 right-2 flex gap-1 ${compact ? 'opacity-0 group-hover/model-viewer:opacity-100' : ''}`}>
        {!compact && (
          <button
            type="button"
            onClick={() => setWireframe((value) => !value)}
            className={`rounded-md border border-white/10 px-2 py-1.5 text-[10px] text-white backdrop-blur ${wireframe ? 'bg-sky-500/70' : 'bg-black/55 hover:bg-black/75'}`}
          >
            Wireframe
          </button>
        )}
        <button type="button" onClick={() => resetViewRef.current()} className="rounded-md border border-white/10 bg-black/55 p-1.5 text-white hover:bg-black/75" aria-label="Reset 3D view">
          <RotateCcw className="h-3.5 w-3.5" />
        </button>
        <button type="button" onClick={() => void download()} className="rounded-md border border-white/10 bg-black/55 p-1.5 text-white hover:bg-black/75" aria-label="Download STL">
          <Download className="h-3.5 w-3.5" />
        </button>
        <button type="button" onClick={() => setFullscreen((value) => !value)} className="rounded-md border border-white/10 bg-black/55 p-1.5 text-white hover:bg-black/75" aria-label={fullscreen ? 'Exit fullscreen' : 'Open fullscreen'}>
          {fullscreen ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
        </button>
      </div>
    </div>
  );
}

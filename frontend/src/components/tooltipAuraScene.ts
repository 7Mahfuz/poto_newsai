import {
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  Color,
  Mesh,
  NormalBlending,
  OrthographicCamera,
  PlaneGeometry,
  Points,
  PointsMaterial,
  Scene,
  ShaderMaterial,
  SRGBColorSpace,
  Vector2,
  Vector4,
  WebGLRenderer,
} from 'three'
import { resolveAuraColors } from '../lib/tooltipModel'
import type { TooltipTone } from '../lib/tooltipModel'

export interface TooltipAuraTarget {
  active: boolean
  x: number
  y: number
  width: number
  height: number
  tone: TooltipTone
  theme: 'light' | 'claude' | 'leaf' | 'dark'
}

export interface TooltipAuraSceneHandle {
  setTarget: (target: TooltipAuraTarget) => void
  setReducedMotion: (reduced: boolean) => void
  resize: (width: number, height: number, dpr: number) => void
  dispose: () => void
}

const HALO_VERT = /* glsl */ `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = vec4(position.xy, 0.0, 1.0);
}
`

const HALO_FRAG = /* glsl */ `
uniform vec2 uResolution;
uniform vec4 uBox;
uniform float uTime;
uniform float uOpacity;
uniform vec3 uPrimary;
uniform vec3 uSecondary;
varying vec2 vUv;

float sdRoundBox(vec2 p, vec2 b, float r) {
  vec2 q = abs(p) - b + vec2(r);
  return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

void main() {
  if (uOpacity <= 0.002) discard;
  vec2 pixel = vec2(vUv.x * uResolution.x, (1.0 - vUv.y) * uResolution.y);
  vec2 rel = pixel - uBox.xy;
  float dist = sdRoundBox(rel, uBox.zw, 12.0);
  float outside = max(dist, 0.0);

  float breathe = 0.88 + 0.12 * sin(uTime * 2.4);
  float angle = atan(rel.y, rel.x);
  float shimmer = 0.5 + 0.5 * sin(angle * 2.0 - uTime * 2.1);

  float rim = exp(-abs(dist - 1.0) * 0.34) * 0.46;
  float halo = exp(-outside * 0.052) * 0.38 * breathe;
  float mask = smoothstep(-8.0, 2.0, dist);

  vec3 col = mix(uPrimary, uSecondary, shimmer * 0.45 + clamp(-rel.y / max(uBox.w, 1.0) * 0.25 + 0.15, 0.0, 0.55));
  float alpha = clamp((rim + halo) * mask * uOpacity, 0.0, 0.68);
  if (alpha <= 0.002) discard;
  gl_FragColor = vec4(col, alpha);
}
`

function createSparkTexture(): CanvasTexture {
  const c = document.createElement('canvas')
  c.width = 32
  c.height = 32
  const ctx = c.getContext('2d')
  if (ctx) {
    const grad = ctx.createRadialGradient(16, 16, 0, 16, 16, 16)
    grad.addColorStop(0, 'rgba(255, 255, 255, 1)')
    grad.addColorStop(0.4, 'rgba(255, 232, 185, 0.85)')
    grad.addColorStop(1, 'rgba(255, 160, 110, 0)')
    ctx.fillStyle = grad
    ctx.fillRect(0, 0, 32, 32)
  }
  const tex = new CanvasTexture(c)
  tex.colorSpace = SRGBColorSpace
  return tex
}

const SPARK_COUNT = 28

export function createTooltipAuraScene(canvas: HTMLCanvasElement): TooltipAuraSceneHandle {
  const renderer = new WebGLRenderer({
    canvas,
    alpha: true,
    antialias: true,
    powerPreference: 'low-power',
  })
  renderer.setClearColor(0x000000, 0)

  const scene = new Scene()
  const camera = new OrthographicCamera(-1, 1, 1, -1, 0, 10)
  camera.position.z = 1

  const uResolution = new Vector2(window.innerWidth || 1, window.innerHeight || 1)
  const uBox = new Vector4(0, 0, 80, 28)
  const uPrimary = new Color('#5280a0')
  const uSecondary = new Color('#f09d51')

  const haloGeo = new PlaneGeometry(2, 2)
  const haloMat = new ShaderMaterial({
    vertexShader: HALO_VERT,
    fragmentShader: HALO_FRAG,
    transparent: true,
    depthWrite: false,
    blending: NormalBlending,
    uniforms: {
      uResolution: { value: uResolution },
      uBox: { value: uBox },
      uTime: { value: 0 },
      uOpacity: { value: 0 },
      uPrimary: { value: uPrimary },
      uSecondary: { value: uSecondary },
    },
  })
  const haloMesh = new Mesh(haloGeo, haloMat)
  haloMesh.frustumCulled = false
  scene.add(haloMesh)

  const sparkPositions = new Float32Array(SPARK_COUNT * 3)
  const sparkSeeds = new Float32Array(SPARK_COUNT * 3)
  for (let i = 0; i < SPARK_COUNT; i++) {
    sparkSeeds[i * 3] = Math.random() * 2 - 1
    sparkSeeds[i * 3 + 1] = Math.random()
    sparkSeeds[i * 3 + 2] = 0.55 + Math.random() * 0.85
  }
  const sparkGeo = new BufferGeometry()
  sparkGeo.setAttribute('position', new BufferAttribute(sparkPositions, 3))
  const sparkTex = createSparkTexture()
  const sparkMat = new PointsMaterial({
    map: sparkTex,
    color: uPrimary,
    size: 6,
    sizeAttenuation: false,
    transparent: true,
    opacity: 0,
    depthWrite: false,
    blending: NormalBlending,
  })
  const sparks = new Points(sparkGeo, sparkMat)
  sparks.frustumCulled = false
  scene.add(sparks)

  let viewW = window.innerWidth || 1
  let viewH = window.innerHeight || 1
  let reducedMotion = false
  let rafId = 0
  let disposed = false
  let lastFrame = 0
  let currentOpacity = 0

  let target: TooltipAuraTarget = {
    active: false,
    x: 0,
    y: 0,
    width: 160,
    height: 52,
    tone: 'accent',
    theme: 'light',
  }

  const syncTargetBox = () => {
    const cx = target.x + target.width / 2
    const cy = target.y + target.height / 2
    uBox.set(cx, cy, Math.max(24, target.width / 2), Math.max(16, target.height / 2))
  }

  const updateSparks = (dt: number, elapsed: number) => {
    const cx = uBox.x
    const cy = uBox.y
    const hw = uBox.z + 10
    const hh = uBox.w + 8
    const pos = sparkGeo.getAttribute('position') as BufferAttribute

    for (let i = 0; i < SPARK_COUNT; i++) {
      const idx = i * 3
      let life = sparkSeeds[idx + 1] + dt * 0.42 * sparkSeeds[idx + 2]
      if (life >= 1) {
        life -= 1
        sparkSeeds[idx] = Math.random() * 2 - 1
      }
      sparkSeeds[idx + 1] = life

      const slot = sparkSeeds[idx]
      const px = cx + slot * hw + Math.sin(elapsed * 2.2 + i * 1.7) * 6
      const py = cy + hh * (1 - life * 2.15) - life * 16
      const ndcX = (px / Math.max(viewW, 1)) * 2 - 1
      const ndcY = 1 - (py / Math.max(viewH, 1)) * 2
      pos.setXYZ(i, ndcX, ndcY, 0)
    }
    pos.needsUpdate = true
  }

  const stopLoop = () => {
    if (rafId) {
      cancelAnimationFrame(rafId)
      rafId = 0
    }
  }

  const renderOnce = () => {
    renderer.render(scene, camera)
  }

  const tick = (now: number) => {
    if (disposed) return
    const dt = lastFrame ? Math.min(0.05, (now - lastFrame) / 1000) : 0.016
    lastFrame = now

    const goal = target.active ? (reducedMotion ? 0.65 : 1) : 0
    const rate = target.active ? 14 : 9
    currentOpacity += (goal - currentOpacity) * Math.min(1, dt * rate)

    haloMat.uniforms.uTime.value = now / 1000
    haloMat.uniforms.uOpacity.value = currentOpacity
    sparkMat.opacity = reducedMotion ? 0 : currentOpacity * 0.78

    if (!reducedMotion) {
      updateSparks(dt, now / 1000)
    }

    renderOnce()

    if (!target.active && currentOpacity < 0.005) {
      currentOpacity = 0
      haloMat.uniforms.uOpacity.value = 0
      sparkMat.opacity = 0
      renderOnce()
      rafId = 0
      lastFrame = 0
      return
    }
    rafId = requestAnimationFrame(tick)
  }

  const ensureLoop = () => {
    if (disposed || rafId) return
    lastFrame = 0
    rafId = requestAnimationFrame(tick)
  }

  const resize = (width: number, height: number, dpr: number) => {
    viewW = Math.max(1, width)
    viewH = Math.max(1, height)
    renderer.setPixelRatio(Math.min(dpr || 1, 2))
    renderer.setSize(viewW, viewH, false)
    uResolution.set(viewW, viewH)
    if (currentOpacity > 0) renderOnce()
  }

  resize(window.innerWidth, window.innerHeight, window.devicePixelRatio || 1)

  return {
    setTarget: (next) => {
      target = next
      const palette = resolveAuraColors(next.theme, next.tone)
      uPrimary.set(palette.primary)
      uSecondary.set(palette.secondary)
      sparkMat.color.copy(next.theme === 'dark' ? uSecondary : uPrimary)
      syncTargetBox()
      if (next.active || currentOpacity > 0) ensureLoop()
    },
    setReducedMotion: (reduced) => {
      reducedMotion = reduced
      if (currentOpacity > 0) ensureLoop()
    },
    resize,
    dispose: () => {
      disposed = true
      stopLoop()
      haloGeo.dispose()
      haloMat.dispose()
      sparkGeo.dispose()
      sparkMat.dispose()
      sparkTex.dispose()
      renderer.dispose()
    },
  }
}

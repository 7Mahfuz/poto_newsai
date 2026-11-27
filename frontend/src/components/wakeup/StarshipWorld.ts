import {
  ACESFilmicToneMapping,
  AdditiveBlending,
  BackSide,
  BoxGeometry,
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  Color,
  ConeGeometry,
  CylinderGeometry,
  DirectionalLight,
  DoubleSide,
  ExtrudeGeometry,
  FogExp2,
  Group,
  HemisphereLight,
  LineBasicMaterial,
  LineSegments,
  Mesh,
  MeshBasicMaterial,
  MeshStandardMaterial,
  PerspectiveCamera,
  PlaneGeometry,
  PointLight,
  Points,
  PointsMaterial,
  Scene,
  ShaderMaterial,
  Shape,
  SphereGeometry,
  SRGBColorSpace,
  TorusGeometry,
  WebGLRenderer,
} from 'three'
import type { Material, Texture } from 'three'

export interface StarshipWorldHandle {
  setIntensity: (value: number) => void
  setIgnited: (ignited: boolean) => void
  setReducedMotion: (reduced: boolean) => void
  stoke: () => void
  dispose: () => void
}

export interface StarshipWorldOptions {
  initialIntensity?: number
  reducedMotion?: boolean
}

function mulberry32(seed: number): () => number {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

function createGlowTexture(): CanvasTexture {
  const canvas = document.createElement('canvas')
  canvas.width = 64
  canvas.height = 64
  const ctx = canvas.getContext('2d')
  if (ctx) {
    const grad = ctx.createRadialGradient(32, 32, 0, 32, 32, 32)
    grad.addColorStop(0, 'rgba(255, 255, 255, 1)')
    grad.addColorStop(0.3, 'rgba(170, 224, 255, 0.8)')
    grad.addColorStop(1, 'rgba(120, 175, 240, 0)')
    ctx.fillStyle = grad
    ctx.fillRect(0, 0, 64, 64)
  }
  const tex = new CanvasTexture(canvas)
  tex.colorSpace = SRGBColorSpace
  return tex
}

const SPACE_VERT = /* glsl */ `
varying vec3 vDir;
void main() {
  vDir = normalize(position);
  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
}
`

const SPACE_FRAG = /* glsl */ `
uniform float uIntensity;
varying vec3 vDir;
void main() {
  float horizon = smoothstep(-0.35, 0.55, vDir.y);
  float band = exp(-abs(vDir.y + 0.08) * 4.5);
  vec3 deep = vec3(0.02, 0.03, 0.068);
  vec3 nebulaCool = vec3(0.055, 0.11, 0.22);
  vec3 nebulaWarm = vec3(0.14, 0.065, 0.055);
  vec3 col = mix(deep, nebulaCool, band * (0.45 + uIntensity * 0.45));
  col += nebulaWarm * max(0.0, -vDir.x * 0.45) * band * 0.55;
  col = mix(col, deep * 0.75, horizon * 0.6);
  gl_FragColor = vec4(col, 1.0);
}
`

const PLUME_VERT = /* glsl */ `
uniform float uTime;
uniform float uIntensity;
uniform float uBoost;
varying vec2 vUv;

void main() {
  vUv = uv;
  vec3 pos = position;
  float dist = clamp(uv.y, 0.0, 1.0);
  float power = clamp(uIntensity + uBoost * 0.45, 0.08, 1.45);
  float lengthScale = 0.28 + power * 1.12;
  float pinch = 1.0 - dist * 0.62;
  float ripple = 1.0 + sin(dist * 18.0 - uTime * 28.0) * 0.075 * dist;
  pos.x *= pinch * ripple * (0.72 + power * 0.35);
  pos.y *= lengthScale;
  gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
}
`

const PLUME_FRAG = /* glsl */ `
uniform float uTime;
uniform float uIntensity;
uniform float uBoost;
uniform float uPhase;
varying vec2 vUv;

void main() {
  float dist = clamp(vUv.y, 0.0, 1.0);
  float radial = abs(vUv.x - 0.5) * 2.0;
  float power = clamp(uIntensity + uBoost * 0.45, 0.0, 1.45);

  float coreMask = smoothstep(1.0, 0.05, radial + dist * 0.32);
  float lengthFade = (1.0 - smoothstep(0.15, 0.98, dist)) * smoothstep(0.0, 0.08, dist + 0.03);
  float shock = 0.72 + 0.28 * sin(dist * 26.0 - uTime * 34.0 + uPhase);
  float flicker = 0.9 + 0.1 * sin(uTime * 41.0 + uPhase * 3.0);

  float alpha = coreMask * lengthFade * shock * flicker * smoothstep(0.05, 0.25, power + 0.06);
  if (alpha < 0.01) discard;

  vec3 ember = vec3(0.85, 0.46, 0.34);
  vec3 plasma = vec3(0.49, 0.73, 0.96);
  vec3 hotCore = vec3(0.92, 0.97, 1.0);

  float heat = smoothstep(0.18, 0.78, power);
  vec3 outerCol = mix(ember, plasma, heat);
  vec3 col = mix(outerCol, hotCore, smoothstep(0.35, 0.95, (1.0 - radial) * (1.0 - dist * 0.7) * (0.45 + heat * 0.65)));

  gl_FragColor = vec4(col * (1.25 + power * 0.65), alpha * 0.92);
}
`

function createWingGeometry(side: 1 | -1): ExtrudeGeometry {
  const shape = new Shape()
  if (side === 1) {
    shape.moveTo(0.34, -0.45)
    shape.lineTo(2.45, 0.92)
    shape.lineTo(2.6, 1.38)
    shape.lineTo(0.44, 1.24)
    shape.closePath()
  } else {
    shape.moveTo(-0.34, -0.45)
    shape.lineTo(-0.44, 1.24)
    shape.lineTo(-2.6, 1.38)
    shape.lineTo(-2.45, 0.92)
    shape.closePath()
  }
  const geo = new ExtrudeGeometry(shape, {
    depth: 0.08,
    bevelEnabled: true,
    bevelThickness: 0.02,
    bevelSize: 0.02,
    bevelSegments: 1,
  })
  geo.rotateX(Math.PI / 2)
  geo.translate(0, 0.04, 0)
  return geo
}

function createTailFinGeometry(): ExtrudeGeometry {
  const shape = new Shape()
  shape.moveTo(0, 0)
  shape.lineTo(0.95, 0.08)
  shape.lineTo(1.22, 0.85)
  shape.lineTo(0.75, 0.92)
  shape.closePath()
  const geo = new ExtrudeGeometry(shape, {
    depth: 0.05,
    bevelEnabled: true,
    bevelThickness: 0.015,
    bevelSize: 0.015,
    bevelSegments: 1,
  })
  geo.rotateY(-Math.PI / 2)
  return geo
}

export function createStarshipWorld(
  container: HTMLElement,
  options: StarshipWorldOptions = {},
): StarshipWorldHandle {
  const rng = mulberry32(20261127)
  const disposables: Array<{ dispose: () => void }> = []
  const trackGeo = <T extends BufferGeometry>(g: T): T => {
    disposables.push(g)
    return g
  }
  const trackMat = <T extends Material>(m: T): T => {
    disposables.push(m)
    return m
  }
  const trackTex = <T extends Texture>(t: T): T => {
    disposables.push(t)
    return t
  }

  const width = Math.max(container.clientWidth, 1)
  const height = Math.max(container.clientHeight, 1)

  const renderer = new WebGLRenderer({ antialias: true, powerPreference: 'high-performance' })
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2))
  renderer.setSize(width, height)
  renderer.outputColorSpace = SRGBColorSpace
  renderer.toneMapping = ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.12
  renderer.domElement.style.display = 'block'
  renderer.domElement.style.width = '100%'
  renderer.domElement.style.height = '100%'
  container.appendChild(renderer.domElement)

  const scene = new Scene()
  scene.fog = new FogExp2(0x060a14, 0.012)

  const baseFov = 46
  const computeFov = (w: number, h: number, extra = 0) => {
    const aspect = w / Math.max(h, 1)
    const narrowBoost = aspect < 1 ? (1 - aspect) * 18 : 0
    return baseFov + narrowBoost + extra
  }
  const camera = new PerspectiveCamera(computeFov(width, height), width / height, 0.1, 180)
  const baseCamPos = { x: 2.55, y: 1.55, z: 7.0 }
  const baseLookAt = { x: -0.2, y: 0.1, z: -2.4 }
  camera.position.set(baseCamPos.x, baseCamPos.y, baseCamPos.z)
  camera.lookAt(baseLookAt.x, baseLookAt.y, baseLookAt.z)

  let targetIntensity = options.initialIntensity ?? 0.16
  let currentIntensity = targetIntensity
  let ignited = false
  let reducedMotion = options.reducedMotion ?? false
  let boost = 0
  let pointerX = 0
  let pointerY = 0
  let smoothPointerX = 0
  let smoothPointerY = 0
  let launchDistance = 0

  const glowTex = trackTex(createGlowTexture())

  // Deep-space sky sphere
  const spaceUniforms = { uIntensity: { value: currentIntensity } }
  const spaceMat = trackMat(
    new ShaderMaterial({
      uniforms: spaceUniforms,
      vertexShader: SPACE_VERT,
      fragmentShader: SPACE_FRAG,
      side: BackSide,
      depthWrite: false,
    }),
  )
  scene.add(new Mesh(trackGeo(new SphereGeometry(110, 24, 16)), spaceMat))

  // Distant static background stars
  const bgCount = 260
  const bgPos = new Float32Array(bgCount * 3)
  for (let i = 0; i < bgCount; i++) {
    const theta = rng() * Math.PI * 2
    const phi = Math.acos(2 * rng() - 1)
    const r = 88
    bgPos[i * 3] = r * Math.sin(phi) * Math.cos(theta)
    bgPos[i * 3 + 1] = r * Math.cos(phi)
    bgPos[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta)
  }
  const bgGeo = trackGeo(new BufferGeometry())
  bgGeo.setAttribute('position', new BufferAttribute(bgPos, 3))
  const bgMat = trackMat(
    new PointsMaterial({
      color: 0xcfe2ff,
      size: 0.42,
      map: glowTex,
      transparent: true,
      opacity: 0.58,
      depthWrite: false,
      blending: AdditiveBlending,
    }),
  )
  scene.add(new Points(bgGeo, bgMat))

  // Scene lights
  scene.add(new HemisphereLight(0x6d93d6, 0x0e1424, 1.05))
  const rimLight = new DirectionalLight(0xbcd6ff, 1.85)
  rimLight.position.set(-5, 7, -3)
  scene.add(rimLight)
  const fillLight = new DirectionalLight(0xd97757, 0.55)
  fillLight.position.set(5, 2, 4)
  scene.add(fillLight)

  const engineLight = new PointLight(0x7fb2e5, 2.2, 22, 1.6)
  engineLight.position.set(0, 0.1, 2.5)
  scene.add(engineLight)

  // Starship hierarchy
  const shipGroup = new Group()
  scene.add(shipGroup)

  const hullMat = trackMat(
    new MeshStandardMaterial({ color: 0x424d66, roughness: 0.36, metalness: 0.68, flatShading: true }),
  )
  const darkArmorMat = trackMat(
    new MeshStandardMaterial({ color: 0x222938, roughness: 0.48, metalness: 0.62, flatShading: true }),
  )
  const trimMat = trackMat(
    new MeshStandardMaterial({
      color: 0xd97757,
      emissive: new Color(0xd97757),
      emissiveIntensity: 0.35,
      roughness: 0.38,
      metalness: 0.4,
      flatShading: true,
    }),
  )
  const canopyMat = trackMat(
    new MeshStandardMaterial({ color: 0x0f192b, roughness: 0.16, metalness: 0.88, flatShading: true }),
  )
  const coreMat = trackMat(
    new MeshStandardMaterial({
      color: 0x1b2738,
      emissive: new Color(0xd97757),
      emissiveIntensity: 1.4,
      roughness: 0.25,
      metalness: 0.2,
    }),
  )

  // Forward tapered nose cone (-Z forward)
  const nose = new Mesh(trackGeo(new ConeGeometry(0.42, 2.25, 6)), hullMat)
  nose.rotation.x = -Math.PI / 2
  nose.scale.set(1.12, 1, 0.62)
  nose.position.set(0, 0, -1.78)
  shipGroup.add(nose)

  // Main mid fuselage
  const fuselage = new Mesh(trackGeo(new CylinderGeometry(0.42, 0.56, 2.2, 6)), hullMat)
  fuselage.rotation.x = -Math.PI / 2
  fuselage.scale.set(1.16, 1, 0.66)
  fuselage.position.set(0, 0, 0.42)
  shipGroup.add(fuselage)

  // Dorsal spine ridge + cockpit canopy
  const spine = new Mesh(trackGeo(new BoxGeometry(0.24, 0.2, 2.15)), darkArmorMat)
  spine.position.set(0, 0.27, 0.25)
  shipGroup.add(spine)

  const canopy = new Mesh(trackGeo(new CylinderGeometry(0.11, 0.22, 1.05, 5)), canopyMat)
  canopy.rotation.x = -Math.PI / 2
  canopy.scale.set(1.05, 1, 0.65)
  canopy.position.set(0, 0.26, -0.82)
  shipGroup.add(canopy)

  // Swept delta wings + terracotta accent stripes
  const rightWing = new Mesh(trackGeo(createWingGeometry(1)), hullMat)
  const leftWing = new Mesh(trackGeo(createWingGeometry(-1)), hullMat)
  shipGroup.add(rightWing, leftWing)

  const wingStripeGeo = trackGeo(new BoxGeometry(1.75, 0.035, 0.08))
  for (const side of [-1, 1] as const) {
    const stripe = new Mesh(wingStripeGeo, trimMat)
    stripe.position.set(side * 1.42, 0.055, 0.52)
    stripe.rotation.y = side * -0.58
    shipGroup.add(stripe)
  }

  // Wingtip nav lights
  const navGeo = trackGeo(new SphereGeometry(0.055, 8, 6))
  const portNav = new Mesh(navGeo, trackMat(new MeshBasicMaterial({ color: 0xd97757 })))
  portNav.position.set(-2.54, 0.02, 1.24)
  const starNav = new Mesh(navGeo, trackMat(new MeshBasicMaterial({ color: 0x7fb2e5 })))
  starNav.position.set(2.54, 0.02, 1.24)
  shipGroup.add(portNav, starNav)

  // Angled twin vertical tail fins
  const finGeo = trackGeo(createTailFinGeometry())
  for (const side of [-1, 1] as const) {
    const fin = new Mesh(finGeo, darkArmorMat)
    fin.position.set(side * 0.56, 0.14, 0.52)
    fin.rotation.z = side * -0.34
    shipGroup.add(fin)
  }

  // Thruster nacelles + inner glowing cores + procedural shader plumes
  const nozzleOuterGeo = trackGeo(new CylinderGeometry(0.21, 0.27, 0.44, 10, 1, true))
  nozzleOuterGeo.rotateX(Math.PI / 2)
  const nozzleCoreGeo = trackGeo(new CylinderGeometry(0.17, 0.17, 0.08, 10))
  nozzleCoreGeo.rotateX(Math.PI / 2)
  const plumePlaneGeo = trackGeo(new PlaneGeometry(0.54, 2.75, 10, 14))
  plumePlaneGeo.translate(0, 1.35, 0)
  plumePlaneGeo.rotateX(Math.PI / 2)

  const plumeMaterials: ShaderMaterial[] = []
  const thrusters: Array<{ x: number; y: number; z: number; scale: number }> = [
    { x: -0.62, y: -0.02, z: 1.56, scale: 0.92 },
    { x: 0.62, y: -0.02, z: 1.56, scale: 0.92 },
    { x: 0, y: 0.04, z: 1.66, scale: 1.12 },
  ]

  for (let i = 0; i < thrusters.length; i++) {
    const t = thrusters[i]
    const nacelle = new Mesh(trackGeo(new CylinderGeometry(0.23, 0.25, 1.2, 8)), darkArmorMat)
    nacelle.rotation.x = Math.PI / 2
    nacelle.position.set(t.x, t.y, t.z - 0.55)
    shipGroup.add(nacelle)

    const nozzle = new Mesh(nozzleOuterGeo, darkArmorMat)
    nozzle.position.set(t.x, t.y, t.z + 0.08)
    nozzle.scale.setScalar(t.scale)
    shipGroup.add(nozzle)

    const core = new Mesh(nozzleCoreGeo, coreMat)
    core.position.set(t.x, t.y, t.z + 0.04)
    core.scale.setScalar(t.scale)
    shipGroup.add(core)

    for (let p = 0; p < 2; p++) {
      const mat = trackMat(
        new ShaderMaterial({
          uniforms: {
            uTime: { value: 0 },
            uIntensity: { value: currentIntensity },
            uBoost: { value: 0 },
            uPhase: { value: i * 2.1 + p * 1.57 },
          },
          vertexShader: PLUME_VERT,
          fragmentShader: PLUME_FRAG,
          transparent: true,
          depthWrite: false,
          blending: AdditiveBlending,
          side: DoubleSide,
        }),
      )
      const plume = new Mesh(plumePlaneGeo, mat)
      plume.position.set(t.x, t.y, t.z + 0.14)
      plume.rotation.z = p * (Math.PI / 2)
      plume.scale.set(t.scale, t.scale, t.scale)
      plumeMaterials.push(mat)
      shipGroup.add(plume)
    }
  }

  // Shockwave pulse ring for afterburner boost clicks
  const ringMat = trackMat(
    new MeshBasicMaterial({
      color: 0x8ad0ff,
      transparent: true,
      opacity: 0,
      blending: AdditiveBlending,
      depthWrite: false,
    }),
  )
  const pulseRing = new Mesh(trackGeo(new TorusGeometry(0.45, 0.035, 8, 28)), ringMat)
  pulseRing.position.set(0, 0.02, 1.85)
  shipGroup.add(pulseRing)
  let ringProgress = 1

  // Warp star-streaks (LineSegments pool)
  const streakCount = 240
  const streakBase = new Float32Array(streakCount * 3)
  const streakPos = new Float32Array(streakCount * 6)
  const resetStreak = (idx: number, randomZ: boolean) => {
    const angle = rng() * Math.PI * 2
    const radius = 2.4 + rng() * 26
    streakBase[idx * 3] = Math.cos(angle) * radius
    streakBase[idx * 3 + 1] = Math.sin(angle) * radius * 0.72
    streakBase[idx * 3 + 2] = randomZ ? -75 + rng() * 92 : -75 - rng() * 20
  }
  for (let i = 0; i < streakCount; i++) resetStreak(i, true)

  const streakGeo = trackGeo(new BufferGeometry())
  streakGeo.setAttribute('position', new BufferAttribute(streakPos, 3))
  const streakMat = trackMat(
    new LineBasicMaterial({
      color: 0xbfe2ff,
      transparent: true,
      opacity: 0.75,
      blending: AdditiveBlending,
    }),
  )
  scene.add(new LineSegments(streakGeo, streakMat))

  // Thruster exhaust sparks pool
  const sparkCount = 150
  const sparkPos = new Float32Array(sparkCount * 3)
  const sparkVel = new Float32Array(sparkCount * 3)
  const sparkLife = new Float32Array(sparkCount)
  const resetSpark = (idx: number, burst = false) => {
    const nozzle = thrusters[idx % thrusters.length]
    const spread = burst ? 0.35 : 0.16
    sparkPos[idx * 3] = nozzle.x + (rng() - 0.5) * spread
    sparkPos[idx * 3 + 1] = nozzle.y + (rng() - 0.5) * spread
    sparkPos[idx * 3 + 2] = nozzle.z + 0.25 + rng() * 0.3
    sparkVel[idx * 3] = (rng() - 0.5) * (burst ? 2.4 : 0.9)
    sparkVel[idx * 3 + 1] = (rng() - 0.5) * (burst ? 2.0 : 0.8)
    sparkVel[idx * 3 + 2] = (burst ? 16 : 9) + rng() * 10
    sparkLife[idx] = burst ? 0.02 + rng() * 0.15 : rng()
  }
  for (let i = 0; i < sparkCount; i++) resetSpark(i, false)

  const sparkGeo = trackGeo(new BufferGeometry())
  sparkGeo.setAttribute('position', new BufferAttribute(sparkPos, 3))
  const sparkMat = trackMat(
    new PointsMaterial({
      color: 0xffb27d,
      size: 0.18,
      map: glowTex,
      transparent: true,
      opacity: 0.85,
      depthWrite: false,
      blending: AdditiveBlending,
    }),
  )
  shipGroup.add(new Points(sparkGeo, sparkMat))

  const onPointerMove = (e: PointerEvent) => {
    const rect = container.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) return
    pointerX = ((e.clientX - rect.left) / rect.width) * 2 - 1
    pointerY = ((e.clientY - rect.top) / rect.height) * 2 - 1
  }
  window.addEventListener('pointermove', onPointerMove, { passive: true })

  let viewWidth = width
  let viewHeight = height

  const resizeObserver = new ResizeObserver((entries) => {
    const entry = entries[0]
    if (!entry) return
    viewWidth = Math.max(entry.contentRect.width, 1)
    viewHeight = Math.max(entry.contentRect.height, 1)
    camera.aspect = viewWidth / viewHeight
    camera.updateProjectionMatrix()
    renderer.setSize(viewWidth, viewHeight)
  })
  resizeObserver.observe(container)

  const stoke = () => {
    boost = Math.min(1, boost + 0.72)
    ringProgress = 0
    let burstLeft = 36
    for (let i = 0; i < sparkCount && burstLeft > 0; i++) {
      if (sparkLife[i] > 0.45 || i % 4 === 0) {
        resetSpark(i, true)
        burstLeft--
      }
    }
  }

  const emberCol = new Color(0xd97757)
  const plasmaCol = new Color(0x88d4ff)
  const coreCol = new Color()

  let rafId = 0
  let lastTime = performance.now()
  let elapsed = 0
  let disposed = false

  const tick = (now: number) => {
    if (disposed) return
    const rawDt = Math.min((now - lastTime) / 1000, 0.05)
    lastTime = now
    const motionScale = reducedMotion ? 0.15 : 1
    elapsed += rawDt * motionScale

    currentIntensity += (targetIntensity - currentIntensity) * Math.min(1, rawDt * 3.4)
    boost = Math.max(0, boost - rawDt * 1.15)
    const effective = Math.min(1.4, currentIntensity + boost * 0.42)

    spaceUniforms.uIntensity.value = currentIntensity
    const heat = Math.min(1, Math.max(0, (effective - 0.18) / 0.65))
    coreCol.copy(emberCol).lerp(plasmaCol, heat)
    coreMat.emissive.copy(coreCol)
    coreMat.emissiveIntensity = 0.75 + effective * 2.8

    engineLight.color.copy(coreCol)
    const flicker = reducedMotion ? 1 : 0.92 + 0.08 * Math.sin(elapsed * 29)
    engineLight.intensity = (1.2 + effective * 12.5) * flicker
    engineLight.position.set(shipGroup.position.x, shipGroup.position.y, shipGroup.position.z + 2.4)

    for (const mat of plumeMaterials) {
      mat.uniforms.uTime.value = elapsed
      mat.uniforms.uIntensity.value = currentIntensity
      mat.uniforms.uBoost.value = boost
    }

    // Update shockwave ring
    if (ringProgress < 1) {
      ringProgress = Math.min(1, ringProgress + rawDt * 2.1 * motionScale)
      const s = 0.9 + ringProgress * 3.2
      pulseRing.scale.set(s, s, 1)
      pulseRing.position.z = 1.8 + ringProgress * 3.6
      ringMat.opacity = (1 - ringProgress) * 0.72
    } else {
      ringMat.opacity = 0
    }

    // Update warp star-streaks
    const warpFactor = ignited ? 3.2 : 0.25 + effective * 1.8
    const starSpeed = (4 + warpFactor * 36) * motionScale
    const streakLen = reducedMotion ? 0.2 : 0.15 + Math.pow(warpFactor, 1.55) * 2.6
    const stAttr = streakGeo.attributes.position as BufferAttribute
    for (let i = 0; i < streakCount; i++) {
      streakBase[i * 3 + 2] += starSpeed * rawDt
      if (streakBase[i * 3 + 2] > 18) resetStreak(i, false)
      const x = streakBase[i * 3]
      const y = streakBase[i * 3 + 1]
      const z = streakBase[i * 3 + 2]
      streakPos[i * 6] = x
      streakPos[i * 6 + 1] = y
      streakPos[i * 6 + 2] = z
      streakPos[i * 6 + 3] = x
      streakPos[i * 6 + 4] = y
      streakPos[i * 6 + 5] = z - streakLen
    }
    stAttr.needsUpdate = true
    streakMat.opacity = Math.min(0.95, 0.32 + effective * 0.55)

    // Update thruster sparks
    const spAttr = sparkGeo.attributes.position as BufferAttribute
    const activeSparks = Math.floor(sparkCount * Math.min(1, 0.25 + effective * 0.8))
    for (let i = 0; i < sparkCount; i++) {
      if (i > activeSparks) {
        sparkPos[i * 3 + 1] = -999
        continue
      }
      sparkLife[i] += rawDt * (1.2 + effective * 1.6) * motionScale
      if (sparkLife[i] >= 1) resetSpark(i, false)
      sparkPos[i * 3] += sparkVel[i * 3] * rawDt * motionScale
      sparkPos[i * 3 + 1] += sparkVel[i * 3 + 1] * rawDt * motionScale
      sparkPos[i * 3 + 2] += sparkVel[i * 3 + 2] * (0.6 + effective * 0.8) * rawDt * motionScale
    }
    spAttr.needsUpdate = true
    sparkMat.color.copy(coreCol)
    sparkMat.opacity = Math.min(0.95, 0.35 + effective * 0.6)

    // Ship banking, rumble & jump launch
    const targetPx = reducedMotion ? 0 : pointerX
    const targetPy = reducedMotion ? 0 : pointerY
    smoothPointerX += (targetPx - smoothPointerX) * Math.min(1, rawDt * 4.5)
    smoothPointerY += (targetPy - smoothPointerY) * Math.min(1, rawDt * 4.5)

    if (ignited && !reducedMotion) {
      launchDistance = Math.min(48, launchDistance + rawDt * (24 + launchDistance * 2.2))
    }

    const hoverY = reducedMotion ? 0 : Math.sin(elapsed * 1.6) * 0.08
    const rumble = reducedMotion ? 0 : (Math.sin(elapsed * 43) * 0.01 + Math.cos(elapsed * 37) * 0.01) * effective
    shipGroup.position.set(
      smoothPointerX * 0.55 + rumble,
      hoverY - smoothPointerY * 0.28 + rumble,
      -launchDistance,
    )
    shipGroup.rotation.z = -smoothPointerX * 0.26 + (reducedMotion ? 0 : Math.sin(elapsed * 1.1) * 0.03)
    shipGroup.rotation.x = -smoothPointerY * 0.14
    shipGroup.rotation.y = -smoothPointerX * 0.12

    // Camera chase & subtle FOV stretch on ready jump
    const targetFov = computeFov(viewWidth, viewHeight, ignited && !reducedMotion ? 12 : effective * 4)
    if (Math.abs(camera.fov - targetFov) > 0.05) {
      camera.fov += (targetFov - camera.fov) * Math.min(1, rawDt * 5)
      camera.updateProjectionMatrix()
    }
    camera.position.set(
      baseCamPos.x - smoothPointerX * 0.65,
      baseCamPos.y + smoothPointerY * 0.35,
      baseCamPos.z + (ignited ? 0.6 : 0),
    )
    camera.lookAt(baseLookAt.x + smoothPointerX * 0.25, baseLookAt.y - smoothPointerY * 0.18, baseLookAt.z)

    renderer.render(scene, camera)
    rafId = requestAnimationFrame(tick)
  }

  rafId = requestAnimationFrame(tick)

  return {
    setIntensity(value: number) {
      targetIntensity = Math.min(1.25, Math.max(0.08, value))
    },
    setIgnited(isIgnited: boolean) {
      if (isIgnited && !ignited) stoke()
      ignited = isIgnited
    },
    setReducedMotion(reduced: boolean) {
      reducedMotion = reduced
    },
    stoke() {
      stoke()
    },
    dispose() {
      disposed = true
      cancelAnimationFrame(rafId)
      resizeObserver.disconnect()
      window.removeEventListener('pointermove', onPointerMove)
      for (const item of disposables) item.dispose()
      renderer.dispose()
      renderer.domElement.remove()
    },
  }
}

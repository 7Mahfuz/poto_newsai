import {
  ACESFilmicToneMapping,
  AdditiveBlending,
  BackSide,
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  Color,
  ConeGeometry,
  CylinderGeometry,
  DodecahedronGeometry,
  DoubleSide,
  FogExp2,
  Group,
  HemisphereLight,
  IcosahedronGeometry,
  Mesh,
  MeshStandardMaterial,
  NormalBlending,
  PerspectiveCamera,
  PlaneGeometry,
  PointLight,
  Points,
  PointsMaterial,
  Scene,
  ShaderMaterial,
  SphereGeometry,
  SRGBColorSpace,
  WebGLRenderer,
} from 'three'
import type { Material, Texture } from 'three'

export interface CampfireWorldHandle {
  setIntensity: (value: number) => void
  setReducedMotion: (reduced: boolean) => void
  stoke: () => void
  dispose: () => void
}

export interface CampfireWorldOptions {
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

function createSoftSpriteTexture(): CanvasTexture {
  const canvas = document.createElement('canvas')
  canvas.width = 64
  canvas.height = 64
  const ctx = canvas.getContext('2d')
  if (ctx) {
    const grad = ctx.createRadialGradient(32, 32, 0, 32, 32, 32)
    grad.addColorStop(0, 'rgba(255, 255, 255, 1)')
    grad.addColorStop(0.35, 'rgba(255, 240, 210, 0.72)')
    grad.addColorStop(1, 'rgba(255, 200, 140, 0)')
    ctx.fillStyle = grad
    ctx.fillRect(0, 0, 64, 64)
  }
  const tex = new CanvasTexture(canvas)
  tex.colorSpace = SRGBColorSpace
  return tex
}

const SKY_VERT = /* glsl */ `
varying vec3 vWorldPos;
void main() {
  vec4 wp = modelMatrix * vec4(position, 1.0);
  vWorldPos = wp.xyz;
  gl_Position = projectionMatrix * viewMatrix * wp;
}
`

const SKY_FRAG = /* glsl */ `
uniform float uIntensity;
varying vec3 vWorldPos;
void main() {
  float h = clamp(normalize(vWorldPos).y * 1.15 + 0.08, 0.0, 1.0);
  vec3 horizon = mix(vec3(0.095, 0.125, 0.21), vec3(0.16, 0.13, 0.16), uIntensity * 0.45);
  vec3 mid = vec3(0.055, 0.075, 0.135);
  vec3 zenith = vec3(0.025, 0.032, 0.058);
  vec3 col = mix(horizon, mid, smoothstep(0.0, 0.35, h));
  col = mix(col, zenith, smoothstep(0.3, 0.95, h));
  gl_FragColor = vec4(col, 1.0);
}
`

const FLAME_VERT = /* glsl */ `
uniform float uTime;
uniform float uIntensity;
uniform float uBoost;
uniform float uPhase;
varying vec2 vUv;

void main() {
  vUv = uv;
  vec3 pos = position;
  float h = clamp(uv.y, 0.0, 1.0);
  float power = clamp(uIntensity + uBoost * 0.45, 0.05, 1.35);

  float swayA = sin(uTime * 5.2 + h * 5.0 + uPhase) * 0.12 * h * h;
  float swayB = cos(uTime * 7.8 - h * 6.4 + uPhase * 1.7) * 0.07 * h;
  pos.x += (swayA + swayB) * (0.4 + power * 0.7);
  pos.z += sin(uTime * 4.4 + h * 4.3 + uPhase * 2.1) * 0.08 * h * (0.4 + power * 0.7);
  pos.y *= 0.22 + power * 0.98;
  float width = mix(0.55, 1.15, clamp(power, 0.0, 1.2));
  pos.x *= width;
  pos.z *= width;

  gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);
}
`

const FLAME_FRAG = /* glsl */ `
uniform float uTime;
uniform float uIntensity;
uniform float uBoost;
uniform float uPhase;
varying vec2 vUv;

float hash(vec2 p) {
  return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453);
}

float noise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(
    mix(hash(i + vec2(0.0, 0.0)), hash(i + vec2(1.0, 0.0)), u.x),
    mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x),
    u.y
  );
}

void main() {
  float h = vUv.y;
  float n1 = noise(vec2(vUv.x * 4.5 + uPhase, h * 4.2 - uTime * 3.1));
  float n2 = noise(vec2(vUv.x * 9.0 - uPhase, h * 7.0 - uTime * 5.2));
  float n = n1 * 0.65 + n2 * 0.35;

  float power = clamp(uIntensity + uBoost * 0.5, 0.0, 1.35);
  float edge = smoothstep(0.02, 0.22, h) * (1.0 - smoothstep(0.32, 0.98, h + (1.0 - n) * 0.26));
  float alpha = edge * smoothstep(0.06, 0.28, power + 0.05) * 0.9;
  if (alpha < 0.01) discard;

  vec3 clay = vec3(0.76, 0.31, 0.16);
  vec3 amber = vec3(0.96, 0.56, 0.22);
  vec3 gold = vec3(1.0, 0.87, 0.58);

  vec3 col = mix(clay, amber, smoothstep(0.08, 0.55, n + (1.0 - h) * 0.25));
  col = mix(col, gold, smoothstep(0.55, 0.92, (1.0 - h) * 0.7 + n * 0.45) * clamp(power, 0.2, 1.2));

  gl_FragColor = vec4(col * (1.1 + power * 0.45), alpha);
}
`

export function createCampfireWorld(
  container: HTMLElement,
  options: CampfireWorldOptions = {},
): CampfireWorldHandle {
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
  renderer.toneMappingExposure = 1.08
  renderer.domElement.style.display = 'block'
  renderer.domElement.style.width = '100%'
  renderer.domElement.style.height = '100%'
  container.appendChild(renderer.domElement)

  const scene = new Scene()
  scene.fog = new FogExp2(0x0d1220, 0.032)

  const camera = new PerspectiveCamera(46, width / height, 0.1, 140)
  const baseCamPos = { x: 0, y: 3.15, z: 9.8 }
  const baseLookAt = { x: 0, y: 1.05, z: 0 }
  camera.position.set(baseCamPos.x, baseCamPos.y, baseCamPos.z)
  camera.lookAt(baseLookAt.x, baseLookAt.y, baseLookAt.z)

  let targetIntensity = options.initialIntensity ?? 0.16
  let currentIntensity = targetIntensity
  let reducedMotion = options.reducedMotion ?? false
  let boost = 0
  let pointerX = 0
  let pointerY = 0
  let smoothPointerX = 0
  let smoothPointerY = 0

  // Sky dome
  const skyUniforms = { uIntensity: { value: currentIntensity } }
  const skyMat = trackMat(
    new ShaderMaterial({
      uniforms: skyUniforms,
      vertexShader: SKY_VERT,
      fragmentShader: SKY_FRAG,
      side: BackSide,
      depthWrite: false,
    }),
  )
  const sky = new Mesh(trackGeo(new SphereGeometry(80, 24, 16)), skyMat)
  scene.add(sky)

  // Stars
  const starCount = 190
  const starPositions = new Float32Array(starCount * 3)
  for (let i = 0; i < starCount; i++) {
    const theta = rng() * Math.PI * 2
    const phi = rng() * Math.PI * 0.42
    const r = 64
    starPositions[i * 3] = r * Math.sin(phi) * Math.cos(theta)
    starPositions[i * 3 + 1] = r * Math.cos(phi) + 4
    starPositions[i * 3 + 2] = r * Math.sin(phi) * Math.sin(theta)
  }
  const starGeo = trackGeo(new BufferGeometry())
  starGeo.setAttribute('position', new BufferAttribute(starPositions, 3))
  const spriteTex = trackTex(createSoftSpriteTexture())
  const starMat = trackMat(
    new PointsMaterial({
      color: 0xdce6ff,
      size: 0.48,
      map: spriteTex,
      transparent: true,
      opacity: 0.65,
      depthWrite: false,
      blending: AdditiveBlending,
    }),
  )
  scene.add(new Points(starGeo, starMat))

  // Ambient twilight + warm hearth lights
  const hemiLight = new HemisphereLight(0x3a4d75, 0x111319, 0.72)
  scene.add(hemiLight)

  const fireLight = new PointLight(0xff8c42, 1.5, 24, 1.7)
  fireLight.position.set(0, 1.25, 0)
  scene.add(fireLight)

  const emberFillLight = new PointLight(0xd97757, 0.8, 8, 2)
  emberFillLight.position.set(0, 0.4, 0)
  scene.add(emberFillLight)

  // Low-poly forest clearing terrain
  const groundGeo = trackGeo(new PlaneGeometry(74, 74, 36, 36))
  groundGeo.rotateX(-Math.PI / 2)
  const gPos = groundGeo.attributes.position
  const gColors = new Float32Array(gPos.count * 3)
  const earthCol = new Color(0x1b1d1b)
  const mossCol = new Color(0x1f2822)
  const tempCol = new Color()
  for (let i = 0; i < gPos.count; i++) {
    const x = gPos.getX(i)
    const z = gPos.getZ(i)
    const dist = Math.hypot(x, z)
    if (dist > 3.6) {
      const hill = Math.min(2.6, (dist - 3.6) * 0.085) * (0.65 + 0.35 * Math.sin(x * 0.32) * Math.cos(z * 0.28))
      const jitter = (rng() - 0.5) * 0.32
      gPos.setY(i, hill + jitter)
    } else {
      gPos.setY(i, (rng() - 0.5) * 0.04)
    }
    tempCol.copy(earthCol).lerp(mossCol, Math.min(1, dist / 14) * (0.5 + rng() * 0.5))
    gColors[i * 3] = tempCol.r
    gColors[i * 3 + 1] = tempCol.g
    gColors[i * 3 + 2] = tempCol.b
  }
  groundGeo.setAttribute('color', new BufferAttribute(gColors, 3))
  groundGeo.computeVertexNormals()
  const groundMat = trackMat(
    new MeshStandardMaterial({
      vertexColors: true,
      roughness: 0.96,
      metalness: 0.02,
      flatShading: true,
    }),
  )
  scene.add(new Mesh(groundGeo, groundMat))

  // Surrounding pine forest ring
  const trunkGeo = trackGeo(new CylinderGeometry(0.16, 0.26, 1.5, 6))
  const trunkMat = trackMat(new MeshStandardMaterial({ color: 0x3b2a22, roughness: 0.95, flatShading: true }))
  const pineCones = [
    trackGeo(new ConeGeometry(1.45, 2.3, 7)),
    trackGeo(new ConeGeometry(1.16, 2.05, 7)),
    trackGeo(new ConeGeometry(0.84, 1.8, 6)),
  ]
  const pineColors = [0x1c2f27, 0x22382e, 0x182722, 0x263d31]
  const pineMats = pineColors.map((c) =>
    trackMat(new MeshStandardMaterial({ color: c, roughness: 0.92, flatShading: true })),
  )

  const forestGroup = new Group()
  const treeCount = 34
  for (let i = 0; i < treeCount; i++) {
    const ring = i < 16 ? 0 : 1
    const baseAngle = (i / (ring === 0 ? 16 : treeCount - 16)) * Math.PI * 2
    const angle = baseAngle + (rng() - 0.5) * 0.24
    // Leave a slight front viewing corridor around +Z so the camera sees the campfire unobstructed
    if (ring === 0 && Math.abs(Math.sin(angle)) < 0.34 && Math.cos(angle) > 0.7) continue
    const radius = (ring === 0 ? 7.6 : 12.2) + rng() * 3.8
    const tree = new Group()
    const scale = (ring === 0 ? 0.95 : 1.15) + rng() * 0.55

    const trunk = new Mesh(trunkGeo, trunkMat)
    trunk.position.y = 0.75
    tree.add(trunk)

    const mat = pineMats[Math.floor(rng() * pineMats.length)]
    const tiers = 3
    for (let t = 0; t < tiers; t++) {
      const cone = new Mesh(pineCones[t], mat)
      cone.position.y = 1.9 + t * 1.18
      cone.rotation.y = rng() * Math.PI
      tree.add(cone)
    }

    tree.position.set(Math.sin(angle) * radius, 0, Math.cos(angle) * radius)
    tree.scale.setScalar(scale)
    tree.rotation.z = (rng() - 0.5) * 0.05
    tree.rotation.x = (rng() - 0.5) * 0.05
    forestGroup.add(tree)
  }
  scene.add(forestGroup)

  // Clearing rocks for silhouette depth
  const boulderGeo = trackGeo(new DodecahedronGeometry(0.55, 0))
  const rockMat = trackMat(new MeshStandardMaterial({ color: 0x3b3e42, roughness: 0.94, flatShading: true }))
  for (let i = 0; i < 10; i++) {
    const angle = (i / 10) * Math.PI * 2 + rng() * 0.3
    const radius = 5.4 + rng() * 5.2
    const rock = new Mesh(boulderGeo, rockMat)
    rock.position.set(Math.sin(angle) * radius, 0.14, Math.cos(angle) * radius)
    rock.scale.set(0.7 + rng() * 0.9, 0.45 + rng() * 0.45, 0.7 + rng() * 0.8)
    rock.rotation.set(rng() * 1.5, rng() * 3.1, 0)
    scene.add(rock)
  }

  // Campfire hearth: stone ring + split logs + ember bed
  const hearthGroup = new Group()
  const stoneGeo = trackGeo(new IcosahedronGeometry(0.26, 0))
  const stoneMat = trackMat(new MeshStandardMaterial({ color: 0x4b4c4e, roughness: 0.92, flatShading: true }))
  const stoneCount = 12
  for (let i = 0; i < stoneCount; i++) {
    const a = (i / stoneCount) * Math.PI * 2
    const stone = new Mesh(stoneGeo, stoneMat)
    stone.position.set(Math.cos(a) * 1.12, 0.12, Math.sin(a) * 1.12)
    stone.scale.set(1.15 + rng() * 0.35, 0.7 + rng() * 0.25, 0.95 + rng() * 0.3)
    stone.rotation.set(rng(), rng(), rng())
    hearthGroup.add(stone)
  }

  const logGeo = trackGeo(new CylinderGeometry(0.11, 0.13, 1.75, 6))
  const logMat = trackMat(new MeshStandardMaterial({ color: 0x452c20, roughness: 0.9, flatShading: true }))
  for (let i = 0; i < 6; i++) {
    const a = (i / 6) * Math.PI * 2 + 0.22
    const log = new Mesh(logGeo, logMat)
    log.position.set(Math.cos(a) * 0.34, 0.34, Math.sin(a) * 0.34)
    log.rotation.order = 'YXZ'
    log.rotation.y = -a + Math.PI / 2
    log.rotation.x = 0.92 + (rng() - 0.5) * 0.08
    hearthGroup.add(log)
  }

  const emberMat = trackMat(
    new MeshStandardMaterial({
      color: 0x2c140e,
      emissive: new Color(0xd95f32),
      emissiveIntensity: 0.8,
      roughness: 0.85,
      flatShading: true,
    }),
  )
  const emberBed = new Mesh(trackGeo(new CylinderGeometry(0.75, 0.88, 0.12, 10)), emberMat)
  emberBed.position.y = 0.07
  hearthGroup.add(emberBed)
  scene.add(hearthGroup)

  // Layered procedural flame planes
  const flameMaterials: ShaderMaterial[] = []
  const flamePlaneGeo = trackGeo(new PlaneGeometry(1.35, 2.25, 10, 14))
  flamePlaneGeo.translate(0, 1.05, 0)
  for (let i = 0; i < 4; i++) {
    const mat = trackMat(
      new ShaderMaterial({
        uniforms: {
          uTime: { value: 0 },
          uIntensity: { value: currentIntensity },
          uBoost: { value: 0 },
          uPhase: { value: i * 1.57 },
        },
        vertexShader: FLAME_VERT,
        fragmentShader: FLAME_FRAG,
        transparent: true,
        depthWrite: false,
        blending: AdditiveBlending,
        side: DoubleSide,
      }),
    )
    const mesh = new Mesh(flamePlaneGeo, mat)
    mesh.position.y = 0.18
    mesh.rotation.y = (i * Math.PI) / 4
    flameMaterials.push(mat)
    scene.add(mesh)
  }

  // Rising sparks / embers pool
  const sparkCount = 140
  const sparkPos = new Float32Array(sparkCount * 3)
  const sparkLife = new Float32Array(sparkCount)
  const sparkSpeed = new Float32Array(sparkCount)
  const sparkSeed = new Float32Array(sparkCount)
  const resetSpark = (idx: number, burst = false) => {
    const a = rng() * Math.PI * 2
    const r = rng() * (burst ? 0.55 : 0.45)
    sparkPos[idx * 3] = Math.cos(a) * r
    sparkPos[idx * 3 + 1] = 0.28 + rng() * 0.35
    sparkPos[idx * 3 + 2] = Math.sin(a) * r
    sparkLife[idx] = burst ? 0.05 + rng() * 0.2 : rng()
    sparkSpeed[idx] = (burst ? 2.2 : 1.0) + rng() * 1.6
    sparkSeed[idx] = rng() * 10
  }
  for (let i = 0; i < sparkCount; i++) resetSpark(i, false)

  const sparkGeo = trackGeo(new BufferGeometry())
  sparkGeo.setAttribute('position', new BufferAttribute(sparkPos, 3))
  const sparkMat = trackMat(
    new PointsMaterial({
      color: 0xffb366,
      size: 0.18,
      map: spriteTex,
      transparent: true,
      opacity: 0.85,
      depthWrite: false,
      blending: AdditiveBlending,
    }),
  )
  scene.add(new Points(sparkGeo, sparkMat))

  // Soft kindling smoke particles
  const smokeCount = 42
  const smokePos = new Float32Array(smokeCount * 3)
  const smokeLife = new Float32Array(smokeCount)
  const resetSmoke = (idx: number) => {
    const a = rng() * Math.PI * 2
    const r = rng() * 0.35
    smokePos[idx * 3] = Math.cos(a) * r
    smokePos[idx * 3 + 1] = 0.65 + rng() * 0.4
    smokePos[idx * 3 + 2] = Math.sin(a) * r
    smokeLife[idx] = rng()
  }
  for (let i = 0; i < smokeCount; i++) resetSmoke(i)

  const smokeGeo = trackGeo(new BufferGeometry())
  smokeGeo.setAttribute('position', new BufferAttribute(smokePos, 3))
  const smokeMat = trackMat(
    new PointsMaterial({
      color: 0x8b93a8,
      size: 0.9,
      map: spriteTex,
      transparent: true,
      opacity: 0.14,
      depthWrite: false,
      blending: NormalBlending,
    }),
  )
  scene.add(new Points(smokeGeo, smokeMat))

  // Forest fireflies near outer pines
  const flyCount = 36
  const flyBase = new Float32Array(flyCount * 3)
  const flyPos = new Float32Array(flyCount * 3)
  for (let i = 0; i < flyCount; i++) {
    const a = rng() * Math.PI * 2
    const r = 4.6 + rng() * 6.5
    flyBase[i * 3] = Math.sin(a) * r
    flyBase[i * 3 + 1] = 0.6 + rng() * 2.8
    flyBase[i * 3 + 2] = Math.cos(a) * r
    flyPos[i * 3] = flyBase[i * 3]
    flyPos[i * 3 + 1] = flyBase[i * 3 + 1]
    flyPos[i * 3 + 2] = flyBase[i * 3 + 2]
  }
  const flyGeo = trackGeo(new BufferGeometry())
  flyGeo.setAttribute('position', new BufferAttribute(flyPos, 3))
  const flyMat = trackMat(
    new PointsMaterial({
      color: 0xa6d8b8,
      size: 0.16,
      map: spriteTex,
      transparent: true,
      opacity: 0.42,
      depthWrite: false,
      blending: AdditiveBlending,
    }),
  )
  scene.add(new Points(flyGeo, flyMat))

  const onPointerMove = (e: PointerEvent) => {
    const rect = container.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) return
    pointerX = ((e.clientX - rect.left) / rect.width) * 2 - 1
    pointerY = ((e.clientY - rect.top) / rect.height) * 2 - 1
  }
  window.addEventListener('pointermove', onPointerMove, { passive: true })

  const resizeObserver = new ResizeObserver((entries) => {
    const entry = entries[0]
    if (!entry) return
    const w = Math.max(entry.contentRect.width, 1)
    const h = Math.max(entry.contentRect.height, 1)
    camera.aspect = w / h
    camera.updateProjectionMatrix()
    renderer.setSize(w, h)
  })
  resizeObserver.observe(container)

  const stoke = () => {
    boost = Math.min(1, boost + 0.55)
    let burstLeft = 28
    for (let i = 0; i < sparkCount && burstLeft > 0; i++) {
      if (sparkLife[i] > 0.55 || i % 5 === 0) {
        resetSpark(i, true)
        burstLeft--
      }
    }
  }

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

    currentIntensity += (targetIntensity - currentIntensity) * Math.min(1, rawDt * 3.2)
    boost = Math.max(0, boost - rawDt * 0.95)
    const effective = Math.min(1.25, currentIntensity + boost * 0.38)

    skyUniforms.uIntensity.value = currentIntensity
    emberMat.emissiveIntensity = 0.35 + effective * 1.65

    const flicker = reducedMotion
      ? 1
      : 0.9 + 0.1 * Math.sin(elapsed * 11.4) + 0.06 * Math.cos(elapsed * 19.3)
    fireLight.intensity = (0.6 + effective * 14.5) * flicker
    fireLight.position.x = reducedMotion ? 0 : Math.sin(elapsed * 8.2) * 0.05
    fireLight.position.z = reducedMotion ? 0 : Math.cos(elapsed * 7.1) * 0.05
    emberFillLight.intensity = 0.4 + effective * 2.8

    for (const mat of flameMaterials) {
      mat.uniforms.uTime.value = elapsed
      mat.uniforms.uIntensity.value = currentIntensity
      mat.uniforms.uBoost.value = boost
    }

    // Update sparks
    const sAttr = sparkGeo.attributes.position as BufferAttribute
    const activeSparks = Math.floor(sparkCount * Math.min(1, 0.25 + effective * 0.8))
    for (let i = 0; i < sparkCount; i++) {
      if (i > activeSparks) {
        sparkPos[i * 3 + 1] = -20
        continue
      }
      sparkLife[i] += rawDt * (0.28 + effective * 0.36) * motionScale
      if (sparkLife[i] >= 1) resetSpark(i, false)
      const t = sparkLife[i]
      const seed = sparkSeed[i]
      sparkPos[i * 3] += Math.sin(elapsed * 2.8 + seed + t * 5) * rawDt * 0.45 * motionScale
      sparkPos[i * 3 + 1] += sparkSpeed[i] * (0.65 + effective * 0.9) * rawDt * motionScale
      sparkPos[i * 3 + 2] += Math.cos(elapsed * 2.5 + seed + t * 4) * rawDt * 0.45 * motionScale
    }
    sAttr.needsUpdate = true
    sparkMat.opacity = Math.min(0.95, 0.35 + effective * 0.65)

    // Update early smoke wisps (fade down as blaze catches)
    const smAttr = smokeGeo.attributes.position as BufferAttribute
    for (let i = 0; i < smokeCount; i++) {
      smokeLife[i] += rawDt * 0.22 * motionScale
      if (smokeLife[i] >= 1) resetSmoke(i)
      smokePos[i * 3] += Math.sin(elapsed * 0.8 + i) * rawDt * 0.16 * motionScale
      smokePos[i * 3 + 1] += rawDt * 0.85 * motionScale
      smokePos[i * 3 + 2] += Math.cos(elapsed * 0.7 + i) * rawDt * 0.16 * motionScale
    }
    smAttr.needsUpdate = true
    smokeMat.opacity = Math.max(0.03, 0.24 - currentIntensity * 0.18)

    // Update fireflies
    const fAttr = flyGeo.attributes.position as BufferAttribute
    for (let i = 0; i < flyCount; i++) {
      flyPos[i * 3] = flyBase[i * 3] + Math.sin(elapsed * 0.7 + i * 1.9) * 0.45
      flyPos[i * 3 + 1] = flyBase[i * 3 + 1] + Math.sin(elapsed * 1.1 + i * 2.3) * 0.28
      flyPos[i * 3 + 2] = flyBase[i * 3 + 2] + Math.cos(elapsed * 0.65 + i * 1.4) * 0.45
    }
    fAttr.needsUpdate = true

    // Subtle damped parallax
    const targetPx = reducedMotion ? 0 : pointerX
    const targetPy = reducedMotion ? 0 : pointerY
    smoothPointerX += (targetPx - smoothPointerX) * Math.min(1, rawDt * 4)
    smoothPointerY += (targetPy - smoothPointerY) * Math.min(1, rawDt * 4)
    const drift = reducedMotion ? 0 : Math.sin(elapsed * 0.35) * 0.18
    camera.position.set(
      baseCamPos.x + smoothPointerX * 0.75 + drift,
      baseCamPos.y - smoothPointerY * 0.28,
      baseCamPos.z,
    )
    camera.lookAt(baseLookAt.x + smoothPointerX * 0.12, baseLookAt.y - smoothPointerY * 0.08, baseLookAt.z)

    renderer.render(scene, camera)
    rafId = requestAnimationFrame(tick)
  }

  rafId = requestAnimationFrame(tick)

  return {
    setIntensity(value: number) {
      targetIntensity = Math.min(1.2, Math.max(0.05, value))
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

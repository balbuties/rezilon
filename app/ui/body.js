// Reze's 3D body: plays the moods in moods.js, moves her lips, and stops drawing when she sleeps.
import { Engine, Vec3, Quat } from "./engine/dist/index.js"
import { IDLES, MOODS, REST } from "./moods.js"

const FPS = 30
const BLINK = "まばたき", WINK = "ウィンク"
const FACES = [...new Set(Object.values(MOODS).flat().flatMap(m => Object.keys(m.face)).concat(WINK))].filter(f => f !== BLINK)
const MOUTH = new Set(["あ", "い", "う", "お", "え２"])
const turn = (x, y, z) => {                       // degrees to a rotation
  const [a, b, c] = [x, y, z].map(d => d * Math.PI / 360)
  const [sx, cx, sy, cy, sz, cz] = [Math.sin(a), Math.cos(a), Math.sin(b), Math.cos(b), Math.sin(c), Math.cos(c)]
  return new Quat(sx * cy * cz + cx * sy * sz, cx * sy * cz - sx * cy * sz, cx * cy * sz + sx * sy * cz, cx * cy * cz - sx * sy * sz)
}
const linear = hex => new Vec3(...[1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
  .map(v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4))
// Materials the engine can't recognize by name, grouped the way the creator does.
// Her neck and arms share her face's style, or a line shows where they meet.
const STYLE = { cloth_smooth: ["bozi", "choker"], cloth_rough: ["Rubber", "Leather"], face: ["face01", "skin", "skin_torso"] }
const pick = list => list[Math.floor(Math.random() * list.length)]

export class Body {
  constructor(canvas) {
    this.canvas = canvas
    this.state = "asleep"; this.feeling = null; this.feelingEnds = 0
    this.pose = MOODS.asleep[0]; this.poseName = "asleep"; this.poseSince = 0
    // Current values. Every frame moves them a step toward the pose.
    this.now = { head: [...this.pose.head], eyes: [0, 0], face: {}, sway: .3, bounce: 0, breath: .5, lids: 1,
                 bones: Object.fromEntries(Object.entries(REST).map(([k, v]) => [k, [...v]])) }
    for (const f of FACES) this.now.face[f] = 0
    this.idle = null; this.nextIdle = 0; this.phase = 0; this.swayPhase = 0
    this.levels = []; this.levelStart = 0; this.mouth = 0
    this.last = 0; this.drawing = false; this.frames = 0
  }

  async load() {
    if (!(await fetch("/body/reze.pmx", { method: "HEAD" })).ok) throw new Error("it isn't installed")
    if (!navigator.gpu) throw new Error("3D isn't available on this PC")
    // The model creator's own scene: magenta sky light, a white sun from the side, and the soft view.
    this.engine = new Engine(this.canvas, {
      background: null, bloom: { enabled: false }, view: { transform: "soft", exposure: 0 },
      world: { color: linear("#ed6aff"), strength: .66 },
      sun: { color: new Vec3(1, 1, 1), strength: .64, direction: new Vec3(.3946, -.3584, .8462), shadow: .35 },
    })
    await this.engine.init()
    this.engine.setOutlineEnabled(true)
    this.engine.setOutlineWidth(.55); this.engine.setOutlineColor({ x: .10, y: .05, z: .13 })   // thin, dark plum
    this.model = await this.engine.loadModel("reze", "/body/reze.pmx")
    await this.engine.autoStyleGroups("reze", STYLE)
    this.apply(performance.now()); this.engine.render()     // her bones have no position until the first frame
    const head = this.model.getBoneWorldPosition("頭")
    this.engine.setCameraTarget(new Vec3(head.x, head.y - 2.1, head.z))
    // Eye level with a long lens, like a portrait. From above or up close, her face looks squashed.
    this.engine.setCameraBeta(1.56); this.engine.setCameraFov(.35)
    this.engine.setCameraDistance(29)
    this.setState(this.state)
  }

  // What she is doing: asleep, listening, thinking or talking.
  setState(state) {
    const now = performance.now(), dozing = state === "asleep" && this.state !== "asleep"
    if (this.state === "talking" && state !== "talking") this.feelingEnds = now + 2500   // the mood lingers a moment
    this.state = state
    this.sleepAt = now + (dozing ? 2600 : 0); this.stopAt = this.sleepAt + 2500
    if (!this.model) return
    this.choose(now); this.wake()
  }

  // How she feels about what she is saying.
  setFeeling(name) {
    if (!MOODS[name]) return
    this.feeling = name; this.feelingEnds = Infinity; this.poseName = null
    if (this.model) { this.choose(performance.now()); this.wake() }
  }

  speak(levels) { this.levels = levels; this.levelStart = performance.now() }

  wake() {
    if (this.drawing) return
    this.drawing = true; this.last = 0
    requestAnimationFrame(t => this.frame(t))
  }

  choose(now) {
    let name = { asleep: now < this.sleepAt ? "sleepy" : "asleep", listening: "listening", thinking: "thinking", talking: "neutral" }[this.state]
    if (now > this.feelingEnds) { this.feeling = null; this.feelingEnds = Infinity }
    if (this.feeling && (this.state === "talking" || this.state === "listening" || name === "sleepy" && this.feelingEnds < Infinity)) name = this.feeling
    const stale = now - this.poseSince > 9000 && this.state === "talking"        // change it up in long answers
    if (name === this.poseName && !stale) return
    if (name === "hello" && stale) name = "cheerful"        // she only waves once
    const others = MOODS[name].filter(p => p !== this.pose)
    this.pose = pick(others.length ? others : MOODS[name]); this.poseName = name; this.poseSince = now
    const awake = name !== "asleep" && name !== "sleepy"
    if (awake !== this.blinking) {
      this.blinking = awake
      this.model.setAutoBlink(awake ? { interval: 4 } : null)
      this.model.setEyeTracking(awake ? { strength: .6 } : null)
    }
  }

  frame(now) {
    if (this.state === "asleep" && now > this.stopAt) { this.drawing = false; return }   // asleep: nothing is drawn
    requestAnimationFrame(t => this.frame(t))
    if (now - this.last < 1000 / FPS - 2) return
    const dt = Math.min(.25, this.last ? (now - this.last) / 1000 : .033)
    this.last = now; this.frames++
    this.choose(now)
    this.blend(now, dt)
    this.apply(now)
    this.engine.setCameraAlpha(Math.PI); this.engine.setCameraBeta(1.56)      // she always faces you
    this.engine.render()
  }

  // Draw at the size she is really shown, or her edges turn rough.
  setSize(width, height) {
    if (!this.model) return
    const k = Math.min(1, 2600 / width)
    this.engine.setRenderSize(Math.round(width * k), Math.round(height * k))
    this.engine.render()
  }

  blend(now, dt) {
    const p = this.pose, c = this.now, quick = this.poseName === "surprised" ? 11 : 4.5
    const slow = 1 - Math.exp(-dt * quick), fast = 1 - Math.exp(-dt * quick * 1.6)
    const toward = (from, to, k) => from + (to - from) * k

    // Now and then she glances around or shifts her weight.
    if (this.idle && now > this.idle.end) { this.idle = null; this.nextIdle = now + 6000 + Math.random() * 9000 }
    if (!this.idle && this.state !== "asleep" && now > this.nextIdle) {
      if (this.nextIdle) { const [s, head, eyes, bones] = pick(IDLES); this.idle = { end: now + s * 1000, head, eyes, bones } }
      else this.nextIdle = now + 5000
    }
    const extra = this.state === "asleep" ? null : this.idle

    c.head = c.head.map((v, i) => toward(v, p.head[i] + (extra?.head[i] ?? 0), slow))
    c.eyes = c.eyes.map((v, i) => toward(v, (p.eyes?.[i] ?? 0) + (extra?.eyes[i] ?? 0), fast))
    for (const b in REST) c.bones[b] = c.bones[b].map((v, i) => toward(v, REST[b][i] + (p.bones?.[b]?.[i] ?? 0) + (extra?.bones[b]?.[i] ?? 0), slow))
    for (const f of FACES) c.face[f] = toward(c.face[f], p.face[f] ?? 0, fast)
    const winking = p.wink && now - this.poseSince > 700 && now - this.poseSince < 1250
    c.face[WINK] = toward(c.face[WINK], winking ? 1 : 0, 1 - Math.exp(-dt * 18))
    c.lids = toward(c.lids, p.face[BLINK] ?? 0, slow)
    for (const k of ["sway", "bounce", "breath"]) c[k] = toward(c[k], p[k] ?? { sway: 1, bounce: 0, breath: 1 }[k], slow)
    this.phase += dt * 1.7 * c.breath; this.swayPhase += dt * .55 * c.sway

    const talking = Math.min(1, (this.levels[Math.floor((now - this.levelStart) / 1000 * 30)] ?? 0) * 7)
    this.mouth = toward(this.mouth, talking, 1 - Math.exp(-dt * 20))
  }

  apply(now) {
    const c = this.now, breath = Math.sin(this.phase), sway = Math.sin(this.swayPhase) * c.sway
    const hop = Math.abs(Math.sin(now / 1000 * 4.2)) * c.bounce
    const doze = this.pose.nod ? Math.max(0, Math.sin(now / 1000 * 2.4)) * 7 : 0
    const [nod, side, tilt] = c.head, b = c.bones
    const pose = {}
    for (const name in b) pose[name] = [...b[name]]
    pose["左腕"][2] += breath * .6 + hop * 2; pose["右腕"][2] -= breath * .6 + hop * 2
    if (this.pose.wave && now - this.poseSince < 2600) pose["右ひじ"][2] += Math.sin(now / 1000 * 9) * 11
    pose["上半身"][0] += breath * .7; pose["上半身"][1] += sway * 1.5; pose["上半身"][2] += sway * .6
    pose["上半身2"][0] += breath * .5 - hop * 1.5
    pose["首"] = [nod * .4 + doze * .4, side * .4 - sway, tilt * .3]
    pose["頭"] = [nod * .6 + doze * .6 + Math.sin(now / 1250) * 1.2 - hop * 1.5, side * .6 + Math.sin(now / 2700) * 2, tilt * .7 + sway * 1.6]
    pose["両目"] = [c.eyes[0], c.eyes[1], 0]
    // On her model, positive x tips back, so nods and leans are flipped here.
    for (const k of ["首", "頭", "上半身", "上半身2"]) pose[k][0] *= -1
    this.model.rotateBones(Object.fromEntries(Object.entries(pose).map(([k, r]) => [k, turn(...r)])), 0)

    const quiet = 1 - this.mouth * .6               // the mood's mouth gives way to speech
    const shape = (Math.sin(now / 130) + 1) / 2
    const speech = { "あ": this.mouth * (.35 + .4 * shape), "お": this.mouth * .35 * (1 - shape), "い": this.mouth * .2 * shape, "う": 0, "え２": 0 }
    for (const f of FACES) if (!MOUTH.has(f)) this.model.setMorphWeight(f, Math.round(c.face[f] * 250) / 250, 0)
    for (const f of MOUTH) this.model.setMorphWeight(f, Math.min(1, speech[f] + (c.face[f] ?? 0) * quiet), 0)
    // Her eyelids belong to the engine's own blinking while she is awake.
    if (!this.blinking || c.lids > .03) this.model.setMorphWeight(BLINK, c.lids, 0)
    else if (this.lidsWereOurs) this.model.setMorphWeight(BLINK, 0, 0)
    this.lidsWereOurs = !this.blinking || c.lids > .03
  }
}

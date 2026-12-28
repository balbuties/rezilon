// Subtitles that follow her voice: one sentence at a time, each word lighting up as she says it.
// The timing is worked out from how loud her voice is, so the words wait while she pauses.

const QUIET = .012, PER_SECOND = 30, LATE = 90        // LATE: ms between being told and hearing it

export class Subtitles {
  constructor(el, longest = 95) { this.el = el; this.longest = longest; this.timers = []; this.shown = "" }

  // Sentences, and long ones cut at a comma or a space.
  parts(text) {
    const out = []
    for (let s of text.replace(/[*_#`~<>|]/g, "").split(/(?<=[.!?])\s+|\n+/).map(s => s.trim()).filter(Boolean)) {
      while (s.length > this.longest) {
        const near = s.slice(0, this.longest), comma = Math.max(near.lastIndexOf(", "), near.lastIndexOf("; ")) + 1
        const cut = comma > this.longest * .4 ? comma : near.lastIndexOf(" ") > 0 ? near.lastIndexOf(" ") : this.longest
        out.push(s.slice(0, cut).trim()); s = s.slice(cut).trim()
      }
      if (s) out.push(s)
    }
    return out
  }

  // What she is about to say, still dim.
  prepare(text) { this.clear(); this.write(this.parts(text)[0] ?? "") }

  // Words without a voice.
  show(text) { this.clear(); this.write(text, "said") }

  // She starts saying this now. levels: how loud she is, 30 times a second.
  start(text, levels) {
    this.clear()
    const parts = this.parts(text).map(p => p.split(/\s+/)), begun = performance.now(), voiced = []
    levels.forEach((l, i) => { if (l > QUIET) voiced.push(i) })
    if (!parts.length || !voiced.length) return this.show(text)
    const weight = w => w.replace(/[^\p{L}\p{N}]/gu, "").length + 1.6, total = parts.flat().reduce((a, w) => a + weight(w), 0)
    const at = (ms, act) => this.timers.push(setTimeout(act, Math.max(0, begun + ms + LATE - performance.now())))
    let done = 0
    parts.forEach((words, p) => words.forEach((w, i) => {
      const frame = voiced[Math.min(voiced.length - 1, Math.floor(done / total * voiced.length))]
      done += weight(w)
      if (!i) at(p ? frame / PER_SECOND * 1000 - 160 : -LATE, () => this.write(words.join(" ")))
      at(frame / PER_SECOND * 1000, () => this.light(i))
    }))
    at((voiced.at(-1) + 4) / PER_SECOND * 1000, () => this.light(Infinity))
  }

  clear() { this.timers.forEach(clearTimeout); this.timers = [] }

  light(n) { [...this.el.children].forEach((s, i) => { s.className = i < n ? "said" : i === n ? "now" : "" }) }

  write(text, look = "") {
    if (text === this.shown && !look) return this.light(-1)
    this.shown = look ? "" : text
    this.el.replaceChildren(...text.split(/\s+/).filter(Boolean).flatMap((w, i) => { const s = document.createElement("span"); s.textContent = w; s.className = look; s.style.setProperty("--i", i); return [s, " "] }))   // always plain text
    this.el.getAnimations().forEach(a => a.cancel())
    this.el.animate([{ opacity: 0, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }], { duration: 220, easing: "ease-out" })
  }
}

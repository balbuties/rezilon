// Reze's moods. Everything here is fixed data: she only blends from one entry to the next.
//
// head:  [nod, turn, tilt] in degrees (nod is down, turn is to her left)
// eyes:  [down, side] in degrees, added to where she is looking
// face:  the model's own face shapes, 0 to 1
// bones: extra rotation in degrees on top of the resting pose
// sway:  how lively she is; bounce: small hops; breath: breathing speed
// Each mood has a few versions so she doesn't repeat herself.

export const REST = {
  "左腕": [0, 0, -38], "右腕": [0, 0, 38], "左ひじ": [0, 10, -6], "右ひじ": [0, -10, 6],
  "左肩": [0, 0, 0], "右肩": [0, 0, 0], "右手首": [0, 0, 0], "左手首": [0, 0, 0],
  "上半身": [0, 0, 0], "上半身2": [0, 0, 0],
}

// Only shapes that really exist on her model are used; many of its named ones are empty.
// Keep these light. Past about half strength, or with her head tipped down, she stops looking like Reze.
export const MOODS = {
  neutral: [
    { head: [0, 0, 2], face: {} },
    { head: [0, -3, -2], face: { "口角上げ": .2 } },
  ],
  listening: [
    { head: [0, 0, 6], face: { "上": .2, "口角上げ": .2 } },
    { head: [0, 4, -5], face: { "上": .15, "口角上げ": .3 } },
  ],
  cheerful: [
    { head: [-1, 0, 6], face: { "上": .3, "口角上げ": .7 }, sway: 1.5, bounce: .6 },
    { head: [-1, 4, -6], face: { "上": .25, "口角上げ": .6, "い": .2 }, sway: 1.5, bounce: .5 },
  ],
  hello: [
    { head: [0, 0, 6], face: { "上": .25, "口角上げ": .6 }, sway: 1.3, bones: { "右ひじ": [0, -136, -81] }, wave: true },
  ],
  teasing: [
    { head: [0, -6, 6], face: { "にやり": .5, "口角上げ": .3, "じと目_R2": .22, "じと目_L2": .22 }, bones: { "上半身": [2, 0, 0] } },
    { head: [0, 5, -6], face: { "にやり": .4, "口角上げ": .4 }, bones: { "上半身": [2, 3, 0] }, wink: true },
  ],
  wink: [
    { head: [0, 4, -7], face: { "口角上げ": .6, "上": .15 }, bones: { "上半身": [2, 3, 0] }, wink: true },
  ],
  sad: [
    { head: [3, -3, -4], eyes: [3, 0], face: { "困る": .6, "口角下げ": .5, "じと目_R2": .15, "じと目_L2": .15 }, sway: .5, breath: .65, bones: { "左肩": [0, 0, -4], "右肩": [0, 0, 4] } },
    { head: [2, 6, 5], eyes: [4, 3], face: { "困る": .55, "口角下げ": .4 }, sway: .5, breath: .65, bones: { "右腕": [0, -35, 0], "右ひじ": [0, -130, -70] } },
  ],
  thinking: [
    { head: [-2, 8, -5], eyes: [-6, 6], face: { "上": .25, "Mouth_Small": .4 } },
    { head: [-1, -8, 5], eyes: [-6, -6], face: { "真面目": .2, "Mouth_Small": .3 } },
  ],
  surprised: [
    { head: [-3, 0, 0], face: { "びっくり": .45, "上": .55, "お": .35 }, bones: { "上半身": [-3, 0, 0], "右腕": [0, -35, 0], "右ひじ": [0, -130, -70] } },
    { head: [-2, 0, 5], face: { "びっくり": .4, "上": .5, "あ": .25 }, bones: { "上半身": [-2, 0, 0] } },
  ],
  annoyed: [
    { head: [0, 11, 2], eyes: [0, -7], face: { "真面目": .5, "口角下げ": .5, "じと目_R2": .2, "じと目_L2": .2 }, sway: .6 },
    { head: [0, -11, -2], eyes: [0, 7], face: { "真面目": .45, "口角下げ": .5, "じと目_R2": .2, "じと目_L2": .2 }, sway: .6 },
  ],
  sleepy: [
    { head: [5, 0, 4], face: { "まばたき": .5 }, sway: .5, breath: .6, nod: true },
  ],
  asleep: [
    { head: [8, 0, 5], face: { "まばたき": 1 }, sway: .3, breath: .5 },
  ],
}
// Little things she does while awake: [seconds, head, eyes, bones]
export const IDLES = [
  [1.6, [0, 12, 0], [0, 8], {}],
  [1.6, [0, -12, 0], [0, -8], {}],
  [1.4, [-4, 0, 6], [-6, 0], {}],
  [2.2, [0, 0, -5], [0, 0], { "上半身": [0, 5, 3] }],
  [1.8, [2, 0, 0], [0, 0], { "左肩": [0, 0, 6], "右肩": [0, 0, -6], "上半身2": [-4, 0, 0] }],
]

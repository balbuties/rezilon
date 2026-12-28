// Expressions for when the table lamp goes off and on. Imported before body.js, so her face knows these shapes.
import { MOODS } from "./moods.js"

Object.assign(MOODS, {
  gasp:   [{ head: [-3, -2, 2], face: { "びっくり": .5, "上": .55, "お": .5 }, bones: { "上半身": [-3, 0, 0], "左肩": [0, 0, 5], "右肩": [0, 0, -5] } }],
  who:    [{ head: [0, 10, 5], eyes: [2, 8], face: { "困る": .3, "Mouth_Small": .35, "上": .15 }, bones: { "上半身": [0, 4, 0] } }],
  tease:  [{ head: [0, 5, -8], eyes: [0, -2], face: { "にやり": .5, "口角上げ": .35, "じと目_R2": .3, "じと目_L2": .3 }, bones: { "上半身": [4, 3, 0] } }],
  cozy:   [{ head: [1, 0, 8], face: { "まばたき": .4, "口角上げ": .55 }, bones: { "左肩": [0, 0, -3], "右肩": [0, 0, 3] } }],
  shy:    [{ head: [2, -9, -6], eyes: [5, -8], face: { "困る": .35, "口角上げ": .5, "照れ": .8 }, bones: { "上半身": [0, -3, 0], "左肩": [0, 0, 4], "右肩": [0, 0, -4] } }],
  squint: [{ head: [2, -7, -5], face: { "まばたき": .72, "困る": .4, "Mouth_Small": .3 }, bones: { "上半身": [-2, -3, 0] } }],
})

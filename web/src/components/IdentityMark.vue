<script setup>
// A small whorl drawn from the environment's id: the same id always gives the
// same mark, so each browser identity is recognisable at a glance.
import { computed } from 'vue'

const props = defineProps({
  seed: { type: String, required: true },
  size: { type: Number, default: 32 },
  live: { type: Boolean, default: false },
})

const HUES = [
  ['#0b7f75', '#e4f1ef'], ['#3a63c7', '#e7edfa'], ['#8350c0', '#f0e9f8'], ['#b84a6f', '#f8e8ee'],
  ['#b9661c', '#f8eddf'], ['#4f8128', '#ebf3e3'], ['#1f7fa3', '#e3f1f7'], ['#5d6470', '#eceef1'],
]

function rng(seed) {
  let h = 2166136261
  for (const ch of seed) { h ^= ch.charCodeAt(0); h = Math.imul(h, 16777619) }
  let x = h >>> 0 || 1
  return () => { x ^= x << 13; x ^= x >>> 17; x ^= x << 5; return ((x >>> 0) % 10000) / 10000 }
}

const mark = computed(() => {
  const r = rng(props.seed)
  const [ink, tint] = HUES[Math.floor(r() * HUES.length)]
  const rings = [3.2, 6.2, 9.2, 12.2].map((radius, i) => {
    const c = 2 * Math.PI * radius
    const gaps = i === 0 ? 1 : 1 + Math.floor(r() * 3)
    const parts = []
    let left = c
    for (let g = 0; g < gaps; g++) {
      const gap = c * (0.06 + r() * 0.1)
      const dash = g === gaps - 1 ? Math.max(left - gap, c * 0.15) : (left - gap * (gaps - g)) * (0.35 + r() * 0.4)
      parts.push(dash.toFixed(2), gap.toFixed(2))
      left -= dash + gap
    }
    return { radius, dash: parts.join(' '), rotate: Math.floor(r() * 360) }
  })
  return { ink, tint, rings }
})
</script>

<template>
  <span class="mark" :class="{ live }" :style="{ width: size + 'px', height: size + 'px', background: mark.tint }" aria-hidden="true">
    <svg viewBox="0 0 32 32" :width="size" :height="size">
      <circle
        v-for="(ring, i) in mark.rings" :key="i" cx="16" cy="16" :r="ring.radius"
        fill="none" :stroke="mark.ink" stroke-width="1.7" stroke-linecap="round"
        :stroke-dasharray="ring.dash" :transform="`rotate(${ring.rotate} 16 16)`"
      />
    </svg>
  </span>
</template>

<style scoped>
.mark { display: inline-flex; flex: none; border-radius: 9px; position: relative; }
.mark.live::after {
  content: ""; position: absolute; right: -2px; bottom: -2px; width: 10px; height: 10px; border-radius: 50%;
  background: var(--live); border: 2px solid #fff;
}
</style>

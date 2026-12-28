<script setup>
import { onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import * as echarts from 'echarts'

const props = defineProps({
  option: { type: Object, required: true },
  size: { type: String, default: '' }
})

const el = ref(null)
const chart = shallowRef(null)
let observer = null
let resizeHandler = null
let resizeTimer = null

function render() {
  if (!chart.value) return
  try {
    chart.value.setOption(props.option, true)
  } catch (error) {
    console.error('[ChartBox] render failed', error)
  }
}

function resize() {
  if (!chart.value) return
  try {
    chart.value.resize()
  } catch (error) {
    console.error('[ChartBox] resize failed', error)
  }
}

function scheduleResize() {
  if (resizeTimer) clearTimeout(resizeTimer)
  resizeTimer = setTimeout(resize, 100)
}

onMounted(() => {
  if (!el.value) return
  try {
    chart.value = echarts.init(el.value)
  } catch (error) {
    console.error('[ChartBox] init failed', error)
    chart.value = null
    return
  }
  render()
  // 旧版浏览器没有 ResizeObserver 时退化到 window resize，避免图表初始化报错。
  if (typeof window !== 'undefined' && typeof window.ResizeObserver === 'function') {
    observer = new window.ResizeObserver(resize)
    observer.observe(el.value)
  } else if (typeof window !== 'undefined') {
    resizeHandler = scheduleResize
    window.addEventListener('resize', resizeHandler)
  }
})

watch(
  () => props.option,
  () => render(),
  { deep: true }
)

onBeforeUnmount(() => {
  if (observer) {
    observer.disconnect()
    observer = null
  }
  if (resizeHandler) {
    window.removeEventListener('resize', resizeHandler)
    resizeHandler = null
  }
  if (resizeTimer) {
    clearTimeout(resizeTimer)
    resizeTimer = null
  }
  if (chart.value) {
    try {
      chart.value.dispose()
    } catch {
      /* ignore dispose errors on teardown */
    }
    chart.value = null
  }
})
</script>

<template>
  <div ref="el" :class="['chart', size]" />
</template>

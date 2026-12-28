<template>
  <div :class="['file-upload', { 'is-multiple': multiple }]">
    <div class="file-upload-actions">
      <el-button size="small" :loading="uploading" :icon="Upload" @click="pick">{{ label }}</el-button>
      <el-progress v-if="uploading" :percentage="progress" :stroke-width="4" style="width: 90px" />
    </div>

    <template v-if="multiple">
      <div v-if="items.length" class="file-upload-list">
        <div v-for="item in items" :key="item.id" class="file-upload-item">
          <el-link type="primary" :underline="false" @click="download(item)">{{ item.name }}</el-link>
          <el-button v-if="clearable" link type="danger" size="small" @click="remove(item.id)">移除</el-button>
        </div>
      </div>
      <span v-else-if="placeholder" class="muted">{{ placeholder }}</span>
    </template>
    <template v-else>
      <el-link v-if="modelValue" type="primary" :underline="false" @click="downloadSingle">
        {{ fileName || `文件 #${modelValue}` }}
      </el-link>
      <el-button v-if="modelValue && clearable" link type="danger" size="small" @click="clear">移除</el-button>
    </template>

    <input
      ref="inputRef"
      type="file"
      :accept="accept"
      :multiple="multiple"
      style="display: none"
      @change="onChange"
    />
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Upload } from '@element-plus/icons-vue'
import { fileApi } from '@/api'
import { saveBlob } from '@/utils/download'

const props = defineProps({
  modelValue: { type: [Number, Array, null], default: null },
  bizType: { type: String, default: '' },
  bizId: { type: Number, default: null },
  label: { type: String, default: '上传附件' },
  accept: { type: String, default: '' },
  multiple: { type: Boolean, default: false },
  placeholder: { type: String, default: '' },
  clearable: { type: Boolean, default: true }
})

const emit = defineEmits(['update:modelValue', 'uploaded'])

const inputRef = ref(null)
const uploading = ref(false)
const progress = ref(0)
const fileName = ref('')
const meta = ref({})

const ids = computed(() => {
  if (props.multiple) {
    const raw = Array.isArray(props.modelValue) ? props.modelValue : props.modelValue ? [props.modelValue] : []
    const result = []
    for (const value of raw) {
      const id = Number(value)
      if (Number.isFinite(id) && id > 0 && !result.includes(id)) result.push(id)
    }
    return result
  }
  const id = Number(props.modelValue)
  return Number.isFinite(id) && id > 0 ? [id] : []
})

const items = computed(() =>
  ids.value.map((id) => ({
    id,
    name: meta.value[id]?.name || `附件 #${id}`
  }))
)

watch(
  ids,
  (values) => {
    const missing = values.filter((id) => !meta.value[id])
    for (const id of missing) {
      fileApi
        .detail(id)
        .then((data) => {
          if (data && data.id) meta.value = { ...meta.value, [data.id]: { id: data.id, name: data.name } }
        })
        .catch(() => {})
    }
  },
  { immediate: true }
)

function remember(file) {
  if (!file || !file.id) return
  meta.value = { ...meta.value, [file.id]: { id: file.id, name: file.name || `附件 #${file.id}` } }
}

function pick() {
  inputRef.value?.click()
}

async function onChange(event) {
  const picked = Array.from(event.target.files || [])
  event.target.value = ''
  if (!picked.length) return
  const form = new FormData()
  if (props.multiple) {
    picked.forEach((file) => form.append('files', file))
  } else {
    form.append('file', picked[0])
  }
  if (props.bizType) form.append('biz_type', props.bizType)
  if (props.bizId) form.append('biz_id', String(props.bizId))

  uploading.value = true
  progress.value = 0
  try {
    const data = await fileApi.upload(form, (value) => (progress.value = value))
    if (props.multiple) {
      const uploaded = (Array.isArray(data) ? data : data && data.id ? [data] : []).filter((item) => item && item.id)
      if (!uploaded.length) {
        ElMessage.warning('上传结果为空，请重试')
        return
      }
      const next = [...ids.value]
      for (const file of uploaded) {
        remember(file)
        const id = Number(file.id)
        if (!next.includes(id)) next.push(id)
      }
      emit('update:modelValue', next)
      emit('uploaded', uploaded)
      ElMessage.success(`成功上传 ${uploaded.length} 个文件`)
    } else {
      if (!data || !data.id) {
        ElMessage.warning('上传结果为空，请重试')
        return
      }
      remember(data)
      fileName.value = data.name || ''
      emit('update:modelValue', data.id)
      emit('uploaded', data)
      ElMessage.success('上传成功')
    }
  } finally {
    uploading.value = false
  }
}

async function download(item) {
  const response = await fileApi.download(item.id)
  saveBlob(response, item.name || `file-${item.id}`)
}

async function downloadSingle() {
  if (!props.modelValue) return
  const response = await fileApi.download(props.modelValue)
  saveBlob(response, fileName.value || `file-${props.modelValue}`)
}

function remove(id) {
  emit(
    'update:modelValue',
    ids.value.filter((item) => item !== id)
  )
}

function clear() {
  fileName.value = ''
  emit('update:modelValue', props.multiple ? [] : null)
}
</script>

<style scoped>
.file-upload {
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.file-upload.is-multiple {
  display: flex;
  align-items: flex-start;
  width: 100%;
}

.file-upload-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.file-upload-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.file-upload-item {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
</style>

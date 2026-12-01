<template>
  <div class="fc">
    <el-input
      v-if="showTitle"
      v-model="title"
      class="fc-title"
      placeholder="标题"
      maxlength="200"
      show-word-limit
    />
    <el-input
      ref="textEl"
      v-model="content"
      type="textarea"
      :rows="rows"
      :placeholder="placeholder"
      resize="vertical"
      @paste="onPaste"
      @input="onTextInput"
      @keydown.esc="mentionOpen = false"
    />

    <!-- @ 提及候选 -->
    <div v-if="mentionOpen" class="fc-mention-list">
      <div class="fc-mention-row" @mousedown.prevent="pickMentionAll">
        <el-icon><User /></el-icon>所有人
      </div>
      <div
        v-for="u in mentionResults"
        :key="u.id"
        class="fc-mention-row"
        @mousedown.prevent="pickMention(u)"
      >
        <el-icon><User /></el-icon>{{ u.name }}
        <span class="fc-mention-role">{{ roleLabel(u.role) }}</span>
      </div>
      <div v-if="!mentionResults.length" class="fc-mention-empty">无匹配用户</div>
    </div>

    <!-- 已上传附件 -->
    <div v-if="attachments.length" class="fc-atts">
      <div v-for="(a, i) in attachments" :key="a.url" class="fc-att" :title="a.name || ''">
        <img v-if="a.type === 'image'" :src="a.thumb_url || a.url" alt="" />
        <template v-else-if="a.type === 'video'">
          <img v-if="a.thumb_url" :src="a.thumb_url" alt="" />
          <div v-else class="fc-ph"><el-icon><VideoCamera /></el-icon></div>
          <span class="fc-play">▶</span>
        </template>
        <div v-else class="fc-doc">
          <el-icon><Document /></el-icon>
          <span class="fc-doc-name">{{ a.name }}</span>
        </div>
        <el-icon class="fc-x" @click="removeAttachment(i)"><Close /></el-icon>
      </div>
    </div>

    <!-- 项目引用 -->
    <div v-if="refs.length" class="fc-refs">
      <span v-for="r in refs" :key="r.id" class="fc-ref">
        {{ r.name }}
        <el-icon @click="removeRef(r.id)"><Close /></el-icon>
      </span>
    </div>

    <div class="fc-actions">
      <el-upload :show-file-list="false" multiple :accept="imgAccept" :http-request="onUploadRequest">
        <el-button text size="small" :icon="Picture">图片</el-button>
      </el-upload>
      <el-upload :show-file-list="false" multiple :accept="vidAccept" :http-request="onUploadRequest">
        <el-button text size="small" :icon="VideoCamera">视频</el-button>
      </el-upload>
      <el-upload :show-file-list="false" multiple :accept="docAccept" :http-request="onUploadRequest">
        <el-button text size="small" :icon="Paperclip">文件</el-button>
      </el-upload>
      <el-button text size="small" :icon="Link" @click="openLinkDialog">链接</el-button>
      <el-popover v-model:visible="emojiOpen" trigger="click" :width="340" placement="top-start">
        <template #reference>
          <el-button text size="small" :icon="Sunny">表情</el-button>
        </template>
        <div class="fc-emoji-grid">
          <span v-for="e in EMOJIS" :key="e" class="fc-emoji" @click="insertEmoji(e)">{{ e }}</span>
        </div>
      </el-popover>
      <el-button text size="small" :icon="Link" @click="openPicker">引用项目</el-button>
      <span v-if="uploading" class="fc-uploading">
        上传中{{ queueTotal > 1 ? ` ${finished}/${queueTotal}` : '' }} {{ uploadingPct }}%
      </span>
      <span class="fc-hint">可直接粘贴截图 · 支持 Markdown</span>
      <span class="fc-spacer" />
      <el-button type="primary" size="small" :loading="submitting" :disabled="!canSubmit" @click="submit">
        {{ submitText }}
      </el-button>
    </div>

    <!-- 插入链接 -->
    <el-dialog v-model="linkVisible" title="插入链接" width="460px" append-to-body>
      <div class="fc-link-form">
        <el-input v-model="linkText" placeholder="链接文字（可选）" maxlength="100" />
        <el-input v-model="linkUrl" placeholder="https://..." maxlength="500" />
      </div>
      <template #footer>
        <el-button @click="linkVisible = false">取消</el-button>
        <el-button type="primary" @click="insertLink">插入</el-button>
      </template>
    </el-dialog>

    <!-- 项目选择 -->
    <el-dialog v-model="pickerVisible" title="引用项目" width="520px" append-to-body>
      <el-input v-model="query" placeholder="搜索项目名称" clearable :prefix-icon="Search" @input="doSearch" />
      <div v-loading="searching" class="fc-picker">
        <div v-for="p in results" :key="p.id" class="fc-pick-row" @click="pickRef(p)">
          <span class="fc-pick-name">{{ p.name }}</span>
          <span class="fc-pick-sub">{{ p.owner_name || '' }}</span>
        </div>
        <div v-if="!searching && !results.length" class="fc-pick-empty">没有找到项目</div>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onBeforeUnmount } from 'vue'
import { ElMessage } from 'element-plus'
import type { UploadRequestOptions } from 'element-plus'
import { Paperclip, Link, Close, Document, VideoCamera, Search, Picture, User, Sunny } from '@element-plus/icons-vue'
import { forumApi, videoThumb, type MentionCandidate } from '@/api/forum'
import type { ForumAttachment, ForumProjectRef } from '@/types'

const props = withDefaults(defineProps<{
  showTitle?: boolean
  placeholder?: string
  rows?: number
  submitting?: boolean
  submitText?: string
}>(), {
  showTitle: false,
  placeholder: '写点什么…',
  rows: 3,
  submitting: false,
  submitText: '发布',
})

const emit = defineEmits<{
  submit: [payload: {
    title: string; content: string; attachments: ForumAttachment[]
    project_refs: number[]; mentions: number[]; mention_all: boolean
  }]
}>()

const title = ref('')
const content = ref('')
const attachments = ref<ForumAttachment[]>([])
const refs = ref<ForumProjectRef[]>([])
const textEl = ref<{ input?: HTMLTextAreaElement } | null>(null)

const uploading = ref(false)
const uploadingPct = ref(0)
const queueTotal = ref(0)
const finished = ref(0)

const canSubmit = computed(() => {
  if (props.submitting || uploading.value) return false
  if (!content.value.trim()) return false
  if (props.showTitle && !title.value.trim()) return false
  return true
})

/* ---------- 附件上传 ---------- */
const IMG = ['.jpg', '.jpeg', '.png', '.gif', '.webp']
const VID = ['.mp4', '.mov', '.m4v', '.3gp', '.webm']
const DOC = ['.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.md', '.txt', '.csv', '.zip']
const MAX_MB: Record<string, number> = { image: 20, video: 150, doc: 300 }
const imgAccept = IMG.join(',')
const vidAccept = VID.join(',')
const docAccept = DOC.join(',')

function kindOf(name: string): 'image' | 'video' | 'doc' | null {
  const ext = '.' + (name.split('.').pop() || '').toLowerCase()
  if (IMG.includes(ext)) return 'image'
  if (VID.includes(ext)) return 'video'
  if (DOC.includes(ext)) return 'doc'
  return null
}

async function handleFile(file: File) {
  const kind = kindOf(file.name)
  if (!kind) {
    ElMessage.error('不支持该文件类型（图片/视频/文档）')
    return
  }
  if (file.size > MAX_MB[kind] * 1024 * 1024) {
    ElMessage.error(`${kind === 'image' ? '图片' : kind === 'video' ? '视频' : '文件'}不能超过 ${MAX_MB[kind]}MB`)
    return
  }
  queueTotal.value += 1
  uploading.value = true
  try {
    const thumb = kind === 'video' ? await videoThumb(file) : null
    const att = await forumApi.upload(file, thumb, (pct) => { uploadingPct.value = pct })
    attachments.value.push(att)
  } catch (err) {
    ElMessage.error(uploadErr(err))
  } finally {
    finished.value += 1
    if (finished.value >= queueTotal.value) {
      uploading.value = false
      uploadingPct.value = 0
      queueTotal.value = 0
      finished.value = 0
    }
  }
}

function uploadErr(err: unknown): string {
  const e = err as { code?: string; response?: { status?: number; data?: { detail?: string } } }
  const detail = e?.response?.data?.detail
  if (detail) return detail
  if (e?.response?.status === 413) return '文件过大，被服务器拦截'
  if (e?.code === 'ECONNABORTED') return '上传超时，请检查网络'
  return '上传失败，请重试'
}

function onUploadRequest(opt: UploadRequestOptions) {
  return handleFile(opt.file)
}

function onPaste(ev: ClipboardEvent) {
  const files = Array.from(ev.clipboardData?.files || [])
  if (!files.length) return            // 普通文本粘贴放行
  ev.preventDefault()
  for (const f of files) void handleFile(f)
}

function removeAttachment(i: number) {
  attachments.value.splice(i, 1)
}

/* ---------- @ 提及 ---------- */
const mentionOpen = ref(false)
const mentionResults = ref<MentionCandidate[]>([])
const mentionIds = ref<number[]>([])
const mentionAll = ref(false)
let mentionQuery = ''
let mentionAt = -1            // '@' 在文本中的下标
let mentionTimer: ReturnType<typeof setTimeout> | null = null

const roleLabel = (r: string) => ({ admin: '管理员', project_manager: '项目经理', observer: '观察者' }[r] || r)

function textareaEl(): HTMLTextAreaElement | null {
  return (textEl.value as any)?.textarea || null
}

/* 输入时检测光标前的 '@片段'（不含空白），有则弹出候选 */
function onTextInput() {
  const el = textareaEl()
  if (!el) return
  const caret = el.selectionStart ?? content.value.length
  const before = content.value.slice(0, caret)
  const at = before.lastIndexOf('@')
  if (at < 0 || /\s/.test(before.slice(at + 1))) {
    mentionOpen.value = false
    return
  }
  // '@' 前必须是行首或空白，避免把邮箱当成提及
  const prev = at > 0 ? before[at - 1] : ' '
  if (!/\s/.test(prev)) {
    mentionOpen.value = false
    return
  }
  mentionAt = at
  mentionQuery = before.slice(at + 1)
  mentionOpen.value = true
  if (mentionTimer) clearTimeout(mentionTimer)
  mentionTimer = setTimeout(async () => {
    try {
      mentionResults.value = await forumApi.mentionCandidates(mentionQuery)
    } catch {
      mentionResults.value = []
    }
  }, 150)
}

/* 用选中项替换当前 '@片段' */
function replaceMentionInserted(text: string, userId?: number) {
  const el = textareaEl()
  const caret = el?.selectionStart ?? content.value.length
  content.value = content.value.slice(0, mentionAt) + text + content.value.slice(caret)
  if (userId != null && !mentionIds.value.includes(userId)) mentionIds.value.push(userId)
  mentionOpen.value = false
  if (el) {
    const pos = mentionAt + text.length
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(pos, pos) })
  }
}

function pickMention(u: MentionCandidate) {
  replaceMentionInserted(`@${u.name} `, u.id)
}

function pickMentionAll() {
  mentionAll.value = true
  replaceMentionInserted('@所有人 ')
}

/* ---------- 链接 / 表情 ---------- */
const linkVisible = ref(false)
const linkText = ref('')
const linkUrl = ref('')
const emojiOpen = ref(false)

/* 常用表情（QQ 风格）。插入为 Unicode 字符，任何端都能正常显示 */
const EMOJIS = [
  '😀', '😁', '😂', '🤣', '😃', '😄', '😅', '😆', '😉', '😊',
  '🙂', '😋', '😎', '😍', '😘', '😜', '🤪', '🤗', '🤔', '😐',
  '😑', '😶', '😏', '😒', '🙄', '😬', '😌', '😔', '😪', '😴',
  '😷', '🤒', '🤕', '🤢', '😵', '🤯', '🥳', '😕', '😟', '🙁',
  '😮', '😲', '😳', '🥺', '😨', '😰', '😥', '😢', '😭', '😱',
  '😖', '😣', '😞', '😓', '😩', '😫', '😤', '😡', '😠', '🤬',
  '👍', '👎', '👌', '✌️', '🤞', '🤝', '👏', '🙌', '🙏', '💪',
  '👀', '🤷', '🤦', '🙋', '💃', '🎉', '🎊', '❤️', '💔', '💯',
  '🔥', '⭐', '✨', '⚡', '💥', '💦', '👍🏻', '🎁', '✅', '❌',
  '❗', '❓', '💡', '📌', '🔔', '🎵', '📎', '📷', '💻', '☕',
]

/* 在光标处插入文本（替换选中内容），并保持光标在插入内容之后 */
function insertAtCursor(text: string) {
  const el = textareaEl()
  if (!el) {
    content.value += text
    return
  }
  const start = el.selectionStart ?? content.value.length
  const end = el.selectionEnd ?? start
  content.value = content.value.slice(0, start) + text + content.value.slice(end)
  const pos = start + text.length
  requestAnimationFrame(() => { el.focus(); el.setSelectionRange(pos, pos) })
}

function insertEmoji(e: string) {
  insertAtCursor(e)
  emojiOpen.value = false
}

/* 打开链接框：若已选中文字，自动带入链接文字 */
function openLinkDialog() {
  const el = textareaEl()
  const selected = el ? content.value.slice(el.selectionStart ?? 0, el.selectionEnd ?? 0) : ''
  linkText.value = selected.trim()
  linkUrl.value = 'https://'
  linkVisible.value = true
}

function insertLink() {
  const url = linkUrl.value.trim()
  if (!url || url === 'https://') {
    ElMessage.warning('请输入链接地址')
    return
  }
  if (!/^https?:\/\//i.test(url)) {
    ElMessage.warning('链接需以 http:// 或 https:// 开头')
    return
  }
  const label = linkText.value.trim() || url
  insertAtCursor(`[${label}](${url})`)
  linkVisible.value = false
}

/* ---------- 项目引用 ---------- */
const pickerVisible = ref(false)
const query = ref('')
const results = ref<(ForumProjectRef & { status: string })[]>([])
const searching = ref(false)
let searchTimer: ReturnType<typeof setTimeout> | null = null

function openPicker() {
  pickerVisible.value = true
  void doSearch()
}
function doSearch() {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(async () => {
    searching.value = true
    try {
      results.value = await forumApi.searchProjects(query.value)
    } catch {
      results.value = []
    } finally {
      searching.value = false
    }
  }, 200)
}
function pickRef(p: ForumProjectRef) {
  if (!refs.value.some((r) => r.id === p.id)) refs.value.push({ id: p.id, name: p.name })
  pickerVisible.value = false
}
function removeRef(id: number) {
  refs.value = refs.value.filter((r) => r.id !== id)
}

/* ---------- 提交 ---------- */
function submit() {
  if (!canSubmit.value) return
  emit('submit', {
    title: title.value.trim(),
    content: content.value.trim(),
    attachments: [...attachments.value],
    project_refs: refs.value.map((r) => r.id),
    mentions: [...mentionIds.value],
    mention_all: mentionAll.value,
  })
}

function reset() {
  title.value = ''
  content.value = ''
  attachments.value = []
  refs.value = []
  mentionIds.value = []
  mentionAll.value = false
  mentionOpen.value = false
}

onBeforeUnmount(() => {
  if (searchTimer) clearTimeout(searchTimer)
  if (mentionTimer) clearTimeout(mentionTimer)
})

defineExpose({ reset, focus: () => textEl.value?.input?.focus() })
</script>

<style scoped>
.fc { display: flex; flex-direction: column; gap: 8px; }
.fc-title { margin-bottom: 2px; }

.fc-atts { display: flex; flex-wrap: wrap; gap: 8px; }
.fc-att { position: relative; width: 72px; height: 72px; border: 1px solid var(--c-border);
  border-radius: var(--r-sm); overflow: hidden; background: var(--c-surface-2); }
.fc-att img { width: 100%; height: 100%; object-fit: cover; display: block; }
.fc-ph { width: 100%; height: 100%; display: flex; align-items: center; justify-content: center;
  color: var(--c-ink-3); font-size: 22px; }
.fc-play { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
  color: #fff; text-shadow: 0 1px 4px rgba(0,0,0,.6); font-size: 18px; pointer-events: none; }
.fc-doc { width: 100%; height: 100%; padding: 6px; display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 4px; color: var(--c-ink-2); }
.fc-doc-name { font-size: 10px; max-width: 100%; overflow: hidden; text-overflow: ellipsis;
  white-space: nowrap; }
.fc-x { position: absolute; top: 0; right: 0; background: rgba(0,0,0,.55); color: #fff;
  border-radius: 0 0 0 4px; cursor: pointer; font-size: 13px; padding: 1px; }

.fc-refs { display: flex; flex-wrap: wrap; gap: 6px; }
.fc-ref { display: inline-flex; align-items: center; gap: 4px; padding: 2px 8px;
  border-radius: 999px; background: var(--c-accent-soft, #eef3ff); color: var(--c-accent, #1a73e8);
  font-size: 12px; }
.fc-ref .el-icon { cursor: pointer; }

.fc-actions { display: flex; align-items: center; gap: 4px; flex-wrap: wrap; }
.fc-spacer { flex: 1; }
.fc-hint { font-size: 11px; color: var(--c-ink-3); margin-left: 6px; }
.fc-uploading { font-size: 12px; color: var(--c-accent, #1a73e8); }

.fc-picker { max-height: 320px; overflow-y: auto; margin-top: 10px; }
.fc-pick-row { display: flex; align-items: center; justify-content: space-between;
  padding: 8px 10px; border-radius: 6px; cursor: pointer; }
.fc-pick-row:hover { background: var(--c-surface-2); }
.fc-pick-name { font-size: 14px; }
.fc-pick-sub { font-size: 12px; color: var(--c-ink-3); }
.fc-pick-empty { padding: 20px; text-align: center; color: var(--c-ink-3); font-size: 13px; }

/* 表情面板 */
.fc-emoji-grid { display: grid; grid-template-columns: repeat(10, 1fr); gap: 2px; }
.fc-emoji { font-size: 20px; line-height: 30px; text-align: center; cursor: pointer;
  border-radius: 4px; user-select: none; }
.fc-emoji:hover { background: var(--c-surface-2); }

/* 链接表单 */
.fc-link-form { display: flex; flex-direction: column; gap: 10px; }
</style>

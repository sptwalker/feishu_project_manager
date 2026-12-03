<template>
  <div class="iforum">
    <header class="if-head">
      <div class="if-head-left">
        <h2>内部论坛</h2>
        <span class="if-sub">项目经理 / 管理员可发言，观察者可阅读</span>
      </div>
      <div class="if-tools">
        <el-input
          v-model="keyword"
          placeholder="搜索话题"
          clearable
          :prefix-icon="Search"
          class="if-search"
          @input="onSearchInput"
        />
        <el-button v-if="canWrite && !topicId" type="primary" :icon="EditPen" @click="openComposer">
          发新帖
        </el-button>
      </div>
    </header>

    <!-- 未读提及统计 -->
    <div v-if="unreadCount > 0" class="if-unread-bar" @click="jumpFirstUnread">
      你有 <b>{{ unreadCount }}</b> 条未读提及
      <span class="if-unread-topic" v-if="unreadTopics.length === 1">· {{ unreadTopics[0].title }}</span>
      <span class="if-unread-topic" v-else>· 分布在 {{ unreadTopics.length }} 个话题</span>
    </div>

    <div v-if="forbidden" class="if-empty">没有访问内部论坛的权限。</div>

    <!-- ========== 主题列表 ========== -->
    <div v-else-if="!topicId" v-loading="loading" class="if-list">
      <div class="if-row if-row-head">
        <div class="if-col-title">主题</div>
        <div class="if-col-author">作者</div>
        <div class="if-col-count">回复</div>
        <div class="if-col-time">最后回复</div>
      </div>
      <div v-for="t in topics" :key="t.id" class="if-row if-row-item" @click="openTopic(t.id)">
        <div class="if-col-title">
          <div class="if-item-title">
            <span v-if="t.unread_mentions" class="if-dot" :title="`${t.unread_mentions} 条未读提及`" />
            <span v-if="t.status === 'closed'" class="if-badge">已关闭</span>
            <span v-if="t.pinned" class="if-badge pin">置顶</span>
            {{ t.title }}
          </div>
          <div v-if="t.excerpt" class="if-excerpt">{{ t.excerpt }}</div>
        </div>
        <div class="if-col-author">{{ t.author_name }}</div>
        <div class="if-col-count">{{ t.reply_count }}</div>
        <div class="if-col-time">{{ fmt(t.last_activity_at) }}</div>
      </div>
      <div v-if="!topics.length && !loading" class="if-empty">还没有话题，发第一帖吧。</div>
      <el-pagination
        v-if="total > size"
        class="if-page"
        layout="prev, pager, next"
        :total="total"
        :page-size="size"
        :current-page="page"
        @current-change="(p: number) => { page = p; loadTopics() }"
      />
    </div>

    <!-- ========== 主题详情 ========== -->
    <div v-else v-loading="detailLoading" class="if-detail">
      <el-button text :icon="ArrowLeft" class="if-back" @click="closeTopic">返回列表</el-button>

      <div class="if-topic-head">
        <h3>
          <span v-if="topic?.status === 'closed'" class="if-badge">已关闭</span>
          {{ topic?.title }}
        </h3>
        <div v-if="canEditTopic" class="if-topic-actions">
          <el-button size="small" @click="toggleClosed">{{ topic?.status === 'closed' ? '重新开放' : '关闭话题' }}</el-button>
          <el-popconfirm title="删除后不可恢复，确定删除这个话题？" width="240" @confirm="deleteTopic">
            <template #reference>
              <el-button size="small" type="danger" plain>删除</el-button>
            </template>
          </el-popconfirm>
        </div>
      </div>
      <div class="if-topic-meta">
        {{ topic?.author_name }} · 发表于 {{ fmt(topic?.created_at) }} · {{ topic?.view_count }} 次浏览
      </div>

      <div
        v-for="node in postTree"
        :key="node.post.id"
        class="if-post"
        :class="{ 'is-child': node.depth > 0 }"
        :style="{ '--depth': node.depth }"
      >
        <div class="if-post-side">
          <img
            v-if="node.post.author_avatar"
            :src="node.post.author_avatar"
            class="if-avatar if-avatar-img"
            alt=""
          />
          <div v-else class="if-avatar">{{ (node.post.author_name || '?').slice(0, 1) }}</div>
          <div class="if-post-author">{{ node.post.author_name }}</div>
          <div class="if-role">{{ roleLabel(node.post.author_role) }}</div>
        </div>
        <div class="if-post-main">
          <div class="if-post-bar">
            <span class="if-floor">{{ node.post.floor_no }} 楼</span>
            <span v-if="node.post.author_id === topic?.author_id" class="if-lz">楼主</span>
            <span v-if="node.post.mention_unread" class="if-dot" title="未读提及" />
            <span class="if-post-time">{{ fmt(node.post.created_at) }}</span>
            <span class="if-spacer" />
            <span
              v-if="canWrite && topic?.status !== 'closed'"
              class="if-reply-btn"
              @click="startReply(node.post)"
            >回复</span>
            <el-popconfirm v-if="node.post.can_delete && node.post.floor_no > 1" title="删除这条回复？" @confirm="deletePost(node.post)">
              <template #reference><span class="if-del">删除</span></template>
            </el-popconfirm>
          </div>

          <!-- 树形层级：被回复对象摘要 -->
          <div v-if="node.parent" class="if-quote">
            <span class="if-quote-author">{{ node.parent.author_name }}</span>
            <span class="if-quote-text">{{ excerptOf(node.parent.content) }}</span>
          </div>

          <div class="if-post-content md" v-html="renderMd(node.post.content)"></div>

          <div v-if="node.post.attachments.length" class="if-atts">
            <template v-for="a in node.post.attachments" :key="a.url">
              <img
                v-if="a.type === 'image'"
                :src="a.thumb_url || a.url"
                class="if-img"
                alt=""
                loading="lazy"
                @click="zoom = a.url"
              />
              <video
                v-else-if="a.type === 'video'"
                :src="a.url"
                :poster="a.thumb_url || undefined"
                class="if-vid"
                controls
                preload="metadata"
              />
              <span v-else class="if-doc" @click="downloadDoc(a)">
                <el-icon><Document /></el-icon>{{ a.name }}
              </span>
            </template>
          </div>

          <div v-if="node.post.project_refs.length" class="if-refs">
            <a
              v-for="r in node.post.project_refs"
              :key="r.id"
              class="if-ref-card"
              :href="`/overview?project=${r.id}`"
              target="_blank"
              rel="noopener noreferrer"
              title="在新窗口打开项目详情"
            >
              <div class="if-ref-name">{{ r.name }}</div>
              <div class="if-ref-meta">
                <span v-if="r.status" :style="{ color: statusColor(r.status as ProjectStatus) }">
                  {{ statusLabel(r.status as ProjectStatus) }}
                </span>
                <span>{{ r.owner_name || '—' }}</span>
                <span v-if="!r.is_group && r.completion != null">{{ r.completion }}%</span>
              </div>
            </a>
          </div>
        </div>
      </div>

      <div v-if="canWrite" class="if-reply" ref="replyBox">
        <div class="if-reply-title">
          <template v-if="replyTo">
            回复 <b>{{ replyTo.author_name }}</b>（{{ replyTo.floor_no }} 楼）
            <span class="if-reply-cancel" @click="cancelReply">取消</span>
          </template>
          <template v-else>回复话题</template>
        </div>
        <ForumComposer
          v-if="topic?.status !== 'closed'"
          ref="replyRef"
          :placeholder="replyTo ? `回复 ${replyTo.author_name}…` : '写下你的回复…'"
          submit-text="回复"
          :submitting="replying"
          @submit="onReply"
        />
        <div v-else class="if-closed">话题已关闭，不能再回复。</div>
      </div>
    </div>

    <!-- 新帖 -->
    <el-dialog v-model="composerVisible" title="发布新话题" width="780px" append-to-body>
      <ForumComposer
        ref="composerRef"
        show-title
        :rows="12"
        placeholder="正文（支持 Markdown）"
        submit-text="发布"
        :submitting="posting"
        @submit="onCreate"
      />
    </el-dialog>

    <div v-if="zoom" class="if-zoom" @click="zoom = ''">
      <img :src="zoom" alt="" />
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Search, EditPen, Document, ArrowLeft } from '@element-plus/icons-vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import { forumApi } from '@/api/forum'
import { useAuthStore } from '@/stores/auth'
import { projectStatusLabel, projectStatusColor } from '@/utils/labels'
import type { ForumAttachment, ForumPost, ForumTopicSummary, ProjectStatus } from '@/types'
import ForumComposer from '@/components/ForumComposer.vue'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()

const forbidden = ref(false)
const canWrite = ref(false)
const canModerate = ref(false)

const keyword = ref('')
const topics = ref<ForumTopicSummary[]>([])
const total = ref(0)
const page = ref(1)
const size = ref(20)
const loading = ref(false)

const topicId = ref<number | null>(null)
const topic = ref<ForumTopicSummary | null>(null)
const posts = ref<ForumPost[]>([])
const detailLoading = ref(false)

/* 树形回复：把扁平的楼层按下标一次建树，再深度优先拍平成带层级的渲染序列。
   depth 用于缩进，parent 用于显示「回复 @谁」摘要。 */
interface PostNode { post: ForumPost; depth: number; parent: ForumPost | null }
const postTree = computed<PostNode[]>(() => {
  const byId = new Map<number, ForumPost>()
  const children = new Map<number | null, ForumPost[]>()
  for (const p of posts.value) byId.set(p.id, p)
  for (const p of posts.value) {
    // 父楼层已被删除时挂到根，避免整棵子树消失
    const pid = p.quote_post_id && byId.has(p.quote_post_id) ? p.quote_post_id : null
    if (!children.has(pid)) children.set(pid, [])
    children.get(pid)!.push(p)
  }
  const out: PostNode[] = []
  const walk = (parentId: number | null, depth: number, parent: ForumPost | null) => {
    for (const p of children.get(parentId) ?? []) {
      out.push({ post: p, depth, parent })
      walk(p.id, depth + 1, p)
    }
  }
  walk(null, 0, null)
  return out
})

/* 回复目标（树形分支） */
const replyTo = ref<ForumPost | null>(null)
const replyBox = ref<HTMLElement | null>(null)

function startReply(p: ForumPost) {
  replyTo.value = p
  nextTick(() => {
    replyBox.value?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    replyRef.value?.focus()
  })
}
function cancelReply() {
  replyTo.value = null
}

/* 引用摘要：去掉 Markdown 记号，压成单行 */
function excerptOf(src: string): string {
  const plain = (src || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '[图片]')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')
    .replace(/[#>*_`~]/g, '')
    .replace(/\s+/g, ' ')
    .trim()
  return plain.length > 60 ? plain.slice(0, 60) + '…' : plain
}

const composerVisible = ref(false)
const composerRef = ref<InstanceType<typeof ForumComposer> | null>(null)
const replyRef = ref<InstanceType<typeof ForumComposer> | null>(null)
const posting = ref(false)
const replying = ref(false)
const zoom = ref('')

const statusLabel = (s: ProjectStatus) => projectStatusLabel[s] || s
const statusColor = (s: ProjectStatus) => projectStatusColor[s] || 'inherit'
const roleLabel = (r: string) => ({ admin: '管理员', project_manager: '项目经理', observer: '观察者' }[r] || r)

/* 作者本人或管理员可关闭/删除话题（与后端一致） */
const canEditTopic = computed(() =>
  !!topic.value && (topic.value.author_id === auth.currentUser?.id || canModerate.value))

function fmt(s?: string | null): string {
  if (!s) return '—'
  return s.replace('T', ' ').slice(5, 16)
}

function renderMd(src: string): string {
  const html = DOMPurify.sanitize(marked.parse(src || '') as string)
  // 高亮 @提及：只处理标签之外的文本，避免破坏属性
  return html.replace(/(<[^>]*>)|@([\p{L}\p{N}_\-]+)/gu,
    (_whole, tag, name) => (tag ? tag : `<span class="if-mention">@${name}</span>`))
}

/* ---------- 未读提及 ---------- */
const unreadCount = ref(0)
const unreadTopics = ref<{ id: number; title: string; count: number }[]>([])
let unreadTimer: ReturnType<typeof setInterval> | null = null

async function loadUnread() {
  try {
    const d = await forumApi.unreadMentions()
    unreadCount.value = d.count
    unreadTopics.value = d.topics
  } catch {
    // 静默：红点属增强功能，失败不打断浏览
  }
}

function jumpFirstUnread() {
  const t = unreadTopics.value[0]
  if (t) openTopic(t.id)
}

/* ---------- 列表 ---------- */
async function loadTopics() {
  loading.value = true
  try {
    const data = await forumApi.topics({ page: page.value, size: size.value, keyword: keyword.value })
    topics.value = data.items
    total.value = data.total
    forbidden.value = false
  } catch (err) {
    if ((err as { response?: { status?: number } })?.response?.status === 403) {
      forbidden.value = true
    } else {
      ElMessage.error('加载话题失败')
    }
  } finally {
    loading.value = false
  }
}

let searchTimer: ReturnType<typeof setTimeout> | null = null
function onSearchInput() {
  if (searchTimer) clearTimeout(searchTimer)
  searchTimer = setTimeout(() => { page.value = 1; void loadTopics() }, 300)
}

/* ---------- 详情 ---------- */
async function loadDetail(id: number) {
  detailLoading.value = true
  try {
    const data = await forumApi.topic(id)
    topic.value = data.topic
    posts.value = data.posts
    canWrite.value = data.can_write
    canModerate.value = data.can_moderate
    // 打开话题会把本页提及标为已读，同步刷新顶部统计
    void loadUnread()
  } catch {
    ElMessage.error('加载话题失败')
    closeTopic()
  } finally {
    detailLoading.value = false
  }
}

function openTopic(id: number) {
  topicId.value = id
  router.replace({ query: { ...route.query, topic: String(id) } })
  void loadDetail(id)
}

function closeTopic() {
  topicId.value = null
  topic.value = null
  posts.value = []
  const q = { ...route.query }
  delete q.topic
  router.replace({ query: q })
}

/* ---------- 发帖 / 回复 ---------- */
function openComposer() {
  composerVisible.value = true
}

async function onCreate(payload: { title: string; content: string; attachments: ForumAttachment[]; project_refs: number[]; mentions: number[]; mention_all: boolean }) {
  posting.value = true
  try {
    const { id } = await forumApi.createTopic(payload)
    composerVisible.value = false
    composerRef.value?.reset()
    ElMessage.success('已发布')
    await loadTopics()
    openTopic(id)
  } catch (err) {
    ElMessage.error(errDetail(err) || '发布失败')
  } finally {
    posting.value = false
  }
}

async function onReply(payload: { content: string; attachments: ForumAttachment[]; project_refs: number[]; mentions: number[]; mention_all: boolean }) {
  if (!topicId.value) return
  replying.value = true
  try {
    const parent = replyTo.value
    await forumApi.reply(topicId.value, {
      ...payload,
      quote_post_id: parent ? parent.id : null,
    })
    replyRef.value?.reset()
    replyTo.value = null
    await loadDetail(topicId.value)
    await loadTopics()          // 回复数/最后回复时间是列表字段，必须同步刷新
    ElMessage.success('已回复')
  } catch (err) {
    ElMessage.error(errDetail(err) || '回复失败')
  } finally {
    replying.value = false
  }
}

/* ---------- 关闭 / 删除 ---------- */
async function toggleClosed() {
  if (!topic.value) return
  const next = topic.value.status === 'closed' ? 'open' : 'closed'
  try {
    await forumApi.patchTopic(topic.value.id, { status: next })
    await loadDetail(topic.value.id)
    await loadTopics()
    ElMessage.success(next === 'closed' ? '话题已关闭' : '话题已重新开放')
  } catch (err) {
    ElMessage.error(errDetail(err) || '操作失败')
  }
}

async function deleteTopic() {
  if (!topic.value) return
  try {
    await forumApi.removeTopic(topic.value.id)
    ElMessage.success('话题已删除')
    await loadTopics()
    closeTopic()
  } catch (err) {
    ElMessage.error(errDetail(err) || '删除失败')
  }
}

async function deletePost(p: ForumPost) {
  try {
    await forumApi.removePost(p.id)
    if (topicId.value) await loadDetail(topicId.value)
    await loadTopics()          // 同步列表上的回复数
    ElMessage.success('回复已删除')
  } catch (err) {
    ElMessage.error(errDetail(err) || '删除失败')
  }
}

/* ---------- 附件 / 项目 ---------- */
async function downloadDoc(a: ForumAttachment) {
  try {
    await forumApi.download(a.url, a.name || 'download')
  } catch {
    ElMessage.error('下载失败')
  }
}

function errDetail(err: unknown): string {
  return (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || ''
}

onMounted(async () => {
  try {
    const cap = await forumApi.capabilities()
    canWrite.value = cap.can_write
    canModerate.value = cap.can_moderate
  } catch (err) {
    if ((err as { response?: { status?: number } })?.response?.status === 403) {
      forbidden.value = true
      return
    }
  }
  const qid = Number(route.query.topic)
  if (qid) {
    topicId.value = qid
    void loadDetail(qid)
  } else {
    void loadTopics()
  }
  void loadUnread()
  // 停留在论坛页时也能及时看到新提及（30s；切回页面时立即刷新）
  unreadTimer = setInterval(loadUnread, 30000)
  document.addEventListener('visibilitychange', onVisible)
})

function onVisible() {
  if (document.visibilityState === 'visible') void loadUnread()
}

onBeforeUnmount(() => {
  if (searchTimer) clearTimeout(searchTimer)
  if (unreadTimer) clearInterval(unreadTimer)
  document.removeEventListener('visibilitychange', onVisible)
})
</script>

<style scoped>
.iforum { max-width: 1080px; margin: 0 auto; padding: 4px 0 24px; }

.if-head { display: flex; align-items: flex-end; justify-content: space-between; gap: 16px;
  padding-bottom: 12px; border-bottom: 1px solid var(--c-border); }
.if-head-left h2 { margin: 0; font-size: 20px; }
.if-sub { font-size: 12px; color: var(--c-ink-3); }
.if-tools { display: flex; align-items: center; gap: 8px; }
.if-search { width: 220px; }

.if-list { margin-top: 8px; }
.if-row { display: grid; grid-template-columns: 1fr 130px 60px 120px; gap: 10px;
  align-items: center; padding: 10px 8px; border-bottom: 1px solid var(--c-border); }
.if-row-head { font-size: 12px; color: var(--c-ink-3); font-weight: 600; background: var(--c-surface-2); }
.if-row-item { cursor: pointer; transition: background .15s; }
.if-row-item:hover { background: var(--c-surface-2); }
/* grid 子项默认 min-width:auto，会随长文本撑破列宽；置 0 才能让 ellipsis 生效 */
.if-col-title { min-width: 0; }
.if-item-title { font-size: 15px; font-weight: 600; display: flex; align-items: center; gap: 6px;
  min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.if-excerpt { font-size: 12px; color: var(--c-ink-3); margin-top: 3px;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 100%; }
.if-col-author, .if-col-count, .if-col-time { font-size: 13px; color: var(--c-ink-2); }
.if-badge { font-size: 11px; padding: 1px 6px; border-radius: 4px;
  background: var(--c-surface-2); color: var(--c-ink-3); font-weight: 500; }
.if-badge.pin { color: #c0392b; background: #fdecea; }
/* 未读提及红点 */
.if-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%;
  background: #e5484d; flex-shrink: 0; }
.if-unread-bar { margin-top: 10px; padding: 8px 12px; border-radius: 6px; cursor: pointer;
  background: #fdecea; color: #b42318; font-size: 13px; }
.if-unread-bar b { font-size: 15px; }
.if-unread-topic { color: #b42318; opacity: .8; }
.if-mention { color: #1a73e8; font-weight: 600; background: #eef3ff;
  padding: 0 3px; border-radius: 3px; }
.if-empty { padding: 40px; text-align: center; color: var(--c-ink-3); font-size: 14px; }
.if-page { margin-top: 14px; justify-content: center; }

/* 详情 */
.if-back { margin-bottom: 4px; padding-left: 0; }
.if-topic-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.if-topic-head h3 { margin: 0; font-size: 19px; display: flex; align-items: center; gap: 8px; }
.if-topic-actions { display: flex; gap: 8px; flex-shrink: 0; }
.if-topic-meta { font-size: 12px; color: var(--c-ink-3); margin: 6px 0 14px; }

.if-post { display: flex; gap: 14px; padding: 14px 0; border-top: 1px solid var(--c-border); }
/* 树形层级：按 depth 缩进，并用左侧竖线标出分支 */
.if-post.is-child {
  margin-left: calc(var(--depth) * 26px);
  padding-left: 14px;
  border-left: 2px solid var(--c-border);
  border-top: 1px dashed var(--c-border);
}
.if-post.is-child .if-avatar { width: 34px; height: 34px; font-size: 14px; }
.if-post.is-child .if-post-side { width: 76px; }
/* 被回复对象摘要 */
.if-quote {
  margin: 0 0 8px; padding: 6px 10px; border-left: 3px solid var(--c-border);
  background: var(--c-surface-2); border-radius: 4px;
  font-size: 12px; color: var(--c-ink-3); overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap;
}
.if-quote-author { color: var(--c-accent, #1a73e8); font-weight: 600; margin-right: 6px; }
.if-reply-btn { font-size: 12px; color: var(--c-ink-3); cursor: pointer; }
.if-reply-btn:hover { color: var(--c-accent, #1a73e8); }
.if-reply-cancel { font-size: 12px; font-weight: 400; color: var(--c-ink-3);
  cursor: pointer; margin-left: 8px; }
.if-reply-cancel:hover { color: #c0392b; }
.if-post-side { width: 92px; flex-shrink: 0; text-align: center; }
.if-avatar { width: 46px; height: 46px; border-radius: 50%; margin: 0 auto 6px;
  display: flex; align-items: center; justify-content: center; font-size: 18px; font-weight: 700;
  background: var(--c-accent-soft, #eef3ff); color: var(--c-accent, #1a73e8); }
.if-avatar-img { object-fit: cover; display: block; background: var(--c-surface-2); }
.if-post-author { font-size: 13px; font-weight: 600; }
.if-role { font-size: 11px; color: var(--c-ink-3); margin-top: 2px; }
.if-post-main { flex: 1; min-width: 0; }
.if-post-bar { display: flex; align-items: center; gap: 8px; margin-bottom: 8px; }
.if-floor { font-weight: 700; font-size: 13px; color: var(--c-accent, #1a73e8); }
.if-lz { font-size: 11px; color: #c0392b; }
.if-post-time { font-size: 12px; color: var(--c-ink-3); }
.if-spacer { flex: 1; }
.if-del { font-size: 12px; color: var(--c-ink-3); cursor: pointer; }
.if-del:hover { color: #c0392b; }
.if-post-content { font-size: 14px; line-height: 1.65; color: var(--c-ink); word-break: break-word; }
.if-post-content :deep(p) { margin: 0 0 8px; }
.if-post-content :deep(code) { background: var(--c-surface-2); padding: 1px 4px; border-radius: 3px; }
.if-post-content :deep(pre) { background: var(--c-surface-2); padding: 10px; border-radius: 6px; overflow-x: auto; }

.if-atts { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.if-img { max-width: 180px; max-height: 180px; border-radius: 6px; border: 1px solid var(--c-border);
  cursor: zoom-in; object-fit: contain; background: var(--c-surface-2); }
.if-vid { max-width: 360px; max-height: 240px; border-radius: 6px; background: #000; }
.if-doc { display: inline-flex; align-items: center; gap: 4px; padding: 6px 10px;
  border: 1px solid var(--c-border); border-radius: 6px; font-size: 13px; cursor: pointer; }
.if-doc:hover { border-color: var(--c-accent, #1a73e8); color: var(--c-accent, #1a73e8); }

.if-refs { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.if-ref-card { display: block; text-decoration: none; color: inherit;
  min-width: 180px; padding: 8px 10px; border: 1px solid var(--c-border);
  border-left: 3px solid var(--c-accent, #1a73e8); border-radius: 6px; cursor: pointer;
  background: var(--c-surface); transition: box-shadow .15s; }
.if-ref-card:hover { box-shadow: 0 2px 8px rgba(0,0,0,.08); }
.if-ref-name { font-size: 13px; font-weight: 600; margin-bottom: 4px; }
.if-ref-meta { display: flex; gap: 10px; font-size: 11px; color: var(--c-ink-3); }

.if-reply { margin-top: 18px; padding-top: 14px; border-top: 1px solid var(--c-border); }
.if-reply-title { font-size: 13px; font-weight: 600; margin-bottom: 8px; }
.if-closed { padding: 12px; text-align: center; color: var(--c-ink-3); font-size: 13px;
  background: var(--c-surface-2); border-radius: 6px; }

.if-zoom { position: fixed; inset: 0; z-index: 4000; background: rgba(0,0,0,.82);
  display: flex; align-items: center; justify-content: center; cursor: zoom-out; }
.if-zoom img { max-width: 92vw; max-height: 92vh; }
</style>

import api from './client'
import type {
  ForumAttachment, ForumTopicDetail, ForumTopicSummary, ForumProjectRef,
} from '@/types'

const UPLOAD_TIMEOUT = 600000

export interface ForumTopicPayload {
  title: string
  content: string
  attachments: ForumAttachment[]
  project_refs: number[]
  mentions: number[]
  mention_all: boolean
}

export interface ForumPostPayload {
  content: string
  attachments: ForumAttachment[]
  project_refs: number[]
  mentions: number[]
  mention_all: boolean
  quote_post_id?: number | null
}

export interface MentionCandidate {
  id: number
  name: string
  name_en?: string | null
  role: string
}

/* 内部论坛：项目经理/管理员可写，观察者只读，成员接口 403 */
export const forumApi = {
  capabilities() {
    return api.get<{ role: string; can_read: boolean; can_write: boolean; can_moderate: boolean }>(
      '/forum/capabilities').then((r) => r.data)
  },

  topics(params: { page?: number; size?: number; keyword?: string } = {}) {
    return api.get<{ items: ForumTopicSummary[]; total: number; page: number; size: number }>(
      '/forum/topics', { params }).then((r) => r.data)
  },

  topic(id: number, params: { page?: number; size?: number } = {}) {
    return api.get<ForumTopicDetail>(`/forum/topics/${id}`, { params }).then((r) => r.data)
  },

  createTopic(payload: ForumTopicPayload) {
    return api.post<{ id: number }>('/forum/topics', payload).then((r) => r.data)
  },

  reply(topicId: number, payload: ForumPostPayload) {
    return api.post<{ id: number; floor_no: number }>(`/forum/topics/${topicId}/posts`, payload)
      .then((r) => r.data)
  },

  patchTopic(id: number, payload: { title?: string; status?: 'open' | 'closed' }) {
    return api.patch<ForumTopicSummary>(`/forum/topics/${id}`, payload).then((r) => r.data)
  },

  removeTopic(id: number) {
    return api.delete(`/forum/topics/${id}`)
  },

  removePost(id: number) {
    return api.delete(`/forum/posts/${id}`)
  },

  /* 上传图片/视频/文档；视频可带浏览器抽帧的缩略图 */
  upload(file: File, thumb: Blob | null, onProgress?: (pct: number) => void) {
    const form = new FormData()
    form.append('file', file)
    if (thumb) form.append('thumb', thumb, 'thumb.jpg')
    return api.post<ForumAttachment>('/forum/upload', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: UPLOAD_TIMEOUT,
      onUploadProgress: (e) => {
        if (onProgress && e.total) onProgress(Math.round((e.loaded / e.total) * 100))
      },
    }).then((r) => r.data)
  },

  /* 项目搜索（引用卡片）：只取名称/状态等展示字段 */
  searchProjects(q: string) {
    return api.get<(ForumProjectRef & { status: string })[]>('/forum/projects', { params: { q } })
      .then((r) => r.data)
  },

  /* @ 候选人 */
  mentionCandidates(q = '') {
    return api.get<MentionCandidate[]>('/forum/mentions/candidates', { params: { q } })
      .then((r) => r.data)
  },

  /* 当前用户未读提及：入口红点 + 论坛顶部统计 */
  unreadMentions() {
    return api.get<{ count: number; topics: { id: number; title: string; count: number }[] }>(
      '/forum/mentions/unread').then((r) => r.data)
  },

  /* 文档下载：走鉴权接口取 blob（<a href> 带不了 JWT） */
  async download(url: string, name: string) {
    const path = url.replace(/^\/api\/v1/, '')
    const resp = await api.get(path, { responseType: 'blob', timeout: UPLOAD_TIMEOUT })
    const obj = URL.createObjectURL(resp.data as Blob)
    const a = document.createElement('a')
    a.href = obj
    a.download = name || 'download'
    document.body.appendChild(a)
    a.click()
    a.remove()
    setTimeout(() => URL.revokeObjectURL(obj), 1000)
  },
}

/* 浏览器端抽取视频首帧：后端没有 ffmpeg，避免引入重依赖。
   失败返回 null（前端显示占位，不影响视频上传）。 */
export function videoThumb(file: File): Promise<Blob | null> {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file)
    const video = document.createElement('video')
    let settled = false
    const finish = (b: Blob | null) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      URL.revokeObjectURL(url)
      resolve(b)
    }
    const timer = setTimeout(() => finish(null), 8000)

    video.preload = 'metadata'
    video.muted = true
    video.src = url
    video.onloadedmetadata = () => {
      try { video.currentTime = Math.min(0.5, (video.duration || 1) / 2) } catch { finish(null) }
    }
    video.onseeked = () => {
      const w = video.videoWidth
      const h = video.videoHeight
      if (!w || !h) return finish(null)
      const scale = Math.min(1, 480 / Math.max(w, h))
      const canvas = document.createElement('canvas')
      canvas.width = Math.round(w * scale)
      canvas.height = Math.round(h * scale)
      const ctx = canvas.getContext('2d')
      if (!ctx) return finish(null)
      ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
      canvas.toBlob((b) => finish(b), 'image/jpeg', 0.82)
    }
    video.onerror = () => finish(null)
  })
}

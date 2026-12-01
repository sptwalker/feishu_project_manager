// 与后端 schema 对应的类型定义

export type ProjectStatus = 'planned' | 'in_progress' | 'paused' | 'completed' | 'cancelled'
export type ProjectUrgency = 'low' | 'medium' | 'high' | 'urgent'
export type TaskStatus = 'pending' | 'in_progress' | 'completed' | 'blocked'
export type TaskPriority = 'low' | 'medium' | 'high'
export type RiskStatus = 'open' | 'monitoring' | 'resolved'

export interface User {
  id: number
  feishu_user_id: string
  name: string
  name_en?: string | null
  position?: string | null
  avatar_url?: string | null
  department?: string | null
  role: string
  status?: string
  discuss_perms?: string[]
  last_login_at?: string | null
  created_at?: string
  updated_at?: string
}

export interface SalesCode {
  id: number
  code: string
  prefix: string            // 前缀
  created_at: string        // 生成时间
  generated_by: string      // 生成人
  issued_to: string         // 发放对象
  redeemed: boolean         // 是否核销
  redeemed_at?: string | null   // 核销时间
  redeemed_by?: string | null   // 核销人
}

export interface SalesCodePrefix {
  id: number
  prefix: string
  remark: string
  max_count?: number | null   // 数量上限（空=无限制）
  disabled: boolean
  created_by: string
  created_at: string
  used: number                // 已生成数量
  remaining?: number | null   // 剩余可生成（无限制则为空）
}

export interface Department {
  id: number
  name: string
  short_name?: string | null
  leader?: string | null
  responsibility?: string | null
  color?: string | null
  created_at?: string
  updated_at?: string
}

export interface DocumentAttachment {
  url: string
  title?: string | null
  added_at: string
}

export interface ImageItem {
  url: string          // /api/v1/uploads/<filename>
  name?: string | null
  size?: number | null
}

/* 缩略图地址：与后端 backend/utils/images.py 的命名约定一致（<name>_thumb.jpg）。
   时间线只显示 160-220px，用缩略图（约 30-80KB）替代动辄数 MB 的原图。
   尚未回填的历史图片没有缩略图，调用方用 onerror 回落原图即可（不会 404 挂图）。 */
export function thumbUrl(url: string): string {
  const base = url.split('?')[0]
  return base.replace(/(\.[^./]+)$/, '_thumb.jpg')
}

export interface VideoItem {
  url: string          // /api/v1/uploads/<filename>
  name?: string | null
  size?: number | null
}

/* ---------- 内部论坛 ---------- */
export interface ForumAttachment {
  type: 'image' | 'video' | 'doc'
  name?: string | null
  size?: number | null
  url: string
  thumb_url?: string | null
}

export interface ForumProjectRef {
  id: number
  name: string
  status?: string | null
  urgency?: string | null
  completion?: number | null
  owner_name?: string | null
  is_group?: boolean
}

export interface ForumTopicSummary {
  id: number
  board_id: number
  title: string
  author_id: number
  author_name: string
  author_role: string
  status: 'open' | 'closed' | 'deleted'
  pinned: boolean
  reply_count: number
  view_count: number
  last_activity_at: string | null
  created_at: string | null
  excerpt?: string
  unread_mentions?: number
}

export interface ForumPost {
  id: number
  topic_id: number
  floor_no: number
  author_id: number
  author_name: string
  author_role: string
  author_avatar?: string | null
  content: string
  attachments: ForumAttachment[]
  project_refs: ForumProjectRef[]
  quote_post_id?: number | null
  created_at: string | null
  updated_at: string | null
  can_delete: boolean
  mention_unread?: boolean
}

export interface ForumTopicDetail {
  topic: ForumTopicSummary
  posts: ForumPost[]
  total: number
  page: number
  size: number
  can_write: boolean
  can_moderate: boolean
}

export interface AnnotationReply {
  id: string
  author_name: string
  content: string
  created_at: string
}

export interface Annotation {
  id: string
  author_name: string
  content: string
  created_at: string
  replies?: AnnotationReply[] | null
}

export interface ProgressEntry {
  time: string
  content: string
  status: string
  meeting_session?: number | null
  id?: string | null
  reply_to?: string | null
  annotations?: Annotation[] | null
  attachments?: DocumentAttachment[] | null
  images?: ImageItem[] | null
  videos?: VideoItem[] | null
  // 仅前端编辑态使用的临时标记：标识本次编辑会话中新增（点"添加一条"）的行，用于显示"周会记录："标签。不持久化到后端。
  _isNew?: boolean
}

export interface MeetingState {
  active: boolean
  base_monday: string
  base_count: number
  this_week_monday: string
  this_week_count: number
  this_week_recorded: boolean
  last_meeting: { date: string; count: number } | null
  calibration_count: number
  calibration_monday: string
  // 事件驱动周期（上次会议日期 + new_cycle_days 天进入新周期）
  can_open_new_cycle?: boolean
  next_count?: number
  days_since_last?: number | null
  new_cycle_days?: number
}

export interface MeetingItem {
  dept?: string | null
  dept_short?: string | null
  dept_color?: string | null
  project: string
  owner?: string | null
  status: string
  content: string
  time: string
  urgency: string
}

export interface MeetingRecordDetail {
  session: number
  meeting_date?: string | null
  recorder?: string | null
  status: string
  doc_url?: string | null
  items: MeetingItem[]
}

export interface MeetingSessions {
  sessions: number[]
  current: number
}

export interface MeetingSendResult {
  ok: boolean
  doc_url?: string | null
  message: string
}

export interface Project {
  id: number
  name: string
  record_date: string
  content?: string | null
  status: ProjectStatus
  urgency: ProjectUrgency
  department?: string | null
  owner_name?: string | null
  related_name?: string | null
  completion: number
  is_long_term?: boolean
  estimated_end_date?: string | null
  actual_end_date?: string | null
  progress_log?: ProgressEntry[] | null
  is_group?: boolean          // 项目组容器
  parent_id?: number | null   // 所属项目组ID（顶层为空）
  ceo_focus?: boolean         // CEO重点关注（置顶），全局最多3个，仅管理员可设
  version: number   // 乐观锁版本号：更新请求带回，后端不一致返回 409
  created_at: string
  updated_at: string
}

export interface Task {
  id: number
  project_id: number
  parent_task_id?: number | null
  name: string
  description?: string | null
  owner_name?: string | null
  status: TaskStatus
  priority: TaskPriority
  completion: number
  due_date?: string | null
  start_date?: string | null
  end_date?: string | null
  created_at: string
  updated_at: string
}

export interface Risk {
  id: number
  project_id: number
  title: string
  description?: string | null
  status: RiskStatus
  owner_name?: string | null
  created_at: string
  updated_at: string
}

export interface DashboardStats {
  projects: {
    total: number
    by_status: Record<string, number>
    avg_completion: number
    overdue: number
  }
  tasks: {
    total: number
    by_status: Record<string, number>
    overdue: number
  }
  risks: {
    total: number
    by_status: Record<string, number>
  }
}

export interface Token {
  access_token: string
  refresh_token: string
  token_type: string
}

export interface OperationLog {
  id: number
  user_name: string
  project_id?: number | null
  action: string
  target?: string | null
  description: string
  occurred_at: string
}

// 周会汇报页：汇报顺序与计时设置
export interface MeetingReportOrder {
  departments: string[]
  members: Record<string, string[]>
}

export interface MeetingTimerSettings {
  total_minutes: number
  person_threshold_minutes: number
}

/* 会议服务端计时状态（锚点 + 主控信息）。active=false 时仅 active/server_now/my_role 有效 */
export interface TimerState {
  active: boolean
  server_now: string
  my_role: 'controller' | 'assistant' | 'none'
  session?: number | null
  status?: 'idle' | 'running' | 'paused' | null
  total_base?: number | null
  total_started_at?: string | null
  current_presenter_key?: string | null
  segment_started_at?: string | null
  person_base?: Record<string, number> | null
  paused_reason?: 'manual' | 'controller_offline' | null
  controller_present?: boolean | null
  controller_online?: boolean | null
  controller_version?: number | null
  offline_seconds?: number | null
  release_seconds?: number | null
}

export interface AtRiskOwner {
  owner: string
  resolvable: boolean
  stalled: { name: string }[]
  pending: { name: string }[]
  stalled_count: number
  pending_count: number
}

export interface FollowupAuto {
  enabled: boolean
  mode: 'weekly' | 'fixed_days' | 'follow_meeting'
  weekday: number
  time: string
  interval_days: number
  follow: string[]
  last_run_date?: string
}

/* ---------- 留言讨论区 ---------- */

export interface SmtpConfig {
  host: string
  port: number
  ssl: boolean
  username: string
  sender: string
  password_set: boolean
}

export interface DiscussBoardInfo {
  enabled: boolean
  title?: string
  welcome_text?: string
  status?: string
  announcement?: string   // 公告 markdown 源文（公开展示于 /forum 顶部）
}

export interface DiscussAuthResult {
  token: string
  nickname: string
  email: string
}

export interface DiscussAttachment {
  type: 'image' | 'video'
  url: string
  name: string
  size: number
}

export interface DiscussMessage {
  id: number
  thread_id: number
  parent_id: number | null
  author_type: 'external' | 'internal'
  author_name: string
  content: string
  attachments: DiscussAttachment[]
  star: number
  created_at: string
  replies?: DiscussMessage[]
  // 内部管理端附加字段
  status?: string
  replied?: boolean
  ext_user_id?: number | null
  ext_email?: string | null
  ext_phone?: string | null
  ext_blocked?: boolean
}

export interface DiscussThreadList {
  total: number
  page: number
  size: number
  items: DiscussMessage[]
}

<template>
  <div class="shell">
    <!-- 左侧导航 -->
    <aside class="sidebar" :class="{ collapsed }">
      <div class="brand">
        <img :src="branding.logoSrc" alt="Logo" class="brand-logo" />
        <span class="brand-name" v-html="branding.data.brand_sidebar"></span>
      </div>

      <nav class="nav">
        <RouterLink to="/board" class="nav-item" active-class="active" :title="collapsed ? '项目看板' : undefined">
          <el-icon><Grid /></el-icon><span>项目看板</span>
        </RouterLink>
        <RouterLink to="/overview" class="nav-item" active-class="active" :title="collapsed ? '项目总览' : undefined">
          <el-icon><Tickets /></el-icon><span>项目总览</span>
        </RouterLink>
        <RouterLink to="/settings" class="nav-item" active-class="active" :title="collapsed ? '系统设置' : undefined">
          <el-icon><Setting /></el-icon><span>系统设置</span>
        </RouterLink>
        <!-- 内部论坛：管理员/项目经理可写，观察者只读；成员完全看不到 -->
        <RouterLink
          v-if="canSeeForum"
          to="/discussions" class="nav-item" active-class="active" :title="collapsed ? '内部论坛' : undefined"
        >
          <el-icon><ChatLineSquare /></el-icon><span>内部论坛</span>
          <span v-if="unreadMentions > 0" class="nav-dot">{{ unreadMentions > 99 ? '99+' : unreadMentions }}</span>
        </RouterLink>
        <RouterLink
          v-if="isAdmin && branding.data.sales_code_enabled"
          to="/sales-codes" class="nav-item" active-class="active" :title="collapsed ? '内部销售码管理' : undefined"
        >
          <el-icon><Ticket /></el-icon><span>内部销售码管理</span>
        </RouterLink>
        <RouterLink
          v-if="branding.data.discuss_enabled && hasAnyDiscussPerm"
          to="/discuss-admin" class="nav-item" active-class="active" :title="collapsed ? '留言讨论区' : undefined"
        >
          <el-icon><ChatDotRound /></el-icon><span>留言讨论区</span>
        </RouterLink>
      </nav>

      <div class="nav-foot">
        <div class="nav-item" :title="collapsed ? '个人信息' : undefined" @click="onCommand('profile')">
          <el-icon><User /></el-icon><span>个人信息</span>
        </div>
        <!-- 部署版本标记：确认线上构建是否为最新（version.ts 由 pre-commit 钩子自动更新） -->
        <div class="ver-tag" :title="`版本 ${APP_VERSION} · 更新 ${APP_UPDATED}`">
          <span>v{{ APP_VERSION }}</span>
          <span class="ver-time">{{ APP_UPDATED }}</span>
        </div>
      </div>
    </aside>

    <!-- 右侧主区 -->
    <div class="main">
      <header class="topbar">
        <div class="topbar-left">
          <el-icon class="collapse-btn" :title="collapsed ? '展开侧栏' : '收起侧栏'" @click="toggleSidebar">
            <Expand v-if="collapsed" /><Fold v-else />
          </el-icon>
          <div class="crumb">
            <slot name="crumb">项目管理</slot>
          </div>
        </div>
        <div class="top-actions">
          <div class="meeting-switch" :class="{ 'is-on': meeting.active }">
            <el-icon class="m-ico"><Calendar /></el-icon>
            <span class="m-label">周例会</span>
            <el-switch
              v-if="isAdmin"
              :model-value="meeting.active"
              @change="onToggleMeeting"
            />
            <span v-else class="m-state" :class="{ on: meeting.active }">
              {{ meeting.active ? '记录中' : '未开启' }}
            </span>
            <el-tooltip content="查看周会记录" placement="bottom">
              <el-button class="m-record-btn" :icon="Document" size="small" circle @click="recordVisible = true" />
            </el-tooltip>
            <!-- 进入全屏周会汇报：仅周会模式开启且管理员可见。
                 颜色区分：会议真正进行中(有主控在计时)显示绿色呼吸；周会刚开启未开始计时显示蓝色「待开始」 -->
            <el-tooltip v-if="isAdmin && meeting.active"
              :content="meetingLive ? '进入周会汇报（全屏）· 进行中' : '进入周会汇报（全屏）· 待开始'" placement="bottom">
              <el-button class="m-record-btn" :class="{ 'm-record-live': meetingLive }"
                :type="meetingLive ? 'success' : 'primary'" :icon="Monitor" size="small" circle @click="enterMeetingReport" />
            </el-tooltip>
          </div>
          <el-dropdown trigger="click" @command="onCommand">
            <span class="user">
              <span class="uname">{{ userName }}</span>
              <span class="avatar">{{ initial }}</span>
              <el-icon><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="settings">个人设置</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </header>

      <main class="content">
        <RouterView />
      </main>
    </div>

    <MeetingRecordDialog v-model:visible="recordVisible" :session="meeting.currentCount" />
    <MeetingConfirmDialog
      v-model:visible="confirmVisible"
      :default-session="confirmSession"
      @opened="recordVisible = true"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Document, Monitor } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { useMeetingStore } from '@/stores/meeting'
import { timerApi } from '@/api/resources'
import { forumApi } from '@/api/forum'
import MeetingRecordDialog from '@/components/MeetingRecordDialog.vue'
import MeetingConfirmDialog from '@/components/MeetingConfirmDialog.vue'
import { useBrandingStore } from '@/stores/branding'
import { APP_VERSION, APP_UPDATED } from '@/version'

const router = useRouter()
const auth = useAuthStore()
const meeting = useMeetingStore()
const branding = useBrandingStore()
const recordVisible = ref(false)
const confirmVisible = ref(false)
const confirmSession = ref(1)

// 侧边栏折叠（localStorage 记住偏好）
const collapsed = ref(localStorage.getItem('fpm_sidebar_collapsed') === '1')
function toggleSidebar() {
  collapsed.value = !collapsed.value
  localStorage.setItem('fpm_sidebar_collapsed', collapsed.value ? '1' : '0')
}

const userName = computed(() => auth.currentUser?.name ?? '')
const initial = computed(() => (auth.currentUser?.name ? auth.currentUser.name.slice(0, 1) : '我'))
const isAdmin = computed(() => auth.currentUser?.role === 'admin')
/* 内部论坛：管理员/项目经理可写，观察者只读；成员看不到入口 */
const canSeeForum = computed(() =>
  ['admin', 'project_manager', 'observer'].includes(auth.currentUser?.role || ''))

/* 未读提及红点：定时轮询 + 回到页面时立即刷新 */
const unreadMentions = ref(0)
let unreadTimer: ReturnType<typeof setInterval> | null = null
async function loadUnreadMentions() {
  if (!canSeeForum.value) return
  try {
    unreadMentions.value = (await forumApi.unreadMentions()).count
  } catch {
    // 静默：红点属增强功能
  }
}
/* 切回标签页/窗口时立刻拉一次——后台标签的定时器会被浏览器节流，
   只靠轮询会让红点延迟很久才出现 */
function onVisibilityChange() {
  if (document.visibilityState === 'visible') void loadUnreadMentions()
}
/* 有任一留言区权限才显示后台菜单（无权者进不去，与端点门控一致） */
const hasAnyDiscussPerm = computed(() => (auth.currentUser?.discuss_perms || []).length > 0)

function onCommand(cmd: string) {
  if (cmd === 'logout') {
    auth.logout()
    router.replace({ name: 'login' })
  } else if (cmd === 'profile') {
    router.push({ name: 'settings', query: { tab: 'profile' } })
  } else if (cmd === 'settings') {
    router.push({ name: 'settings' })
  }
}

/* 进入全屏周会汇报页：二次确认后跳转（按钮仅在管理员 + 周会模式开启时可见） */
async function enterMeetingReport() {
  try {
    await ElMessageBox.confirm(
      '要开周会了？是否进入全屏会议页面主持本次周会？进入后点击 ▶ 开始计时。',
      '进入周会汇报',
      { type: 'warning', confirmButtonText: '进入', cancelButtonText: '取消' },
    )
  } catch {
    return  // 用户取消
  }
  router.push('/meeting-report')
}

async function onToggleMeeting(val: string | number | boolean) {
  const next = Boolean(val)
  if (next) {
    // 开启：取最新状态，判断是否进入新周期（上次会议日期 + N 天后）
    await meeting.load()
    const st = meeting.state
    const session = st?.next_count ?? st?.calibration_count ?? meeting.currentCount ?? 1
    const newCycle = !!st && !!st.can_open_new_cycle
    if (newCycle) {
      try {
        await ElMessageBox.confirm(
          `上轮周会已经结束超过${st?.new_cycle_days ?? 3}天，现在开启周会模式将进入新的第${session}次周会周期，新周会记录将开启。`,
          '开启新周期周会',
          { type: 'warning', confirmButtonText: '确认开启', cancelButtonText: '取消' },
        )
      } catch {
        return  // 用户取消，开关回弹
      }
    }
    confirmSession.value = session
    confirmVisible.value = true   // 打开信息确认窗（确认后才真正开启）
  } else {
    // 关闭：归档当前周会并关闭模式（后端校验：会议进行中时仅主控端可结束）
    try {
      await meeting.closeMeeting()
      ElMessage.info('已结束本次周会并归档')
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail
      // 仅主控可结束：开关受 meeting.active 控制，失败后自动回弹为"开"
      ElMessage.error(detail || '操作失败（需要管理员权限）')
    }
  }
  await refreshMeetingLive()  // 开/关后立即刷新「进行中」状态
}

/* 会议是否真正进行中（有主控在计时：running/paused）——决定全屏按钮蓝（待开始）/绿（进行中）。
   仅周会模式开启时查询；空 client_id 只读状态，不参与主控认领。 */
const meetingLive = ref(false)
async function refreshMeetingLive() {
  if (!meeting.active) { meetingLive.value = false; return }
  try {
    const st = await timerApi.state('')
    meetingLive.value = !!st.active && (st.status === 'running' || st.status === 'paused')
  } catch {
    meetingLive.value = false
  }
}
let liveTimer: ReturnType<typeof setInterval> | null = null

onMounted(async () => {
  if (!auth.currentUser) await auth.fetchCurrentUser()
  await meeting.load()
  if (meeting.active && isAdmin.value) {
    ElMessage.info('现在系统在公司周例会记录状态')
  }
  await refreshMeetingLive()
  // 低频轮询（12s）：反映他端「开始/暂停计时」导致的进行中状态变化（仅 active 时发请求）
  liveTimer = setInterval(refreshMeetingLive, 12000)
  // 未读提及（30s 一轮；打开论坛或切回标签页时立即刷新）
  void loadUnreadMentions()
  unreadTimer = setInterval(loadUnreadMentions, 30000)
  document.addEventListener('visibilitychange', onVisibilityChange)
  window.addEventListener('focus', loadUnreadMentions)
})

onBeforeUnmount(() => {
  if (liveTimer) clearInterval(liveTimer)
  if (unreadTimer) clearInterval(unreadTimer)
  document.removeEventListener('visibilitychange', onVisibilityChange)
  window.removeEventListener('focus', loadUnreadMentions)
})
</script>

<style scoped>
.shell {
  display: flex;
  height: 100vh;
  overflow: hidden;
}

/* 侧栏 */
.sidebar {
  width: var(--sidebar-w);
  flex-shrink: 0;
  background: var(--c-sidebar);
  color: var(--c-on-dark);
  display: flex;
  flex-direction: column;
  padding: var(--sp-5) var(--sp-3);
  transition: width 0.2s ease;
  overflow: hidden;
}
/* 折叠态：只留图标，宽度收窄 */
.sidebar.collapsed { width: 64px; padding-left: var(--sp-2); padding-right: var(--sp-2); }
.sidebar.collapsed .brand { padding-bottom: var(--sp-4); }
.sidebar.collapsed .brand-logo { width: 40px; }
.sidebar.collapsed .brand-name { display: none; }
.sidebar.collapsed .nav-item { justify-content: center; padding-left: 0; padding-right: 0; gap: 0; }
.sidebar.collapsed .nav-item span { display: none; }
.brand {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--sp-2);
  padding: 0 var(--sp-2) var(--sp-6);
}
.brand-logo {
  width: 120px;
  height: auto;
  object-fit: contain;
  display: block;
}
.brand-name {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 22px;
  letter-spacing: -0.02em;
  color: var(--c-on-dark);
  text-align: center;
}
.brand-name :deep(.brand-accent) { color: var(--c-accent); }

.nav { display: flex; flex-direction: column; gap: 2px; flex: 1; }
.nav-foot { padding-top: var(--sp-3); border-top: 1px solid var(--c-sidebar-hover); }

/* 部署版本标记 */
.ver-tag {
  display: flex; flex-direction: column; align-items: center; gap: 1px;
  padding: var(--sp-2) 0 2px;
  font-size: 11px; line-height: 1.3;
  color: var(--c-on-dark-dim); opacity: 0.6;
  user-select: text;
}
.ver-time { font-size: 10px; opacity: 0.8; }
.sidebar.collapsed .ver-time { display: none; }

.nav-item {
  display: flex;
  align-items: center;
  gap: var(--sp-3);
  padding: 10px var(--sp-3);
  border-radius: var(--r-sm);
  color: var(--c-on-dark-dim);
  font-weight: 500;
  cursor: pointer;
  transition: background 0.15s, color 0.15s;
}
.nav-item:hover { background: var(--c-sidebar-hover); color: var(--c-on-dark); }
.nav-item.active {
  background: var(--c-accent);
  color: #fff;
}
.nav-item.disabled { opacity: 0.4; cursor: not-allowed; }
.nav-item.disabled:hover { background: transparent; color: var(--c-on-dark-dim); }
/* 内部论坛未读提及红点 */
.nav-dot {
  margin-left: auto; min-width: 18px; height: 18px; padding: 0 5px;
  display: inline-flex; align-items: center; justify-content: center;
  border-radius: 999px; background: #e5484d; color: #fff;
  font-size: 11px; font-weight: 700; line-height: 1;
}
.sidebar.collapsed .nav-dot {
  position: absolute; top: 4px; right: 4px; margin: 0;
  min-width: 8px; height: 8px; padding: 0; font-size: 0;
}

/* 主区 */
.main { flex: 1; display: flex; flex-direction: column; min-width: 0; }
.topbar {
  height: var(--topbar-h);
  flex-shrink: 0;
  background: var(--c-surface);
  border-bottom: 1px solid var(--c-border);
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--sp-6);
}
.crumb { font-family: var(--font-display); font-weight: 600; color: var(--c-ink-2); }
.topbar-left { display: flex; align-items: center; gap: var(--sp-4); }
.collapse-btn { cursor: pointer; font-size: 20px; color: var(--c-ink-3); transition: color 0.15s; }
.collapse-btn:hover { color: var(--c-accent); }
.top-actions { display: flex; align-items: center; gap: var(--sp-4); }
.meeting-switch {
  display: flex; align-items: center; gap: var(--sp-2);
  padding: 5px 12px; border-radius: 999px;
  background: var(--c-surface-2); transition: background 0.2s;
}
.meeting-switch.is-on { background: #e8f0fe; }
.m-ico { font-size: 16px; color: var(--c-ink-3); }
.meeting-switch.is-on .m-ico { color: #1a73e8; }
.m-label { font-size: 13px; font-weight: 600; color: var(--c-ink-2); }
.meeting-switch.is-on .m-label { color: #1a73e8; }
.m-state { font-size: 12px; font-weight: 600; color: var(--c-ink-3); }
.m-state.on { color: #1a73e8; }
/* 全屏汇报「进行中」绿色按钮：轻微呼吸光晕，提示会议进行中 */
.m-record-live { animation: live-pulse 2s ease-in-out infinite; }
@keyframes live-pulse {
  0%, 100% { box-shadow: 0 0 0 0 rgba(26, 127, 75, 0.4); }
  50% { box-shadow: 0 0 0 5px rgba(26, 127, 75, 0); }
}
@media (prefers-reduced-motion: reduce) { .m-record-live { animation: none; } }
.user { display: flex; align-items: center; gap: var(--sp-2); cursor: pointer; color: var(--c-ink-2); }
.uname { font-weight: 600; font-size: 13px; color: var(--c-ink-2); }
.avatar {
  width: 32px; height: 32px;
  display: grid; place-items: center;
  background: var(--c-accent-soft);
  color: var(--c-accent);
  border-radius: 50%;
  font-weight: 600;
}
.content { flex: 1; overflow-y: auto; }
</style>

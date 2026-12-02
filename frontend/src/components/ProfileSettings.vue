<template>
  <div class="profile">
    <div class="pf-card">
      <div class="pf-avatar-wrap">
        <img v-if="avatarSrc" :src="avatarSrc" class="pf-avatar" alt="头像" />
        <div v-else class="pf-avatar pf-avatar-fallback">{{ initial }}</div>
        <div v-if="uploading" class="pf-uploading">上传中…</div>
        <el-upload
          :show-file-list="false"
          accept="image/jpeg,image/png,image/gif,image/bmp"
          :before-upload="beforeUpload"
          :http-request="doUpload"
          class="pf-slot"
        >
          <el-button size="small" type="primary" :loading="uploading">更换头像</el-button>
        </el-upload>
      </div>
      <div class="pf-info">
        <div class="pf-name">{{ user?.name || '—' }}</div>
        <div class="pf-meta">{{ roleLabel }}<span v-if="user?.department"> · {{ user.department }}</span></div>
        <div class="pf-tip">
          支持 JPG / PNG / GIF / BMP，不超过 {{ maxMB }}MB。JPG/PNG/BMP 会自动居中裁剪为
          {{ size }}×{{ size }} 像素；GIF 保留动画（边长不超过 {{ size * 2 }} 像素）。
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import type { UploadRequestOptions } from 'element-plus'
import { userApi } from '@/api/resources'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const uploading = ref(false)
const maxMB = 2
const size = 200

const user = computed(() => auth.currentUser)
const initial = computed(() => (user.value?.name ? user.value.name.slice(0, 1) : '?'))

/* 自定义头像存相对路径；飞书登录带的是外链 */
const avatarSrc = computed(() => {
  const url = user.value?.avatar_url || ''
  return url ? `${url}${url.includes('?') ? '&' : '?'}v=${avatarVersion.value}` : ''
})
/* 换头像后要破除浏览器缓存 */
const avatarVersion = ref(Date.now())

const roleLabel = computed(() => {
  const r = user.value?.role
  return ({ admin: '管理员', project_manager: '项目经理', observer: '观察者', member: '成员' } as Record<string, string>)[r || ''] || r || ''
})

function beforeUpload(file: File): boolean {
  const ext = '.' + (file.name.split('.').pop() || '').toLowerCase()
  if (![".jpg", ".jpeg", ".png", ".gif", ".bmp"].includes(ext)) {
    ElMessage.error('仅支持 JPG / PNG / GIF / BMP 格式头像')
    return false
  }
  if (file.size > maxMB * 1024 * 1024) {
    ElMessage.error(`头像不能超过 ${maxMB}MB`)
    return false
  }
  return true
}

async function doUpload(opt: UploadRequestOptions) {
  uploading.value = true
  try {
    await userApi.uploadAvatar(opt.file)
    await auth.fetchCurrentUser()
    avatarVersion.value = Date.now()
    ElMessage.success('头像已更新')
  } catch (err) {
    ElMessage.error(errMsg(err))
  } finally {
    uploading.value = false
  }
}

function errMsg(err: unknown): string {
  const e = err as { code?: string; response?: { status?: number; data?: { detail?: string } } }
  return e?.response?.data?.detail
    || (e?.code === 'ECONNABORTED' ? '上传超时，请重试' : '上传失败，请重试')
}

onMounted(() => { if (!auth.currentUser) void auth.fetchCurrentUser() })
</script>

<style scoped>
.profile { padding: var(--sp-4) 0; }
.pf-card { display: flex; gap: var(--sp-5); align-items: flex-start; }
.pf-avatar-wrap { display: flex; flex-direction: column; align-items: center; gap: 10px; position: relative; }
.pf-avatar {
  width: 104px; height: 104px; border-radius: 50%; object-fit: cover;
  border: 1px solid var(--c-border); background: var(--c-surface-2);
}
.pf-avatar-fallback {
  display: flex; align-items: center; justify-content: center;
  font-size: 38px; font-weight: 700;
  background: var(--c-accent-soft, #eef3ff); color: var(--c-accent, #1a73e8);
}
.pf-uploading { font-size: 12px; color: var(--c-accent, #1a73e8); }
.pf-slot { display: inline-flex; }
.pf-info { flex: 1; min-width: 0; padding-top: 6px; }
.pf-name { font-size: 20px; font-weight: 700; }
.pf-meta { font-size: 13px; color: var(--c-ink-2); margin-top: 4px; }
.pf-tip { font-size: 12px; color: var(--c-ink-3); margin-top: 14px; line-height: 1.6; max-width: 520px; }
</style>

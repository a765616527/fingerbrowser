<script setup>
import { reactive, ref, onMounted, onActivated } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api, fmtTime } from '../api'
import { shared, loadGroups } from '../store'

const loading = ref(false)
const dlg = reactive({ visible: false, id: null, name: '', remark: '' })

async function load() {
  loading.value = true
  try { await loadGroups() } finally { loading.value = false }
}
onMounted(load)
onActivated(load)

function edit(row = null) {
  Object.assign(dlg, { visible: true, id: row?.id || null, name: row?.name || '', remark: row?.remark || '' })
}
async function save() {
  if (!dlg.name.trim()) return ElMessage.warning('请输入分组名称')
  if (dlg.id) await api.put(`/api/groups/${dlg.id}`, { name: dlg.name, remark: dlg.remark })
  else await api.post('/api/groups', { name: dlg.name, remark: dlg.remark })
  dlg.visible = false
  ElMessage.success('已保存')
  load()
}
async function remove(row) {
  await ElMessageBox.confirm(`删除分组「${row.name}」？其中的 ${row.profile_count} 个环境会变为未分组，不会被删除。`, '删除分组', { type: 'warning' })
  await api.del(`/api/groups/${row.id}`)
  ElMessage.success('已删除')
  load()
}
</script>

<template>
  <div class="page">
    <div class="page-head">
      <h2 class="page-title">分组 <span class="count num">{{ shared.groups.length }}</span></h2>
      <div class="grow" />
      <el-button type="primary" icon="Plus" @click="edit()">新建分组</el-button>
    </div>
    <div class="table-area">
      <el-table :data="shared.groups" v-loading="loading" height="100%">
        <template #empty>
          <div class="empty">
            <p class="empty-title">还没有分组</p>
            <p>按项目、平台或负责人给环境归类，环境列表上方可以按分组筛选。</p>
          </div>
        </template>
        <el-table-column label="名称" prop="name" min-width="160" />
        <el-table-column label="环境数" prop="profile_count" width="100" />
        <el-table-column label="备注" prop="remark" min-width="200" show-overflow-tooltip />
        <el-table-column label="创建时间" width="180">
          <template #default="{ row }">{{ fmtTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="" width="120" fixed="right" align="right">
          <template #default="{ row }">
            <el-button size="small" link @click="edit(row)">编辑</el-button>
            <el-button size="small" link type="danger" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
    <el-dialog v-model="dlg.visible" :title="dlg.id ? '编辑分组' : '新建分组'" width="440px">
      <el-form label-width="60px">
        <el-form-item label="名称"><el-input v-model="dlg.name" maxlength="40" @keyup.enter="save" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="dlg.remark" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dlg.visible = false">取消</el-button>
        <el-button type="primary" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.table-area { flex: 1; min-height: 0; margin: 0 -28px; }
.table-area :deep(.el-table) { padding: 0 16px; }
.empty { padding: 56px 0 40px; color: var(--slate); }
.empty p { margin: 0 0 6px; }
.empty .empty-title { color: var(--ink); font-size: 15px; font-weight: 600; }
</style>

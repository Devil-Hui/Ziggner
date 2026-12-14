import { describe, it, expect } from 'vitest'
import { packs } from '@/i18n'
import type { Translations } from '@/i18n'

const resolve = (obj: Record<string, unknown>, path: string): string => {
  let cur: unknown = obj
  for (const k of path.split('.')) {
    if (cur == null || typeof cur !== 'object') return path
    cur = (cur as Record<string, unknown>)[k]
  }
  return typeof cur === 'string' ? cur : path
}

// Every key that the i18n migration introduced must actually resolve.
const MIGRATED = [
 'i18nMigration.admin.taskCenter.viewAllTasks','i18nMigration.admin.imageCropper.loadFailed',
 'i18nMigration.admin.media.imageUploadHint','i18nMigration.admin.media.videoUploadHint',
 'i18nMigration.common.pagination.total','i18nMigration.common.pagination.pageSize','i18nMigration.common.pagination.perPage',
 'i18nMigration.store.chat.cartShare','i18nMigration.store.chat.sending','i18nMigration.store.chat.delivered','i18nMigration.store.chat.read',
 'i18nMigration.common.confirmAdd','i18nMigration.store.chat.viewProduct','i18nMigration.store.chat.viewOrder',
 'i18nMigration.common.imageLoadFailed','i18nMigration.common.retry','i18nMigration.common.reload',
 'i18nMigration.common.errorState.title','i18nMigration.common.errorState.message',
 'i18nMigration.common.language.zh','i18nMigration.common.language.zhShort',
 'i18nMigration.store.chat.consultProduct','i18nMigration.store.chat.sendToAgent','i18nMigration.store.chat.relatedOrder',
]

describe('migrated i18n keys resolve in every pack', () => {
  for (const [lang, pack] of Object.entries(packs)) {
    it(`all keys resolve in ${lang}`, () => {
      const bad = MIGRATED.filter(k => resolve(pack as unknown as Record<string, unknown>, k) === k)
      expect(bad, `unresolved in ${lang}`).toEqual([])
    })
  }
})

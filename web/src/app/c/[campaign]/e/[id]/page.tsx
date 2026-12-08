'use client'

import { useEffect, useState } from 'react'
import { useParams, useRouter } from 'next/navigation'

import { Shell } from '@/components/product/Shell'
import { EntityProfile } from '@/components/product/EntityProfile'
import { describeFailure, labAPI, type EntityRead } from '@/lib/api'
import { useRuns } from '@/lib/role'

/**
 * One entity, at its own address, so it can be bookmarked and sent.
 * The shell section follows the seat. `runs === true`, never `!== false`:
 * `useRuns` is `null` while resolving and must land on the player-safe tab.
 */
export default function EntityPage() {
  const params = useParams<{ campaign: string; id: string }>()
  const router = useRouter()
  // Decoded here because `useParams` does not, and ids carry a colon
  // (`cos:strahd-von-zarovich`) that every link encodes.
  const campaign = decodeURIComponent(params.campaign)
  const entityId = decodeURIComponent(params.id)

  const runs = useRuns(campaign)

  const [entity, setEntity] = useState<EntityRead | null>(null)
  const [failed, setFailed] = useState('')

  useEffect(() => {
    let cancelled = false
    labAPI
      .entity(entityId, campaign)
      .then((found) => !cancelled && setEntity(found))
      .catch((error) => !cancelled && setFailed(describeFailure(error)))
    return () => {
      cancelled = true
    }
  }, [entityId, campaign])

  return (
    <Shell campaign={campaign} section={runs === true ? 'library' : 'cast'}>
      {failed && (
        <p className="mx-auto max-w-3xl px-6 py-12 text-ui text-ink-dim">
          {failed.includes('404')
            ? `This table holds nothing called ${entityId}.`
            : 'Could not reach the API.'}
        </p>
      )}
      {entity && (
        <EntityProfile
          entity={entity}
          campaign={campaign}
          onOpenSection={(id) =>
            router.push(`/c/${campaign}/s/${encodeURIComponent(id)}`)
          }
        />
      )}
    </Shell>
  )
}
